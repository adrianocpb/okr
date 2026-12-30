from functools import partial

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import urlencode

from apps.acompanhamento import encerramento, services
from apps.acompanhamento.forms import (
    AtualizacaoIniciativaForm,
    CheckInForm,
    DadosDoLoteForm,
    EncerramentoForm,
    LinhaCheckInForm,
    LinhaIniciativaForm,
    ReabrirCicloForm,
)
from apps.acompanhamento.linha_do_tempo import CATEGORIAS, linha_do_tempo
from apps.acompanhamento.models import CheckIn
from apps.acompanhamento.selectors import situacoes_em_lote
from apps.cadastros import selectors as cadastros
from apps.cadastros.services import exigir_empresa_inteira
from apps.core.acesso import ator_da_requisicao, escopo_da_requisicao
from apps.core.erros import AcessoNegado
from apps.core.views_apoio import executar, filtros, inteiro, pagina
from apps.okrs import selectors as okrs
from apps.okrs.filtros import ler_area, ler_dimensao


def checkin_novo(request, kr_pk):
    escopo = escopo_da_requisicao(request)
    kr = okrs.kr_para_alterar(escopo, kr_pk)
    hoje = timezone.localdate()
    form = CheckInForm(request.POST or None, kr=kr, hoje=hoje, usuario=request.user)
    if request.method == "POST" and form.is_valid():
        checkin = executar(
            form,
            lambda: services.registrar_checkin(
                kr_id=kr.pk,
                dados=form.dados(),
                ator=ator_da_requisicao(request),
                escopo=escopo,
                hoje=hoje,
            ),
        )
        if checkin:
            messages.success(request, "Check-in registrado.")
            return redirect("okrs:kr_detalhe", pk=kr.pk)
    return render(
        request,
        "acompanhamento/checkin_form.html",
        {"form": form, "kr": kr, "original": None, "hoje": hoje},
    )


def checkin_retificar(request, pk):
    escopo = escopo_da_requisicao(request)
    original = CheckIn.objects.select_related("autor_informado").filter(pk=pk).first()
    if original is None:
        raise AcessoNegado()
    kr = okrs.kr_para_alterar(escopo, original.kr_id)
    hoje = timezone.localdate()
    form = CheckInForm(
        request.POST or None, kr=kr, hoje=hoje, original=original, usuario=request.user
    )
    if request.method == "POST" and form.is_valid():
        checkin = executar(
            form,
            lambda: services.retificar_checkin(
                original.pk,
                dados=form.dados(),
                ator=ator_da_requisicao(request),
                escopo=escopo,
                hoje=hoje,
            ),
        )
        if checkin:
            messages.success(request, "Retificação registrada. O check-in original foi preservado.")
            return redirect("okrs:kr_detalhe", pk=kr.pk)
    return render(
        request,
        "acompanhamento/checkin_form.html",
        {"form": form, "kr": kr, "original": original, "hoje": hoje},
    )


ITENS_NA_TELA = 50


def atualizar_krs(request):
    """Aba KRs da tela Atualizar: vários check-ins de uma vez."""
    escopo = escopo_da_requisicao(request)
    hoje = timezone.localdate()
    lista = _ler_filtros(request, escopo, "atrasados", "dimensao")
    dimensao, contexto_dimensao = ler_dimensao(request)

    if request.method == "POST":
        krs = _itens_enviados(request, "kr", okrs.krs_para_checkin, escopo, hoje)
        situacoes_em_lote(krs, hoje)
    else:
        buscar = partial(okrs.krs_para_checkin, dimensao=dimensao)
        krs = list(buscar(escopo, hoje, **lista["recorte"]))
        if not krs:
            lista.update(
                _explicar_vazio(buscar, okrs.krs_para_checkin, escopo, hoje, lista["recorte"])
            )
        situacoes_em_lote(krs, hoje)
        if lista["filtros"]["atrasados"] == "1":
            krs = [kr for kr in krs if kr.situacao.atrasado]
        krs = _paginar(request, krs, lista)

    fins = [kr.objetivo.ciclo.data_fim for kr in krs]
    geral = DadosDoLoteForm(
        request.POST or None,
        initial={"data_referencia": min([hoje, *fins])},
        com_ciclo_terminado=any(fim < hoje for fim in fins),
    )
    linhas = [LinhaCheckInForm(request.POST or None, kr=kr) for kr in krs]
    if request.method == "POST":
        quantidade = _gravar_lote(
            request, geral, linhas, services.registrar_checkins_em_lote, escopo, hoje
        )
        if quantidade:
            plural = "s registrados" if quantidade > 1 else " registrado"
            messages.success(request, f"{quantidade} check-in{plural}.")
            return redirect(request.get_full_path())
    pessoas = okrs.owners_e_responsaveis(escopo, lista["empresa_id"])
    contexto = {"aba": "krs", "geral": geral, "linhas": linhas, **lista, **pessoas}
    contexto |= contexto_dimensao
    return _tela_atualizar(request, "acompanhamento/atualizar_krs.html", contexto, escopo, hoje)


