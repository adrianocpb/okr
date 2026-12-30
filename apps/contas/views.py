from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_not_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from apps.auditoria.selectors import historico_legivel
from apps.cadastros import selectors as cadastros
from apps.contas import selectors, services
from apps.contas.forms import EntrarForm, TrocarSenhaForm, UsuarioForm
from apps.contas.models import Usuario
from apps.core.acesso import ator_da_requisicao, escopo_da_requisicao, somente_administrador
from apps.core.erros import ErroDeNegocio
from apps.core.views_apoio import executar, filtros, inteiro, pagina
from apps.okrs import selectors as okrs

# Limitação de tentativas de login: após LIMITE_TENTATIVAS erros seguidos para o
# mesmo e-mail ou o mesmo endereço, novas tentativas ficam bloqueadas por
# BLOQUEIO_SEGUNDOS. O contador fica no cache (uma máquina no protótipo).
LIMITE_TENTATIVAS = 5
BLOQUEIO_SEGUNDOS = 15 * 60


def _ip(request) -> str:
    # Fly.io informa o IP real do visitante neste cabeçalho; localmente, REMOTE_ADDR.
    return request.META.get("HTTP_FLY_CLIENT_IP") or request.META.get("REMOTE_ADDR", "")


def _chaves_tentativas(request, email: str) -> list[str]:
    return [f"login-falhas:email:{email}", f"login-falhas:ip:{_ip(request)}"]


def _bloqueado(chaves: list[str]) -> bool:
    return any(cache.get(chave, 0) >= LIMITE_TENTATIVAS for chave in chaves)


def _registrar_falha(chaves: list[str]) -> None:
    for chave in chaves:
        cache.add(chave, 0, BLOQUEIO_SEGUNDOS)
        try:
            cache.incr(chave)
        except ValueError:
            cache.set(chave, 1, BLOQUEIO_SEGUNDOS)


