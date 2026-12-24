from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.acompanhamento import encerramento, services
from apps.acompanhamento.forms import (
    AtualizacaoIniciativaForm,
    CheckInForm,
    DadosDoLoteForm,
    EncerramentoForm,
    LinhaCheckInForm,
    ReabrirCicloForm,
)
from apps.acompanhamento.linha_do_tempo import CATEGORIAS, linha_do_tempo
from apps.acompanhamento.models import CheckIn
from apps.acompanhamento.selectors import situacoes_em_lote
from apps.cadastros import selectors as cadastros
from apps.core.acesso import ator_da_requisicao, escopo_da_requisicao
from apps.core.erros import AcessoNegado
from apps.core.views_apoio import executar, filtros, inteiro, pagina
from apps.okrs import selectors as okrs


def checkin_novo(request, kr_pk):
    escopo = escopo_da_requisicao(request)
    kr = okrs.obter_kr(escopo, kr_pk)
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
    kr = okrs.obter_kr(escopo, original.kr_id)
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


KRS_POR_PAGINA = 50


def atualizar_krs(request):
    """Vários check-ins em uma só tela. Só as linhas preenchidas são gravadas."""
    escopo = escopo_da_requisicao(request)
    hoje = timezone.localdate()
    valores, filtros_qs = filtros(request, "empresa", "owner", "responsavel", "ciclo", "atrasados")
    empresa_id = inteiro(valores["empresa"])
    ciclo_id = inteiro(valores["ciclo"])

    if request.method == "POST":
        # Os KRs vêm da própria tela enviada, e não dos filtros: a lista pode ter
        # mudado (por exemplo, "só atrasados") entre abrir e salvar.
        enviados = {int(pk) for pk in request.POST.getlist("kr") if pk.isdigit()}
        krs = list(okrs.krs_para_checkin(escopo, hoje, ids=enviados))
        situacoes_em_lote(krs, hoje)
        if len(krs) < len(enviados):
            messages.warning(
                request,
                "Alguns KRs saíram da lista porque foram encerrados ou não aceitam mais check-ins.",
            )
        pagina_atual = None
    else:
        krs = list(
            okrs.krs_para_checkin(
                escopo,
                hoje,
                empresa_id=empresa_id,
                owner_id=inteiro(valores["owner"]),
                responsavel_id=inteiro(valores["responsavel"]),
                ciclo_id=ciclo_id,
            )
        )
        situacoes_em_lote(krs, hoje)
        if valores["atrasados"] == "1":
            krs = [kr for kr in krs if kr.situacao.atrasado]
        pagina_atual = Paginator(krs, KRS_POR_PAGINA).get_page(request.GET.get("pagina"))
        krs = list(pagina_atual.object_list)

    fins = [kr.objetivo.ciclo.data_fim for kr in krs]
    geral = DadosDoLoteForm(
        request.POST or None,
        initial={"data_referencia": min([hoje, *fins])},
        com_ciclo_terminado=any(fim < hoje for fim in fins),
    )
    linhas = [LinhaCheckInForm(request.POST or None, kr=kr) for kr in krs]
    if request.method == "POST":
        quantidade = _gravar_lote(request, geral, linhas, escopo, hoje)
        if quantidade:
            messages.success(
                request,
                f"{quantidade} check-in{'s registrados' if quantidade > 1 else ' registrado'}.",
            )
            return redirect(request.get_full_path())

    return render(
        request,
        "acompanhamento/atualizar_krs.html",
        {
            "geral": geral,
            "linhas": linhas,
            "pagina": pagina_atual,
            "filtros": valores,
            "filtrado": any(valores.values()),
            "filtros_qs": filtros_qs,
            "empresa_id": empresa_id,
            "owner_id": inteiro(valores["owner"]),
            "responsavel_id": inteiro(valores["responsavel"]),
            "ciclo_id": ciclo_id,
            "empresas": cadastros.listar_empresas(escopo, situacao="todas"),
            "grupos_ciclo": cadastros.opcoes_de_ciclo(escopo, empresa_id=empresa_id),
            **okrs.owners_e_responsaveis(escopo, empresa_id),
        },
    )


def _gravar_lote(request, geral, linhas, escopo, hoje) -> int:
    """Grava as linhas preenchidas; devolve quantas (0 se nada foi gravado)."""
    validas = [linha.is_valid() for linha in linhas]
    if not (geral.is_valid() and all(validas)):
        messages.error(request, "Nada foi gravado. Corrija os campos destacados.")
        return 0
    preenchidas = [linha for linha in linhas if linha.preenchida]
    if not preenchidas:
        messages.info(request, "Nenhum KR foi preenchido, então nada foi gravado.")
        return 0
    data_referencia = geral.cleaned_data["data_referencia"]
    for linha in preenchidas:
        linha.validar_data(data_referencia)
    if not any(linha.errors for linha in preenchidas):
        comuns = {
            "data_referencia": data_referencia,
            "confirmar_ciclo_encerrado": geral.cleaned_data.get("confirmar_ciclo_encerrado"),
        }
        try:
            criados = services.registrar_checkins_em_lote(
                {linha.kr.pk: {**linha.dados(), **comuns} for linha in preenchidas},
                ator=ator_da_requisicao(request),
                escopo=escopo,
                hoje=hoje,
            )
            return len(criados)
        except services.ErrosDoLote as lote:
            for linha in preenchidas:
                for mensagem in lote.erros.get(linha.kr.pk, []):
                    linha.add_error(None, mensagem)
    messages.error(request, "Nada foi gravado. Corrija os KRs destacados.")
    return 0


def atualizacao_nova(request, iniciativa_pk):
    escopo = escopo_da_requisicao(request)
    iniciativa = okrs.obter_iniciativa(escopo, iniciativa_pk)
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
    objetivo = okrs.obter_objetivo(escopo_da_requisicao(request), objetivo_pk)
    categoria = request.GET.get("tipo", "")
    if categoria not in CATEGORIAS:
        categoria = ""
    itens = linha_do_tempo(objetivo, categoria)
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