def atualizar_iniciativas(request):
    """Aba Iniciativas da tela Atualizar: status e comentário de várias de uma vez."""
    escopo = escopo_da_requisicao(request)
    hoje = timezone.localdate()
    lista = _ler_filtros(request, escopo, "situacao")

    if request.method == "POST":
        iniciativas = _itens_enviados(
            request, "iniciativa", okrs.iniciativas_para_atualizar, escopo, hoje
        )
    else:
        buscar = partial(okrs.iniciativas_para_atualizar, situacao=lista["filtros"]["situacao"])
        iniciativas = list(buscar(escopo, hoje, **lista["recorte"]))
        if not iniciativas:
            base = okrs.iniciativas_para_atualizar
            lista.update(_explicar_vazio(buscar, base, escopo, hoje, lista["recorte"]))
        iniciativas = _paginar(request, iniciativas, lista)
    for iniciativa in iniciativas:
        iniciativa.atrasada = iniciativa.atrasada_em(hoje)

    geral = DadosDoLoteForm(request.POST or None, initial={"data_referencia": hoje})
    linhas = [LinhaIniciativaForm(request.POST or None, iniciativa=i) for i in iniciativas]
    if request.method == "POST":
        quantidade = _gravar_lote(
            request, geral, linhas, services.registrar_atualizacoes_em_lote, escopo, hoje
        )
        if quantidade:
            plural = "iniciativas atualizadas" if quantidade > 1 else "iniciativa atualizada"
            messages.success(request, f"{quantidade} {plural}.")
            return redirect(request.get_full_path())
    pessoas = okrs.owners_e_responsaveis(escopo, lista["empresa_id"], de_iniciativas=True)
    contexto = {"aba": "iniciativas", "geral": geral, "linhas": linhas, **lista, **pessoas}
    return _tela_atualizar(
        request, "acompanhamento/atualizar_iniciativas.html", contexto, escopo, hoje
    )


# Apoio às duas abas da tela Atualizar.


def _ler_filtros(request, escopo, *proprios) -> dict:
    """Filtros da tela. `proprios`: os que só existem na aba atual."""
    valores, filtros_qs = filtros(
        request, "empresa", "area", "owner", "responsavel", "ciclo", *proprios
    )
    recorte = {
        f"{nome}_id": inteiro(valores[nome])
        for nome in ("empresa", "owner", "responsavel", "ciclo")
    }
    areas = list(cadastros.listar_areas(escopo, recorte["empresa_id"]))
    recorte["area"] = ler_area(valores["area"], areas)
    # O responsável não acompanha a troca de aba: a lista de nomes é outra.
    comuns = {n: valores[n] for n in ("empresa", "area", "owner", "ciclo") if valores[n]}
    return {
        "filtros": valores,
        "filtrado": any(valores.values()),
        "filtros_qs": filtros_qs,
        "abas_qs": urlencode(comuns),
        "recorte": recorte,
        "areas": areas,
        "area_atual": recorte["area"],
        **recorte,
    }


