"""Mapa dos OKRs e dimensão do KR."""

from datetime import date

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.cadastros.tests.fabricas import ATOR, TODAS, dimensao
from apps.okrs import services as okrs
from apps.okrs.filtros import TODOS, Filtros
from apps.okrs.tests.fabricas import Cenario
from apps.painel.mapa import montar_mapa

pytestmark = pytest.mark.django_db
HOJE = date(2026, 6, 15)


@pytest.fixture(autouse=True)
def hoje_fixo(monkeypatch):
    monkeypatch.setattr(timezone, "localdate", lambda *a, **k: HOJE)


@pytest.fixture
def alfa():
    return Cenario()


def vincular(menor, anual):
    okrs.vincular(
        objetivo_trimestral_id=menor.pk, objetivo_anual_id=anual.pk, ator=ATOR, escopo=TODAS
    )


def desenho(no):
    """Nó → (título, [filhos]) para comparar a árvore inteira."""
    nome = no.objeto.sigla if no.tipo == "empresa" else no.objeto.titulo
    return (nome, [desenho(filho) for filho in no.filhos]) if no.filhos else nome


def mapa(da_dimensao=None, **filtros):
    resultado = montar_mapa(TODAS, Filtros(**filtros), HOJE, da_dimensao)
    return [desenho(no) for no in resultado.empresas]


@pytest.fixture
def arvore(alfa):
    """Anual com um KR e um objetivo do T2 vinculado; e um objetivo solto no T1."""
    anual = alfa.objetivo(titulo="Anual")
    alfa.kr(anual, titulo="KR anual", dimensao=dimensao("Mercado"))
    menor = alfa.objetivo(titulo="Do T2", ciclo=alfa.t2)
    vincular(menor, anual)
    kr = alfa.kr(menor, titulo="KR T2", dimensao=dimensao("Pessoas"))
    alfa.iniciativa(menor, titulo="Ligada", krs=[kr])
    alfa.iniciativa(menor, titulo="Solta")
    alfa.iniciativa(menor, titulo="Cancelada", krs=[kr], status="cancelada")
    alfa.objetivo(titulo="Do T1", ciclo=alfa.t1)
    return alfa


RAMO_T2 = ("Do T2", [("KR T2", ["Ligada"]), "Solta"])


def test_liga_empresa_objetivos_krs_e_iniciativas(arvore):
    assert mapa() == [("ALF", [("Anual", [RAMO_T2, "KR anual"])])]
    assert mapa(ciclo=TODOS) == [("ALF", [("Anual", [RAMO_T2, "KR anual"]), "Do T1"])]


def test_ciclo_anual_traz_os_ciclos_menores(arvore):
    assert mapa(ciclo=arvore.anual.pk) == mapa(ciclo=TODOS)


def test_ciclo_menor_mostra_o_anual_como_contexto(arvore):
    resultado = montar_mapa(TODAS, Filtros(ciclo=arvore.t2.pk), HOJE)

    [empresa] = resultado.empresas
    [anual] = empresa.filhos
    assert anual.contexto
    assert [desenho(filho) for filho in anual.filhos] == [RAMO_T2]
    assert (resultado.total_objetivos, resultado.total_krs) == (1, 1)


def test_filtro_de_dimensao_deixa_so_o_caminho_ate_os_krs(arvore):
    assert mapa(dimensao("Pessoas").pk) == [
        ("ALF", [("Anual", [("Do T2", [("KR T2", ["Ligada"])])])])
    ]
    assert mapa(dimensao("Mercado").pk) == [("ALF", [("Anual", ["KR anual"])])]
    assert mapa("sem") == []


def test_objetivo_que_contribui_para_dois_anuais_aparece_nos_dois(arvore):
    outro = arvore.objetivo(titulo="Outro anual")
    vincular(outro.empresa.objetivos.get(titulo="Do T2"), outro)

    assert mapa() == [("ALF", [("Anual", [RAMO_T2, "KR anual"]), ("Outro anual", [RAMO_T2])])]
    assert montar_mapa(TODAS, Filtros(), HOJE).total_krs == 2


def test_tela_do_mapa(client, arvore):
    conteudo = client.get(reverse("painel:mapa")).content.decode()

    for texto in ("Anual", "Do T2", "KR T2", "Ligada", "KR · Pessoas", "2 objetivos e 2 KRs"):
        assert texto in conteudo
    assert "Cancelada" not in conteudo.replace(">Cancelado<", "")
    vazio = client.get(reverse("painel:mapa"), {"dimensao": "sem"}).content.decode()
    assert "Nenhum KR com esses filtros" in vazio


def test_consultas_do_mapa_nao_crescem_com_os_registros(client, arvore):
    def consultas():
        with CaptureQueriesContext(connection) as captura:
            client.get(reverse("painel:mapa"))
        return len(captura)

    antes = consultas()
    for n in range(4):
        objetivo = arvore.objetivo(titulo=f"Mais {n}")
        kr = arvore.kr(objetivo, titulo=f"KR mais {n}")
        arvore.iniciativa(objetivo, titulo=f"Ação mais {n}", krs=[kr])
    assert consultas() == antes


# ---------------------------------------------------------------- dimensão


def test_filtro_de_dimensao_nas_listas_de_krs(client, arvore):
    arvore.kr(arvore.empresa.objetivos.get(titulo="Anual"), titulo="KR neutro")
    esperados = {
        dimensao("Mercado").pk: {"KR anual"},
        "sem": {"KR neutro"},
        "x": {"KR anual", "KR neutro"},
    }

    for rota in ("painel:kr_lista", "acompanhamento:atualizar_krs"):
        for valor, titulos in esperados.items():
            filtros = {"ciclo": arvore.anual.pk, "dimensao": valor}
            conteudo = client.get(reverse(rota), filtros).content.decode()
            vistos = {t for t in ("KR anual", "KR neutro", "KR T2") if f"{t}<" in conteudo}
            assert vistos == titulos, (rota, valor)


def test_formulario_do_kr_grava_a_dimensao(client, alfa):
    kr = alfa.kr(alfa.objetivo())
    url = reverse("okrs:kr_editar", args=[kr.pk])
    dados = {n: v for n, v in client.get(url).context["form"].initial.items() if v is not None}

    client.post(url, dados | {"dimensao": dimensao("Inovação").pk})

    kr.refresh_from_db()
    assert kr.dimensao.nome == "Inovação"
    detalhe = client.get(reverse("okrs:kr_detalhe", args=[kr.pk])).content.decode()
    assert "<dd>Inovação</dd>" in detalhe
