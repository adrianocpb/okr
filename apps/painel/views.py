from dataclasses import replace

from django.shortcuts import render
from django.utils import timezone

from apps.acompanhamento.selectors import detalhar_situacoes
from apps.core.acesso import escopo_da_requisicao
from apps.core.views_apoio import pagina
from apps.okrs.filtros import ler as ler_filtros
from apps.painel import selectors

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

    todos = selectors.krs_dos_objetivos(list(filtros.objetivos(escopo, hoje)), hoje)
    contagens = selectors.contar(todos).contagens
    krs = [
        kr
        for kr in todos
        if (not situacao or kr.categoria == situacao) and (not atrasados or kr.situacao.atrasado)
    ]
    pagina_atual = pagina(request, selectors.ordenar_krs(krs))
    detalhar_situacoes(pagina_atual.object_list, hoje)
    contexto.update(
        pagina=pagina_atual,
        # Cada situação liga e desliga o próprio filtro.
        situacoes=[
            (
                codigo,
                rotulo,
                contagens.get(codigo, 0),
                codigo == situacao,
                filtros.qs(situacao="" if codigo == situacao else codigo, atrasados=atrasados),
            )
            for codigo, rotulo in selectors.SITUACOES_KR.items()
            if contagens.get(codigo) or codigo == situacao
        ],
        situacao_atual=situacao,
        atrasados=atrasados,
        total_atrasados=sum(kr.situacao.atrasado for kr in todos),
        qs_atrasados=filtros.qs(situacao=situacao, atrasados="" if atrasados else "1"),
        qs_compartilhado=filtros.qs(),
        filtros_qs=filtros.qs(situacao=situacao, atrasados=atrasados),
        filtrado=contexto["filtrado"] or bool(situacao or atrasados),
    )
    return render(request, "painel/kr_lista.html", contexto)