def _itens_enviados(request, campo, buscar, escopo, hoje) -> list:
    """Itens da própria tela enviada, e não dos filtros: a lista pode ter mudado (por
    exemplo, "só atrasados") entre abrir e salvar."""
    enviados = {int(pk) for pk in request.POST.getlist(campo) if pk.isdigit()}
    itens = list(buscar(escopo, hoje, ids=enviados))
    if len(itens) < len(enviados):
        messages.warning(
            request, "Alguns itens saíram da lista porque não aceitam mais atualizações."
        )
    return itens


def _explicar_vazio(buscar, base, escopo, hoje, recorte) -> dict:
    """Por que a lista veio vazia: o próximo ciclo a começar ou o ciclo sem itens.

    `buscar` já traz os filtros próprios da aba; `base` é a mesma busca sem eles.
    """
    if not recorte["ciclo_id"]:
        futuros = buscar(escopo, hoje, ciclos_futuros=True, **recorte)
        proximo = futuros.order_by("objetivo__ciclo__data_inicio", "id").first()
        return {"proximo_ciclo": proximo and proximo.objetivo.ciclo}
    if base(escopo, hoje, ciclo_id=recorte["ciclo_id"]).exists():
        return {}
    ciclos = cadastros.listar_ciclos(escopo).filter(pk=recorte["ciclo_id"])
    return {"ciclo_vazio": ciclos.first()}


def _paginar(request, itens, lista) -> list:
    lista["pagina"] = Paginator(itens, ITENS_NA_TELA).get_page(request.GET.get("pagina"))
    return list(lista["pagina"].object_list)


def _tela_atualizar(request, template, contexto, escopo, hoje):
    contexto |= {
        "antes_do_inicio": any(
            linha.objetivo.ciclo.data_inicio > hoje for linha in contexto["linhas"]
        ),
        "empresas": cadastros.listar_empresas(escopo, situacao="todas"),
        "grupos_ciclo": cadastros.opcoes_de_ciclo(escopo, empresa_id=contexto["empresa_id"]),
    }
    return render(request, template, contexto)


def _gravar_lote(request, geral, linhas, registrar, escopo, hoje) -> int:
    """Grava as linhas preenchidas; devolve quantas (0 se nada foi gravado)."""
    validas = [linha.is_valid() for linha in linhas]
    if not (geral.is_valid() and all(validas)):
        messages.error(request, "Nada foi gravado. Corrija os campos destacados.")
        return 0
    preenchidas = [linha for linha in linhas if linha.preenchida]
    if not preenchidas:
        messages.info(request, "Nenhuma linha foi preenchida, então nada foi gravado.")
        return 0
    data_referencia = geral.cleaned_data["data_referencia"]
    for linha in preenchidas:
        linha.validar_data(data_referencia)
    if not any(linha.errors for linha in preenchidas):
        try:
            criados = registrar(
                {linha.item.pk: {**linha.dados(), **geral.cleaned_data} for linha in preenchidas},
                ator=ator_da_requisicao(request),
                escopo=escopo,
                hoje=hoje,
            )
            return len(criados)
        except services.ErrosDoLote as lote:
            for linha in preenchidas:
                for mensagem in lote.erros.get(linha.item.pk, []):
                    linha.add_error(None, mensagem)
    messages.error(request, "Nada foi gravado. Corrija as linhas destacadas.")
    return 0


def atualizacao_nova(request, iniciativa_pk):
    escopo = escopo_da_requisicao(request)
    iniciativa = okrs.iniciativa_para_alterar(escopo, iniciativa_pk)
    hoje = timezone.localdate()
    form = AtualizacaoIniciativaForm(
        request.POST or None, iniciativa=iniciativa, hoje=hoje, usuario=request.user
    )
    if request.method == "POST" and form.is_valid():
        atualizacao = executar(
            form,
            lambda: services.registrar_atualizacao(
                iniciativa_id=iniciativa.pk,
                dados=form.cleaned_data,
                ator=ator_da_requisicao(request),
                escopo=escopo,
                hoje=hoje,
            ),
        )
        if atualizacao:
            messages.success(request, "Atualização registrada.")
            return redirect("okrs:iniciativa_detalhe", pk=iniciativa.pk)
    return render(
        request,
        "acompanhamento/atualizacao_form.html",
        {"form": form, "iniciativa": iniciativa},
    )


