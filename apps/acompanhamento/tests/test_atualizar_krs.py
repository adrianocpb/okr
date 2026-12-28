"""Tela "Atualizar KRs": vários check-ins de uma vez."""

from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.acompanhamento import services
from apps.acompanhamento.grafico import serie_do_kr
from apps.acompanhamento.models import CheckIn
from apps.cadastros import services as cadastros
from apps.cadastros.tests.fabricas import ATOR, TODAS, trimestre
from apps.okrs import services as okrs
from apps.okrs.tests.fabricas import Cenario

pytestmark = pytest.mark.django_db
HOJE = date(2026, 6, 15)
URL = "acompanhamento:atualizar_krs"


@pytest.fixture(autouse=True)
def hoje_fixo(monkeypatch):
    monkeypatch.setattr(timezone, "localdate", lambda *a, **k: HOJE)


@pytest.fixture
def alfa():
    return Cenario()


def html(resposta):
    return resposta.content.decode()


def enviar(client, *krs, data="2026-06-15", filtros="", **campos):
    """`campos`: por exemplo, valor_12="130" preenche o valor do KR 12."""
    dados = {"kr": [kr.pk for kr in krs], "data_referencia": data}
    for nome, valor in campos.items():
        campo, _, pk = nome.rpartition("_")
        dados[f"kr-{pk}-{campo}" if pk.isdigit() else nome] = valor
    return client.post(reverse(URL) + filtros, dados, follow=True)


def checkin(kr, valor="110", data=HOJE - timedelta(days=5), status="atencao"):
    return services.registrar_checkin(
        kr_id=kr.pk,
        dados={
            "data_referencia": data,
            "valor": D(valor),
            "status_informado": status,
            "autor_informado": kr.responsavel,
        },
        ator=ATOR,
        escopo=TODAS,
        hoje=HOJE,
    )


# ------------------------------------------------------------------ gravação


def test_grava_so_as_linhas_preenchidas(client, alfa, usuario_admin):
    objetivo = alfa.objetivo()
    a, b = alfa.kr(objetivo, titulo="A"), alfa.kr(objetivo, titulo="B", responsavel=alfa.bruno)

    resposta = enviar(
        client, a, b, **{f"valor_{b.pk}": "1.130,5", f"status_informado_{b.pk}": "no_ritmo"}
    )

    assert "1 check-in registrado." in html(resposta)
    [criado] = CheckIn.objects.all()
    assert (criado.kr, criado.valor, criado.data_referencia) == (b, D("1130.5"), HOJE)
    assert criado.autor_informado == alfa.bruno  # responsável pelo KR
    assert criado.registrado_por == usuario_admin


def test_o_que_fica_em_branco_repete_o_ultimo_checkin(client, alfa):
    objetivo = alfa.objetivo()
    so_valor, so_status = alfa.kr(objetivo, titulo="A"), alfa.kr(objetivo, titulo="B")
    checkin(so_valor)
    checkin(so_status)

    enviar(
        client,
        so_valor,
        so_status,
        **{f"valor_{so_valor.pk}": "120", f"status_informado_{so_status.pk}": "em_risco"},
    )

    novo_a, novo_b = so_valor.checkins.latest("pk"), so_status.checkins.latest("pk")
    assert (novo_a.valor, novo_a.status_informado) == (D("120"), "atencao")
    assert (novo_b.valor, novo_b.status_informado) == (D("110"), "em_risco")


def test_primeiro_checkin_exige_valor_e_status(client, alfa):
    objetivo = alfa.objetivo()
    a, b = alfa.kr(objetivo, titulo="A"), alfa.kr(objetivo, titulo="B")

    conteudo = html(
        enviar(client, a, b, **{f"valor_{a.pk}": "120", f"status_informado_{b.pk}": "no_ritmo"})
    )

    assert "Escolha o status." in conteudo
    assert "Informe o valor do primeiro check-in." in conteudo
    assert 'value="120"' in conteudo  # o que foi digitado não se perde
    assert not CheckIn.objects.exists()


def test_erro_em_um_kr_nao_grava_nenhum(client, alfa):
    objetivo = alfa.objetivo()
    bom, ruim = alfa.kr(objetivo, titulo="Bom"), alfa.kr(objetivo, titulo="Ruim")
    alfa.bruno.vinculos.all().delete()
    type(ruim).objects.filter(pk=ruim.pk).update(responsavel=alfa.bruno)

    conteudo = html(
        enviar(
            client,
            bom,
            ruim,
            **{
                f"valor_{bom.pk}": "120",
                f"status_informado_{bom.pk}": "no_ritmo",
                f"valor_{ruim.pk}": "120",
                f"status_informado_{ruim.pk}": "no_ritmo",
            },
        )
    )

    assert "Nada foi gravado" in conteudo
    assert "vinculado à empresa" in conteudo
    assert not CheckIn.objects.exists()


