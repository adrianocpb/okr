"""Encerramento do ciclo com nota e aprendizado."""

from datetime import date
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.acompanhamento import encerramento, services
from apps.auditoria.models import RegistroAlteracao
from apps.cadastros import services as cadastros
from apps.cadastros.tests.fabricas import ATOR, TODAS
from apps.contas import services as contas
from apps.core.erros import ErroDeNegocio
from apps.okrs import selectors as okrs_selectors
from apps.okrs import services as okrs
from apps.okrs.tests.fabricas import Cenario

pytestmark = pytest.mark.django_db
HOJE = date(2026, 6, 15)  # T1 terminou; T2 e o ano em andamento


@pytest.fixture(autouse=True)
def hoje_fixo(monkeypatch):
    monkeypatch.setattr(timezone, "localdate", lambda *a, **k: HOJE)


@pytest.fixture
def alfa():
    return Cenario()


def html(resposta):
    return resposta.content.decode()


def checkin(kr, data=date(2026, 3, 20), **medida):
    dados = {
        "data_referencia": data,
        "status_informado": "no_ritmo",
        "autor_informado": kr.responsavel,
        "confirmar_ciclo_encerrado": True,
        **medida,
    }
    return services.registrar_checkin(kr_id=kr.pk, dados=dados, ator=ATOR, escopo=TODAS, hoje=HOJE)


def encerrar(ciclo, notas, **extra):
    ciclo.refresh_from_db()
    parametros = {"aprendizados": "Começar antes.", "versao": ciclo.versao, **extra}
    return encerramento.encerrar_ciclo(
        ciclo.pk,
        avaliacoes={o.pk: {"nota": D(nota), "aprendizado": ""} for o, nota in notas.items()},
        ator=ATOR,
        escopo=TODAS,
        hoje=HOJE,
        **parametros,
    )


# ------------------------------------------------------------------ sugestão


def test_nota_sugerida_e_a_media_dos_krs_limitada_entre_zero_e_um(alfa):
    objetivo = alfa.objetivo(ciclo=alfa.t1)
    checkin(alfa.kr(objetivo, titulo="Muito acima"), valor=D("200"))  # 200% conta como 1,0
    checkin(alfa.kr(objetivo, titulo="Abaixo do início"), valor=D("50"))  # -100% conta como 0,0
    checkin(alfa.kr(objetivo, titulo="Metade"), valor=D("125"))  # 50%
    alfa.kr(objetivo, titulo="Sem check-in")  # conta como 0,0

    [avaliado] = encerramento.objetivos_a_avaliar(alfa.t1, HOJE)

    assert avaliado.nota_sugerida == D("0.4")  # (1 + 0 + 0,5 + 0) / 4 = 0,375


def test_kr_de_manutencao_conta_um_dentro_do_limite_e_zero_fora(alfa):
    objetivo = alfa.objetivo(ciclo=alfa.t1)
    medicao = {
        "tipo_medicao": "manutencao",
        "regra": "manter_acima",
        "valor_inicial": None,
        "meta": None,
        "limite_inferior": D("90"),
    }
    checkin(alfa.kr(objetivo, titulo="Dentro", **medicao), valor=D("95"))
    checkin(alfa.kr(objetivo, titulo="Fora", **medicao), valor=D("80"))

    [avaliado] = encerramento.objetivos_a_avaliar(alfa.t1, HOJE)

    assert avaliado.nota_sugerida == D("0.5")


def test_rascunhos_e_cancelados_ficam_fora_e_sem_kr_nao_ha_sugestao(alfa):
    ativo = alfa.objetivo(titulo="Ativo", ciclo=alfa.t1)
    alfa.objetivo(titulo="Rascunho", ciclo=alfa.t1, status="rascunho")
    alfa.objetivo(titulo="Cancelado", ciclo=alfa.t1, status="cancelado", comentario_status="x")

    avaliados = encerramento.objetivos_a_avaliar(alfa.t1, HOJE)

    assert avaliados == [ativo]
    assert avaliados[0].nota_sugerida is None


# ------------------------------------------------------------------ encerrar


def test_encerrar_grava_notas_media_e_auditoria(alfa):
    a = alfa.objetivo(titulo="A", ciclo=alfa.t1)
    b = alfa.objetivo(titulo="B", ciclo=alfa.t1)

    ciclo = encerrar(alfa.t1, {a: "0.8", b: "0.5"}, proximo_ciclo="Menos metas")

    a.refresh_from_db()
    assert ciclo.fechado
    assert ciclo.nota == D("0.7")  # 0,65 arredonda para cima
    assert a.nota == D("0.8")
    registro = RegistroAlteracao.objects.filter(objeto_id=ciclo.pk, acao="alteracao").latest("pk")
    assert registro.alteracoes["nota"]["depois"] == "0.7"


