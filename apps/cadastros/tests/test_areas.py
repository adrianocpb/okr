"""Áreas da empresa: cadastro, uso no objetivo e filtro."""

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from apps.cadastros import services
from apps.cadastros.models import Area
from apps.cadastros.tests import fabricas
from apps.cadastros.tests.fabricas import ATOR, TODAS
from apps.okrs import services as okrs
from apps.okrs.tests.fabricas import Cenario

pytestmark = pytest.mark.django_db


@pytest.fixture
def alfa():
    return Cenario()


def alternar(area):
    area.refresh_from_db()
    return services.alternar_area(area.pk, versao=area.versao, ator=ATOR, escopo=TODAS)


def test_nome_unico_na_empresa_mas_livre_entre_empresas(alfa):
    beta = fabricas.empresa(nome="Beta", sigla="BET")
    fabricas.area(alfa.empresa, "Operações")

    with pytest.raises(ValidationError, match="já tem uma área"):
        fabricas.area(alfa.empresa, "  OPERACOES ")
    assert fabricas.area(beta, "Operações").nome == "Operações"


def test_administrador_cadastra_edita_arquiva_e_reativa_pela_tela(client, alfa):
    pagina = reverse("cadastros:empresa_detalhe", args=[alfa.empresa.pk])

    client.post(reverse("cadastros:area_nova", args=[alfa.empresa.pk]), {"nome": "TI"})
    area = Area.objects.get()
    client.post(
        reverse("cadastros:area_editar", args=[area.pk]), {"nome": "Tecnologia", "versao": 1}
    )
    conteudo = client.get(pagina).content.decode()
    assert "Tecnologia" in conteudo
    for rota, pk in (("nova", alfa.empresa.pk), ("editar", area.pk), ("alternar", area.pk)):
        assert reverse(f"cadastros:area_{rota}", args=[pk]) in conteudo

    for arquivada in (True, False):
        area.refresh_from_db()
        client.post(reverse("cadastros:area_alternar", args=[area.pk]), {"versao": area.versao})
        area.refresh_from_db()
        assert area.arquivado is arquivada


def test_usuario_comum_ve_as_areas_mas_nao_as_altera(cliente_anonimo, alfa):
    area = fabricas.area(alfa.empresa, "TI")
    cliente_anonimo.force_login(alfa.ana)

    pagina = cliente_anonimo.get(reverse("cadastros:empresa_detalhe", args=[alfa.empresa.pk]))
    assert "TI" in pagina.content.decode()
    assert "Nova área" not in pagina.content.decode()
    for rota, pk in (("area_nova", alfa.empresa.pk), ("area_editar", area.pk)):
        resposta = cliente_anonimo.post(reverse(f"cadastros:{rota}", args=[pk]), {"nome": "X"})
        assert resposta.status_code == 403
    assert Area.objects.get().nome == "TI"


def test_objetivo_so_aceita_area_ativa_da_propria_empresa(alfa):
    beta = fabricas.empresa(nome="Beta", sigla="BET")
    with pytest.raises(ValidationError, match="mesma empresa"):
        alfa.objetivo(area=fabricas.area(beta, "Alheia"))

    area = fabricas.area(alfa.empresa, "TI")
    objetivo = alfa.objetivo(area=area)
    alternar(area)
    with pytest.raises(ValidationError, match="arquivada"):
        alfa.objetivo(titulo="Outro", area=Area.objects.get(pk=area.pk))
    # Quem já estava na área continua editável.
    editado = okrs.atualizar_objetivo(
        objetivo.pk, dados={"titulo": "Novo título"}, versao=1, ator=ATOR, escopo=TODAS
    )
    assert editado.area_id == area.pk


def test_formulario_do_objetivo_grava_a_area(client, alfa):
    area = fabricas.area(alfa.empresa, "TI")
    dados = {
        "titulo": "Objetivo da TI",
        "ciclo": alfa.anual.pk,
        "area": area.pk,
        "owner": alfa.ana.pk,
        "sponsor": alfa.bruno.pk,
        "status": "ativo",
    }
    client.post(reverse("okrs:objetivo_novo") + f"?empresa={alfa.empresa.pk}", dados)

    objetivo = alfa.empresa.objetivos.get()
    assert objetivo.area == area
    pagina = client.get(reverse("okrs:objetivo_editar", args=[objetivo.pk]))
    assert pagina.context["form"]["area"].value() == area.pk


def test_filtro_por_area_vale_em_todas_as_telas(client, alfa):
    ti, rh = fabricas.area(alfa.empresa, "TI"), fabricas.area(alfa.empresa, "RH")
    for nome, area in (("da TI", ti), ("do RH", rh), ("geral", None)):
        objetivo = alfa.objetivo(titulo=f"Objetivo {nome}", area=area)
        alfa.kr(objetivo, titulo=f"KR {nome}")
        alfa.iniciativa(objetivo, titulo=f"Ação {nome}")
    telas = {
        "painel:painel": "Objetivo",
        "okrs:objetivo_lista": "Objetivo",
        "painel:kr_lista": "KR",
        "painel:mapa": "Objetivo",
        "acompanhamento:atualizar_krs": "KR",
        "acompanhamento:atualizar_iniciativas": "Ação",
    }

    for rota, prefixo in telas.items():
        for valor, esperado in ((ti.pk, {"da TI"}), ("geral", {"geral"}), ("x", None)):
            filtros = {"area": valor, "ciclo": alfa.anual.pk}
            conteudo = client.get(reverse(rota), filtros).content.decode()
            vistos = {n for n in ("da TI", "do RH", "geral") if f"{prefixo} {n}<" in conteudo}
            assert vistos == (esperado or {"da TI", "do RH", "geral"}), (rota, valor)


def test_trocar_de_empresa_descarta_a_area_da_anterior(client, alfa):
    beta = Cenario("Beta", "BET")
    beta.kr(beta.objetivo(), titulo="KR da Beta")
    area = fabricas.area(alfa.empresa, "TI")

    for rota in ("painel:kr_lista", "acompanhamento:atualizar_krs"):
        filtros = {"empresa": beta.empresa.pk, "area": area.pk, "ciclo": beta.anual.pk}
        assert "KR da Beta" in client.get(reverse(rota), filtros).content.decode()
