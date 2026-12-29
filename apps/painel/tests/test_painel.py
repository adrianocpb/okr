import re
from datetime import date
from decimal import Decimal as D

import pytest
from django.core.management import CommandError, call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.acompanhamento import services as acompanhamento
from apps.cadastros.tests import fabricas as cadastros
from apps.cadastros.tests.fabricas import ATOR, TODAS
from apps.core.acesso import EscopoAcesso
from apps.okrs import services as okrs_services
from apps.okrs.filtros import TODOS as SEM_FILTRO
from apps.okrs.filtros import Filtros
from apps.okrs.models import Objetivo
from apps.okrs.tests.fabricas import Cenario
from apps.painel.selectors import montar_painel

pytestmark = pytest.mark.django_db
HOJE = date(2026, 6, 15)


def checkin(kr, valor, status, hoje=HOJE, **extra):
    return acompanhamento.registrar_checkin(
        kr_id=kr.pk,
        dados={
            "data_referencia": hoje,
            "valor": D(valor) if valor is not None else None,
            "status_informado": status,
            "autor_informado": kr.responsavel,
            **extra,
        },
        ator=ATOR,
        escopo=TODAS,
        hoje=hoje,
    )


def painel(filtros=None, escopo=TODAS, hoje=HOJE):
    return montar_painel(escopo, filtros or Filtros(), hoje)


@pytest.fixture
def alfa():
    return Cenario()


# ------------------------------------------------- agregação por contagem


def test_distribuicao_por_situacao_e_situacao_mais_critica(alfa):
    objetivo = alfa.objetivo()
    kr_ok = alfa.kr(objetivo, titulo="No ritmo")
    kr_risco = alfa.kr(objetivo, titulo="Em risco")
    alfa.kr(objetivo, titulo="Sem check-in")
    checkin(kr_ok, "190", "no_ritmo")
    checkin(kr_risco, "105", "em_risco")

    [cartao] = painel().cartoes

    assert cartao.distribuicao.itens == [
        ("em_risco", "Em risco", 1),
        ("sem_checkin", "Sem check-in", 1),
        ("no_ritmo", "No ritmo", 1),
    ]
    assert cartao.distribuicao.mais_critica == ("em_risco", "Em risco")


def test_painel_nao_soma_nem_tira_media_de_percentuais(client, alfa, monkeypatch):
    monkeypatch.setattr(timezone, "localdate", lambda *a, **k: HOJE)
    objetivo = alfa.objetivo()
    checkin(alfa.kr(objetivo, titulo="KR zero"), "100", "atencao")  # 0%
    checkin(alfa.kr(objetivo, titulo="KR cem"), "150", "no_ritmo")  # 100%

    conteudo = client.get(reverse("painel:kr_lista")).content.decode()
    conteudo += client.get(reverse("painel:painel")).content.decode()

    assert "0% · 100 clientes" in conteudo and "100% · 150 clientes" in conteudo
    assert "50%" not in conteudo  # nenhuma média entre KRs diferentes
    assert not any(hasattr(cartao, "percentual") for cartao in painel().cartoes)


def test_kr_concluido_conta_como_concluido_e_cancelado_nao_conta(alfa):
    objetivo = alfa.objetivo()
    concluido = alfa.kr(objetivo, titulo="Concluído")
    cancelado = alfa.kr(objetivo, titulo="Cancelado")
    okrs_services.atualizar_kr(
        concluido.pk, dados={"status": "concluido"}, versao=1, ator=ATOR, escopo=TODAS
    )
    okrs_services.atualizar_kr(
        cancelado.pk, dados={"status": "cancelado"}, versao=1, ator=ATOR, escopo=TODAS
    )

    resultado = painel()

    assert resultado.distribuicao.itens == [("concluido", "Concluído", 1)]


def test_objetivos_mais_criticos_aparecem_primeiro(alfa):
    tranquilo = alfa.objetivo(titulo="A tranquilo")
    critico = alfa.objetivo(titulo="B crítico")
    checkin(alfa.kr(tranquilo), "190", "no_ritmo")
    checkin(alfa.kr(critico), "105", "em_risco")

    assert [c.objetivo.titulo for c in painel().cartoes] == ["B crítico", "A tranquilo"]


# ----------------------------------------------------------------- filtros


