"""Cadastro de dimensões dos KRs."""

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from apps.cadastros import services
from apps.cadastros.models import Dimensao
from apps.cadastros.tests import fabricas
from apps.cadastros.tests.fabricas import ATOR, TODAS
from apps.okrs import services as okrs
from apps.okrs.tests.fabricas import Cenario

pytestmark = pytest.mark.django_db


@pytest.fixture
def alfa():
    return Cenario()


def arquivar(dimensao):
    return services.alternar_dimensao(dimensao.pk, versao=dimensao.versao, ator=ATOR, escopo=TODAS)


def test_dimensao_nova_pode_ser_escolhida_no_kr_e_filtrada(client, alfa):
    client.post(reverse("cadastros:dimensao_nova"), {"nome": "Sustentabilidade"})
    nova = Dimensao.objects.get(nome="Sustentabilidade")
    kr = alfa.kr(alfa.objetivo(), titulo="KR verde", dimensao=nova)
    alfa.kr(alfa.objetivo(titulo="Outro"), titulo="KR sem eixo")

    formulario = client.get(reverse("okrs:kr_editar", args=[kr.pk])).content.decode()
    assert f'value="{nova.pk}" selected' in formulario
    for rota in ("painel:kr_lista", "painel:mapa", "acompanhamento:atualizar_krs"):
        filtros = {"dimensao": nova.pk, "ciclo": alfa.anual.pk}
        conteudo = client.get(reverse(rota), filtros).content.decode()
        assert "KR verde" in conteudo, rota
        assert "KR sem eixo" not in conteudo, rota


def test_nome_repetido_e_recusado_na_tela(client):
    resposta = client.post(reverse("cadastros:dimensao_nova"), {"nome": " INOVACAO "})
    assert "Já existe uma dimensão com este nome." in resposta.content.decode()


def test_renomear_vale_para_os_krs_e_arquivar_preserva(client, alfa):
    mercado = fabricas.dimensao("Mercado")
    kr = alfa.kr(alfa.objetivo(), dimensao=mercado)

    client.post(
        reverse("cadastros:dimensao_editar", args=[mercado.pk]), {"nome": "Clientes", "versao": 1}
    )
    kr.refresh_from_db()
    assert kr.dimensao.nome == "Clientes"

    client.post(reverse("cadastros:dimensao_alternar", args=[mercado.pk]), {"versao": 2})
    mercado.refresh_from_db()
    assert mercado.arquivado
    lista = client.get(reverse("cadastros:dimensao_lista")).content.decode()
    assert "Arquivada" in lista and "1 KR<" in lista


def test_dimensao_arquivada_so_continua_em_quem_ja_a_usa(alfa):
    mercado = fabricas.dimensao("Mercado")
    objetivo = alfa.objetivo()
    kr = alfa.kr(objetivo, dimensao=mercado)
    mercado = arquivar(mercado)

    with pytest.raises(ValidationError, match="arquivada"):
        alfa.kr(objetivo, titulo="Outro", dimensao=mercado)
    editado = okrs.atualizar_kr(
        kr.pk, dados={"titulo": "Novo título"}, versao=kr.versao, ator=ATOR, escopo=TODAS
    )
    assert editado.dimensao_id == mercado.pk


def test_usuario_comum_nao_acessa_o_cadastro(cliente_anonimo, alfa):
    cliente_anonimo.force_login(alfa.ana)
    for rota in ("dimensao_lista", "dimensao_nova"):
        assert cliente_anonimo.get(reverse(f"cadastros:{rota}")).status_code == 403
