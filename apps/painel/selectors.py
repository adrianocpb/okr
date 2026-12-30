"""Painel e lista de KRs: visão consolidada dos OKRs, com filtros e o que exige ação.

Regras de agregação (Especificação §7.4): percentuais de KRs diferentes nunca são
somados nem tirados em média. Objetivos, empresas e o painel mostram apenas a
distribuição de KRs por situação e a situação mais crítica.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from django.db.models import Count, Q

from apps.acompanhamento.selectors import situacoes_em_lote
from apps.cadastros.models import Empresa
from apps.core.acesso import EscopoAcesso
from apps.okrs.filtros import Filtros
from apps.okrs.models import Iniciativa, Objetivo, ResultadoChave
from apps.okrs.selectors import SEM_DIMENSAO, alteraveis

# Situações de KR, da mais crítica para a menos crítica (Especificação §7.4).
SITUACOES_KR = {
    "em_risco": "Em risco",
    "atencao": "Atenção",
    "sem_checkin": "Sem check-in",
    "no_ritmo": "No ritmo",
    "concluido": "Concluído",
}
ORDEM_CRITICIDADE = list(SITUACOES_KR)


@dataclass
class Acao:
    """Item de "Agir agora": um KR ou uma iniciativa, uma única vez, com seus motivos."""

    objeto: ResultadoChave | Iniciativa
    motivos: list[tuple[str, str]]  # (gravidade: "alta" ou "media", texto)
    ordem: tuple

    @property
    def eh_kr(self) -> bool:
        return isinstance(self.objeto, ResultadoChave)


@dataclass
class Distribuicao:
    contagens: dict[str, int] = field(default_factory=dict)

    def adicionar(self, categoria: str) -> None:
        self.contagens[categoria] = self.contagens.get(categoria, 0) + 1

    @property
    def itens(self) -> list[tuple[str, str, int]]:
        """(código, rótulo, quantidade) na ordem de criticidade, só com quantidade > 0."""
        return [
            (codigo, SITUACOES_KR[codigo], self.contagens[codigo])
            for codigo in ORDEM_CRITICIDADE
            if self.contagens.get(codigo)
        ]

    @property
    def resumo(self) -> str:
        """Contagens em texto, para quem não vê a barra: "1 em risco, 2 no ritmo"."""
        return ", ".join(f"{n} {rotulo.lower()}" for _, rotulo, n in self.itens) or "Sem KRs"

    @property
    def mais_critica(self) -> tuple[str, str] | None:
        itens = self.itens
        return (itens[0][0], itens[0][1]) if itens else None

    @property
    def total(self) -> int:
        return sum(self.contagens.values())


@dataclass
class CartaoObjetivo:
    objetivo: Objetivo
    distribuicao: Distribuicao


@dataclass
class LinhaEmpresa:
    empresa: Empresa
    distribuicao: Distribuicao


@dataclass
class Painel:
    cartoes: list[CartaoObjetivo]
    distribuicao: Distribuicao
    empresas: list[LinhaEmpresa]
    acoes: list[Acao]

    @property
    def total_objetivos(self) -> int:
        return len(self.cartoes)


def categoria_do_kr(kr: ResultadoChave) -> str:
    """Situação do KR para contagem: KR concluído conta como concluído; senão vale o
    status do último check-in; sem check-in, 'sem_checkin'."""
    if kr.status == ResultadoChave.Status.CONCLUIDO:
        return "concluido"
    return kr.situacao.status or "sem_checkin"


def krs_dos_objetivos(objetivos: list[Objetivo], hoje: date) -> list[ResultadoChave]:
    """KRs não cancelados dos objetivos, com `kr.situacao` (sem os textos de exibição) e
    `kr.categoria`/`kr.rotulo_categoria`. É a mesma conta no Painel e na lista de KRs.
    `kr.total_iniciativas` e `kr.iniciativas_concluidas` não contam as canceladas."""
    status = Iniciativa.Status
    por_id = {objetivo.pk: objetivo for objetivo in objetivos}
    krs = list(
        ResultadoChave.objects.filter(objetivo__in=list(por_id))
        .exclude(status=ResultadoChave.Status.CANCELADO)
        .select_related("responsavel", "dimensao")
        .annotate(
            total_iniciativas=Count("iniciativas", filter=~Q(iniciativas__status=status.CANCELADA)),
            iniciativas_concluidas=Count(
                "iniciativas", filter=Q(iniciativas__status=status.CONCLUIDA)
            ),
        )
        .order_by("id")
    )
    for kr in krs:
        kr.objetivo = por_id[kr.objetivo_id]  # reaproveita o objetivo já carregado
    situacoes_em_lote(krs, hoje, detalhar=False)
    for kr in krs:
        kr.categoria = categoria_do_kr(kr)
        kr.rotulo_categoria = SITUACOES_KR[kr.categoria]
    return krs


def na_dimensao(krs: list[ResultadoChave], dimensao: int | str | None) -> list[ResultadoChave]:
    if not dimensao:
        return krs
    procurada = None if dimensao == SEM_DIMENSAO else dimensao
    return [kr for kr in krs if kr.dimensao_id == procurada]


def contar(krs: list[ResultadoChave]) -> Distribuicao:
    distribuicao = Distribuicao()
    for kr in krs:
        distribuicao.adicionar(kr.categoria)
    return distribuicao


def _dias(quantidade: int) -> str:
    return f"{quantidade} dia{'s' if quantidade != 1 else ''}"


def _acao_do_kr(kr: ResultadoChave) -> Acao | None:
    """KR em risco, fora do limite ou com check-in atrasado, se ainda aceita check-in."""
    if (
        kr.status != ResultadoChave.Status.ATIVO
        or kr.objetivo.status != Objetivo.Status.ATIVO
        or kr.objetivo.ciclo.fechado
    ):
        return None
    situacao = kr.situacao
    em_risco = situacao.status == "em_risco"
    fora = situacao.progresso is not None and situacao.progresso.atendido is False
    motivos = []
    if em_risco:
        motivos.append(("alta", "Em risco"))
    if fora:
        motivos.append(("alta", "Fora do limite"))
    if situacao.atrasado:
        motivos.append(("media", f"Check-in atrasado há {_dias(situacao.dias_em_atraso)}"))
    if not motivos:
        return None
    return Acao(kr, motivos, _ordem_da_acao(em_risco, fora, situacao.dias_em_atraso, kr))


def _acoes_de_iniciativas(objetivos: list[Objetivo], hoje: date) -> list[Acao]:
    iniciativas = (
        Iniciativa.objects.filter(
            objetivo__in=[o.pk for o in objetivos if o.status == Objetivo.Status.ATIVO],
            prazo__lt=hoje,
        )
        .exclude(status__in=Iniciativa.STATUS_ENCERRADOS)
        .select_related("objetivo__empresa", "responsavel")
    )
    acoes = []
    for iniciativa in iniciativas:
        dias = (hoje - iniciativa.prazo).days
        motivo = ("media", f"Iniciativa atrasada há {_dias(dias)}")
        acoes.append(Acao(iniciativa, [motivo], _ordem_da_acao(False, False, dias, iniciativa)))
    return acoes


def _ordem_da_acao(em_risco: bool, fora: bool, dias: int, objeto) -> tuple:
    """Em risco, depois fora do limite, depois o maior atraso."""
    return (not em_risco, not fora, -dias, objeto.titulo, objeto.pk)


def montar_painel(escopo: EscopoAcesso, filtros: Filtros, hoje: date) -> Painel:
    objetivos = list(filtros.objetivos(escopo, hoje))
    krs = krs_dos_objetivos(objetivos, hoje)
    krs_por_objetivo: dict[int, list[ResultadoChave]] = defaultdict(list)
    krs_por_empresa: dict[int, list[ResultadoChave]] = defaultdict(list)
    for kr in krs:
        krs_por_objetivo[kr.objetivo_id].append(kr)
        krs_por_empresa[kr.objetivo.empresa_id].append(kr)

    cartoes = []
    for objetivo in objetivos:
        cartoes.append(CartaoObjetivo(objetivo, contar(krs_por_objetivo.get(objetivo.pk, []))))
    cartoes.sort(key=_ordem_do_cartao)

    empresas = {objetivo.empresa_id: objetivo.empresa for objetivo in objetivos}
    # "Agir agora" só traz o que a pessoa pode atualizar.
    seus = alteraveis(escopo, [objetivo.pk for objetivo in objetivos])
    acoes = [acao for kr in krs if kr.objetivo_id in seus and (acao := _acao_do_kr(kr))]
    acoes.extend(_acoes_de_iniciativas([o for o in objetivos if o.pk in seus], hoje))
    acoes.sort(key=lambda acao: acao.ordem)
    return Painel(
        cartoes=cartoes,
        distribuicao=contar(krs),
        empresas=[
            LinhaEmpresa(empresa, contar(krs_por_empresa.get(pk, [])))
            for pk, empresa in sorted(empresas.items(), key=lambda item: item[1].sigla)
        ],
        acoes=acoes,
    )


def _ordem_do_cartao(cartao: CartaoObjetivo):
    """Objetivos mais críticos primeiro; depois empresa e título."""
    critica = cartao.distribuicao.mais_critica
    posicao = ORDEM_CRITICIDADE.index(critica[0]) if critica else len(ORDEM_CRITICIDADE)
    objetivo = cartao.objetivo
    return (posicao, objetivo.empresa.sigla, objetivo.chave_titulo)


def ordenar_krs(krs: list[ResultadoChave]) -> list[ResultadoChave]:
    """KRs mais críticos primeiro; depois empresa, objetivo e ordem de cadastro."""
    return sorted(
        krs,
        key=lambda kr: (
            ORDEM_CRITICIDADE.index(kr.categoria),
            kr.objetivo.empresa.sigla,
            kr.objetivo.chave_titulo,
            kr.pk,
        ),
    )
