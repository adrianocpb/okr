"""Cadastro de usuários: dados, vínculos com empresas, perfil e senha.

Só o Administrador chega a estas operações; a verificação fica nas views.
"""

import secrets
from collections.abc import Iterable

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction

from apps.auditoria.models import RegistroAlteracao
from apps.auditoria.services import registrar_alteracao
from apps.cadastros.models import Area, Empresa
from apps.contas.models import Usuario, VinculoUsuarioEmpresa
from apps.core import services as core
from apps.core.acesso import Ator

Acao = RegistroAlteracao.Acao

# Sem caracteres que se confundem ao copiar (0/O, 1/l/I).
_ALFABETO_SENHA = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def gerar_senha_temporaria(tamanho: int = 14) -> str:
    return "".join(secrets.choice(_ALFABETO_SENHA) for _ in range(tamanho))


def normalizar_email(email: str) -> str:
    return (email or "").strip().lower()


def _validar(
    *,
    nome: str,
    email: str,
    administrador: bool,
    ve_todas_empresas: bool,
    empresas_ids: set[int],
    ja_vinculadas: set[int] = frozenset(),
    usuario_id: int | None = None,
) -> dict[int, Empresa]:
    """Reúne todos os erros do cadastro de uma vez; devolve as empresas escolhidas."""
    erros = {}
    if not nome.strip():
        erros["nome"] = "Informe o nome."
    try:
        validate_email(email)
    except ValidationError:
        erros["email"] = "Informe um e-mail válido."
    else:
        if Usuario.objects.filter(username=email).exclude(pk=usuario_id).exists():
            erros["email"] = "Já existe uma conta com este e-mail."

    empresas = Empresa.objects.in_bulk(empresas_ids)
    arquivadas = [e.sigla for pk, e in empresas.items() if e.arquivado and pk not in ja_vinculadas]
    if set(empresas) != empresas_ids:
        erros["empresas"] = "Selecione apenas empresas disponíveis."
    elif arquivadas:
        siglas = ", ".join(arquivadas)
        erros["empresas"] = f"Empresa arquivada não pode receber novos vínculos: {siglas}."
    elif not empresas_ids and not (administrador or ve_todas_empresas):
        erros["empresas"] = "Selecione ao menos uma empresa. É ela que define o que o usuário vê."
    if erros:
        raise ValidationError(erros)
    return empresas


# Acesso às áreas de uma empresa: None = todas; vazio = só os objetivos da empresa toda.
Areas = frozenset[int] | None


def _areas_dos_vinculos(usuario: Usuario) -> dict[int, Areas]:
    return {
        v.empresa_id: None if v.todas_areas else frozenset(a.pk for a in v.areas.all())
        for v in usuario.vinculos.prefetch_related("areas")
    }


def _resolver_areas(empresas_ids: set[int], areas_por_empresa, atuais: dict[int, Areas]):
    """Áreas de cada empresa escolhida. A empresa que não vier em `areas_por_empresa`
    mantém o acesso atual ou, se for nova, recebe todas as áreas."""
    escolhidas = {}
    for pk in empresas_ids:
        areas = (areas_por_empresa or {}).get(pk, atuais.get(pk))
        escolhidas[pk] = None if areas is None else frozenset(areas)
    ids = frozenset().union(*(areas for areas in escolhidas.values() if areas))
    mantidas = frozenset().union(*(areas for areas in atuais.values() if areas))
    registros = Area.objects.in_bulk(ids)
    for pk, areas in escolhidas.items():
        for area_id in areas or ():
            area = registros.get(area_id)
            if area is None or area.empresa_id != pk:
                raise ValidationError({"areas": "Selecione apenas áreas da própria empresa."})
            if area.arquivado and area_id not in mantidas:
                raise ValidationError(
                    {"areas": f"Área arquivada não pode ser escolhida: {area.nome}."}
                )
    return escolhidas


def _definir_areas(vinculo: VinculoUsuarioEmpresa, areas: Areas) -> None:
    vinculo.todas_areas = areas is None
    vinculo.save(update_fields=["todas_areas"])
    vinculo.areas.set(areas or ())


def _alterar_areas(usuario: Usuario, areas_por_empresa: dict[int, Areas], ator: Ator) -> None:
    """Muda o acesso às áreas em empresas já vinculadas, com auditoria."""
    vinculos = usuario.vinculos.filter(empresa__in=areas_por_empresa).select_related("empresa")
    for vinculo in vinculos.order_by("empresa__sigla"):
        antes = vinculo.acesso
        _definir_areas(vinculo, areas_por_empresa[vinculo.empresa_id])
        sigla = vinculo.empresa.sigla
        registrar_alteracao(
            objeto=usuario,
            acao=Acao.ALTERACAO,
            ator=ator,
            alteracoes={
                "acesso": {"antes": f"{sigla}: {antes}", "depois": f"{sigla}: {vinculo.acesso}"}
            },
            empresa_id=vinculo.empresa_id,
        )


