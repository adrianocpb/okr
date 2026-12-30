"""Mapa visual: empresa → objetivo anual → objetivo do ciclo menor → KR → iniciativa."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from apps.acompanhamento.selectors import detalhar_situacoes
from apps.cadastros.models import Empresa
from apps.core.acesso import EscopoAcesso
from apps.okrs.filtros import Filtros
from apps.okrs.models import Iniciativa, Objetivo, ResultadoChave, VinculoObjetivo
from apps.okrs.selectors import listar_objetivos
from apps.painel.selectors import Distribuicao, contar, krs_dos_objetivos, na_dimensao


@dataclass
class No:
    tipo: str  # "empresa", "objetivo", "kr" ou "iniciativa"
    objeto: Empresa | Objetivo | ResultadoChave | Iniciativa
    filhos: list[No] = field(default_factory=list)
    distribuicao: Distribuicao | None = None  # KRs do objetivo, por situação
    # Objetivo anual fora dos filtros, mostrado só para situar o que contribui para ele.
    contexto: bool = False


@dataclass
class Mapa:
    empresas: list[No]
    total_objetivos: int
    total_krs: int


def montar_mapa(
    escopo: EscopoAcesso, filtros: Filtros, hoje: date, dimensao: int | str | None = None
) -> Mapa:
    """Árvore dos objetivos filtrados. Um ciclo anual traz também os ciclos menores dele.

    Um objetivo que contribui para mais de um anual aparece em cada um. Com `dimensao`,
    ficam só os KRs dela e os objetivos que levam até eles.
    """
    objetivos = {o.pk: o for o in filtros.objetivos(escopo, hoje, com_subciclos=True)}
    anuais_de: dict[int, list[int]] = defaultdict(list)
    for anual_id, menor_id in VinculoObjetivo.objects.filter(
        objetivo_trimestral__in=list(objetivos)
    ).values_list("objetivo_anual_id", "objetivo_trimestral_id"):
        anuais_de[menor_id].append(anual_id)
    fora = {pk for pks in anuais_de.values() for pk in pks} - set(objetivos)
    contexto = {o.pk: o for o in listar_objetivos(escopo).filter(pk__in=fora)}
    # Um anual que a pessoa não vê (de outra área) não entra: quem contribui só para
    # ele aparece direto na empresa.
    for menor_id, anuais in anuais_de.items():
        anuais_de[menor_id] = [pk for pk in anuais if pk in objetivos or pk in contexto]

    todos_krs = krs_dos_objetivos(list(objetivos.values()), hoje)
    krs = na_dimensao(todos_krs, dimensao)
    detalhar_situacoes(krs, hoje)
    do_kr, do_objetivo = _iniciativas(objetivos, {kr.pk for kr in todos_krs}, hoje)
    krs_de: dict[int, list[ResultadoChave]] = defaultdict(list)
    for kr in krs:
        krs_de[kr.objetivo_id].append(kr)

    nos = {}
    for pk, objetivo in objetivos.items():
        # Com o filtro de dimensão, a iniciativa sem KR não pertence a nenhuma delas.
        soltas = [] if dimensao else do_objetivo[pk]
        filhos = [No("kr", kr, do_kr[kr.pk]) for kr in krs_de[pk]] + soltas
        nos[pk] = No("objetivo", objetivo, filhos, contar(krs_de[pk]))
    nos |= {pk: No("objetivo", objetivo, contexto=True) for pk, objetivo in contexto.items()}

    menores_de: dict[int, list[No]] = defaultdict(list)
    for pk in objetivos:
        if nos[pk].filhos or not dimensao:
            for anual_id in anuais_de[pk]:
                menores_de[anual_id].append(nos[pk])
    for anual_id, menores in menores_de.items():
        # Os objetivos menores vêm antes dos KRs do anual.
        nos[anual_id].filhos = menores + nos[anual_id].filhos

    visiveis = {pk: no for pk, no in nos.items() if no.filhos or not (dimensao or no.contexto)}
    empresas: dict[int, No] = {}
    for pk, no in visiveis.items():
        if not anuais_de.get(pk):
            empresa = no.objeto.empresa
            empresas.setdefault(empresa.pk, No("empresa", empresa)).filhos.append(no)
    return Mapa(
        empresas=sorted(empresas.values(), key=lambda no: no.objeto.sigla),
        total_objetivos=sum(not no.contexto for no in visiveis.values()),
        total_krs=len(krs),
    )


def _iniciativas(objetivos, krs_ids: set[int], hoje: date):
    """Nós das iniciativas não canceladas: (por KR, por objetivo quando não há KR)."""
    do_kr: dict[int, list[No]] = defaultdict(list)
    do_objetivo: dict[int, list[No]] = defaultdict(list)
    iniciativas = (
        Iniciativa.objects.filter(objetivo__in=list(objetivos))
        .exclude(status=Iniciativa.Status.CANCELADA)
        .select_related("responsavel")
        .prefetch_related("krs")
        .order_by("prioridade", "id")
    )
    for iniciativa in iniciativas:
        iniciativa.atrasada = iniciativa.atrasada_em(hoje)
        no = No("iniciativa", iniciativa)
        ligados = [kr.pk for kr in iniciativa.krs.all() if kr.pk in krs_ids]
        for kr_id in ligados:
            do_kr[kr_id].append(no)
        if not ligados:
            do_objetivo[iniciativa.objetivo_id].append(no)
    return do_kr, do_objetivo
