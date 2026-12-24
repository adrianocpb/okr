"""Criação de dados fictícios para os testes."""

from itertools import count

from apps.cadastros import services
from apps.contas import services as contas
from apps.contas.models import Usuario
from apps.core.acesso import Ator, EscopoAcesso

ATOR = Ator.local()
TODAS = EscopoAcesso.todas()
_numeros = count(1)


def empresa(nome="Empresa Alfa", sigla="ALF"):
    return services.criar_empresa(nome=nome, sigla=sigla, ator=ATOR, escopo=TODAS)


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


def usuario(nome="Fulana de Tal", email=None, empresas=(), administrador=False):
    """Usuário já com acesso liberado (sem troca de senha pendente)."""
    criado, _ = contas.criar_usuario(
        nome=nome,
        email=email or f"usuario{next(_numeros)}@exemplo.com",
        administrador=administrador,
        empresas_ids=[e.pk for e in empresas],
        ator=ATOR,
    )
    Usuario.objects.filter(pk=criado.pk).update(deve_trocar_senha=False)
    criado.refresh_from_db()
    return criado


def desativar(usuario):
    return contas.definir_ativo(usuario, False, ator=ATOR)
