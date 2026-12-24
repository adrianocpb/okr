import pytest
from django.core.exceptions import ValidationError

from apps.auditoria.models import RegistroAlteracao
from apps.auditoria.services import historico_do_objeto
from apps.cadastros import selectors, services
from apps.cadastros.models import Empresa
from apps.cadastros.tests import fabricas
from apps.cadastros.tests.fabricas import ATOR, TODAS
from apps.core.acesso import EscopoAcesso
from apps.core.erros import AcessoNegado, ConflitoDeVersao, PermissaoNegada

pytestmark = pytest.mark.django_db
Acao = RegistroAlteracao.Acao


# ---------------------------------------------------------------- empresas


def test_criar_empresa_normaliza_e_audita():
    empresa = fabricas.empresa(nome="  Empresa   Alfa ", sigla=" alf ")

    assert empresa.nome == "Empresa Alfa"
    assert empresa.sigla == "ALF"
    registro = historico_do_objeto(empresa).get()
    assert registro.acao == Acao.CRIACAO
    assert registro.empresa_id == empresa.pk
    assert "chave_nome" not in registro.alteracoes  # campo derivado não é auditado


@pytest.mark.parametrize(
    "nome_repetido", ["empresa alfa", "EMPRESA ALFA", "Émpresa Alfá", " Empresa  Alfa "]
)
def test_nome_de_empresa_e_unico_sem_distinguir_maiusculas_e_acentos(nome_repetido):
    fabricas.empresa(nome="Empresa Alfa", sigla="ALF")

    with pytest.raises(ValidationError) as erro:
        fabricas.empresa(nome=nome_repetido, sigla="OUT")

    assert erro.value.message_dict == {"nome": ["Já existe uma empresa com este nome."]}


def test_sigla_e_unica_sem_distinguir_maiusculas():
    fabricas.empresa(nome="Alfa", sigla="ALF")

    with pytest.raises(ValidationError) as erro:
        fabricas.empresa(nome="Outra", sigla="alf")

    assert erro.value.message_dict == {"sigla": ["Já existe uma empresa com esta sigla."]}


def test_atualizar_empresa_registra_antes_e_depois():
    empresa = fabricas.empresa()

    empresa = services.atualizar_empresa(
        empresa.pk, nome="Alfa Participações", sigla="ALF", versao=1, ator=ATOR, escopo=TODAS
    )

    registro = historico_do_objeto(empresa).filter(acao=Acao.ALTERACAO).get()
    assert registro.alteracoes == {
        "nome": {"antes": "Empresa Alfa", "depois": "Alfa Participações"}
    }
    assert empresa.chave_nome == "alfa participacoes"


def test_atualizar_empresa_com_versao_antiga_e_recusado():
    empresa = fabricas.empresa()
    services.atualizar_empresa(empresa.pk, nome="A", sigla="ALF", versao=1, ator=ATOR, escopo=TODAS)

    with pytest.raises(ConflitoDeVersao):
        services.atualizar_empresa(
            empresa.pk, nome="B", sigla="ALF", versao=1, ator=ATOR, escopo=TODAS
        )

    assert Empresa.objects.get(pk=empresa.pk).nome == "A"


def test_arquivar_empresa_nao_exclui_e_some_das_ativas():
    empresa = fabricas.empresa()

    services.arquivar_empresa(empresa.pk, versao=1, ator=ATOR, escopo=TODAS)

    assert Empresa.objects.filter(pk=empresa.pk).exists()
    assert not selectors.listar_empresas(TODAS).exists()
    assert selectors.listar_empresas(TODAS, situacao="arquivadas").count() == 1
    assert not selectors.empresas_para_vinculo(TODAS).exists()


def test_busca_de_empresa_ignora_acentos_e_maiusculas():
    fabricas.empresa(nome="Água Viva Indústria", sigla="AVI")
    fabricas.empresa(nome="Outra", sigla="OUT")

    assert [e.sigla for e in selectors.listar_empresas(TODAS, busca="agua")] == ["AVI"]
    assert [e.sigla for e in selectors.listar_empresas(TODAS, busca="INDUSTRIA")] == ["AVI"]
    assert [e.sigla for e in selectors.listar_empresas(TODAS, busca="avi")] == ["AVI"]


def test_escopo_restrito_nao_cria_empresa():
    with pytest.raises(PermissaoNegada):
        services.criar_empresa(nome="X", sigla="X", ator=ATOR, escopo=EscopoAcesso.restrito([1]))


def test_escopo_restrito_nao_ve_nem_altera_empresa_de_fora():
    a = fabricas.empresa(nome="A", sigla="A")
    b = fabricas.empresa(nome="B", sigla="B")
    escopo_a = EscopoAcesso.restrito([a.pk])

    assert [e.pk for e in selectors.listar_empresas(escopo_a)] == [a.pk]
    with pytest.raises(AcessoNegado):
        selectors.obter_empresa(escopo_a, b.pk)
    with pytest.raises(AcessoNegado):
        services.atualizar_empresa(b.pk, nome="Z", sigla="B", versao=1, ator=ATOR, escopo=escopo_a)
    with pytest.raises(AcessoNegado):
        services.arquivar_empresa(b.pk, versao=1, ator=ATOR, escopo=escopo_a)
