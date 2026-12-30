from dataclasses import replace

from django.shortcuts import render
from django.utils import timezone

from apps.acompanhamento.selectors import detalhar_situacoes
from apps.core.acesso import escopo_da_requisicao
from apps.core.views_apoio import pagina
from apps.okrs.filtros import ler as ler_filtros
from apps.okrs.filtros import ler_dimensao
from apps.painel import selectors
from apps.painel.mapa import montar_mapa

OBJETIVOS_NO_PAINEL = 5
ACOES_VISIVEIS = 5
LIMITE_ACOES = 30


def painel(request):
    escopo = escopo_da_requisicao(request)
    hoje = timezone.localdate()
    filtros, contexto = ler_filtros(request, escopo)
    resultado = selectors.montar_painel(escopo, filtros, hoje)
    contexto.update(
        painel=resultado,
        situacoes=[
            (codigo, rotulo, quantidade, filtros.qs(situacao=codigo))
            for codigo, rotulo, quantidade in resultado.distribuicao.itens
        ],
        # Com uma só empresa, a comparação repetiria o total.
        linhas_empresa=[
            (linha, replace(filtros, empresa_id=linha.empresa.pk).qs())
            for linha in resultado.empresas
            if len(resultado.empresas) > 1
        ],
        cartoes=resultado.cartoes[:OBJETIVOS_NO_PAINEL],
        acoes=resultado.acoes[:ACOES_VISIVEIS],
        mais_acoes=resultado.acoes[ACOES_VISIVEIS:LIMITE_ACOES],
        acoes_ocultas=max(len(resultado.acoes) - LIMITE_ACOES, 0),
    )
    return render(request, "painel/painel.html", contexto)


def kr_lista(request):
    """KRs dos objetivos filtrados. Só consulta: a atualização fica em Atualizar KRs."""
    escopo = escopo_da_requisicao(request)
    hoje = timezone.localdate()
    filtros, contexto = ler_filtros(request, escopo)
    situacao = request.GET.get("situacao", "")
    if situacao not in selectors.SITUACOES_KR:
        situacao = ""
    atrasados = "1" if request.GET.get("atrasados") == "1" else ""

    iniciativas = request.GET.get("iniciativas", "")
    if iniciativas not in ("com", "sem"):
        iniciativas = ""

    dimensao, contexto_dimensao = ler_dimensao(request)
    contexto.update(contexto_dimensao)

    todos = selectors.krs_dos_objetivos(list(filtros.objetivos(escopo, hoje)), hoje)
    todos = selectors.na_dimensao(todos, dimensao)
    com_iniciativas = sum(bool(kr.total_iniciativas) for kr in todos)
    sem_iniciativas = len(todos) - com_iniciativas
    if iniciativas:
        todos = [kr for kr in todos if bool(kr.total_iniciativas) == (iniciativas == "com")]
    contagens = selectors.contar(todos).contagens
    krs = [
        kr
        for kr in todos
        if (not situacao or kr.categoria == situacao) and (not atrasados or kr.situacao.atrasado)
    ]
    pagina_atual = pagina(request, selectors.ordenar_krs(krs))
    detalhar_situacoes(pagina_atual.object_list, hoje)

    def qs(**mudancas):
        proprios = {
            "dimensao": dimensao,
            "situacao": situacao,
            "atrasados": atrasados,
            "iniciativas": iniciativas,
        }
        return filtros.qs(**{**proprios, **mudancas})

    contexto.update(
        pagina=pagina_atual,
        # Cada situação liga e desliga o próprio filtro.
        situacoes=[
            (
                codigo,
                rotulo,
                contagens.get(codigo, 0),
                codigo == situacao,
                qs(situacao="" if codigo == situacao else codigo),
            )
            for codigo, rotulo in selectors.SITUACOES_KR.items()
            if contagens.get(codigo) or codigo == situacao
        ],
        situacao_atual=situacao,
        atrasados=atrasados,
        total_atrasados=sum(kr.situacao.atrasado for kr in todos),
        qs_atrasados=qs(atrasados="" if atrasados else "1"),
        qs_compartilhado=filtros.qs(),
        filtros_qs=qs(),
        filtrado=contexto["filtrado"] or bool(dimensao or situacao or atrasados or iniciativas),
        opcoes_iniciativas=[
            ("", "Todos", not iniciativas),
            ("com", f"Com iniciativas ({com_iniciativas})", iniciativas == "com"),
            ("sem", f"Sem iniciativas ({sem_iniciativas})", iniciativas == "sem"),
        ],
    )
    return render(request, "painel/kr_lista.html", contexto)


def mapa(request):
    """Árvore dos OKRs, da empresa às iniciativas. Só consulta."""
    escopo = escopo_da_requisicao(request)
    filtros, contexto = ler_filtros(request, escopo)
    dimensao, contexto_dimensao = ler_dimensao(request)
    contexto.update(
        contexto_dimensao,
        mapa=montar_mapa(escopo, filtros, timezone.localdate(), dimensao),
        qs_compartilhado=filtros.qs(),
        filtros_qs=filtros.qs(dimensao=dimensao),
        filtrado=contexto["filtrado"] or bool(dimensao),
    )
    return render(request, "painel/mapa.html", contexto)
