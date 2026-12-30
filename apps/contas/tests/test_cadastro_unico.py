"""Cadastro único de usuários: dados, empresas, perfil e o que cada um vê."""

import re

import pytest
from django.core.exceptions import ValidationError
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from apps.acompanhamento import services as acompanhamento
from apps.auditoria.models import RegistroAlteracao
from apps.auditoria.services import historico_do_objeto
from apps.cadastros import services as cadastros
from apps.cadastros.tests import fabricas
from apps.cadastros.tests.fabricas import ATOR, TODAS
from apps.contas import selectors, services
from apps.contas.models import Usuario
from apps.core.acesso import Ator, EscopoAcesso
from apps.core.erros import AcessoNegado, ConflitoDeVersao
from apps.okrs import services as okrs
from apps.okrs.tests.fabricas import Cenario

pytestmark = pytest.mark.django_db

Acao = RegistroAlteracao.Acao


def html(resposta):
    """Conteúdo sem o token do formulário, que é aleatório e pode conter qualquer sigla."""
    return re.sub(r'name="csrfmiddlewaretoken" value="[^"]*"', "", resposta.content.decode())


def siglas(usuario):
    return set(usuario.empresas.values_list("sigla", flat=True))


@pytest.fixture
def a():
    return fabricas.empresa(nome="Alfa", sigla="ALF")


@pytest.fixture
def b():
    return fabricas.empresa(nome="Beta", sigla="BET")


# ---------------------------------------------------------------- cadastro


def test_usuario_pode_ter_varias_empresas_e_tudo_e_auditado_sem_a_senha(a, b):
    usuario = fabricas.usuario(email="Fulana@Exemplo.com", empresas=[a, b])

    assert usuario.email == usuario.username == "fulana@exemplo.com"
    assert siglas(usuario) == {"ALF", "BET"}
    historico = historico_do_objeto(usuario)
    assert historico.filter(acao=Acao.VINCULO).count() == 2
    campos = set(historico.get(acao=Acao.CRIACAO).alteracoes)
    assert campos == {"nome", "email", "is_active", "is_staff", "ve_todas_empresas"}


def test_empresa_e_obrigatoria_para_usuario_comum_e_opcional_para_administrador():
    with pytest.raises(ValidationError) as erro:
        fabricas.usuario(empresas=[])
    assert "empresas" in erro.value.message_dict
    assert not Usuario.objects.exists()

    assert fabricas.usuario(administrador=True).administrador


def test_empresa_arquivada_nao_recebe_vinculo_novo_mas_mantem_o_existente(a):
    usuario = fabricas.usuario(empresas=[a])
    cadastros.arquivar_empresa(a.pk, versao=1, ator=ATOR, escopo=TODAS)

    with pytest.raises(ValidationError, match="Empresa arquivada"):
        fabricas.usuario(empresas=[a])

    editado = services.atualizar_usuario(
        usuario,
        nome="Novo Nome",
        email=usuario.email,
        administrador=False,
        empresas_ids=[a.pk],
        versao=1,
        ator=ATOR,
    )
    assert editado.nome == "Novo Nome"
    assert siglas(editado) == {"ALF"}


def test_trocar_so_as_empresas_incrementa_a_versao_e_recusa_edicao_antiga(a, b):
    usuario = fabricas.usuario(empresas=[a])
    dados = {"nome": usuario.nome, "email": usuario.email, "administrador": False}

    editado = services.atualizar_usuario(usuario, **dados, empresas_ids=[b.pk], versao=1, ator=ATOR)

    assert editado.versao == 2
    assert siglas(editado) == {"BET"}
    with pytest.raises(ConflitoDeVersao):
        services.atualizar_usuario(editado, **dados, empresas_ids=[a.pk], versao=1, ator=ATOR)


