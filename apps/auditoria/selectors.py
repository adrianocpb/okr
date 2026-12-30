"""Histórico de alterações em formato legível para as telas."""

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import FieldDoesNotExist
from django.db import models
from django.db.models import Q
from django.urls import NoReverseMatch, reverse
from django.utils import formats, timezone

from apps.auditoria.models import RegistroAlteracao
from apps.auditoria.services import historico_do_objeto
from apps.core.acesso import EscopoAcesso

ROTULOS_ESPECIAIS = {
    "empresa": "Empresa",
    "objetivo_anual": "Objetivo anual",
    "objetivo_trimestral": "Objetivo trimestral",
    "kr": "KR",
    "marco": "Marco",
    # Registro de exclusão do objetivo (o que foi removido junto com ele).
    "objetivo": "Objetivo",
    "krs": "KRs",
    "iniciativas": "Iniciativas",
    "is_active": "Ativo",
    "is_staff": "Administrador",
    "acesso": "Acesso",
    "email": "E-mail",
}
DATA_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}")


@dataclass(frozen=True)
class Mudanca:
    campo: str
    antes: str
    depois: str


@dataclass(frozen=True)
class EntradaHistorico:
    data_hora: datetime
    acao: str
    autor: str
    autor_verificado: bool
    mudancas: list[Mudanca]
    tipo_registro: str = ""
    objeto_descricao: str = ""
    url_objeto: str = ""


def _rotulo(modelo: type[models.Model], campo: str) -> str:
    if campo in ROTULOS_ESPECIAIS:
        return ROTULOS_ESPECIAIS[campo]
    try:
        return str(modelo._meta.get_field(campo).verbose_name).capitalize()
    except FieldDoesNotExist, AttributeError:  # relação reversa não tem verbose_name
        return campo


def _texto(valor) -> str:
    if valor is None or valor == "":
        return "—"
    if isinstance(valor, bool):
        return "Sim" if valor else "Não"
    if isinstance(valor, list):
        return "; ".join(str(item) for item in valor) or "—"
    if isinstance(valor, str):
        if not DATA_ISO.match(valor):
            return valor
        try:
            momento = datetime.fromisoformat(valor)
        except ValueError:
            return valor
        if momento.tzinfo is not None:
            return formats.date_format(timezone.localtime(momento), "SHORT_DATETIME_FORMAT")
        if len(valor) == 10:
            return formats.date_format(date.fromisoformat(valor), "SHORT_DATE_FORMAT")
        return valor
    return str(valor)


def _choices(modelo: type[models.Model], campo: str) -> dict:
    try:
        return dict(modelo._meta.get_field(campo).flatchoices)
    except FieldDoesNotExist, AttributeError:
        return {}


def _relacionado(modelo: type[models.Model], campo: str):
    """Modelo apontado pelo campo, se ele for uma chave estrangeira."""
    try:
        definicao = modelo._meta.get_field(campo)
    except FieldDoesNotExist, AttributeError:
        return None
    return definicao.related_model if definicao.many_to_one else None


class _Tradutor:
    """Converte valores gravados na auditoria em texto, resolvendo referências e opções."""

    def __init__(self, modelo: type[models.Model]):
        self.modelo = modelo
        self.cache: dict = {}

    def __call__(self, campo: str, valor) -> str:
        if valor is None or valor == "":
            return "—"
        if isinstance(valor, list):
            return _texto(valor)
        opcoes = _choices(self.modelo, campo)
        if valor in opcoes:
            return str(opcoes[valor])
        relacionado = _relacionado(self.modelo, campo)
        if relacionado is not None and isinstance(valor, int):
            chave = (relacionado, valor)
            if chave not in self.cache:
                registro = relacionado._default_manager.filter(pk=valor).first()
                self.cache[chave] = str(registro) if registro else f"registro nº {valor}"
            return self.cache[chave]
        if _eh_decimal(self.modelo, campo) and isinstance(valor, str):
            return _decimal_legivel(valor)
        return _texto(valor)


def _eh_decimal(modelo: type[models.Model], campo: str) -> bool:
    try:
        return isinstance(modelo._meta.get_field(campo), models.DecimalField)
    except FieldDoesNotExist, AttributeError:
        return False