def test_periodo_padrao_mostra_ciclos_em_andamento(alfa):
    alfa.objetivo(titulo="Anual 2026")
    alfa.objetivo(titulo="Do T1", ciclo=alfa.t1)  # T1 encerrou em 31/03
    alfa.objetivo(titulo="Do T2", ciclo=alfa.t2)  # T2 em andamento em 15/06

    titulos = {c.objetivo.titulo for c in painel().cartoes}

    assert titulos == {"Anual 2026", "Do T2"}


def test_filtros_por_empresa_ciclo_owner_e_status(alfa):
    beta = Cenario(nome="Beta", sigla="BET")
    alfa.objetivo(titulo="Alfa anual")
    alfa.objetivo(titulo="Alfa rascunho", status="rascunho")
    alfa.objetivo(titulo="Alfa T1", ciclo=alfa.t1)
    do_bruno = beta.objetivo(titulo="Beta anual")

    def titulos(**filtros):
        return {c.objetivo.titulo for c in painel(Filtros(**filtros)).cartoes}

    assert titulos(empresa_id=beta.empresa.pk) == {"Beta anual"}
    assert titulos(ciclo=alfa.t1.pk) == {"Alfa T1"}
    assert titulos(ciclo=SEM_FILTRO) == {"Alfa anual", "Alfa T1", "Beta anual"}
    assert titulos(status="rascunho") == {"Alfa rascunho"}
    assert titulos(status=SEM_FILTRO) == {"Alfa anual", "Alfa rascunho", "Beta anual"}
    assert titulos(owner_id=do_bruno.owner_id) == {"Beta anual"}


def test_escopo_restrito_so_mostra_suas_empresas(alfa):
    beta = Cenario(nome="Beta", sigla="BET")
    alfa.objetivo(titulo="Alfa")
    beta.objetivo(titulo="Beta")

    resultado = painel(escopo=EscopoAcesso.restrito([beta.empresa.pk]))

    assert [c.objetivo.titulo for c in resultado.cartoes] == ["Beta"]


def test_linhas_por_empresa_contam_so_os_proprios_krs(alfa):
    beta = Cenario(nome="Beta", sigla="BET")
    checkin(alfa.kr(alfa.objetivo()), "105", "em_risco")
    beta.kr(beta.objetivo())

    linhas = {linha.empresa.sigla: linha.distribuicao.contagens for linha in painel().empresas}

    assert linhas == {"ALF": {"em_risco": 1}, "BET": {"sem_checkin": 1}}


# -------------------------------------------------------------- agir agora


def acoes(**kwargs):
    return [(a.objeto.titulo, [texto for _, texto in a.motivos]) for a in painel(**kwargs).acoes]


def test_agir_agora_mostra_cada_kr_uma_vez_do_mais_grave_ao_menos_grave(alfa):
    objetivo = alfa.objetivo()
    atrasado_e_em_risco = alfa.kr(objetivo, titulo="Risco e atraso")
    atencao = alfa.kr(objetivo, titulo="Só atenção")
    nps = alfa.kr(
        objetivo,
        titulo="NPS",
        tipo_medicao="manutencao",
        regra="manter_acima",
        unidade="pontos",
        limite_inferior=D(70),
    )
    alfa.kr(objetivo, titulo="Nunca atualizado")  # sem check-in desde 01/01
    checkin(atrasado_e_em_risco, "105", "em_risco", hoje=date(2026, 5, 31))
    checkin(atencao, "120", "atencao")
    checkin(nps, "60", "no_ritmo")

    assert acoes() == [
        ("Risco e atraso", ["Em risco", "Check-in atrasado há 1 dia"]),
        ("NPS", ["Fora do limite"]),
        ("Nunca atualizado", ["Check-in atrasado há 151 dias"]),
    ]


def test_agir_agora_inclui_iniciativa_atrasada_e_ignora_as_demais(alfa):
    objetivo = alfa.objetivo()
    alfa.iniciativa(objetivo, titulo="Vencida", prazo=date(2026, 6, 1))
    alfa.iniciativa(objetivo, titulo="No prazo", prazo=date(2026, 7, 1))
    alfa.iniciativa(objetivo, titulo="Vence hoje", prazo=HOJE)

    assert acoes() == [("Vencida", ["Iniciativa atrasada há 14 dias"])]


def test_agir_agora_ignora_objetivo_que_nao_esta_ativo(alfa):
    rascunho = alfa.objetivo(status="rascunho")
    checkin(alfa.kr(rascunho), "105", "em_risco")
    alfa.iniciativa(rascunho, prazo=date(2026, 6, 1))

    assert acoes(filtros=Filtros(status=SEM_FILTRO)) == []


