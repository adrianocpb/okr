"""Tela Atualizar, aba Iniciativas: várias atualizações de uma vez."""

from datetime import date

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.acompanhamento.models import AtualizacaoIniciativa
from apps.cadastros.tests.fabricas import trimestre
from apps.okrs.tests.fabricas import Cenario

pytestmark = pytest.mark.django_db
HOJE = date(2026, 6, 15)
URL = "acompanhamento:atualizar_iniciativas"


@pytest.fixture(autouse=True)
def hoje_fixo(monkeypatch):
    monkeypatch.setattr(timezone, "localdate", lambda *a, **k: HOJE)


@pytest.fixture
def alfa():
    return Cenario()


def html(resposta):
    return resposta.content.decode()


def enviar(client, *iniciativas, data="2026-06-15", **campos):
    """`campos`: por exemplo, status_12="concluida" preenche a iniciativa 12."""
    dados = {"iniciativa": [i.pk for i in iniciativas], "data_referencia": data}
    for nome, valor in campos.items():
        campo, _, pk = nome.rpartition("_")
        dados[f"iniciativa-{pk}-{campo}"] = valor
    return client.post(reverse(URL), dados, follow=True)


def test_grava_so_as_linhas_preenchidas(client, alfa, usuario_admin):
    objetivo = alfa.objetivo()
    a, b, c = (alfa.iniciativa(objetivo, titulo=t) for t in "ABC")

    resposta = enviar(
        client, a, b, c, **{f"status_{a.pk}": "em_andamento", f"comentario_{b.pk}": "Aguardando"}
    )

    assert "2 iniciativas atualizadas." in html(resposta)
    for iniciativa in (a, b, c):
        iniciativa.refresh_from_db()
    assert [i.status for i in (a, b, c)] == ["em_andamento", "nao_iniciada", "nao_iniciada"]
    assert not c.atualizacoes.exists()
    registro = b.atualizacoes.get()
    assert (registro.status, registro.comentario) == ("nao_iniciada", "Aguardando")
    assert (registro.autor_informado, registro.registrado_por) == (alfa.bruno, usuario_admin)


def test_tudo_ou_nada_e_mantem_o_que_foi_digitado(client, alfa):
    objetivo = alfa.objetivo()
    a, b = alfa.iniciativa(objetivo, titulo="A"), alfa.iniciativa(objetivo, titulo="B")

    resposta = enviar(
        client, a, b, **{f"status_{a.pk}": "cancelada", f"comentario_{b.pk}": "Texto guardado"}
    )

    assert "Nada foi gravado" in html(resposta)
    assert "Texto guardado" in html(resposta)
    assert not AtualizacaoIniciativa.objects.exists()


def test_data_futura_e_recusada_sem_gravar(client, alfa):
    a = alfa.iniciativa(alfa.objetivo())

    resposta = enviar(client, a, data="2026-06-16", **{f"status_{a.pk}": "concluida"})

    assert "não pode ser futura" in html(resposta)
    assert not AtualizacaoIniciativa.objects.exists()


def test_data_anterior_a_ultima_exige_o_status(client, alfa):
    a = alfa.iniciativa(alfa.objetivo())
    enviar(client, a, **{f"status_{a.pk}": "em_andamento"})

    resposta = enviar(client, a, data="2026-06-01", **{f"comentario_{a.pk}": "Antes"})

    assert "informe o status" in html(resposta)
    assert a.atualizacoes.count() == 1


def test_filtro_de_situacao(client, alfa):
    objetivo = alfa.objetivo()
    alfa.iniciativa(objetivo, titulo="No prazo")
    alfa.iniciativa(objetivo, titulo="Vencida", prazo=date(2026, 6, 1))
    alfa.iniciativa(objetivo, titulo="Pronta", status="concluida")
    alfa.iniciativa(objetivo, titulo="Descartada", status="cancelada")

    def vistas(situacao):
        conteudo = html(client.get(reverse(URL), {"situacao": situacao}))
        nomes = ("No prazo", "Vencida", "Pronta", "Descartada")
        return [n for n in nomes if f"<strong>{n}</strong>" in conteudo]

    assert vistas("") == ["No prazo", "Vencida"]
    assert vistas("atrasadas") == ["Vencida"]
    assert vistas("todas") == ["No prazo", "Vencida", "Pronta"]


def test_abas_mantem_empresa_owner_e_ciclo_mas_nao_o_responsavel(client, alfa):
    alfa.iniciativa(alfa.objetivo())
    filtros = {
        "empresa": alfa.empresa.pk,
        "owner": alfa.ana.pk,
        "ciclo": alfa.anual.pk,
        "responsavel": alfa.bruno.pk,
    }

    conteudo = html(client.get(reverse(URL), filtros))

    qs = f"empresa={alfa.empresa.pk}&amp;owner={alfa.ana.pk}&amp;ciclo={alfa.anual.pk}"
    assert f'href="{reverse("acompanhamento:atualizar_krs")}?{qs}"' in conteudo
    assert f'href="{reverse(URL)}?{qs}" aria-current="page"' in conteudo


def test_ciclo_futuro_escolhido_aparece_e_ciclo_vazio_e_explicado(client, alfa):
    t3, t4 = trimestre(alfa.anual, 3), trimestre(alfa.anual, 4)
    alfa.iniciativa(alfa.objetivo(ciclo=t3), titulo="Do T3")

    futuro = html(client.get(reverse(URL), {"ciclo": t3.pk}))
    assert "Do T3" in futuro
    assert "Este ciclo ainda não começou" in futuro
    assert "começa em 01/07/2026" in html(client.get(reverse(URL)))
    assert "não tem iniciativas em aberto" in html(client.get(reverse(URL), {"ciclo": t4.pk}))
    krs = html(client.get(reverse("acompanhamento:atualizar_krs"), {"ciclo": t4.pk}))
    assert "não tem KRs ativos" in krs


def test_usuario_comum_nao_ve_nem_grava_em_outra_empresa(client, alfa):
    beta = Cenario("Beta", "BET")
    alheia = beta.iniciativa(beta.objetivo(), titulo="Iniciativa alheia")
    client.force_login(alfa.ana)

    assert "Iniciativa alheia" not in html(client.get(reverse(URL)))
    enviar(client, alheia, **{f"status_{alheia.pk}": "concluida"})

    assert not AtualizacaoIniciativa.objects.exists()


def test_consultas_nao_crescem_com_as_iniciativas(client, alfa):
    objetivo = alfa.objetivo()
    kr = alfa.kr(objetivo)

    def consultas():
        with CaptureQueriesContext(connection) as captura:
            client.get(reverse(URL))
        return len(captura)

    alfa.iniciativa(objetivo, titulo="Uma", krs=[kr])
    antes = consultas()
    for n in range(5):
        alfa.iniciativa(objetivo, titulo=f"Mais {n}", krs=[kr])
    assert consultas() == antes
