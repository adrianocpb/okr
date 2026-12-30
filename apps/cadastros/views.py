from django.contrib import messages
from django.db.models import Count
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.auditoria.selectors import historico_legivel
from apps.cadastros import selectors, services
from apps.cadastros.forms import AreaForm, DimensaoForm, EmpresaForm
from apps.contas.selectors import usuarios_da_empresa
from apps.core.acesso import ator_da_requisicao, escopo_da_requisicao, somente_administrador
from apps.core.views_apoio import alternar_arquivamento as _alternar_arquivamento
from apps.core.views_apoio import executar as _executar
from apps.core.views_apoio import filtros as _filtros
from apps.core.views_apoio import pagina as _pagina
from apps.okrs import selectors as okrs_selectors

# ---------------------------------------------------------------- empresas


def empresa_lista(request):
    escopo = escopo_da_requisicao(request)
    filtros, filtros_qs = _filtros(request, "busca", "situacao")
    situacao = filtros["situacao"] if filtros["situacao"] in selectors.SITUACOES else "ativas"
    empresas = selectors.listar_empresas(escopo, situacao=situacao, busca=filtros["busca"])
    return render(
        request,
        "cadastros/empresa_lista.html",
        {
            "pagina": _pagina(request, empresas),
            "busca": filtros["busca"],
            "situacao": situacao,
            "situacoes": selectors.SITUACOES,
            "filtros_qs": filtros_qs,
        },
    )


def empresa_detalhe(request, pk):
    escopo = escopo_da_requisicao(request)
    empresa = selectors.obter_empresa(escopo, pk)
    return render(
        request,
        "cadastros/empresa_detalhe.html",
        {
            "empresa": empresa,
            "usuarios": usuarios_da_empresa(escopo, empresa),
            "areas": selectors.listar_areas(escopo, empresa.pk),
            "gerencia_ciclos": escopo.ve_empresa_inteira(empresa.pk),
            "ciclos": selectors.ciclos_da_empresa(escopo, empresa),
            "total_objetivos": okrs_selectors.listar_objetivos(
                escopo, empresa_id=empresa.pk
            ).count(),
            "historico": historico_legivel(empresa),
        },
    )


@somente_administrador
def empresa_nova(request):
    form = EmpresaForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        empresa = _executar(
            form,
            lambda: services.criar_empresa(
                nome=form.cleaned_data["nome"],
                sigla=form.cleaned_data["sigla"],
                ator=ator_da_requisicao(request),
                escopo=escopo_da_requisicao(request),
            ),
        )
        if empresa:
            messages.success(request, f"Empresa {empresa.sigla} cadastrada.")
            return redirect("cadastros:empresa_detalhe", pk=empresa.pk)
    return render(request, "cadastros/empresa_form.html", {"form": form, "empresa": None})


@somente_administrador
def empresa_editar(request, pk):
    escopo = escopo_da_requisicao(request)
    empresa = selectors.obter_empresa(escopo, pk)
    inicial = {"nome": empresa.nome, "sigla": empresa.sigla, "versao": empresa.versao}
    form = EmpresaForm(request.POST or None, initial=inicial)
    if request.method == "POST" and form.is_valid():
        atualizada = _executar(
            form,
            lambda: services.atualizar_empresa(
                pk,
                nome=form.cleaned_data["nome"],
                sigla=form.cleaned_data["sigla"],
                versao=form.cleaned_data["versao"] or 0,
                ator=ator_da_requisicao(request),
                escopo=escopo,
            ),
        )
        if atualizada:
            messages.success(request, f"Empresa {atualizada.sigla} atualizada.")
            return redirect("cadastros:empresa_detalhe", pk=pk)
    return render(request, "cadastros/empresa_form.html", {"form": form, "empresa": empresa})


@somente_administrador
@require_POST
def empresa_arquivar(request, pk):
    escopo, ator = escopo_da_requisicao(request), ator_da_requisicao(request)
    _alternar_arquivamento(
        request,
        lambda versao: services.arquivar_empresa(pk, versao=versao, ator=ator, escopo=escopo),
        "Empresa arquivada. Os registros e o histórico foram preservados.",
    )
    return redirect("cadastros:empresa_detalhe", pk=pk)


@somente_administrador
@require_POST
def empresa_reativar(request, pk):
    escopo, ator = escopo_da_requisicao(request), ator_da_requisicao(request)
    _alternar_arquivamento(
        request,
        lambda versao: services.reativar_empresa(pk, versao=versao, ator=ator, escopo=escopo),
        "Empresa reativada.",
    )
    return redirect("cadastros:empresa_detalhe", pk=pk)


