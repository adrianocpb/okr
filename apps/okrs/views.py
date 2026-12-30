from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.acompanhamento.grafico import desenhar, serie_do_kr
from apps.acompanhamento.selectors import atualizacoes_da_iniciativa, checkins_do_kr
from apps.auditoria.selectors import historico_legivel
from apps.cadastros import selectors as cadastros
from apps.core.acesso import ator_da_requisicao, escopo_da_requisicao
from apps.core.erros import ErroDeNegocio
from apps.core.views_apoio import executar as _executar
from apps.core.views_apoio import pagina as _pagina
from apps.okrs import selectors, services
from apps.okrs.filtros import PADRAO_TODOS
from apps.okrs.filtros import ler as ler_filtros
from apps.okrs.forms import (
    CancelarObjetivoForm,
    IniciativaForm,
    KRForm,
    MarcoForm,
    ObjetivoForm,
    VinculoForm,
)


def _pode_alterar(escopo, objetivo) -> bool:
    return objetivo.pk in selectors.alteraveis(escopo, [objetivo.pk])


def _inteiro(valor: str) -> int | None:
    return int(valor) if valor.isdigit() else None


def objetivo_lista(request):
    escopo = escopo_da_requisicao(request)
    filtros, contexto = ler_filtros(request, escopo, padrao=PADRAO_TODOS)
    busca = request.GET.get("busca", "").strip()
    objetivos = filtros.objetivos(escopo, timezone.localdate(), busca=busca)
    pagina_atual = _pagina(request, objetivos)
    selectors.detalhar_objetivos(pagina_atual.object_list)
    contexto.update(
        pagina=pagina_atual,
        busca=busca,
        qs_compartilhado=filtros.qs(),
        filtros_qs=filtros.qs(busca=busca),
        filtrado=contexto["filtrado"] or bool(busca),
    )
    return render(request, "okrs/objetivo_lista.html", contexto)


def objetivo_detalhe(request, pk):
    escopo = escopo_da_requisicao(request)
    objetivo = selectors.obter_objetivo(escopo, pk)
    krs = selectors.krs_do_objetivo(objetivo)
    return render(
        request,
        "okrs/objetivo_detalhe.html",
        {
            "objetivo": objetivo,
            "pode_alterar": _pode_alterar(escopo, objetivo),
            "vinculos": selectors.vinculos_do_objetivo(escopo, objetivo),
            "form_vinculo": VinculoForm(objetivo=objetivo, escopo=escopo),
            "krs": krs,
            "sem_kr_ativo": objetivo.status == objetivo.Status.ATIVO
            and not objetivo.ciclo.fechado
            and not any(kr.status == kr.Status.ATIVO for kr in krs),
            "iniciativas": selectors.iniciativas_do_objetivo(objetivo),
            "desdobramento": selectors.desdobramento_trimestral(escopo, objetivo),
            "historico": historico_legivel(objetivo, escopo),
        },
    )


def objetivo_novo(request):
    escopo = escopo_da_requisicao(request)
    empresa_id = _inteiro(request.GET.get("empresa", ""))
    if empresa_id is None:
        # Primeiro passo: escolher a empresa (ciclos e usuários dependem dela).
        return render(
            request,
            "okrs/objetivo_escolher_empresa.html",
            {"empresas": cadastros.empresas_para_vinculo(escopo).order_by("sigla")},
        )
    empresa = cadastros.obter_empresa(escopo, empresa_id)
    inicial = {}
    if _inteiro(request.GET.get("ciclo", "")):
        inicial["ciclo"] = int(request.GET["ciclo"])
    form = ObjetivoForm(request.POST or None, initial=inicial, empresa=empresa, escopo=escopo)
    if request.method == "POST" and form.is_valid():
        objetivo = _executar(
            form,
            lambda: services.criar_objetivo(
                empresa_id=empresa.pk,
                dados=form.dados(),
                ator=ator_da_requisicao(request),
                escopo=escopo,
            ),
        )
        if objetivo:
            messages.success(request, "Objetivo cadastrado.")
            return redirect("okrs:objetivo_detalhe", pk=objetivo.pk)
    return render(
        request, "okrs/objetivo_form.html", {"form": form, "empresa": empresa, "objetivo": None}
    )


