"""Regras de gravação de empresas e ciclos."""

from datetime import date

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.auditoria.models import RegistroAlteracao
from apps.cadastros import selectors
from apps.cadastros.models import Area, Ciclo, Dimensao, Empresa
from apps.core import services
from apps.core.acesso import Ator, EscopoAcesso
from apps.core.datas import fim_do_periodo, somar_meses
from apps.core.erros import ErroDeNegocio, PermissaoNegada

Acao = RegistroAlteracao.Acao


def _gravar_protegido(funcao, mensagem_duplicidade: str):
    """Converte violação de unicidade do banco (corrida entre duas gravações) em erro amigável."""
    try:
        with transaction.atomic():
            return funcao()
    except IntegrityError as exc:
        raise ErroDeNegocio(mensagem_duplicidade) from exc


# ---------------------------------------------------------------- empresas


def criar_empresa(*, nome: str, sigla: str, ator: Ator, escopo: EscopoAcesso) -> Empresa:
    if not escopo.administrador:
        raise PermissaoNegada("Somente administradores podem cadastrar empresas.")
    return _gravar_protegido(
        lambda: services.criar(Empresa(nome=nome, sigla=sigla), ator=ator),
        "Já existe uma empresa com este nome ou sigla.",
    )


def atualizar_empresa(
    empresa_id: int, *, nome: str, sigla: str, versao: int, ator: Ator, escopo: EscopoAcesso
) -> Empresa:
    empresa = selectors.obter_empresa(escopo, empresa_id)
    return _gravar_protegido(
        lambda: services.atualizar(
            empresa, {"nome": nome, "sigla": sigla}, versao_esperada=versao, ator=ator
        ),
        "Já existe uma empresa com este nome ou sigla.",
    )


def arquivar_empresa(empresa_id: int, *, versao: int, ator: Ator, escopo: EscopoAcesso) -> Empresa:
    empresa = selectors.obter_empresa(escopo, empresa_id)
    return services.arquivar(empresa, versao_esperada=versao, ator=ator)


def reativar_empresa(empresa_id: int, *, versao: int, ator: Ator, escopo: EscopoAcesso) -> Empresa:
    empresa = selectors.obter_empresa(escopo, empresa_id)
    return services.reativar(empresa, versao_esperada=versao, ator=ator)


# ------------------------------------------------------------------- áreas

MENSAGEM_AREA_DUPLICADA = "Esta empresa já tem uma área com este nome."


def _exigir_administrador(escopo: EscopoAcesso) -> None:
    if not escopo.administrador:
        raise PermissaoNegada("Somente administradores podem fazer este cadastro.")


def criar_area(*, empresa_id: int, nome: str, ator: Ator, escopo: EscopoAcesso) -> Area:
    _exigir_administrador(escopo)
    empresa = selectors.obter_empresa(escopo, empresa_id)
    if empresa.arquivado:
        raise ErroDeNegocio("Empresa arquivada não pode receber novas áreas.")
    return _gravar_protegido(
        lambda: services.criar(Area(empresa=empresa, nome=nome), ator=ator), MENSAGEM_AREA_DUPLICADA
    )


def renomear_area(
    area_id: int, *, nome: str, versao: int, ator: Ator, escopo: EscopoAcesso
) -> Area:
    _exigir_administrador(escopo)
    area = selectors.obter_area(escopo, area_id)
    return _gravar_protegido(
        lambda: services.atualizar(area, {"nome": nome}, versao_esperada=versao, ator=ator),
        MENSAGEM_AREA_DUPLICADA,
    )


def alternar_area(area_id: int, *, versao: int, ator: Ator, escopo: EscopoAcesso) -> Area:
    """Arquiva a área ativa ou reativa a arquivada. Os objetivos dela não mudam."""
    _exigir_administrador(escopo)
    area = selectors.obter_area(escopo, area_id)
    operacao = services.reativar if area.arquivado else services.arquivar
    return operacao(area, versao_esperada=versao, ator=ator)


# --------------------------------------------------------------- dimensões

MENSAGEM_DIMENSAO_DUPLICADA = "Já existe uma dimensão com este nome."