def test_editar_pela_tela_troca_email_de_login_sem_mexer_na_senha(client, a, b):
    usuario = fabricas.usuario(nome="Fulana", empresas=[a])
    senha = usuario.password
    dados = {"nome": "Fulana Silva", "email": "Nova@Exemplo.com", "versao": usuario.versao}

    resposta = client.post(
        reverse("contas:usuario_editar", args=[usuario.pk]),
        {**dados, "todas_areas": [a.pk, b.pk]},
        follow=True,
    )

    usuario.refresh_from_db()
    assert "Usuário Fulana Silva atualizado." in html(resposta)
    assert "Vínculo" in html(resposta)
    assert usuario.username == usuario.email == "nova@exemplo.com"
    assert usuario.password == senha
    assert siglas(usuario) == {"ALF", "BET"}


def test_email_de_outro_usuario_e_recusado_na_edicao(client, a):
    fabricas.usuario(email="x@exemplo.com", empresas=[a])
    usuario = fabricas.usuario(empresas=[a])

    resposta = client.post(
        reverse("contas:usuario_editar", args=[usuario.pk]),
        {"nome": "Outra", "email": "X@exemplo.com", "todas_areas": [a.pk], "versao": 1},
    )

    assert "Já existe uma conta com este e-mail." in html(resposta)


def test_administrador_nao_retira_o_proprio_acesso(usuario_admin):
    with pytest.raises(ValidationError, match="próprio acesso"):
        services.atualizar_usuario(
            usuario_admin,
            nome="Admin",
            email=usuario_admin.email,
            administrador=False,
            empresas_ids=[],
            versao=1,
            ator=Ator("Admin", usuario_id=usuario_admin.pk),
        )


def test_novo_usuario_vem_com_a_empresa_de_origem_marcada(client, a):
    conteudo = html(client.get(reverse("contas:usuario_novo"), {"empresa": a.pk}))

    assert "ALF — Alfa" in conteudo
    assert "checked" in conteudo


def test_lista_filtra_por_empresa_e_busca_sem_acentos(client, a, b):
    fabricas.usuario(nome="José Antônio", empresas=[a])
    fabricas.usuario(nome="Maria", empresas=[b])
    url = reverse("contas:usuario_lista")

    assert "José Antônio" not in html(client.get(url, {"empresa": b.pk}))
    assert "José Antônio" in html(client.get(url, {"busca": "jose antonio"}))


def test_usuario_sem_email_nao_recebe_senha(client, a):
    usuario = fabricas.usuario(empresas=[a])
    Usuario.objects.filter(pk=usuario.pk).update(email="", username="sem-email-1")

    resposta = client.post(
        reverse("contas:usuario_redefinir_senha", args=[usuario.pk]), follow=True
    )

    assert "Informe o e-mail deste usuário" in html(resposta)


# ------------------------------------------------------ o que cada usuário vê


def test_escopo_restrito_ve_somente_usuarios_e_empresas_em_comum(a, b):
    da_a, da_b = fabricas.usuario(empresas=[a]), fabricas.usuario(empresas=[b])
    das_duas = fabricas.usuario(empresas=[a, b])
    escopo = EscopoAcesso.restrito([a.pk])

    assert {u.pk for u in selectors.listar_usuarios(escopo)} == {da_a.pk, das_duas.pk}
    vista = selectors.obter_usuario(escopo, das_duas.pk)
    assert [e.sigla for e in vista.empresas_visiveis] == ["ALF"]
    with pytest.raises(AcessoNegado):
        selectors.obter_usuario(escopo, da_b.pk)


def test_colega_ve_o_detalhe_sem_acoes_nem_historico(cliente_anonimo, a):
    eu, colega = fabricas.usuario(empresas=[a]), fabricas.usuario(nome="Colega", empresas=[a])
    cliente_anonimo.force_login(eu)

    conteudo = html(cliente_anonimo.get(reverse("contas:usuario_detalhe", args=[colega.pk])))

    assert "Colega" in conteudo
    for proibido in ("Editar", "Redefinir senha", "Desativar", "Histórico"):
        assert proibido not in conteudo


