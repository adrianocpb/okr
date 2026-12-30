"""Filtros comuns ao Painel, a Objetivos e a KRs.

As três telas usam os mesmos parâmetros na URL, para que um link de uma para outra
conserve o recorte. Só o padrão muda: sem parâmetros, o Painel e os KRs mostram os
objetivos ativos dos ciclos em andamento hoje; a lista de Objetivos mostra tudo.
"""

from dataclasses import dataclass
from datetime import date

from django.utils.http import urlencode

from apps.cadastros import selectors as cadastros
from apps.core.acesso import EscopoAcesso
from apps.core.views_apoio import inteiro
from apps.okrs import selectors
from apps.okrs.models import Objetivo

HOJE = "hoje"
TODOS = "todos"


@dataclass(frozen=True)
class Filtros:
    empresa_id: int | None = None
    ciclo: int | str = HOJE  # pk do ciclo, HOJE (em andamento) ou TODOS
    area: int | str | None = None  # pk da área ou AREA_GERAL (empresa toda)
    owner_id: int | None = None
    status: str = Objetivo.Status.ATIVO  # status do objetivo ou TODOS

    @property
    def ciclo_id(self) -> int | None:
        return self.ciclo if isinstance(self.ciclo, int) else None

    def qs(self, **extras) -> str:
        """Querystring completa (ciclo e status sempre explícitos), para valer igual em
        telas com padrões diferentes."""
        valores = {
            "empresa": self.empresa_id,
            "ciclo": self.ciclo,
            "area": self.area,
            "owner": self.owner_id,
            "status": str(self.status),
            **extras,
        }
        return urlencode({nome: valor for nome, valor in valores.items() if valor})

    def objetivos(
        self, escopo: EscopoAcesso, hoje: date, busca: str = "", com_subciclos: bool = False
    ):
        return selectors.listar_objetivos(
            escopo,
            empresa_id=self.empresa_id,
            ciclo_id=self.ciclo_id,
            com_subciclos=com_subciclos,
            em_andamento_em=hoje if self.ciclo == HOJE else None,
            area=self.area,
            owner_id=self.owner_id,
            status="" if self.status == TODOS else self.status,
            busca=busca,
        )


PADRAO_ATIVOS = Filtros()
PADRAO_TODOS = Filtros(ciclo=TODOS, status=TODOS)


def ler_area(texto: str, areas) -> int | str | None:
    """Área escolhida, se estiver entre as opções; senão, nenhuma."""
    if texto == selectors.AREA_GERAL:
        return texto
    return pk if (pk := inteiro(texto)) in {area.pk for area in areas} else None


def ler_dimensao(request) -> tuple[int | str | None, dict]:
    """Filtro de dimensão das telas de KRs: (valor, contexto do template)."""
    opcoes = [
        (d.pk, f"{d.nome} — arquivada" if d.arquivado else d.nome)
        for d in cadastros.listar_dimensoes()
    ]
    opcoes.append((selectors.SEM_DIMENSAO, "Sem dimensão"))
    texto = request.GET.get("dimensao", "").strip()
    dimensao = texto if texto == selectors.SEM_DIMENSAO else inteiro(texto)
    if dimensao not in dict(opcoes):
        dimensao = None
    return dimensao, {"dimensao": dimensao, "opcoes_dimensao": opcoes}


def ler(request, escopo: EscopoAcesso, padrao: Filtros = PADRAO_ATIVOS) -> tuple[Filtros, dict]:
    """Lê os filtros da URL. Devolve (filtros, contexto do template `okrs/_filtros.html`).

    Valores que não existem mais nas opções (por exemplo, o ciclo de outra empresa
    depois de trocar a empresa) voltam ao padrão, para a tela nunca filtrar por algo
    que não aparece no formulário.
    """

    def valor(nome):
        return request.GET.get(nome, "").strip()

    empresas = list(cadastros.listar_empresas(escopo, situacao="todas"))
    empresa_id = inteiro(valor("empresa"))
    if empresa_id not in {empresa.pk for empresa in empresas}:
        empresa_id = None

    grupos_ciclo = cadastros.opcoes_de_ciclo(escopo, empresa_id=empresa_id)
    ciclo = inteiro(valor("ciclo")) or valor("ciclo")
    ciclos = {ciclo.pk for grupo in grupos_ciclo for ciclo in grupo["ciclos"]}
    if ciclo not in ciclos | {HOJE, TODOS}:
        ciclo = padrao.ciclo

    areas = list(cadastros.listar_areas(escopo, empresa_id))
    area = ler_area(valor("area"), areas)

    owners = list(selectors.owners_e_responsaveis(escopo, empresa_id)["owners"])
    owner_id = inteiro(valor("owner"))
    if owner_id not in {owner.pk for owner in owners}:
        owner_id = None

    status = valor("status")
    if status not in {*Objetivo.Status.values, TODOS}:
        status = TODOS if "status" in request.GET else padrao.status

    filtros = Filtros(
        empresa_id=empresa_id, ciclo=ciclo, area=area, owner_id=owner_id, status=status
    )
    return filtros, {
        "filtros": filtros,
        "filtros_qs": filtros.qs(),
        "filtrado": filtros != padrao,
        "empresas": empresas,
        "grupos_ciclo": grupos_ciclo,
        "ciclo_id": filtros.ciclo_id,
        "areas": areas,
        "area_atual": area,
        "owners": owners,
        "status_opcoes": Objetivo.Status.choices,
    }