def test_avisos_que_sairam_do_painel_aparecem_no_objetivo(client, alfa):
    objetivo = alfa.objetivo()
    url = reverse("okrs:objetivo_detalhe", args=[objetivo.pk])
    aviso = "não tem nenhum KR em andamento"
    assert aviso in client.get(url).content.decode()

    kr = alfa.kr(objetivo)
    alfa.iniciativa(objetivo)
    cadastros.desativar(kr.responsavel)
    conteudo = client.get(url).content.decode()

    assert aviso not in conteudo
    assert '<span class="selo selo--alerta">desativado</span>' in conteudo


# ------------------------------------------------------------------- telas


@pytest.fixture
def hoje_fixo(monkeypatch):
    monkeypatch.setattr(timezone, "localdate", lambda *a, **k: HOJE)


def test_painel_e_a_pagina_inicial(client, alfa, hoje_fixo):
    objetivo = alfa.objetivo(titulo="Crescer receita")
    checkin(alfa.kr(objetivo), "105", "em_risco")

    conteudo = client.get("/").content.decode()

    assert "<h1>Painel</h1>" in conteudo
    assert "Crescer receita" in conteudo
    assert "Agir agora" in conteudo
    assert "alertas</span>" not in conteudo  # o card de alertas saiu
    assert 'aria-label="1 em risco"' in conteudo  # situação em texto, não só cor


def test_filtros_pela_tela(client, alfa, hoje_fixo):
    alfa.objetivo(titulo="Objetivo do T1", ciclo=alfa.t1)

    padrao = client.get("/").content.decode()
    por_ciclo = client.get("/", {"ciclo": alfa.t1.pk}).content.decode()

    assert "Objetivo do T1" not in padrao
    assert "Objetivo do T1" in por_ciclo
    assert '<option value="hoje" selected>Em andamento hoje</option>' in padrao
    assert '<option value="hoje" selected>Em andamento hoje</option>' not in por_ciclo
    assert "ALF · 2026 · T1" in por_ciclo


def links_dos_cards(resposta):
    return re.findall(r'resumo__cartao--link" href="([^"]+)"', resposta.content.decode())


@pytest.mark.parametrize("com_filtro", [False, True])
def test_cards_abrem_listas_com_os_mesmos_filtros_e_totais(client, alfa, hoje_fixo, com_filtro):
    beta = Cenario(nome="Beta", sigla="BET")
    alfa.kr(alfa.objetivo())
    alfa.kr(alfa.objetivo(titulo="Encerrado", ciclo=alfa.t1))
    alfa.objetivo(titulo="Rascunho", status="rascunho")
    beta.kr(beta.objetivo())
    filtros = {"empresa": alfa.empresa.pk, "ciclo": "todos", "status": "todos"}
    resposta = client.get("/", filtros if com_filtro else {})
    painel_ = resposta.context["painel"]

    objetivos, krs = (client.get(link.replace("&amp;", "&")) for link in links_dos_cards(resposta))

    assert objetivos.context["filtros"] == krs.context["filtros"] == resposta.context["filtros"]
    assert objetivos.context["pagina"].paginator.count == painel_.total_objetivos
    assert krs.context["pagina"].paginator.count == painel_.distribuicao.total
    assert (painel_.total_objetivos, painel_.distribuicao.total) == (
        (3, 2) if com_filtro else (2, 2)
    )
    # E a volta ao painel conserva o mesmo recorte.
    volta = re.search(r'href="(/\?[^"]+)">Voltar ao painel', krs.content.decode()).group(1)
    assert client.get(volta.replace("&amp;", "&")).context["filtros"] == krs.context["filtros"]


def test_ciclo_de_outra_empresa_volta_ao_padrao(client, alfa, hoje_fixo):
    beta = Cenario(nome="Beta", sigla="BET")
    beta.objetivo(titulo="Objetivo da Beta")

    resposta = client.get("/", {"empresa": beta.empresa.pk, "ciclo": alfa.t1.pk})

    assert resposta.context["filtros"].ciclo == "hoje"
    assert "Objetivo da Beta" in resposta.content.decode()


# ----------------------------------------------------------- lista de KRs