def objetivo_cancelar(request, pk):
    escopo = escopo_da_requisicao(request)
    objetivo = selectors.objetivo_para_alterar(escopo, pk)
    form = CancelarObjetivoForm(request.POST or None, initial={"versao": objetivo.versao})
    if request.method == "POST" and form.is_valid():
        cancelado = _executar(
            form,
            lambda: services.cancelar_objetivo(
                pk,
                motivo=form.cleaned_data["motivo"],
                versao=form.cleaned_data["versao"],
                ator=ator_da_requisicao(request),
                escopo=escopo,
            ),
        )
        if cancelado:
            messages.success(request, "Objetivo cancelado.")
            return redirect("okrs:objetivo_detalhe", pk=pk)
    return render(request, "okrs/objetivo_cancelar.html", {"objetivo": objetivo, "form": form})


def objetivo_excluir(request, pk):
    """Exclusão limitada: só o Administrador, só objetivo sem acompanhamento."""
    if not request.user.administrador:
        raise PermissionDenied
    escopo = escopo_da_requisicao(request)
    objetivo = selectors.objetivo_para_alterar(escopo, pk)
    motivo = services.motivo_para_nao_excluir(objetivo)
    if request.method == "POST" and not motivo:
        try:
            titulo = services.excluir_objetivo(pk, ator=ator_da_requisicao(request), escopo=escopo)
        except ErroDeNegocio as erro:
            motivo = erro.mensagem
        else:
            messages.success(request, f"Objetivo “{titulo}” excluído.")
            return redirect("okrs:objetivo_lista")
    return render(
        request,
        "okrs/objetivo_excluir.html",
        {
            "objetivo": objetivo,
            "motivo": motivo,
            "krs": objetivo.krs.order_by("pk"),
            "iniciativas": objetivo.iniciativas.order_by("pk"),
        },
    )


def objetivo_editar(request, pk):
    escopo = escopo_da_requisicao(request)
    objetivo = selectors.objetivo_para_alterar(escopo, pk)
    inicial = {
        "titulo": objetivo.titulo,
        "descricao": objetivo.descricao,
        "ciclo": objetivo.ciclo_id,
        "area": objetivo.area_id,
        "owner": objetivo.owner_id,
        "sponsor": objetivo.sponsor_id,
        "status": objetivo.status,
        "comentario_status": objetivo.comentario_status,
        "versao": objetivo.versao,
    }
    form = ObjetivoForm(
        request.POST or None,
        initial=inicial,
        empresa=objetivo.empresa,
        objetivo=objetivo,
        escopo=escopo,
    )
    if request.method == "POST" and form.is_valid():
        atualizado = _executar(
            form,
            lambda: services.atualizar_objetivo(
                pk,
                dados=form.dados(),
                versao=form.cleaned_data["versao"] or 0,
                ator=ator_da_requisicao(request),
                escopo=escopo,
            ),
        )
        if atualizado:
            messages.success(request, "Objetivo atualizado.")
            return redirect("okrs:objetivo_detalhe", pk=pk)
    return render(
        request,
        "okrs/objetivo_form.html",
        {"form": form, "empresa": objetivo.empresa, "objetivo": objetivo},
    )