def criar_dimensao(*, nome: str, ator: Ator, escopo: EscopoAcesso) -> Dimensao:
    _exigir_administrador(escopo)
    return _gravar_protegido(
        lambda: services.criar(Dimensao(nome=nome), ator=ator), MENSAGEM_DIMENSAO_DUPLICADA
    )


def renomear_dimensao(
    dimensao_id: int, *, nome: str, versao: int, ator: Ator, escopo: EscopoAcesso
) -> Dimensao:
    _exigir_administrador(escopo)
    dimensao = selectors.obter_dimensao(dimensao_id)
    return _gravar_protegido(
        lambda: services.atualizar(dimensao, {"nome": nome}, versao_esperada=versao, ator=ator),
        MENSAGEM_DIMENSAO_DUPLICADA,
    )


def alternar_dimensao(
    dimensao_id: int, *, versao: int, ator: Ator, escopo: EscopoAcesso
) -> Dimensao:
    """Arquiva a dimensão ativa ou reativa a arquivada. Os KRs dela não mudam."""
    _exigir_administrador(escopo)
    dimensao = selectors.obter_dimensao(dimensao_id)
    operacao = services.reativar if dimensao.arquivado else services.arquivar
    return operacao(dimensao, versao_esperada=versao, ator=ator)


# ------------------------------------------------------------------ ciclos

MENSAGEM_CICLO_DUPLICADO = "Já existe um ciclo ativo igual para esta empresa."
NOMES_SUBCICLO = {Ciclo.Tipo.TRIMESTRAL: "trimestre", Ciclo.Tipo.BIMESTRAL: "bimestre"}


def periodo_padrao_do_subciclo(anual: Ciclo, tipo: str, numero: int) -> tuple[date, date] | None:
    """Datas sugeridas: blocos de 3 meses (trimestre) ou 2 meses (bimestre) a partir do
    início do ano. Só há sugestão quando o ciclo anual começa no dia 1 e dura 12 meses.
    """
    if not anual_regular(anual):
        return None
    meses = Ciclo.SUBCICLOS[tipo][1]
    inicio = somar_meses(anual.data_inicio, meses * (numero - 1))
    return inicio, fim_do_periodo(inicio, meses)


def periodo_padrao_do_trimestre(anual: Ciclo, trimestre: int) -> tuple[date, date] | None:
    return periodo_padrao_do_subciclo(anual, Ciclo.Tipo.TRIMESTRAL, trimestre)


def anual_regular(anual: Ciclo) -> bool:
    return anual.data_inicio.day == 1 and anual.data_fim == fim_do_periodo(anual.data_inicio, 12)


def exigir_empresa_inteira(escopo: EscopoAcesso, empresa_id: int) -> None:
    """Os ciclos valem para todas as áreas: quem vê só algumas consulta, mas não altera."""
    if not escopo.ve_empresa_inteira(empresa_id):
        raise PermissaoNegada("Só quem vê todas as áreas da empresa pode alterar os ciclos dela.")


@transaction.atomic
def criar_ciclo_anual(
    *,
    empresa_id: int,
    ano: int,
    data_inicio: date | None = None,
    data_fim: date | None = None,
    dividir_trimestres: bool = False,
    dividir_bimestres: bool = False,
    ator: Ator,
    escopo: EscopoAcesso,
) -> Ciclo:
    """Cria um ciclo anual. Sem datas, assume o ano civil (01/01 a 31/12).

    Opcionalmente já cria os trimestres e/ou os bimestres, na mesma transação.
    """
    empresa = selectors.obter_empresa(escopo, empresa_id)
    exigir_empresa_inteira(escopo, empresa.pk)
    if empresa.arquivado:
        raise ErroDeNegocio("Empresa arquivada não pode receber novos ciclos.")
    if (data_inicio is None) != (data_fim is None):
        raise ValidationError(
            {"data_fim": "Informe as duas datas ou deixe ambas em branco para usar o ano civil."}
        )
    if data_inicio is None:
        data_inicio, data_fim = date(ano, 1, 1), date(ano, 12, 31)
    ciclo = Ciclo(
        empresa=empresa,
        tipo=Ciclo.Tipo.ANUAL,
        ano=ano,
        data_inicio=data_inicio,
        data_fim=data_fim,
    )
    anual = _gravar_protegido(lambda: services.criar(ciclo, ator=ator), MENSAGEM_CICLO_DUPLICADO)
    divisoes = [Ciclo.Tipo.TRIMESTRAL] * dividir_trimestres + [
        Ciclo.Tipo.BIMESTRAL
    ] * dividir_bimestres
    if divisoes and not anual_regular(anual):
        raise ValidationError(
            {
                "data_inicio": "Para dividir automaticamente, o ciclo anual precisa começar no "
                "dia 1 e durar 12 meses. Crie sem dividir e cadastre os ciclos menores com datas."
            }
        )
    for tipo in divisoes:
        gerar_subciclos(anual.pk, tipo=tipo, ator=ator, escopo=escopo)
    return anual


