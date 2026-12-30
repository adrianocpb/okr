"""Consultas de usuários, sempre limitadas pelo escopo de acesso."""

from django.db.models import Prefetch, Q, QuerySet

from apps.cadastros.models import Empresa
from apps.contas.models import Usuario, VinculoUsuarioEmpresa
from apps.core.acesso import EscopoAcesso
from apps.core.erros import AcessoNegado
from apps.core.texto import chave_busca

SITUACOES = {"ativos": "Ativos", "desativados": "Desativados", "todos": "Todos"}


def _usuarios_visiveis(escopo: EscopoAcesso) -> QuerySet:
    """Um usuário é visível se tiver vínculo com ao menos uma empresa do escopo."""
    usuarios = Usuario.objects.all()
    if not escopo.irrestrito:
        usuarios = usuarios.filter(vinculos__empresa_id__in=escopo.empresas_ids).distinct()
    return usuarios.prefetch_related(
        Prefetch(
            "empresas",
            queryset=escopo.filtrar(Empresa.objects.order_by("sigla"), campo="id"),
            to_attr="empresas_visiveis",
        ),
        Prefetch(
            "vinculos",
            queryset=escopo.filtrar(
                VinculoUsuarioEmpresa.objects.select_related("empresa")
                .prefetch_related("areas")
                .order_by("empresa__sigla")
            ),
            to_attr="vinculos_visiveis",
        ),
    )


def listar_usuarios(
    escopo: EscopoAcesso,
    *,
    situacao: str = "ativos",
    busca: str = "",
    empresa_id: int | None = None,
) -> QuerySet:
    usuarios = _usuarios_visiveis(escopo)
    if situacao != "todos":
        usuarios = usuarios.filter(is_active=situacao != "desativados")
    if empresa_id:
        usuarios = usuarios.filter(vinculos__empresa_id=empresa_id)
    if busca.strip():
        usuarios = usuarios.filter(
            Q(chave_nome__contains=chave_busca(busca)) | Q(email__icontains=busca.strip())
        )
    return usuarios.distinct().order_by("-is_active", "chave_nome", "id")


def obter_usuario(escopo: EscopoAcesso, usuario_id: int) -> Usuario:
    try:
        return _usuarios_visiveis(escopo).get(pk=usuario_id)
    except Usuario.DoesNotExist as exc:
        raise AcessoNegado() from exc


def usuarios_da_empresa(escopo: EscopoAcesso, empresa: Empresa) -> QuerySet:
    return listar_usuarios(escopo, situacao="todos", empresa_id=empresa.pk)