@pytest.fixture
def cenarios():
    """Alfa com um registro de cada tipo e Beta com um objetivo próprio."""
    alfa, beta = Cenario("Alfa", "ALF"), Cenario("Beta", "BET")
    area = fabricas.area(alfa.empresa, "Segredo área da Alfa")
    anual = alfa.objetivo(titulo="Segredo anual da Alfa", area=area)
    trimestral = alfa.objetivo(titulo="Segredo trimestral da Alfa", ciclo=alfa.t1)
    vinculo = okrs.vincular(
        objetivo_anual_id=anual.pk,
        objetivo_trimestral_id=trimestral.pk,
        ator=ATOR,
        escopo=TODAS,
    )
    kr = alfa.kr(anual, titulo="Segredo KR da Alfa")
    kr_marcos = alfa.kr(
        anual,
        titulo="Segredo marcos da Alfa",
        tipo_medicao="marcos",
        regra="",
        unidade="",
        valor_inicial=None,
        meta=None,
    )
    marco = okrs.adicionar_marco(kr_marcos.pk, descricao="Etapa", ator=ATOR, escopo=TODAS)
    iniciativa = alfa.iniciativa(anual, titulo="Segredo iniciativa da Alfa", krs=[kr])
    checkin = acompanhamento.registrar_checkin(
        kr_id=kr.pk,
        dados={
            "data_referencia": alfa.anual.data_inicio,
            "valor": 110,
            "status_informado": "no_ritmo",
            "comentario": "",
            "autor_informado": alfa.ana,
        },
        ator=ATOR,
        escopo=TODAS,
    )
    beta.objetivo(titulo="Objetivo da Beta")
    alfa.pks = {
        "cadastros:empresa": alfa.empresa.pk,
        "cadastros:ciclo": alfa.anual.pk,
        "cadastros:area": area.pk,
        "cadastros:dimensao": fabricas.dimensao("Mercado").pk,
        "empresa_pk": alfa.empresa.pk,
        "acompanhamento:ciclo": alfa.t1.pk,
        "acompanhamento:checkin": checkin.pk,
        "okrs:objetivo": anual.pk,
        "okrs:kr": kr.pk,
        "okrs:marco": kr_marcos.pk,
        "okrs:iniciativa": iniciativa.pk,
        "contas:usuario": alfa.ana.pk,
        "kr_pk": kr.pk,
        "objetivo_pk": anual.pk,
        "iniciativa_pk": iniciativa.pk,
        "vinculo_pk": vinculo.pk,
        "marco_pk": marco.pk,
    }
    return alfa, beta


def _rotas(resolver=None, prefixo=""):
    for item in (resolver or get_resolver()).url_patterns:
        if isinstance(item, URLResolver):
            yield from _rotas(item, prefixo + (f"{item.namespace}:" if item.namespace else ""))
        elif isinstance(item, URLPattern) and item.name:
            yield prefixo + item.name, list(item.pattern.regex.groupindex)


def _pk_da_alfa(alfa, rota, argumento):
    if argumento != "pk":
        return alfa.pks[argumento]
    return next(pk for chave, pk in alfa.pks.items() if ":" in chave and rota.startswith(chave))


def test_usuario_de_outra_empresa_nao_acessa_nenhum_registro(cliente_anonimo, cenarios):
    """Percorre todas as rotas com registro: uma rota nova entra aqui sozinha."""
    alfa, beta = cenarios
    cliente_anonimo.force_login(beta.ana)
    rotas = [(rota, args) for rota, args in _rotas() if args]
    assert len(rotas) > 25

    for rota, argumentos in rotas:
        url = reverse(rota, kwargs={arg: _pk_da_alfa(alfa, rota, arg) for arg in argumentos})
        for metodo in (cliente_anonimo.get, cliente_anonimo.post):
            resposta = metodo(url, {"versao": 1, "descricao": "Invasão"})
            assert resposta.status_code in (403, 404, 405), (rota, resposta.status_code)