def test_lista_de_krs_filtra_por_situacao_e_atraso(client, alfa, hoje_fixo):
    objetivo = alfa.objetivo()
    checkin(alfa.kr(objetivo, titulo="KR no ritmo"), "190", "no_ritmo")
    checkin(alfa.kr(objetivo, titulo="KR em risco"), "105", "em_risco")
    alfa.kr(objetivo, titulo="KR parado")
    cancelado = alfa.kr(objetivo, titulo="KR cancelado")
    okrs_services.atualizar_kr(
        cancelado.pk, dados={"status": "cancelado"}, versao=1, ator=ATOR, escopo=TODAS
    )

    def titulos(**filtros):
        resposta = client.get(reverse("painel:kr_lista"), filtros)
        return [kr.titulo for kr in resposta.context["pagina"].object_list]

    assert titulos() == ["KR em risco", "KR parado", "KR no ritmo"]
    assert titulos(situacao="em_risco") == ["KR em risco"]
    assert titulos(atrasados="1") == ["KR parado"]
    assert titulos(situacao="em_risco", atrasados="1") == []
    assert len(titulos(situacao="inexistente")) == 3


def test_lista_de_krs_conta_e_filtra_pelas_iniciativas(client, alfa, hoje_fixo):
    objetivo = alfa.objetivo()
    dupla, cancelada, _nenhuma = (alfa.kr(objetivo, titulo=t) for t in ("Dupla", "Só X", "Zero"))
    alfa.iniciativa(objetivo, krs=[dupla])
    alfa.iniciativa(objetivo, krs=[dupla], status="concluida")
    alfa.iniciativa(objetivo, krs=[dupla, cancelada], status="cancelada")

    def abrir(**filtros):
        resposta = client.get(reverse("painel:kr_lista"), filtros)
        krs = resposta.context["pagina"].object_list
        return {kr.titulo for kr in krs}, resposta.content.decode()

    titulos, conteudo = abrir()
    assert titulos == {"Dupla", "Só X", "Zero"}
    assert "2 iniciativas · 1 concluída" in conteudo
    assert conteudo.count('selo--alerta">Sem iniciativas<') == 2
    assert "Com iniciativas (1)" in conteudo and "Sem iniciativas (2)" in conteudo

    assert abrir(iniciativas="com")[0] == {"Dupla"}
    titulos, conteudo = abrir(iniciativas="sem")
    assert titulos == {"Só X", "Zero"}
    assert '<option value="sem" selected>' in conteudo
    # O filtro acompanha os atalhos de situação e as contagens deles.
    assert "situacao=sem_checkin&amp;iniciativas=sem" in conteudo
    assert "Sem check-in <strong>2</strong>" in conteudo
    assert len(abrir(iniciativas="invalido")[0]) == 3


def test_lista_de_krs_respeita_as_empresas_do_usuario(alfa, hoje_fixo):
    beta = Cenario(nome="Beta", sigla="BET")
    alfa.kr(alfa.objetivo(), titulo="KR da Alfa")
    beta.kr(beta.objetivo(), titulo="KR da Beta")
    client = Client()
    client.force_login(alfa.ana)

    for filtros in ({}, {"empresa": beta.empresa.pk}):
        conteudo = client.get(reverse("painel:kr_lista"), filtros).content.decode()
        assert "KR da Alfa" in conteudo
        assert "KR da Beta" not in conteudo
        assert ">BET<" not in conteudo


def test_todos_os_ciclos_mostra_objetivos_fora_do_periodo_atual(client, alfa, hoje_fixo):
    alfa.objetivo(titulo="Objetivo do T1", ciclo=alfa.t1)

    conteudo = client.get("/", {"ciclo": "todos"}).content.decode()

    assert "Objetivo do T1" in conteudo
    assert '<option value="todos" selected>Todos os ciclos</option>' in conteudo


def test_situacao_do_sistema_continua_acessivel(client):
    conteudo = client.get(reverse("core:inicio")).content.decode()

    assert reverse("core:inicio") == "/sistema/"
    assert "Situação do sistema" in conteudo
    assert 'href="/"' in conteudo  # marca e menu levam ao painel


# ---------------------------------------------------------- dados fictícios


def test_gerar_dados_ficticios_exige_confirmacao_e_banco_vazio(alfa):
    with pytest.raises(CommandError, match="--confirmar"):
        call_command("gerar_dados_ficticios")
    with pytest.raises(CommandError, match="já tem empresas"):
        call_command("gerar_dados_ficticios", "--confirmar")


def test_gerar_dados_ficticios_em_banco_vazio(capsys):
    call_command(
        "gerar_dados_ficticios",
        "--confirmar",
        "--empresas=2",
        "--objetivos=6",
        "--checkins=30",
    )

    assert Objetivo.objects.count() == 6
    assert "Dados fictícios gerados" in capsys.readouterr().out