@require_POST
def objetivo_vincular(request, pk):
    escopo = escopo_da_requisicao(request)
    objetivo = selectors.objetivo_para_alterar(escopo, pk)
    form = VinculoForm(request.POST, objetivo=objetivo, escopo=escopo)
    if not form.is_valid():
        messages.error(request, "Selecione um objetivo anual disponível.")
        return redirect("okrs:objetivo_detalhe", pk=pk)
    try:
        services.vincular(
            objetivo_trimestral_id=objetivo.pk,
            objetivo_anual_id=form.cleaned_data["objetivo_anual"].pk,
            ator=ator_da_requisicao(request),
            escopo=escopo,
        )
    except ValidationError as erro:
        messages.error(request, " ".join(erro.messages))
    except ErroDeNegocio as erro:
        messages.error(request, erro.mensagem)
    else:
        messages.success(request, "Objetivo vinculado ao objetivo anual.")
    return redirect("okrs:objetivo_detalhe", pk=pk)


@require_POST
def objetivo_desvincular(request, pk, vinculo_pk):
    try:
        services.desvincular(
            vinculo_pk, ator=ator_da_requisicao(request), escopo=escopo_da_requisicao(request)
        )
    except ErroDeNegocio as erro:
        messages.error(request, erro.mensagem)
    else:
        messages.success(request, "Vínculo removido. O registro permanece no histórico.")
    return redirect("okrs:objetivo_detalhe", pk=pk)


# --------------------------------------------------------------------- KRs


def kr_novo(request, objetivo_pk):
    escopo = escopo_da_requisicao(request)
    objetivo = selectors.objetivo_para_alterar(escopo, objetivo_pk)
    if objetivo.encerrado:
        raise ErroDeNegocio("Objetivo concluído ou cancelado não recebe novos KRs.")
    form = KRForm(request.POST or None, objetivo=objetivo)
    if request.method == "POST" and form.is_valid():
        kr = _executar(
            form,
            lambda: services.criar_kr(
                objetivo_id=objetivo.pk,
                dados=form.dados(),
                ator=ator_da_requisicao(request),
                escopo=escopo,
            ),
        )
        if kr:
            messages.success(request, "KR cadastrado.")
            return redirect("okrs:kr_detalhe", pk=kr.pk)
    return render(
        request,
        "okrs/kr_form.html",
        {"form": form, "objetivo": objetivo, "kr": None},
    )


def kr_detalhe(request, pk):
    escopo = escopo_da_requisicao(request)
    kr = selectors.obter_kr(escopo, pk)
    pode_alterar = _pode_alterar(escopo, kr.objetivo)
    serie = serie_do_kr(kr)
    return render(
        request,
        "okrs/kr_detalhe.html",
        {
            "kr": kr,
            "objetivo": kr.objetivo,
            "situacao": selectors.situacao_do_kr(kr),
            "checkins": checkins_do_kr(kr),
            "serie": serie,
            "desenho": desenhar(serie, timezone.localdate()) if serie.pontos else None,
            "iniciativas": selectors.iniciativas_do_kr(kr),
            "pode_alterar": pode_alterar,
            "pode_registrar": pode_alterar
            and not kr.objetivo.ciclo.fechado
            and kr.status != kr.Status.CANCELADO
            and kr.objetivo.status != kr.objetivo.Status.CANCELADO,
            "marcos": kr.marcos.all(),
            "form_marco": MarcoForm(),
            "historico": historico_legivel(kr),
        },
    )


def kr_editar(request, pk):
    escopo = escopo_da_requisicao(request)
    kr = selectors.kr_para_alterar(escopo, pk)
    form = KRForm(request.POST or None, objetivo=kr.objetivo, kr=kr)
    if request.method == "POST" and form.is_valid():
        atualizado = _executar(
            form,
            lambda: services.atualizar_kr(
                pk,
                dados=form.dados(),
                versao=form.cleaned_data["versao"] or 0,
                ator=ator_da_requisicao(request),
                escopo=escopo,
            ),
        )
        if atualizado:
            messages.success(request, "KR atualizado.")
            return redirect("okrs:kr_detalhe", pk=pk)
    return render(
        request,
        "okrs/kr_form.html",
        {"form": form, "objetivo": kr.objetivo, "kr": kr},
    )