def test_encerrar_antes_do_fim_exige_confirmacao(alfa):
    objetivo = alfa.objetivo(ciclo=alfa.t2)

    with pytest.raises(ValidationError, match="Confirme para encerrar antes do fim"):
        encerrar(alfa.t2, {objetivo: "0.7"})

    assert encerrar(alfa.t2, {objetivo: "0.7"}, confirmar_antecipado=True).fechado


def test_encerrar_e_tudo_ou_nada(alfa):
    a = alfa.objetivo(titulo="A", ciclo=alfa.t1)
    alfa.objetivo(titulo="Criado depois", ciclo=alfa.t1)

    with pytest.raises(ErroDeNegocio, match="mudaram enquanto você avaliava"):
        encerrar(alfa.t1, {a: "0.8"})

    a.refresh_from_db()
    alfa.t1.refresh_from_db()
    assert a.nota is None
    assert not alfa.t1.fechado


def test_nao_encerra_ciclo_sem_objetivos_nem_ciclo_futuro(alfa):
    futuro = cadastros.criar_trimestre(
        ciclo_anual_id=alfa.anual.pk, trimestre=3, ator=ATOR, escopo=TODAS
    )
    alfa.objetivo(ciclo=futuro)

    assert "não tem objetivos" in encerramento.motivo_para_nao_encerrar(alfa.t1, HOJE)
    assert "ainda não começou" in encerramento.motivo_para_nao_encerrar(futuro, HOJE)


def test_ciclo_encerrado_nao_aceita_mudancas(alfa):
    objetivo = alfa.objetivo(ciclo=alfa.t1)
    outro = alfa.objetivo(titulo="De outro ciclo", ciclo=alfa.t2)
    kr = alfa.kr(objetivo)
    marcos = alfa.kr(
        objetivo, titulo="Marcos", tipo_medicao="marcos", regra="", valor_inicial=None, meta=None
    )
    original = checkin(kr, valor=D("120"))
    encerrar(alfa.t1, {objetivo: "0.4"})
    objetivo.refresh_from_db()
    alfa.t1.refresh_from_db()
    comum = {"ator": ATOR, "escopo": TODAS}

    operacoes = [
        lambda: checkin(kr, valor=D("130")),
        lambda: services.retificar_checkin(
            original.pk, dados={"justificativa_retificacao": "x"}, hoje=HOJE, **comum
        ),
        lambda: alfa.objetivo(titulo="Novo", ciclo=alfa.t1),
        lambda: alfa.kr(objetivo, titulo="Novo"),
        lambda: alfa.iniciativa(objetivo),
        lambda: okrs.atualizar_objetivo(
            objetivo.pk, dados={"titulo": "Outro"}, versao=objetivo.versao, **comum
        ),
        lambda: okrs.atualizar_objetivo(
            outro.pk, dados={"ciclo": alfa.t1.pk}, versao=outro.versao, **comum
        ),
        lambda: okrs.cancelar_objetivo(objetivo.pk, motivo="x", versao=objetivo.versao, **comum),
        lambda: okrs.excluir_objetivo(objetivo.pk, **comum),
        lambda: okrs.atualizar_kr(kr.pk, dados={"titulo": "Outro"}, versao=kr.versao, **comum),
        lambda: okrs.adicionar_marco(marcos.pk, descricao="Etapa", **comum),
        lambda: cadastros.atualizar_ciclo(
            alfa.t1.pk, dados={"data_fim": date(2026, 3, 30)}, versao=99, **comum
        ),
    ]

    for operacao in operacoes:
        with pytest.raises(ErroDeNegocio, match="foi encerrado com nota"):
            operacao()
    assert alfa.t1 not in okrs_selectors.ciclos_para_objetivo(alfa.empresa)


def test_ciclo_encerrado_nao_gera_atraso_de_checkin(alfa):
    kr = alfa.kr(alfa.objetivo(ciclo=alfa.t2))
    assert services.okrs.obter_kr(TODAS, kr.pk)
    antes = okrs_selectors.krs_do_objetivo(kr.objetivo)[0].situacao.atrasado
    encerrar(alfa.t2, {kr.objetivo: "0.2"}, confirmar_antecipado=True)

    objetivo = okrs_selectors.obter_objetivo(TODAS, kr.objetivo_id)

    assert antes is True
    assert okrs_selectors.krs_do_objetivo(objetivo)[0].situacao.atrasado is False