def test_binario_e_marcos(client, alfa):
    objetivo = alfa.objetivo()
    sem_valores = {"regra": "", "valor_inicial": None, "meta": None}
    binario = alfa.kr(objetivo, titulo="Sim/não", tipo_medicao="binario", **sem_valores)
    marcos = alfa.kr(objetivo, titulo="Etapas", tipo_medicao="marcos", **sem_valores)
    um, dois = (
        okrs.adicionar_marco(marcos.pk, descricao=nome, ator=ATOR, escopo=TODAS)
        for nome in ("Um", "Dois")
    )

    enviar(
        client,
        binario,
        marcos,
        **{
            f"concluido_{binario.pk}": "sim",
            f"status_informado_{binario.pk}": "concluido",
            f"marcos_{marcos.pk}": [um.pk],
            f"status_informado_{marcos.pk}": "no_ritmo",
        },
    )
    assert binario.checkins.get().concluido is True
    assert list(marcos.checkins.get().marcos_concluidos.all()) == [um]

    # Sem mexer nos marcos nada é gravado; marcar mais um registra.
    enviar(client, marcos, **{f"marcos_{marcos.pk}": [um.pk]})
    assert marcos.checkins.count() == 1
    enviar(client, marcos, **{f"marcos_{marcos.pk}": [um.pk, dois.pk]})
    assert marcos.checkins.latest("pk").marcos_concluidos.count() == 2


def test_data_anterior_ao_ultimo_checkin_nao_repete_valor(client, alfa):
    kr = alfa.kr(alfa.objetivo())
    checkin(kr)

    conteudo = html(
        enviar(client, kr, data="2026-05-01", **{f"status_informado_{kr.pk}": "no_ritmo"})
    )

    assert "Para uma data anterior, informe o valor e o status." in conteudo
    assert kr.checkins.count() == 1


def test_nada_preenchido_nao_grava(client, alfa):
    kr = alfa.kr(alfa.objetivo())

    assert "Nenhuma linha foi preenchida" in html(enviar(client, kr))
    assert not CheckIn.objects.exists()


def test_ciclo_terminado_exige_confirmacao(client, alfa):
    kr = alfa.kr(alfa.objetivo(ciclo=alfa.t1))
    filtros = f"?ciclo={alfa.t1.pk}"
    campos = {f"valor_{kr.pk}": "120", f"status_informado_{kr.pk}": "no_ritmo"}

    tela = html(client.get(reverse(URL) + filtros))
    assert 'value="2026-03-31"' in tela  # sugere o último dia do ciclo
    recusado = html(enviar(client, kr, data="2026-03-31", filtros=filtros, **campos))
    assert "Confirme para registrar um check-in de fechamento" in recusado

    enviar(
        client,
        kr,
        data="2026-03-31",
        filtros=filtros,
        confirmar_ciclo_encerrado="on",
        **campos,
    )
    assert kr.checkins.count() == 1


# ------------------------------------------------------------------- filtros


def test_filtra_por_empresa_owner_responsavel_e_atraso(client, alfa):
    beta = Cenario(nome="Beta", sigla="BET")
    alfa.kr(alfa.objetivo(titulo="O1"), titulo="KR da Ana")
    alfa.kr(
        alfa.objetivo(titulo="O2", owner=alfa.bruno), titulo="KR do Bruno", responsavel=alfa.bruno
    )
    em_dia = alfa.kr(alfa.objetivo(titulo="O3"), titulo="KR em dia")
    checkin(em_dia)
    beta.kr(beta.objetivo(titulo="O4"), titulo="KR da Beta")

    def titulos(**filtros):
        conteudo = html(client.get(reverse(URL), filtros))
        todos = ("KR da Ana", "KR do Bruno", "KR em dia", "KR da Beta")
        return {titulo for titulo in todos if f"<strong>{titulo}</strong>" in conteudo}

    assert titulos() == {"KR da Ana", "KR do Bruno", "KR em dia", "KR da Beta"}
    assert titulos(empresa=beta.empresa.pk) == {"KR da Beta"}
    assert titulos(owner=alfa.bruno.pk) == {"KR do Bruno"}
    assert titulos(responsavel=alfa.ana.pk) == {"KR da Ana", "KR em dia"}
    assert titulos(empresa=alfa.empresa.pk, atrasados="1") == {"KR da Ana", "KR do Bruno"}


