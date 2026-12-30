"""Consultas de empresas e ciclos, sempre limitadas pelo escopo de acesso."""

from datetime import date

from django.db.models import Count, F, Q, QuerySet
from django.utils import timezone

from apps.cadastros.models import Area, Ciclo, Dimensao, Empresa
from apps.core.acesso import EscopoAcesso
from apps.core.erros import AcessoNegado
from apps.core.texto import chave_busca

SITUACOES = {
    "ativas": "Ativas",
    "arquivadas": "Arquivadas",
    "todas": "Todas",
}


def _filtrar_situacao(queryset: QuerySet, situacao: str) -> QuerySet:
    if situacao == "arquivadas":
        return queryset.filter(arquivado_em__isnull=False)
    if situacao == "todas":
        return queryset
    return queryset.filter(arquivado_em__isnull=True)


# ---------------------------------------------------------------- empresas


def _empresas_visiveis(escopo: EscopoAcesso) -> QuerySet:
    return escopo.filtrar(Empresa.objects.all(), campo="id")


def listar_empresas(escopo: EscopoAcesso, *, situacao: str = "ativas", busca: str = "") -> QuerySet:
    empresas = _filtrar_situacao(_empresas_visiveis(escopo), situacao)
    if busca.strip():
        empresas = empresas.filter(
            Q(chave_nome__contains=chave_busca(busca)) | Q(sigla__icontains=busca.strip())
        )
    return empresas.annotate(
        total_usuarios=Count("vinculos", filter=Q(vinculos__usuario__is_active=True))
    ).order_by("chave_nome")


def obter_empresa(escopo: EscopoAcesso, empresa_id: int) -> Empresa:
    try:
        return _empresas_visiveis(escopo).get(pk=empresa_id)
    except Empresa.DoesNotExist as exc:
        raise AcessoNegado() from exc


def listar_areas(escopo: EscopoAcesso, empresa_id: int | None = None) -> QuerySet:
    """Áreas que o escopo vê, com `total_objetivos`; as arquivadas vêm por último."""
    areas = escopo.filtrar(Area.objects.select_related("empresa"), "empresa_id")
    if escopo.parciais:
        areas = areas.filter(~Q(empresa__in=escopo.parciais) | Q(pk__in=escopo.areas_ids))
    if empresa_id:
        areas = areas.filter(empresa_id=empresa_id)
    return areas.annotate(total_objetivos=Count("objetivos")).order_by(
        "empresa__sigla", F("arquivado_em").asc(nulls_first=True), "chave_nome"
    )


def obter_area(escopo: EscopoAcesso, area_id: int) -> Area:
    try:
        return listar_areas(escopo).get(pk=area_id)
    except Area.DoesNotExist as exc:
        raise AcessoNegado() from exc


def listar_dimensoes() -> QuerySet:
    """Dimensões do grupo; as arquivadas vêm por último. Os nomes não são dados de empresa."""
    return Dimensao.objects.order_by(F("arquivado_em").asc(nulls_first=True), "chave_nome")


def obter_dimensao(dimensao_id: int) -> Dimensao:
    try:
        return Dimensao.objects.get(pk=dimensao_id)
    except Dimensao.DoesNotExist as exc:
        raise AcessoNegado() from exc


def empresas_para_vinculo(escopo: EscopoAcesso) -> QuerySet:
    """Empresas que podem receber novos objetivos: ativas e dentro do escopo."""
    return _filtrar_situacao(_empresas_visiveis(escopo), "ativas")


def empresas_para_ciclo(escopo: EscopoAcesso) -> QuerySet:
    """Empresas em que se podem criar ciclos: as ativas de que se veem todas as áreas."""
    return empresas_para_vinculo(escopo).exclude(pk__in=escopo.parciais)


# ------------------------------------------------------------------ ciclos

SITUACOES_CICLO = {
    "": "Todas",
    Ciclo.Situacao.PLANEJADO: Ciclo.Situacao.PLANEJADO.label,
    Ciclo.Situacao.EM_ANDAMENTO: Ciclo.Situacao.EM_ANDAMENTO.label,
    Ciclo.Situacao.ENCERRADO: Ciclo.Situacao.ENCERRADO.label,
}
# Empresa, ano mais recente primeiro, depois a ordem no calendário (anual antes dos subciclos).
ORDEM_CICLOS = ("empresa__sigla", "-ano", "data_inicio", "tipo", "id")