def criar_subciclo(
    *,
    ciclo_anual_id: int,
    tipo: str,
    numero: int,
    data_inicio: date | None = None,
    data_fim: date | None = None,
    ator: Ator,
    escopo: EscopoAcesso,
) -> Ciclo:
    """Cria um trimestre ou bimestre no ciclo anual. Sem datas, usa o período padrão."""
    nome = NOMES_SUBCICLO[tipo]
    anual = selectors.obter_ciclo(escopo, ciclo_anual_id)
    exigir_empresa_inteira(escopo, anual.empresa_id)
    if anual.tipo != Ciclo.Tipo.ANUAL:
        raise ErroDeNegocio(f"{nome.capitalize()}s só podem ser criados em ciclos anuais.")
    if anual.arquivado:
        raise ErroDeNegocio(f"Ciclo anual arquivado não pode receber novos {nome}s.")
    if (data_inicio is None) != (data_fim is None):
        raise ValidationError(
            {
                "data_fim": "Informe as duas datas ou deixe ambas em branco "
                "para usar o período padrão."
            }
        )
    if data_inicio is None:
        padrao = periodo_padrao_do_subciclo(anual, tipo, numero)
        if padrao is None:
            raise ValidationError(
                {
                    "data_inicio": "Este ciclo anual não começa no dia 1 ou não dura 12 meses; "
                    f"informe as datas do {nome}."
                }
            )
        data_inicio, data_fim = padrao
    ciclo = Ciclo(
        empresa_id=anual.empresa_id,
        tipo=tipo,
        ano=anual.ano,
        ciclo_anual=anual,
        data_inicio=data_inicio,
        data_fim=data_fim,
        **{Ciclo.SUBCICLOS[tipo][0]: numero},
    )
    return _gravar_protegido(lambda: services.criar(ciclo, ator=ator), MENSAGEM_CICLO_DUPLICADO)


def criar_trimestre(*, ciclo_anual_id: int, trimestre: int, **kwargs) -> Ciclo:
    return criar_subciclo(
        ciclo_anual_id=ciclo_anual_id, tipo=Ciclo.Tipo.TRIMESTRAL, numero=trimestre, **kwargs
    )


def gerar_subciclos(
    ciclo_anual_id: int, *, tipo: str, ator: Ator, escopo: EscopoAcesso
) -> list[Ciclo]:
    """Cria, de uma vez, os trimestres ou bimestres que ainda não existem no ciclo anual."""
    nome = NOMES_SUBCICLO[tipo]
    campo, _meses, quantidade, _letra = Ciclo.SUBCICLOS[tipo]
    anual = selectors.obter_ciclo(escopo, ciclo_anual_id)
    exigir_empresa_inteira(escopo, anual.empresa_id)
    if anual.tipo != Ciclo.Tipo.ANUAL:
        raise ErroDeNegocio(f"{nome.capitalize()}s só podem ser gerados em ciclos anuais.")
    if not anual_regular(anual):
        raise ErroDeNegocio(
            "A geração automática exige um ciclo anual que comece no dia 1 e dure 12 meses. "
            f"Cadastre os {nome}s individualmente, informando as datas."
        )
    existentes = set(
        anual.subciclos.filter(tipo=tipo, arquivado_em__isnull=True).values_list(campo, flat=True)
    )
    faltantes = [n for n in range(1, quantidade + 1) if n not in existentes]
    if not faltantes:
        raise ErroDeNegocio(f"Este ciclo anual já tem todos os {nome}s.")
    with transaction.atomic():
        return [
            criar_subciclo(ciclo_anual_id=anual.pk, tipo=tipo, numero=n, ator=ator, escopo=escopo)
            for n in faltantes
        ]