def linha_do_tempo_objetivo(request, objetivo_pk):
    escopo = escopo_da_requisicao(request)
    objetivo = okrs.obter_objetivo(escopo, objetivo_pk)
    categoria = request.GET.get("tipo", "")
    if categoria not in CATEGORIAS:
        categoria = ""
    itens = linha_do_tempo(objetivo, categoria, escopo)
    return render(
        request,
        "acompanhamento/linha_do_tempo.html",
        {
            "objetivo": objetivo,
            "pagina": pagina(request, itens),
            "categoria": categoria,
            "categorias": CATEGORIAS,
            "filtros_qs": f"tipo={categoria}" if categoria else "",
        },
    )


# ------------------------------------------------------ encerramento do ciclo


def ciclo_encerrar(request, pk):
    escopo = escopo_da_requisicao(request)
    ciclo = cadastros.obter_ciclo(escopo, pk)
    exigir_empresa_inteira(escopo, ciclo.empresa_id)
    hoje = timezone.localdate()
    motivo = encerramento.motivo_para_nao_encerrar(ciclo, hoje)
    if motivo:
        messages.error(request, motivo)
        return redirect("cadastros:ciclo_detalhe", pk=pk)
    objetivos = encerramento.objetivos_a_avaliar(ciclo, hoje)
    form = EncerramentoForm(request.POST or None, ciclo=ciclo, objetivos=objetivos, hoje=hoje)
    if request.method == "POST" and form.is_valid():
        encerrado = executar(
            form,
            lambda: encerramento.encerrar_ciclo(
                pk,
                avaliacoes=form.avaliacoes(),
                aprendizados=form.cleaned_data["aprendizados"],
                proximo_ciclo=form.cleaned_data["proximo_ciclo"],
                confirmar_antecipado=form.cleaned_data.get("confirmar_antecipado", False),
                versao=form.cleaned_data["versao"],
                ator=ator_da_requisicao(request),
                escopo=escopo,
                hoje=hoje,
            ),
        )
        if encerrado:
            nota = str(encerrado.nota).replace(".", ",")
            messages.success(request, f"Ciclo encerrado com nota {nota}.")
            return redirect("cadastros:ciclo_detalhe", pk=pk)
    return render(
        request,
        "acompanhamento/ciclo_encerrar.html",
        {
            "form": form,
            "ciclo": ciclo,
            "antecipado": hoje <= ciclo.data_fim,
            "rascunhos": ciclo.objetivos.filter(status="rascunho").count(),
            "subciclos_abertos": [
                sub
                for sub in cadastros.subciclos_do_ciclo(ciclo)
                .filter(arquivado_em__isnull=True, fechado_em__isnull=True, objetivos__isnull=False)
                .distinct()
            ],
        },
    )


def ciclo_reabrir(request, pk):
    """Só o Administrador: a nota deixa de valer até um novo encerramento."""
    if not request.user.administrador:
        raise PermissionDenied
    escopo = escopo_da_requisicao(request)
    ciclo = cadastros.obter_ciclo(escopo, pk)
    if not ciclo.fechado:
        messages.error(request, "Este ciclo não está encerrado.")
        return redirect("cadastros:ciclo_detalhe", pk=pk)
    form = ReabrirCicloForm(request.POST or None, initial={"versao": ciclo.versao})
    if request.method == "POST" and form.is_valid():
        reaberto = executar(
            form,
            lambda: encerramento.reabrir_ciclo(
                pk,
                motivo=form.cleaned_data["motivo"],
                versao=form.cleaned_data["versao"],
                ator=ator_da_requisicao(request),
                escopo=escopo,
            ),
        )
        if reaberto:
            messages.success(request, "Ciclo reaberto. Ele voltou a aceitar mudanças.")
            return redirect("cadastros:ciclo_detalhe", pk=pk)
    return render(request, "acompanhamento/ciclo_reabrir.html", {"form": form, "ciclo": ciclo})
