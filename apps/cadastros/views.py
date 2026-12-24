from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.auditoria.selectors import historico_legivel
from apps.cadastros import selectors, services
from apps.cadastros.forms import EmpresaForm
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
