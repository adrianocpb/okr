"""Quem está agindo (Ator) e o que pode acessar (EscopoAcesso).

Todos os services recebem um `Ator`, e todos os selectors de dados de empresa
recebem um `EscopoAcesso`. Com login, o `Ator` vem do usuário autenticado; o
`Ator.local()` fica para requisições sem usuário (por exemplo, nos testes de
services). O Administrador acessa todas as empresas; os demais usuários, somente
aquelas às quais estão vinculados (ou todas, se o cadastro disser), e em cada uma
todas as áreas, algumas ou só os objetivos da empresa toda.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from functools import wraps

from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet


class Origem:
    INTERFACE = "interface"
    COMANDO = "comando"
    SISTEMA = "sistema"

    CHOICES = [
        (INTERFACE, "Interface"),
        (COMANDO, "Comando de administração"),
        (SISTEMA, "Sistema"),
    ]


@dataclass(frozen=True)
class Ator:
    descricao: str
    origem: str = Origem.INTERFACE
    usuario_id: int | None = None

    @property
    def verificado(self) -> bool:
        """Só há identidade verificada quando existe um usuário autenticado."""
        return self.usuario_id is not None

    @classmethod
    def local(cls) -> Ator:
        return cls(descricao="Usuário local (não autenticado)", origem=Origem.INTERFACE)

    @classmethod
    def comando(cls, nome: str) -> Ator:
        return cls(descricao=f"Comando {nome}", origem=Origem.COMANDO)


@dataclass(frozen=True)
class EscopoAcesso:
    """O que se pode acessar. `empresas_ids=None` significa todas as empresas.

    Em uma empresa de `parciais`, só se veem os objetivos da empresa toda (sem área) e
    os das `areas_ids`. Quem tem áreas consulta os da empresa toda sem alterá-los; em
    `so_gerais` ficam as empresas em que o acesso é justamente a eles, com alteração.
    Quem participa de um objetivo (`usuario_id`) sempre o acessa, dentro das empresas.
    A regra sobre objetivos, KRs e iniciativas fica em `apps.okrs.selectors`.
    """

    empresas_ids: frozenset[int] | None
    administrador: bool = False
    usuario_id: int | None = None
    parciais: frozenset[int] = frozenset()
    so_gerais: frozenset[int] = frozenset()
    areas_ids: frozenset[int] = frozenset()

    @classmethod
    def todas(cls, *, administrador: bool = True) -> EscopoAcesso:
        return cls(empresas_ids=None, administrador=administrador)

    @classmethod
    def restrito(cls, empresas_ids: Iterable[int]) -> EscopoAcesso:
        return cls(empresas_ids=frozenset(empresas_ids))

    def permite(self, empresa_id: int | None) -> bool:
        if self.empresas_ids is None:
            return True
        return empresa_id in self.empresas_ids

    @property
    def irrestrito(self) -> bool:
        """Vê todas as empresas. Não é o mesmo que administrar os cadastros."""
        return self.empresas_ids is None

    def ve_empresa_inteira(self, empresa_id: int) -> bool:
        return self.permite(empresa_id) and empresa_id not in self.parciais

    def altera_gerais(self, empresa_id: int) -> bool:
        """Se pode alterar os objetivos da empresa toda (sem área)."""
        return self.ve_empresa_inteira(empresa_id) or empresa_id in self.so_gerais

    def filtrar(self, queryset: QuerySet, campo: str = "empresa_id") -> QuerySet:
        """Restringe um queryset às empresas do escopo, pelo campo informado."""
        if self.empresas_ids is None:
            return queryset
        return queryset.filter(**{f"{campo}__in": self.empresas_ids})


def ator_da_requisicao(request) -> Ator:
    """Quem está agindo: o usuário autenticado, ou o usuário local sem login."""
    usuario = getattr(request, "user", None)
    if usuario is not None and usuario.is_authenticated:
        return Ator(descricao=usuario.nome_exibicao, usuario_id=usuario.pk)
    return Ator.local()


def escopo_da_requisicao(request) -> EscopoAcesso:
    """Todas as empresas para o Administrador e para quem vê todas; para os demais, só
    as vinculadas, com as áreas de cada vínculo. Sem usuário autenticado, nenhuma."""
    usuario = getattr(request, "user", None)
    if usuario is None or not usuario.is_authenticated:
        return EscopoAcesso.restrito(())
    if usuario.administrador:
        return EscopoAcesso.todas()
    if usuario.ve_todas_empresas:
        return EscopoAcesso.todas(administrador=False)
    return escopo_do_usuario(usuario)


def escopo_do_usuario(usuario) -> EscopoAcesso:
    """Escopo dado pelos vínculos do usuário com empresas e áreas."""
    vinculos = list(usuario.vinculos.prefetch_related("areas"))
    parciais = {v.empresa_id: {a.pk for a in v.areas.all()} for v in vinculos if not v.todas_areas}
    return EscopoAcesso(
        empresas_ids=frozenset(v.empresa_id for v in vinculos),
        usuario_id=usuario.pk,
        parciais=frozenset(parciais),
        so_gerais=frozenset(pk for pk, areas in parciais.items() if not areas),
        areas_ids=frozenset().union(*parciais.values()),
    )


def somente_administrador(view):
    """Usuário comum recebe "acesso negado" (403), e não um novo pedido de login."""

    @wraps(view)
    def _view(request, *args, **kwargs):
        if not request.user.administrador:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return _view