def _alterar_vinculos(
    usuario: Usuario,
    *,
    adicionar: Iterable[Empresa],
    remover: Iterable[Empresa],
    areas_por_empresa: dict[int, Areas],
    ator: Ator,
) -> None:
    mudancas = [(e, Acao.DESVINCULO) for e in remover] + [(e, Acao.VINCULO) for e in adicionar]
    for empresa, acao in mudancas:
        if acao == Acao.VINCULO:
            vinculo = VinculoUsuarioEmpresa.objects.create(usuario=usuario, empresa=empresa)
            _definir_areas(vinculo, areas_por_empresa[empresa.pk])
            alteracoes = {
                "empresa": {"antes": None, "depois": str(empresa)},
                "acesso": {"antes": None, "depois": vinculo.acesso},
            }
        else:
            VinculoUsuarioEmpresa.objects.filter(usuario=usuario, empresa=empresa).delete()
            alteracoes = {"empresa": {"antes": str(empresa), "depois": None}}
        registrar_alteracao(
            objeto=usuario,
            acao=acao,
            ator=ator,
            alteracoes=alteracoes,
            empresa_id=empresa.pk,
        )


@transaction.atomic
def criar_usuario(
    *,
    nome: str,
    email: str,
    ator: Ator,
    administrador: bool = False,
    ve_todas_empresas: bool = False,
    empresas_ids: Iterable[int] = (),
    areas_por_empresa: dict[int, Iterable[int] | None] | None = None,
) -> tuple[Usuario, str]:
    """Cria a conta e devolve a senha temporária, que só é exibida uma vez."""
    email = normalizar_email(email)
    empresas = _validar(
        nome=nome,
        email=email,
        administrador=administrador,
        ve_todas_empresas=ve_todas_empresas,
        empresas_ids=set(empresas_ids),
    )
    areas = _resolver_areas(set(empresas), areas_por_empresa, {})
    senha = gerar_senha_temporaria()
    usuario = Usuario(
        username=email,
        email=email,
        nome=nome,
        is_staff=administrador,
        ve_todas_empresas=ve_todas_empresas,
        deve_trocar_senha=True,
    )
    usuario.set_password(senha)
    core.criar(usuario, ator=ator)
    _alterar_vinculos(
        usuario,
        adicionar=sorted(empresas.values(), key=lambda e: e.sigla),
        remover=[],
        areas_por_empresa=areas,
        ator=ator,
    )
    return usuario, senha


@transaction.atomic
def atualizar_usuario(
    usuario: Usuario,
    *,
    nome: str,
    email: str,
    administrador: bool,
    empresas_ids: Iterable[int],
    ve_todas_empresas: bool | None = None,
    areas_por_empresa: dict[int, Iterable[int] | None] | None = None,
    versao: int,
    ator: Ator,
) -> Usuario:
    """Atualiza dados, perfil e vínculos. Trocar o e-mail troca também o login."""
    email = normalizar_email(email)
    if usuario.pk == ator.usuario_id and usuario.administrador and not administrador:
        raise ValidationError(
            {"administrador": "Você não pode retirar o próprio acesso de administrador."}
        )
    if ve_todas_empresas is None:
        ve_todas_empresas = usuario.ve_todas_empresas
    areas_atuais = _areas_dos_vinculos(usuario)
    atuais = set(areas_atuais)
    escolhidas = set(empresas_ids)
    empresas = _validar(
        nome=nome,
        email=email,
        administrador=administrador,
        ve_todas_empresas=ve_todas_empresas,
        empresas_ids=escolhidas,
        ja_vinculadas=atuais,
        usuario_id=usuario.pk,
    )
    areas = _resolver_areas(escolhidas, areas_por_empresa, areas_atuais)
    mudaram = {pk: areas[pk] for pk in escolhidas & atuais if areas[pk] != areas_atuais[pk]}
    versao_antes = usuario.versao
    dados = {
        "nome": nome,
        "email": email,
        "username": email,
        "is_staff": administrador,
        "ve_todas_empresas": ve_todas_empresas,
    }
    if not administrador:
        dados["is_superuser"] = False
    atualizado = core.atualizar(usuario, dados, versao_esperada=versao, ator=ator)
    if escolhidas != atuais or mudaram:
        if atualizado.versao == versao_antes:
            core.confirmar_versao(atualizado, versao)
        _alterar_vinculos(
            atualizado,
            adicionar=sorted((empresas[pk] for pk in escolhidas - atuais), key=lambda e: e.sigla),
            remover=Empresa.objects.filter(pk__in=atuais - escolhidas).order_by("sigla"),
            areas_por_empresa=areas,
            ator=ator,
        )
        _alterar_areas(atualizado, mudaram, ator)
    return atualizado


def redefinir_senha(usuario: Usuario) -> str:
    if not usuario.email:
        raise ValidationError("Informe o e-mail deste usuário antes de gerar a senha.")
    senha = gerar_senha_temporaria()
    usuario.set_password(senha)
    usuario.deve_trocar_senha = True
    usuario.save(update_fields=["password", "deve_trocar_senha"])
    return senha


def definir_ativo(usuario: Usuario, ativo: bool, *, ator: Ator) -> Usuario:
    """Usuário desativado não entra no sistema nem recebe novas responsabilidades; as
    atuais e o histórico são mantidos."""
    if usuario.pk == ator.usuario_id and not ativo:
        raise ValidationError("Você não pode desativar a própria conta.")
    return core.atualizar(usuario, {"is_active": ativo}, versao_esperada=usuario.versao, ator=ator)