# ------------------------------------------------------------------- reabrir


def test_reabrir_volta_a_aceitar_mudancas_e_permite_nova_nota(alfa):
    objetivo = alfa.objetivo(ciclo=alfa.t1)
    ciclo = encerrar(alfa.t1, {objetivo: "0.4"})

    with pytest.raises(ValidationError, match="Informe o motivo"):
        encerramento.reabrir_ciclo(
            ciclo.pk, motivo=" ", versao=ciclo.versao, ator=ATOR, escopo=TODAS
        )
    reaberto = encerramento.reabrir_ciclo(
        ciclo.pk, motivo="Faltou um dado", versao=ciclo.versao, ator=ATOR, escopo=TODAS
    )
    assert not reaberto.fechado
    alfa.kr(objetivo)

    assert encerrar(alfa.t1, {objetivo: "0.9"}).nota == D("0.9")


# --------------------------------------------------------------------- telas


def test_fluxo_pela_tela(client, alfa):
    objetivo = alfa.objetivo(titulo="Crescer receita", ciclo=alfa.t1)
    checkin(alfa.kr(objetivo), valor=D("140"))  # 80%
    url = reverse("acompanhamento:ciclo_encerrar", args=[alfa.t1.pk])
    detalhe = reverse("cadastros:ciclo_detalhe", args=[alfa.t1.pk])

    assert "O período deste ciclo terminou" in html(client.get(detalhe))
    tela = html(client.get(url))
    assert 'value="0,8"' in tela
    assert "Sugerida pelos KRs: 0,8" in tela

    envio = {
        "versao": alfa.t1.versao,
        f"nota_{objetivo.pk}": "0,75",
        f"aprendizado_{objetivo.pk}": "Preço importa",
        "aprendizados": "",
        "proximo_ciclo": "Focar em dois objetivos",
    }
    recusado = html(client.post(url, envio))
    assert "Use uma nota com uma casa decimal" in recusado
    assert "Este campo é obrigatório" in recusado

    envio |= {f"nota_{objetivo.pk}": "0,7", "aprendizados": "Começar pelos maiores clientes"}
    encerrado = html(client.post(url, envio, follow=True))
    assert "Ciclo encerrado com nota 0,7." in encerrado
    assert "Começar pelos maiores clientes" in encerrado
    assert "Nota 0,7" in encerrado
    assert reverse("cadastros:ciclo_editar", args=[alfa.t1.pk]) not in encerrado

    tela_objetivo = html(client.get(reverse("okrs:objetivo_detalhe", args=[objetivo.pk])))
    assert "Preço importa" in tela_objetivo
    assert reverse("okrs:objetivo_editar", args=[objetivo.pk]) not in tela_objetivo
    seguinte = html(client.get(reverse("cadastros:ciclo_detalhe", args=[alfa.t2.pk])))
    assert "Aprendizado do ciclo anterior" in seguinte
    assert "Focar em dois objetivos" in seguinte
    assert "nota 0,7" in html(client.get(reverse("cadastros:ciclo_lista")))


@pytest.mark.parametrize("nota", ["1,1", "-0,1", "10"])
def test_nota_fora_da_faixa_e_recusada_na_tela(client, alfa, nota):
    objetivo = alfa.objetivo(ciclo=alfa.t1)

    client.post(
        reverse("acompanhamento:ciclo_encerrar", args=[alfa.t1.pk]),
        {"versao": 1, f"nota_{objetivo.pk}": nota, "aprendizados": "x"},
    )

    alfa.t1.refresh_from_db()
    assert not alfa.t1.fechado


def test_so_administrador_reabre(client, cliente_anonimo, alfa):
    objetivo = alfa.objetivo(ciclo=alfa.t1)
    ciclo = encerrar(alfa.t1, {objetivo: "0.4"})
    url = reverse("acompanhamento:ciclo_reabrir", args=[ciclo.pk])
    usuario, _ = contas.criar_usuario(nome="Carla Comum", email="carla@exemplo.com")
    usuario.deve_trocar_senha = False
    usuario.save()
    cliente_anonimo.force_login(usuario)

    assert cliente_anonimo.post(url, {"motivo": "x", "versao": ciclo.versao}).status_code == 403
    detalhe = reverse("cadastros:ciclo_detalhe", args=[ciclo.pk])
    assert "Reabrir ciclo" not in html(cliente_anonimo.get(detalhe))

    resposta = client.post(url, {"motivo": "Faltou um dado", "versao": ciclo.versao}, follow=True)
    assert "Ciclo reaberto" in html(resposta)
