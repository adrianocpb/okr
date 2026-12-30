"""Criação de dados fictícios para os testes."""

from itertools import count

from apps.cadastros import services
from apps.cadastros.models import Dimensao
from apps.contas import services as contas
from apps.contas.models import Usuario
from apps.core.acesso import Ator, EscopoAcesso
from apps.core.texto import chave_busca

ATOR = Ator.local()
TODAS = EscopoAcesso.todas()
_numeros = count(1)


def empresa(nome="Empresa Alfa", sigla="ALF"):
    return services.criar_empresa(nome=nome, sigla=sigla, ator=ATOR, escopo=TODAS)


def area(empresa, nome="Comercial"):
    return services.criar_area(empresa_id=empresa.pk, nome=nome, ator=ATOR, escopo=TODAS)


def dimensao(nome):
    """A dimensão com este nome; as cinco iniciais já vêm da migração."""
    existente = Dimensao.objects.filter(chave_nome=chave_busca(nome)).first()
    return existente or services.criar_dimensao(nome=nome, ator=ATOR, escopo=TODAS)


def ciclo_anual(empresa, ano=2026, data_inicio=None, data_fim=None):
    return services.criar_ciclo_anual(
        empresa_id=empresa.pk,
        ano=ano,
        data_inicio=data_inicio,
        data_fim=data_fim,
        ator=ATOR,
        escopo=TODAS,
    )


def trimestre(anual, numero=1, data_inicio=None, data_fim=None):
    return services.criar_trimestre(
        ciclo_anual_id=anual.pk,
        trimestre=numero,
        data_inicio=data_inicio,
        data_fim=data_fim,
        ator=ATOR,
        escopo=TODAS,
    )


def usuario(
    nome="Fulana de Tal",
    email=None,
    empresas=(),
    administrador=False,
    ve_todas_empresas=False,
    areas_por_empresa=None,
):
    """Usuário já com acesso liberado (sem troca de senha pendente). Sem
    `areas_por_empresa`, vê todas as áreas das empresas."""
    criado, _ = contas.criar_usuario(
        nome=nome,
        email=email or f"usuario{next(_numeros)}@exemplo.com",
        administrador=administrador,
        ve_todas_empresas=ve_todas_empresas,
        empresas_ids=[e.pk for e in empresas],
        areas_por_empresa=areas_por_empresa,
        ator=ATOR,
    )
    Usuario.objects.filter(pk=criado.pk).update(deve_trocar_senha=False)
    criado.refresh_from_db()
    return criado


def desativar(usuario):
    return contas.definir_ativo(usuario, False, ator=ATOR)