def test_listas_e_filtros_nao_mostram_dados_de_outra_empresa(cliente_anonimo, cenarios):
    alfa, beta = cenarios
    cliente_anonimo.force_login(beta.ana)
    filtros = [
        {},
        {"empresa": alfa.empresa.pk},
        {"ciclo": alfa.anual.pk, "status": ""},
        {"ciclo": "todos", "owner": alfa.ana.pk},
        {"ciclo": "todos", "area": alfa.pks["cadastros:area"]},
    ]

    for rota, argumentos in _rotas():
        if argumentos:
            continue
        for filtro in filtros:
            conteudo = html(cliente_anonimo.get(reverse(rota), filtro))
            assert "Segredo" not in conteudo, (rota, filtro)
            assert "ALF" not in conteudo, (rota, filtro)


def test_usuario_ve_as_empresas_vinculadas_e_so_elas(cliente_anonimo, cenarios):
    alfa, beta = cenarios
    gama = Cenario("Gama", "GAM")
    gama.objetivo(titulo="Objetivo da Gama")
    cliente_anonimo.force_login(fabricas.usuario(empresas=[alfa.empresa, beta.empresa]))

    for rota in ("okrs:objetivo_lista", "painel:painel"):
        conteudo = html(cliente_anonimo.get(reverse(rota), {"ciclo": "todos"}))
        if rota == "okrs:objetivo_lista":
            conteudo = html(cliente_anonimo.get(reverse(rota)))
        assert "Segredo anual da Alfa" in conteudo, rota
        assert "Objetivo da Beta" in conteudo, rota
        assert "Objetivo da Gama" not in conteudo, rota


def test_nao_cria_ciclo_nem_objetivo_em_outra_empresa(cliente_anonimo, cenarios):
    alfa, beta = cenarios
    cliente_anonimo.force_login(beta.ana)
    antes = alfa.empresa.ciclos.count(), alfa.empresa.objetivos.count()

    cliente_anonimo.post(
        reverse("cadastros:ciclo_anual_novo"), {"empresa": alfa.empresa.pk, "ano": 2030}
    )
    cliente_anonimo.post(
        reverse("okrs:objetivo_novo") + f"?empresa={alfa.empresa.pk}",
        {
            "empresa": alfa.empresa.pk,
            "titulo": "Invasão",
            "ciclo": alfa.anual.pk,
            "owner": alfa.ana.pk,
            "sponsor": alfa.ana.pk,
            "status": "ativo",
        },
    )

    assert (alfa.empresa.ciclos.count(), alfa.empresa.objetivos.count()) == antes


def test_desvincular_da_empresa_tira_o_acesso_na_hora(cliente_anonimo, cenarios):
    alfa, beta = cenarios
    usuario = fabricas.usuario(empresas=[alfa.empresa, beta.empresa])
    cliente_anonimo.force_login(usuario)
    url = reverse("cadastros:ciclo_detalhe", args=[alfa.anual.pk])
    assert cliente_anonimo.get(url).status_code == 200

    services.atualizar_usuario(
        usuario,
        nome=usuario.nome,
        email=usuario.email,
        administrador=False,
        empresas_ids=[beta.empresa.pk],
        versao=1,
        ator=ATOR,
    )

    assert cliente_anonimo.get(url).status_code == 404


def test_usuario_sem_empresa_recebe_orientacao(cliente_anonimo, a):
    usuario = fabricas.usuario(empresas=[a])
    usuario.vinculos.all().delete()
    cliente_anonimo.force_login(usuario)

    assert "não está vinculado a nenhuma empresa" in html(cliente_anonimo.get("/"))


def test_checkin_ja_vem_no_nome_de_quem_esta_logado(cliente_anonimo, cenarios):
    alfa, _ = cenarios
    cliente_anonimo.force_login(alfa.bruno)

    resposta = cliente_anonimo.get(reverse("acompanhamento:checkin_novo", args=[alfa.pks["kr_pk"]]))

    assert resposta.context["form"]["autor_informado"].value() == alfa.bruno.pk