# ------------------------------------------------------------------- áreas


@somente_administrador
def area_nova(request, empresa_pk):
    escopo = escopo_da_requisicao(request)
    empresa = selectors.obter_empresa(escopo, empresa_pk)
    form = AreaForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        area = _executar(
            form,
            lambda: services.criar_area(
                empresa_id=empresa.pk,
                nome=form.cleaned_data["nome"],
                ator=ator_da_requisicao(request),
                escopo=escopo,
            ),
        )
        if area:
            messages.success(request, f"Área {area.nome} cadastrada.")
            return redirect("cadastros:empresa_detalhe", pk=empresa.pk)
    return render(
        request, "cadastros/area_form.html", {"form": form, "empresa": empresa, "area": None}
    )


@somente_administrador
def area_editar(request, pk):
    escopo = escopo_da_requisicao(request)
    area = selectors.obter_area(escopo, pk)
    form = AreaForm(request.POST or None, initial={"nome": area.nome, "versao": area.versao})
    if request.method == "POST" and form.is_valid():
        atualizada = _executar(
            form,
            lambda: services.renomear_area(
                pk,
                nome=form.cleaned_data["nome"],
                versao=form.cleaned_data["versao"] or 0,
                ator=ator_da_requisicao(request),
                escopo=escopo,
            ),
        )
        if atualizada:
            messages.success(request, f"Área {atualizada.nome} atualizada.")
            return redirect("cadastros:empresa_detalhe", pk=area.empresa_id)
    return render(
        request, "cadastros/area_form.html", {"form": form, "empresa": area.empresa, "area": area}
    )


@somente_administrador
@require_POST
def area_alternar(request, pk):
    escopo, ator = escopo_da_requisicao(request), ator_da_requisicao(request)
    area = selectors.obter_area(escopo, pk)
    _alternar_arquivamento(
        request,
        lambda versao: services.alternar_area(pk, versao=versao, ator=ator, escopo=escopo),
        f"Área {area.nome} {'reativada' if area.arquivado else 'arquivada'}.",
    )
    return redirect("cadastros:empresa_detalhe", pk=area.empresa_id)


# --------------------------------------------------------------- dimensões


@somente_administrador
def dimensao_lista(request):
    dimensoes = selectors.listar_dimensoes().annotate(total_krs=Count("krs"))
    return render(request, "cadastros/dimensao_lista.html", {"dimensoes": dimensoes})


@somente_administrador
def dimensao_nova(request):
    form = DimensaoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        dimensao = _executar(
            form,
            lambda: services.criar_dimensao(
                nome=form.cleaned_data["nome"],
                ator=ator_da_requisicao(request),
                escopo=escopo_da_requisicao(request),
            ),
        )
        if dimensao:
            messages.success(request, f"Dimensão {dimensao.nome} cadastrada.")
            return redirect("cadastros:dimensao_lista")
    return render(request, "cadastros/dimensao_form.html", {"form": form, "dimensao": None})


@somente_administrador
def dimensao_editar(request, pk):
    dimensao = selectors.obter_dimensao(pk)
    form = DimensaoForm(
        request.POST or None, initial={"nome": dimensao.nome, "versao": dimensao.versao}
    )
    if request.method == "POST" and form.is_valid():
        atualizada = _executar(
            form,
            lambda: services.renomear_dimensao(
                pk,
                nome=form.cleaned_data["nome"],
                versao=form.cleaned_data["versao"] or 0,
                ator=ator_da_requisicao(request),
                escopo=escopo_da_requisicao(request),
            ),
        )
        if atualizada:
            messages.success(request, f"Dimensão {atualizada.nome} atualizada.")
            return redirect("cadastros:dimensao_lista")
    return render(request, "cadastros/dimensao_form.html", {"form": form, "dimensao": dimensao})


@somente_administrador
@require_POST
def dimensao_alternar(request, pk):
    escopo, ator = escopo_da_requisicao(request), ator_da_requisicao(request)
    dimensao = selectors.obter_dimensao(pk)
    _alternar_arquivamento(
        request,
        lambda versao: services.alternar_dimensao(pk, versao=versao, ator=ator, escopo=escopo),
        f"Dimensão {dimensao.nome} {'reativada' if dimensao.arquivado else 'arquivada'}.",
    )
    return redirect("cadastros:dimensao_lista")