@require_POST
def marco_adicionar(request, pk):
    form = MarcoForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Informe a descrição do marco.")
        return redirect("okrs:kr_detalhe", pk=pk)
    try:
        services.adicionar_marco(
            pk,
            descricao=form.cleaned_data["descricao"],
            prazo=form.cleaned_data["prazo"],
            ator=ator_da_requisicao(request),
            escopo=escopo_da_requisicao(request),
        )
    except ValidationError as erro:
        messages.error(request, " ".join(erro.messages))
    except ErroDeNegocio as erro:
        messages.error(request, erro.mensagem)
    else:
        messages.success(request, "Marco adicionado.")
    return redirect("okrs:kr_detalhe", pk=pk)


@require_POST
def marco_remover(request, pk, marco_pk):
    try:
        services.remover_marco(
            marco_pk, ator=ator_da_requisicao(request), escopo=escopo_da_requisicao(request)
        )
    except ErroDeNegocio as erro:
        messages.error(request, erro.mensagem)
    else:
        messages.success(request, "Marco removido. O registro permanece no histórico do KR.")
    return redirect("okrs:kr_detalhe", pk=pk)


# ------------------------------------------------------------- iniciativas


def iniciativa_nova(request, objetivo_pk):
    escopo = escopo_da_requisicao(request)
    objetivo = selectors.objetivo_para_alterar(escopo, objetivo_pk)
    if objetivo.encerrado:
        raise ErroDeNegocio("Objetivo concluído ou cancelado não recebe novas iniciativas.")
    inicial = {}
    if request.GET.get("kr", "").isdigit():
        inicial["krs"] = [int(request.GET["kr"])]
    form = IniciativaForm(request.POST or None, initial=inicial, objetivo=objetivo)
    if request.method == "POST" and form.is_valid():
        iniciativa = _executar(
            form,
            lambda: services.criar_iniciativa(
                objetivo_id=objetivo.pk,
                dados=form.dados(),
                kr_ids=form.kr_ids(),
                ator=ator_da_requisicao(request),
                escopo=escopo,
            ),
        )
        if iniciativa:
            messages.success(request, "Iniciativa cadastrada.")
            return redirect("okrs:iniciativa_detalhe", pk=iniciativa.pk)
    return render(
        request,
        "okrs/iniciativa_form.html",
        {"form": form, "objetivo": objetivo, "iniciativa": None},
    )


def iniciativa_detalhe(request, pk):
    escopo = escopo_da_requisicao(request)
    iniciativa = selectors.obter_iniciativa(escopo, pk)
    iniciativa.atrasada = iniciativa.atrasada_em(timezone.localdate())
    return render(
        request,
        "okrs/iniciativa_detalhe.html",
        {
            "iniciativa": iniciativa,
            "objetivo": iniciativa.objetivo,
            "pode_alterar": _pode_alterar(escopo, iniciativa.objetivo),
            "atrasada": iniciativa.atrasada,
            "krs": iniciativa.krs.order_by("id"),
            "atualizacoes": atualizacoes_da_iniciativa(iniciativa),
            "historico": historico_legivel(iniciativa),
        },
    )


def iniciativa_editar(request, pk):
    escopo = escopo_da_requisicao(request)
    iniciativa = selectors.iniciativa_para_alterar(escopo, pk)
    form = IniciativaForm(request.POST or None, objetivo=iniciativa.objetivo, iniciativa=iniciativa)
    if request.method == "POST" and form.is_valid():
        atualizada = _executar(
            form,
            lambda: services.atualizar_iniciativa(
                pk,
                dados=form.dados(),
                kr_ids=form.kr_ids(),
                versao=form.cleaned_data["versao"] or 0,
                ator=ator_da_requisicao(request),
                escopo=escopo,
            ),
        )
        if atualizada:
            messages.success(request, "Iniciativa atualizada.")
            return redirect("okrs:iniciativa_detalhe", pk=pk)
    return render(
        request,
        "okrs/iniciativa_form.html",
        {"form": form, "objetivo": iniciativa.objetivo, "iniciativa": iniciativa},
    )