def _destino_seguro(request) -> str:
    destino = request.POST.get("next") or request.GET.get("next") or ""
    if url_has_allowed_host_and_scheme(
        destino, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return destino
    return "/"


@login_not_required
@never_cache
@csrf_protect
def entrar(request):
    if request.user.is_authenticated:
        return redirect(_destino_seguro(request))
    form = EntrarForm(request, data=request.POST or None)
    bloqueio = ""
    if request.method == "POST":
        email = services.normalizar_email(request.POST.get("username", ""))
        chaves = _chaves_tentativas(request, email)
        if _bloqueado(chaves):
            form = EntrarForm(request, initial={"username": email})
            bloqueio = "Muitas tentativas sem sucesso. Aguarde 15 minutos e tente de novo."
        elif form.is_valid():
            for chave in chaves:
                cache.delete(chave)
            login(request, form.get_user())
            return redirect(_destino_seguro(request))
        else:
            _registrar_falha(chaves)
    return render(
        request,
        "contas/entrar.html",
        {"form": form, "bloqueio": bloqueio, "next": _destino_seguro(request)},
    )


@require_POST
def sair(request):
    logout(request)
    messages.info(request, "Você saiu do sistema.")
    return redirect("contas:entrar")


@never_cache
def trocar_senha(request):
    form = TrocarSenhaForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        usuario = form.save()
        usuario.deve_trocar_senha = False
        usuario.save(update_fields=["deve_trocar_senha"])
        update_session_auth_hash(request, usuario)
        messages.success(request, "Senha alterada.")
        return redirect("/")
    return render(
        request,
        "contas/trocar_senha.html",
        {"form": form, "obrigatoria": request.user.deve_trocar_senha},
    )


# ---------------------------------------------------------------- administração


@somente_administrador
def usuario_lista(request):
    escopo = escopo_da_requisicao(request)
    valores, filtros_qs = filtros(request, "busca", "situacao", "empresa")
    situacao = valores["situacao"] if valores["situacao"] in selectors.SITUACOES else "ativos"
    empresa_id = inteiro(valores["empresa"])
    usuarios = selectors.listar_usuarios(
        escopo, situacao=situacao, busca=valores["busca"], empresa_id=empresa_id
    )
    return render(
        request,
        "contas/usuario_lista.html",
        {
            "pagina": pagina(request, usuarios),
            "busca": valores["busca"],
            "situacao": situacao,
            "situacoes": selectors.SITUACOES,
            "empresa_id": empresa_id,
            "empresas": cadastros.listar_empresas(escopo, situacao="todas"),
            "filtros_qs": filtros_qs,
        },
    )


def usuario_detalhe(request, pk):
    """Visível também a colegas das mesmas empresas (Owner, Sponsor e responsáveis têm
    link para cá). Edição, senha e histórico ficam só com o Administrador."""
    escopo = escopo_da_requisicao(request)
    usuario = selectors.obter_usuario(escopo, pk)
    return render(
        request,
        "contas/usuario_detalhe.html",
        {
            "usuario": usuario,
            "responsabilidades": okrs.responsabilidades_do_usuario(escopo, usuario),
            "historico": historico_legivel(usuario) if request.user.administrador else None,
        },
    )


@somente_administrador
@never_cache
def usuario_novo(request):
    inicial = {}
    if request.GET.get("empresa", "").isdigit():
        inicial["empresas"] = [int(request.GET["empresa"])]
    form = UsuarioForm(request.POST or None, initial=inicial)
    confirmar = []
    if request.method == "POST" and form.is_valid():
        confirmar = form.so_empresa_a_confirmar(request.POST.get("so_empresa", ""))
    if request.method == "POST" and form.is_valid() and not confirmar:
        criado = executar(
            form,
            lambda: services.criar_usuario(**form.dados(), ator=ator_da_requisicao(request)),
        )
        if criado:
            return _mostrar_senha(request, *criado, nova_conta=True)
    return _tela_do_usuario(request, form, None, confirmar)


def _tela_do_usuario(request, form, usuario, confirmar):
    """`confirmar`: empresas marcadas sem nenhuma área, para o aviso antes de gravar."""
    return render(
        request,
        "contas/usuario_form.html",
        {
            "form": form,
            "usuario": usuario,
            "acesso": form.acesso_por_empresa(),
            "confirmar": confirmar,
            "nome_informado": (form["nome"].value() or "").strip(),
        },
    )


@somente_administrador
def usuario_editar(request, pk):
    usuario = selectors.obter_usuario(escopo_da_requisicao(request), pk)
    inicial = {
        "nome": usuario.nome,
        "email": usuario.email,
        "administrador": usuario.administrador,
        "ve_todas_empresas": usuario.ve_todas_empresas,
        "empresas": [v.empresa_id for v in usuario.vinculos_visiveis],
        "todas_areas": [v.empresa_id for v in usuario.vinculos_visiveis if v.todas_areas],
        "areas": [a.pk for v in usuario.vinculos_visiveis for a in v.areas.all()],
        "versao": usuario.versao,
    }
    form = UsuarioForm(request.POST or None, initial=inicial, usuario=usuario)
    confirmar = []
    if request.method == "POST" and form.is_valid():
        confirmar = form.so_empresa_a_confirmar(request.POST.get("so_empresa", ""))
    if request.method == "POST" and form.is_valid() and not confirmar:
        atualizado = executar(
            form,
            lambda: services.atualizar_usuario(
                # Cópia nova: se algo for recusado, a tela mantém os dados gravados.
                Usuario.objects.get(pk=pk),
                **form.dados(),
                versao=form.cleaned_data["versao"] or 0,
                ator=ator_da_requisicao(request),
            ),
        )
        if atualizado:
            messages.success(request, f"Usuário {atualizado.nome} atualizado.")
            return redirect("contas:usuario_detalhe", pk=pk)
    return _tela_do_usuario(request, form, usuario, confirmar)


@somente_administrador
@require_POST
@never_cache
def usuario_redefinir_senha(request, pk):
    usuario = get_object_or_404(Usuario, pk=pk)
    try:
        senha = services.redefinir_senha(usuario)
    except ValidationError as erro:
        messages.error(request, " ".join(erro.messages))
        return redirect("contas:usuario_detalhe", pk=pk)
    return _mostrar_senha(request, usuario, senha, nova_conta=False)


@somente_administrador
@require_POST
def usuario_ativo(request, pk):
    usuario = get_object_or_404(Usuario, pk=pk)
    ativo = request.POST.get("ativo") == "1"
    try:
        services.definir_ativo(usuario, ativo, ator=ator_da_requisicao(request))
    except ValidationError as erro:
        messages.error(request, " ".join(erro.messages))
    except ErroDeNegocio as erro:
        messages.error(request, erro.mensagem)
    else:
        situacao = "reativada" if ativo else "desativada"
        messages.success(request, f"Conta de {usuario.nome_exibicao} {situacao}.")
    return redirect("contas:usuario_detalhe", pk=pk)


def _mostrar_senha(request, usuario, senha, *, nova_conta):
    # A senha temporária aparece só nesta resposta: não é gravada em texto em
    # lugar nenhum e não volta a ser exibida.
    return render(
        request,
        "contas/usuario_senha.html",
        {
            "usuario": usuario,
            "senha": senha,
            "nova_conta": nova_conta,
            "endereco": request.build_absolute_uri("/"),
        },
    )