def test_so_mostra_krs_que_aceitam_checkin(client, alfa):
    futuro = cadastros.criar_trimestre(
        ciclo_anual_id=alfa.anual.pk, trimestre=3, ator=ATOR, escopo=TODAS
    )
    alfa.kr(alfa.objetivo(titulo="Ativo"), titulo="Aparece")
    alfa.kr(alfa.objetivo(titulo="Futuro", ciclo=futuro), titulo="Ciclo futuro")
    alfa.kr(alfa.objetivo(titulo="Passado", ciclo=alfa.t1), titulo="Ciclo passado")
    alfa.kr(alfa.objetivo(titulo="Rascunho", status="rascunho"), titulo="Em rascunho")

    conteudo = html(client.get(reverse(URL)))

    assert "Aparece" in conteudo
    assert "Ciclo futuro" not in conteudo
    assert "Ciclo passado" not in conteudo
    assert "Em rascunho" not in conteudo


def test_consultas_nao_crescem_com_a_quantidade_de_krs(client, alfa):
    objetivo = alfa.objetivo()

    def consultas():
        with CaptureQueriesContext(
            connection,
        ) as captura:
            client.get(reverse(URL))
        return len(captura)

    for _ in range(2):
        checkin(alfa.kr(objetivo))
    com_dois = consultas()
    for _ in range(6):
        checkin(alfa.kr(objetivo))

    assert consultas() == com_dois


def test_kr_com_id_acima_de_mil(client, alfa):
    objetivo = alfa.objetivo()
    modelo = type(alfa.kr(objetivo, titulo="Modelo"))
    kr = modelo.objects.get()
    kr.pk, kr._state.adding = 1234, True
    kr.save(force_insert=True)

    assert 'name="kr" value="1234"' in html(client.get(reverse(URL)))


# ------------------------------------------------- ciclo que ainda não começou


@pytest.fixture
def kr_futuro(alfa):
    return alfa.kr(alfa.objetivo(ciclo=trimestre(alfa.anual, 3)), titulo="KR do T3")


def test_ciclo_escolhido_mostra_os_krs_mesmo_antes_do_inicio(client, kr_futuro):
    ciclo = kr_futuro.objetivo.ciclo

    conteudo = html(client.get(reverse(URL), {"ciclo": ciclo.pk}))

    assert "KR do T3" in conteudo
    assert "Este ciclo ainda não começou" in conteudo


def test_sem_ciclo_escolhido_aponta_o_proximo(client, alfa, kr_futuro):
    conteudo = html(client.get(reverse(URL), {"empresa": alfa.empresa.pk}))

    assert "KR do T3" not in conteudo
    assert "começa em 01/07/2026" in conteudo
    assert f'ciclo={kr_futuro.objetivo.ciclo_id}"' in conteudo


def test_checkin_antecipado_grava_aparece_no_grafico_e_pode_ser_retificado(client, kr_futuro):
    filtros = f"?ciclo={kr_futuro.objetivo.ciclo_id}"
    campos = {f"valor_{kr_futuro.pk}": "110", f"status_informado_{kr_futuro.pk}": "no_ritmo"}

    resposta = enviar(client, kr_futuro, filtros=filtros, **campos)

    assert "1 check-in registrado." in html(resposta)
    original = CheckIn.objects.get()
    assert original.data_referencia == HOJE
    assert serie_do_kr(kr_futuro).inicio == HOJE

    services.retificar_checkin(
        original.pk,
        dados={
            "valor": D("112"),
            "status_informado": "no_ritmo",
            "autor_informado": kr_futuro.responsavel,
            "justificativa_retificacao": "Valor corrigido",
        },
        ator=ATOR,
        escopo=TODAS,
        hoje=date(2026, 7, 10),  # o ciclo já começou
    )
    assert CheckIn.objects.count() == 2


def test_depois_do_inicio_a_data_volta_a_ser_do_ciclo(kr_futuro):
    with pytest.raises(ValidationError, match="anterior ao início do ciclo"):
        services.registrar_checkin(
            kr_id=kr_futuro.pk,
            dados={
                "data_referencia": date(2026, 6, 30),
                "valor": D("110"),
                "status_informado": "no_ritmo",
                "autor_informado": kr_futuro.responsavel,
            },
            ator=ATOR,
            escopo=TODAS,
            hoje=date(2026, 7, 10),
        )