def _decimal_legivel(valor: str) -> str:
    """'150.0000' → '150'; '1234.5000' → '1.234,5' (sem zeros desnecessários, em pt-BR)."""
    try:
        numero = Decimal(valor).normalize()
    except InvalidOperation:
        return valor
    casas = max(-numero.as_tuple().exponent, 0)
    return formats.number_format(numero, casas, use_l10n=True, force_grouping=True)


# Tipos que não existem mais no sistema, mas têm registros na auditoria.
TIPOS_EXTINTOS = {"pessoa": "Pessoa"}

# Tela de detalhe de cada tipo de registro auditado (para links na auditoria).
URLS_DE_DETALHE = {
    "cadastros.empresa": "cadastros:empresa_detalhe",
    "contas.usuario": "contas:usuario_detalhe",
    "cadastros.ciclo": "cadastros:ciclo_detalhe",
    "okrs.objetivo": "okrs:objetivo_detalhe",
    "okrs.resultadochave": "okrs:kr_detalhe",
    "okrs.iniciativa": "okrs:iniciativa_detalhe",
}


def _url_do_objeto(tipo: ContentType, objeto_id: int) -> str:
    nome = URLS_DE_DETALHE.get(f"{tipo.app_label}.{tipo.model}")
    if not nome:
        return ""
    try:
        return reverse(nome, args=[objeto_id])
    except NoReverseMatch:
        return ""


CAMPOS_DE_VINCULO = {"objetivo_anual", "objetivo_trimestral"}


def _objetivos_que_pode_citar(escopo: EscopoAcesso | None) -> set[str] | None:
    """Objetivos vinculados, como a auditoria os descreve, que o escopo vê. None = todos."""
    if escopo is None or not escopo.parciais:
        return None
    # Importação local: o módulo de OKRs depende da auditoria.
    from apps.okrs.selectors import listar_objetivos

    return {f"{o.titulo} ({o.ciclo.rotulo})" for o in listar_objetivos(escopo)}


def entradas_legiveis(registros, escopo: EscopoAcesso | None = None) -> list[EntradaHistorico]:
    """Converte registros de auditoria (de qualquer tipo de objeto) em texto legível.

    Com `escopo`, o título de um objetivo vinculado que ele não vê não aparece.
    """
    tradutores: dict = {}
    citaveis = _objetivos_que_pode_citar(escopo)

    def texto(traduzir, campo, valor):
        if valor and citaveis is not None and campo in CAMPOS_DE_VINCULO and valor not in citaveis:
            return "Objetivo de outra área"
        return traduzir(campo, valor)

    entradas = []
    for registro in registros:
        tipo = registro.tipo_conteudo
        modelo = tipo.model_class()
        traduzir = tradutores.setdefault(modelo, _Tradutor(modelo))
        mudancas = [
            Mudanca(
                campo=_rotulo(modelo, campo),
                antes=texto(traduzir, campo, valores.get("antes")),
                depois=texto(traduzir, campo, valores.get("depois")),
            )
            for campo, valores in registro.alteracoes.items()
        ]
        mudancas = [m for m in mudancas if m.antes != m.depois]
        entradas.append(
            EntradaHistorico(
                data_hora=registro.data_hora,
                acao=registro.get_acao_display(),
                autor=registro.ator_descricao,
                autor_verificado=registro.usuario_id is not None,
                mudancas=mudancas,
                tipo_registro=str(modelo._meta.verbose_name).capitalize()
                if modelo
                else TIPOS_EXTINTOS.get(tipo.model, ""),
                objeto_descricao=registro.objeto_descricao,
                url_objeto=""
                if registro.acao == RegistroAlteracao.Acao.EXCLUSAO
                else _url_do_objeto(tipo, registro.objeto_id),
            )
        )
    return entradas


def historico_legivel(
    objeto: models.Model, escopo: EscopoAcesso | None = None
) -> list[EntradaHistorico]:
    registros = historico_do_objeto(objeto).select_related("usuario", "tipo_conteudo")
    return entradas_legiveis(registros, escopo)


# --------------------------------------------------------------- auditoria