def _ciclos_visiveis(escopo: EscopoAcesso) -> QuerySet:
    return escopo.filtrar(Ciclo.objects.select_related("empresa", "ciclo_anual"), "empresa_id")


def _filtrar_situacao_ciclo(ciclos: QuerySet, situacao: str, hoje: date) -> QuerySet:
    if situacao == Ciclo.Situacao.PLANEJADO:
        return ciclos.filter(data_inicio__gt=hoje)
    if situacao == Ciclo.Situacao.EM_ANDAMENTO:
        return ciclos.filter(data_inicio__lte=hoje, data_fim__gte=hoje)
    if situacao == Ciclo.Situacao.ENCERRADO:
        return ciclos.filter(data_fim__lt=hoje)
    return ciclos


def listar_ciclos(
    escopo: EscopoAcesso,
    *,
    empresa_id: int | None = None,
    ano: int | None = None,
    tipo: str = "",
    situacao: str = "",
    incluir_arquivados: bool = False,
    hoje: date | None = None,
) -> QuerySet:
    ciclos = _ciclos_visiveis(escopo)
    if not incluir_arquivados:
        ciclos = ciclos.filter(arquivado_em__isnull=True)
    if empresa_id:
        ciclos = ciclos.filter(empresa_id=empresa_id)
    if ano:
        ciclos = ciclos.filter(ano=ano)
    if tipo in Ciclo.Tipo.values:
        ciclos = ciclos.filter(tipo=tipo)
    ciclos = _filtrar_situacao_ciclo(ciclos, situacao, hoje or timezone.localdate())
    return ciclos.order_by(*ORDEM_CICLOS)


def anos_com_ciclos(escopo: EscopoAcesso) -> list[int]:
    return sorted(set(_ciclos_visiveis(escopo).values_list("ano", flat=True)), reverse=True)


def obter_ciclo(escopo: EscopoAcesso, ciclo_id: int) -> Ciclo:
    try:
        return _ciclos_visiveis(escopo).get(pk=ciclo_id)
    except Ciclo.DoesNotExist as exc:
        raise AcessoNegado() from exc


def ciclos_da_empresa(escopo: EscopoAcesso, empresa: Empresa) -> QuerySet:
    return listar_ciclos(escopo, empresa_id=empresa.pk)


def subciclos_do_ciclo(ciclo: Ciclo, tipo: str = "") -> QuerySet:
    subciclos = ciclo.subciclos.select_related("empresa")
    if tipo:
        subciclos = subciclos.filter(tipo=tipo)
    return subciclos.order_by("arquivado_em", "data_inicio", "tipo")


def trimestres_do_ciclo(ciclo: Ciclo) -> QuerySet:
    return subciclos_do_ciclo(ciclo, Ciclo.Tipo.TRIMESTRAL)


def opcoes_de_ciclo(escopo: EscopoAcesso, *, empresa_id: int | None = None) -> list[dict]:
    """Ciclos agrupados por ciclo anual, para os filtros (`<optgroup>`).

    Cada grupo é um ciclo anual com o ano inteiro primeiro e depois os trimestres e
    os bimestres em ordem. Rótulos completos: "RC · 2026", "RC · 2026 · T1".
    """
    ciclos = list(listar_ciclos(escopo, empresa_id=empresa_id, incluir_arquivados=True))
    grupos: dict[int, dict] = {}
    for ciclo in ciclos:
        if ciclo.tipo == Ciclo.Tipo.ANUAL:
            grupos[ciclo.pk] = {"rotulo": str(ciclo), "ciclos": [ciclo]}
    for ciclo in ciclos:
        if ciclo.eh_subciclo and ciclo.ciclo_anual_id in grupos:
            grupos[ciclo.ciclo_anual_id]["ciclos"].append(ciclo)
    for grupo in grupos.values():
        anual, *subciclos = grupo["ciclos"]
        ordem = {Ciclo.Tipo.TRIMESTRAL: 0, Ciclo.Tipo.BIMESTRAL: 1}
        grupo["ciclos"] = [anual, *sorted(subciclos, key=lambda c: (ordem[c.tipo], c.numero))]
    return list(grupos.values())