def gerar_trimestres(ciclo_anual_id: int, *, ator: Ator, escopo: EscopoAcesso) -> list[Ciclo]:
    return gerar_subciclos(ciclo_anual_id, tipo=Ciclo.Tipo.TRIMESTRAL, ator=ator, escopo=escopo)


def atualizar_ciclo(
    ciclo_id: int,
    *,
    dados: dict,
    versao: int,
    ator: Ator,
    escopo: EscopoAcesso,
) -> Ciclo:
    """Atualiza datas e o ano (anual) ou o número (trimestre/bimestre).

    Empresa, tipo e ciclo anual não mudam após a criação.
    """
    ciclo = selectors.obter_ciclo(escopo, ciclo_id)
    exigir_empresa_inteira(escopo, ciclo.empresa_id)
    if ciclo.arquivado:
        raise ErroDeNegocio("Reative o ciclo antes de editá-lo.")
    ciclo.exigir_aberto()
    permitidos = {"data_inicio", "data_fim"} | (
        {"ano"} if ciclo.tipo == Ciclo.Tipo.ANUAL else {Ciclo.SUBCICLOS[ciclo.tipo][0]}
    )
    return _gravar_protegido(
        lambda: services.atualizar(
            ciclo,
            {campo: valor for campo, valor in dados.items() if campo in permitidos},
            versao_esperada=versao,
            ator=ator,
        ),
        MENSAGEM_CICLO_DUPLICADO,
    )


def arquivar_ciclo(ciclo_id: int, *, versao: int, ator: Ator, escopo: EscopoAcesso) -> Ciclo:
    ciclo = selectors.obter_ciclo(escopo, ciclo_id)
    exigir_empresa_inteira(escopo, ciclo.empresa_id)
    if (
        ciclo.tipo == Ciclo.Tipo.ANUAL
        and ciclo.subciclos.filter(arquivado_em__isnull=True).exists()
    ):
        raise ErroDeNegocio("Arquive primeiro os trimestres e bimestres ativos deste ciclo anual.")
    return services.arquivar(ciclo, versao_esperada=versao, ator=ator)


def reativar_ciclo(ciclo_id: int, *, versao: int, ator: Ator, escopo: EscopoAcesso) -> Ciclo:
    ciclo = selectors.obter_ciclo(escopo, ciclo_id)
    exigir_empresa_inteira(escopo, ciclo.empresa_id)
    if ciclo.empresa.arquivado:
        raise ErroDeNegocio("Reative a empresa antes de reativar o ciclo.")
    if ciclo.eh_subciclo:
        nome = NOMES_SUBCICLO[ciclo.tipo]
        if ciclo.ciclo_anual.arquivado:
            raise ErroDeNegocio(f"Reative o ciclo anual antes de reativar o {nome}.")
        # Ao voltar a ficar ativo, o ciclo não pode conflitar com outro ciclo ativo.
        if Ciclo.objects.filter(
            ciclo_anual_id=ciclo.ciclo_anual_id,
            tipo=ciclo.tipo,
            arquivado_em__isnull=True,
            **{Ciclo.SUBCICLOS[ciclo.tipo][0]: ciclo.numero},
        ).exists():
            raise ErroDeNegocio(f"O ciclo anual já tem outro {ciclo.numero}º {nome} ativo.")
    if ciclo.tipo == Ciclo.Tipo.ANUAL and (
        Ciclo.objects.filter(
            empresa_id=ciclo.empresa_id,
            tipo=Ciclo.Tipo.ANUAL,
            ano=ciclo.ano,
            arquivado_em__isnull=True,
        ).exists()
    ):
        raise ErroDeNegocio(f"A empresa já tem outro ciclo anual de {ciclo.ano} ativo.")
    conflito = ciclo.conflito_de_periodo()
    if conflito:
        raise ErroDeNegocio(
            f"O período se sobrepõe ao ciclo ativo {conflito.rotulo} ({conflito.periodo})."
        )
    return services.reativar(ciclo, versao_esperada=versao, ator=ator)