TIPOS_AUDITADOS = {
    "empresa": ("cadastros", "empresa"),
    "usuario": ("contas", "usuario"),
    # Cadastro unido ao de usuários; os registros antigos continuam consultáveis.
    "pessoa": ("cadastros", "pessoa"),
    "area": ("cadastros", "area"),
    "dimensao": ("cadastros", "dimensao"),
    "ciclo": ("cadastros", "ciclo"),
    "objetivo": ("okrs", "objetivo"),
    "kr": ("okrs", "resultadochave"),
    "iniciativa": ("okrs", "iniciativa"),
}
ROTULOS_TIPOS = {
    "empresa": "Empresas",
    "usuario": "Usuários",
    "pessoa": "Pessoas (cadastro antigo)",
    "area": "Áreas",
    "dimensao": "Dimensões",
    "ciclo": "Ciclos",
    "objetivo": "Objetivos",
    "kr": "KRs",
    "iniciativa": "Iniciativas",
}


def _so_do_escopo_parcial(registros, escopo: EscopoAcesso):
    """Nas empresas de acesso parcial, tira os registros de áreas e OKRs que não se veem.
    Objetivos excluídos também saem: não há mais como saber de que área eram."""
    from apps.cadastros.selectors import listar_areas
    from apps.okrs.models import Iniciativa, Objetivo, ResultadoChave
    from apps.okrs.selectors import restringir

    visiveis = {
        "area": listar_areas(escopo),
        "objetivo": restringir(Objetivo.objects.all(), escopo),
        "kr": restringir(ResultadoChave.objects.all(), escopo, "objetivo"),
        "iniciativa": restringir(Iniciativa.objects.all(), escopo, "objetivo"),
    }
    ocultos = Q(pk__in=[])
    for tipo, itens in visiveis.items():
        app, modelo = TIPOS_AUDITADOS[tipo]
        ocultos |= Q(tipo_conteudo__app_label=app, tipo_conteudo__model=modelo) & ~Q(
            objeto_id__in=itens.values("pk")
        )
    return registros.exclude(ocultos & Q(empresa_id__in=escopo.parciais))


def listar_auditoria(
    escopo: EscopoAcesso,
    *,
    tipo: str = "",
    empresa_id: int | None = None,
    acao: str = "",
    data_de: date | None = None,
    data_ate: date | None = None,
):
    """Registros de alteração estrutural, filtrados e limitados pelo escopo.

    Com escopo restrito, só aparecem registros das empresas permitidas (alterações
    de dados pessoais sem empresa ficam visíveis apenas para administradores).
    """
    registros = RegistroAlteracao.objects.select_related("usuario", "tipo_conteudo")
    if not escopo.irrestrito:
        registros = registros.filter(empresa_id__in=escopo.empresas_ids)
    elif not escopo.administrador:
        registros = registros.exclude(empresa_id__isnull=True)
    if escopo.parciais:
        registros = _so_do_escopo_parcial(registros, escopo)
    if tipo in TIPOS_AUDITADOS:
        app, modelo = TIPOS_AUDITADOS[tipo]
        registros = registros.filter(tipo_conteudo__app_label=app, tipo_conteudo__model=modelo)
    if empresa_id:
        registros = registros.filter(empresa_id=empresa_id)
    if acao in RegistroAlteracao.Acao.values:
        registros = registros.filter(acao=acao)
    if data_de:
        registros = registros.filter(data_hora__date__gte=data_de)
    if data_ate:
        registros = registros.filter(data_hora__date__lte=data_ate)
    return registros.order_by("-data_hora", "-id")


def registros_de_objetos(objetos: list[models.Model]):
    """Registros de auditoria de vários objetos (de tipos diversos)."""
    filtro = Q(pk__in=[])
    por_tipo: dict = {}
    for objeto in objetos:
        tipo = ContentType.objects.get_for_model(objeto, for_concrete_model=True)
        por_tipo.setdefault(tipo.pk, []).append(objeto.pk)
    for tipo_id, ids in por_tipo.items():
        filtro |= Q(tipo_conteudo_id=tipo_id, objeto_id__in=ids)
    return RegistroAlteracao.objects.filter(filtro).select_related("usuario", "tipo_conteudo")
