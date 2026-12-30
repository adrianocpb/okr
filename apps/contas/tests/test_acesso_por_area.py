"""Acesso por área: o cadastro, o aviso e o que cada pessoa vê e altera."""

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.acompanhamento import services as acompanhamento
from apps.auditoria.selectors import listar_auditoria
from apps.auditoria.services import historico_do_objeto
from apps.cadastros import selectors as cadastros
from apps.cadastros import services as cadastros_services
from apps.cadastros.tests import fabricas
from apps.cadastros.tests.fabricas import ATOR, TODAS
from apps.contas import services
from apps.contas.models import Usuario
from apps.contas.tests.test_cadastro_unico import _rotas, html
from apps.core.acesso import EscopoAcesso, escopo_do_usuario
from apps.core.erros import AcessoNegado, PermissaoNegada
from apps.okrs import selectors as okrs
from apps.okrs import services as okrs_services
from apps.okrs.tests.fabricas import Cenario

pytestmark = pytest.mark.django_db


@pytest.fixture
def alfa():
    """Empresa com um objetivo geral e um em cada área; os da área B são "Segredo"."""
    c = Cenario("ALF", "ALF")
    c.a, c.b = fabricas.area(c.empresa, "Área A"), fabricas.area(c.empresa, "Segredo B")
    c.geral = c.objetivo(titulo="Objetivo geral")
    c.da_a = c.objetivo(titulo="Objetivo da A", area=c.a, ciclo=c.t1)
    c.da_b = c.objetivo(titulo="Segredo objetivo", area=c.b, ciclo=c.t1)
    c.kr_geral, c.kr_a = c.kr(c.geral, titulo="KR geral"), c.kr(c.da_a, titulo="KR da A")
    c.kr_b = c.kr(c.da_b, titulo="Segredo KR")
    c.ini_geral = c.iniciativa(c.geral, titulo="Iniciativa geral", krs=[c.kr_geral])
    c.ini_b = c.iniciativa(c.da_b, titulo="Segredo iniciativa", krs=[c.kr_b])
    for menor in (c.da_a, c.da_b):
        okrs_services.vincular(
            objetivo_trimestral_id=menor.pk, objetivo_anual_id=c.geral.pk, ator=ATOR, escopo=TODAS
        )
    return c


def pessoa(c, areas, nome="Pessoa"):
    return fabricas.usuario(
        nome=nome, empresas=[c.empresa], areas_por_empresa={c.empresa.pk: areas}
    )


def titulos(usuario):
    return {o.titulo for o in okrs.listar_objetivos(escopo_do_usuario(usuario))}


TUDO = {"Objetivo geral", "Objetivo da A", "Segredo objetivo"}


# ------------------------------------------------------------ o que se vê


def test_cada_tipo_de_acesso_ve_os_objetivos_certos(alfa):
    outra = Cenario("BET", "BET")
    outra.objetivo(titulo="Da outra empresa")

    assert titulos(pessoa(alfa, None)) == TUDO
    assert titulos(pessoa(alfa, {alfa.a.pk})) == {"Objetivo geral", "Objetivo da A"}
    assert titulos(pessoa(alfa, {alfa.a.pk, alfa.b.pk})) == TUDO
    assert titulos(pessoa(alfa, set())) == {"Objetivo geral"}


def test_combina_uma_empresa_inteira_com_uma_area_de_outra(alfa):
    beta = Cenario("BET", "BET")
    beta.objetivo(titulo="BET com área", area=fabricas.area(beta.empresa, "Vendas"))
    usuario = fabricas.usuario(
        empresas=[alfa.empresa, beta.empresa],
        areas_por_empresa={alfa.empresa.pk: {alfa.a.pk}, beta.empresa.pk: None},
    )

    assert titulos(usuario) == {"Objetivo geral", "Objetivo da A", "BET com área"}


def test_todas_as_areas_inclui_as_criadas_depois_e_area_escolhida_nao(alfa):
    todas, so_a = pessoa(alfa, None), pessoa(alfa, {alfa.a.pk})
    alfa.objetivo(titulo="Área nova", area=fabricas.area(alfa.empresa, "Nova"))

    assert "Área nova" in titulos(todas)
    assert "Área nova" not in titulos(so_a)


@pytest.mark.parametrize("papel", ["owner", "sponsor", "kr", "iniciativa"])
def test_quem_participa_ve_e_altera_o_objetivo_de_outra_area(alfa, papel):
    usuario = pessoa(alfa, {alfa.a.pk})
    if papel in ("owner", "sponsor"):
        alvo = alfa.objetivo(titulo="Participa", area=alfa.b, **{papel: usuario})
    else:
        alvo = alfa.objetivo(titulo="Participa", area=alfa.b)
        getattr(alfa, papel)(alvo, titulo="Meu item", responsavel=usuario)

    assert titulos(usuario) == {"Objetivo geral", "Objetivo da A", "Participa"}
    assert okrs.alteraveis(escopo_do_usuario(usuario), [alvo.pk]) == {alvo.pk}


# -------------------------------------------------------- o que se altera


def test_quem_tem_area_consulta_o_geral_sem_alterar(alfa):
    escopo = escopo_do_usuario(pessoa(alfa, {alfa.a.pk}))

    assert okrs.obter_objetivo(escopo, alfa.geral.pk)
    assert okrs.objetivo_para_alterar(escopo, alfa.da_a.pk)
    with pytest.raises(PermissaoNegada):
        okrs.kr_para_alterar(escopo, alfa.kr_geral.pk)
    with pytest.raises(PermissaoNegada):
        okrs.iniciativa_para_alterar(escopo, alfa.ini_geral.pk)
    with pytest.raises(AcessoNegado):
        okrs.objetivo_para_alterar(escopo, alfa.da_b.pk)


def test_quem_tem_so_a_empresa_altera_o_geral(alfa):
    escopo = escopo_do_usuario(pessoa(alfa, set()))

    assert okrs.objetivo_para_alterar(escopo, alfa.geral.pk)
    with pytest.raises(AcessoNegado):
        okrs.obter_objetivo(escopo, alfa.da_a.pk)


def test_checkin_no_geral_e_recusado_no_servico(alfa):
    escopo = escopo_do_usuario(pessoa(alfa, {alfa.a.pk}))

    with pytest.raises(PermissaoNegada):
        acompanhamento.registrar_checkin(kr_id=alfa.kr_geral.pk, dados={}, ator=ATOR, escopo=escopo)


def test_atualizar_lista_so_o_que_se_pode_alterar(alfa):
    escopo, hoje = escopo_do_usuario(pessoa(alfa, {alfa.a.pk})), timezone.localdate()

    def krs(ciclo):
        return {kr.titulo for kr in okrs.krs_para_checkin(escopo, hoje, ciclo_id=ciclo.pk)}

    assert krs(alfa.anual) == set()
    assert krs(alfa.t1) == {"KR da A"}


def test_nao_cria_nem_move_objetivo_para_onde_nao_tem_acesso(alfa):
    escopo = escopo_do_usuario(pessoa(alfa, {alfa.a.pk}))
    dados = {
        "titulo": "Novo",
        "ciclo": alfa.anual,
        "owner": alfa.ana,
        "sponsor": alfa.bruno,
        "status": "ativo",
    }

    def criar(area):
        return okrs_services.criar_objetivo(
            empresa_id=alfa.empresa.pk, dados={**dados, "area": area}, ator=ATOR, escopo=escopo
        )

    for area in (None, alfa.b):
        with pytest.raises(ValidationError) as erro:
            criar(area)
        assert "area" in erro.value.message_dict
        with pytest.raises(ValidationError):
            okrs_services.atualizar_objetivo(
                alfa.da_a.pk, dados={"area": area}, versao=1, ator=ATOR, escopo=escopo
            )
    assert criar(alfa.a).area == alfa.a


def test_ciclos_so_sao_alterados_por_quem_ve_a_empresa_inteira(alfa):
    for areas in ({alfa.a.pk}, set()):
        escopo = escopo_do_usuario(pessoa(alfa, areas))
        assert cadastros.obter_ciclo(escopo, alfa.t1.pk)
        with pytest.raises(PermissaoNegada):
            cadastros_services.arquivar_ciclo(alfa.t1.pk, versao=1, ator=ATOR, escopo=escopo)
        with pytest.raises(PermissaoNegada):
            cadastros_services.criar_ciclo_anual(
                empresa_id=alfa.empresa.pk, ano=2030, ator=ATOR, escopo=escopo
            )


# ------------------------------------------------------------------ telas


def test_nenhuma_tela_mostra_o_que_e_de_outra_area(cliente_anonimo, alfa):
    """Percorre todas as telas sem registro e as dos registros que a pessoa vê."""
    cliente_anonimo.force_login(pessoa(alfa, {alfa.a.pk}))
    urls = [reverse(rota) for rota, args in _rotas() if not args]
    urls += [reverse("cadastros:ciclo_detalhe", args=[c.pk]) for c in (alfa.anual, alfa.t1)]
    urls += [
        reverse("cadastros:empresa_detalhe", args=[alfa.empresa.pk]),
        reverse("contas:usuario_detalhe", args=[alfa.ana.pk]),
        reverse("okrs:kr_detalhe", args=[alfa.kr_geral.pk]),
        reverse("okrs:objetivo_novo") + f"?empresa={alfa.empresa.pk}",
        reverse("okrs:objetivo_editar", args=[alfa.da_a.pk]),
    ]
    for objetivo in (alfa.geral, alfa.da_a):
        urls.append(reverse("okrs:objetivo_detalhe", args=[objetivo.pk]))
        urls.append(reverse("acompanhamento:linha_do_tempo", args=[objetivo.pk]))

    vistas = 0
    for url in urls:
        for filtro in ({}, {"ciclo": "todos", "status": "todos"}, {"ciclo": alfa.t1.pk}):
            resposta = cliente_anonimo.get(url, {"empresa": alfa.empresa.pk, **filtro})
            assert "Segredo" not in html(resposta), (url, filtro)
            vistas += resposta.status_code == 200
    assert vistas > 40


def test_registros_de_outra_area_nao_abrem_pelo_endereco(cliente_anonimo, alfa):
    cliente_anonimo.force_login(pessoa(alfa, {alfa.a.pk}))
    for rota, pk in (
        ("okrs:objetivo_detalhe", alfa.da_b.pk),
        ("okrs:objetivo_editar", alfa.da_b.pk),
        ("okrs:kr_detalhe", alfa.kr_b.pk),
        ("acompanhamento:checkin_novo", alfa.kr_b.pk),
        ("okrs:iniciativa_detalhe", alfa.ini_b.pk),
    ):
        assert cliente_anonimo.get(reverse(rota, args=[pk])).status_code == 404, rota


def test_objetivo_geral_abre_sem_botoes_e_recusa_a_edicao(cliente_anonimo, alfa):
    cliente_anonimo.force_login(pessoa(alfa, {alfa.a.pk}))

    conteudo = html(cliente_anonimo.get(reverse("okrs:objetivo_detalhe", args=[alfa.geral.pk])))
    assert "Você pode consultá-lo, mas não alterá-lo" in conteudo
    for botao in ("Editar", "Novo KR", "Nova iniciativa", "Cancelar objetivo"):
        assert botao not in conteudo
    kr = html(cliente_anonimo.get(reverse("okrs:kr_detalhe", args=[alfa.kr_geral.pk])))
    assert "Registrar check-in" not in kr
    editar = cliente_anonimo.get(reverse("okrs:objetivo_editar", args=[alfa.geral.pk]))
    assert editar.status_code == 403

    da_area = html(cliente_anonimo.get(reverse("okrs:objetivo_detalhe", args=[alfa.da_a.pk])))
    assert "Editar" in da_area and "Novo KR" in da_area


def test_mapa_mostra_o_da_area_quando_o_anual_e_de_outra(cliente_anonimo, alfa):
    anual_b = alfa.objetivo(titulo="Segredo anual", area=alfa.b)
    solto = alfa.objetivo(titulo="Contribui para B", area=alfa.a, ciclo=alfa.t2)
    okrs_services.vincular(
        objetivo_trimestral_id=solto.pk, objetivo_anual_id=anual_b.pk, ator=ATOR, escopo=TODAS
    )
    cliente_anonimo.force_login(pessoa(alfa, {alfa.a.pk}))

    conteudo = html(cliente_anonimo.get(reverse("painel:mapa"), {"ciclo": "todos"}))

    assert "Contribui para B" in conteudo
    assert "Segredo" not in conteudo


def test_auditoria_parcial_mantem_o_que_e_da_empresa_e_da_area(alfa):
    escopo = escopo_do_usuario(pessoa(alfa, {alfa.a.pk}))
    descricoes = " | ".join(r.objeto_descricao for r in listar_auditoria(escopo))

    assert "Objetivo geral" in descricoes and "KR da A" in descricoes
    assert "Segredo" not in descricoes


# ------------------------------------------------------- todas as empresas


def test_ver_todas_as_empresas_nao_e_ser_administrador(cliente_anonimo, alfa):
    usuario = fabricas.usuario(ve_todas_empresas=True)
    depois = Cenario("Nova", "NOV")
    depois.objetivo(titulo="Criado depois")
    cliente_anonimo.force_login(usuario)

    lista = html(cliente_anonimo.get(reverse("okrs:objetivo_lista")))
    assert "Segredo objetivo" in lista and "Criado depois" in lista
    for rota in ("contas:usuario_lista", "cadastros:dimensao_lista", "cadastros:empresa_nova"):
        assert cliente_anonimo.get(reverse(rota)).status_code == 403
    with pytest.raises(PermissaoNegada):
        cadastros_services.criar_area(
            empresa_id=alfa.empresa.pk,
            nome="X",
            ator=ATOR,
            escopo=EscopoAcesso.todas(administrador=False),
        )


def test_registros_sem_empresa_da_auditoria_sao_so_do_administrador(alfa):
    sem_empresa = listar_auditoria(TODAS).filter(empresa_id=None)
    assert sem_empresa.exists()
    vistos = listar_auditoria(EscopoAcesso.todas(administrador=False))
    assert not vistos.filter(empresa_id=None).exists()


# --------------------------------------------------------------- cadastro


def enviar(client, usuario=None, **dados):
    url = (
        reverse("contas:usuario_editar", args=[usuario.pk])
        if usuario
        else reverse("contas:usuario_novo")
    )
    base = {"nome": "Beltrana", "email": "beltrana@exemplo.com"}
    if usuario:
        usuario.refresh_from_db()
        base = {"nome": usuario.nome, "email": usuario.email, "versao": usuario.versao}
    return html(client.post(url, {**base, **dados}, follow=True))


def acesso(usuario):
    return {v.empresa.sigla: v.acesso for v in usuario.vinculos.select_related("empresa")}


AVISO = "não vai ver os objetivos das áreas"


def test_marcar_a_area_ja_inclui_a_empresa(client, alfa):
    assert AVISO not in enviar(client, areas=[alfa.a.pk])

    assert acesso(Usuario.objects.get(nome="Beltrana")) == {"ALF": "Área A"}


def test_so_a_empresa_pede_confirmacao_antes_de_gravar(client, alfa):
    conteudo = enviar(client, empresas=[alfa.empresa.pk])
    assert f"Beltrana {AVISO}" in conteudo
    assert not Usuario.objects.filter(nome="Beltrana").exists()

    enviar(client, empresas=[alfa.empresa.pk], so_empresa=str(alfa.empresa.pk))
    usuario = Usuario.objects.get(nome="Beltrana")
    assert acesso(usuario) == {"ALF": "Só objetivos da empresa"}

    # O que já estava assim não é perguntado de novo em outra edição.
    assert "atualizado" in enviar(client, usuario, empresas=[alfa.empresa.pk], nome="Outro nome")


def test_confirmar_uma_empresa_nao_vale_para_outra(client, alfa):
    beta = fabricas.empresa("BET", "BET")

    conteudo = enviar(client, empresas=[alfa.empresa.pk, beta.pk], so_empresa=str(alfa.empresa.pk))

    assert AVISO in conteudo
    assert not Usuario.objects.filter(nome="Beltrana").exists()


@pytest.mark.parametrize("perfil", ["administrador", "ve_todas_empresas"])
def test_quem_ve_tudo_nao_recebe_o_aviso_mas_quem_deixa_de_ver_sim(client, alfa, perfil):
    assert AVISO not in enviar(client, empresas=[alfa.empresa.pk], **{perfil: "on"})
    usuario = Usuario.objects.get(nome="Beltrana")
    assert usuario.ve_tudo

    assert AVISO in enviar(client, usuario, empresas=[alfa.empresa.pk])


def test_mudar_as_areas_e_auditado_e_a_tela_volta_marcada(client, alfa):
    usuario = pessoa(alfa, None)
    enviar(client, usuario, areas=[alfa.a.pk])

    usuario.refresh_from_db()
    assert usuario.versao == 2
    registro = historico_do_objeto(usuario).first()
    assert registro.alteracoes["acesso"] == {
        "antes": "ALF: Todas as áreas",
        "depois": "ALF: Área A",
    }
    form = html(client.get(reverse("contas:usuario_editar", args=[usuario.pk])))
    assert f'name="areas" value="{alfa.a.pk}" data-area checked' in form
    assert f'name="areas" value="{alfa.b.pk}" data-area>' in form
    assert "Área A" in html(client.get(reverse("contas:usuario_lista")))


def test_atualizar_sem_informar_areas_mantem_o_acesso(alfa):
    usuario = pessoa(alfa, {alfa.a.pk})
    services.atualizar_usuario(
        usuario,
        nome="Outro nome",
        email=usuario.email,
        administrador=False,
        empresas_ids=[alfa.empresa.pk],
        versao=1,
        ator=ATOR,
    )

    assert acesso(usuario) == {"ALF": "Área A"}


def test_area_de_outra_empresa_ou_arquivada_e_recusada_mas_a_atual_fica(alfa):
    beta = fabricas.empresa("BET", "BET")
    with pytest.raises(ValidationError, match="própria empresa"):
        fabricas.usuario(empresas=[beta], areas_por_empresa={beta.pk: {alfa.a.pk}})

    antigo = pessoa(alfa, {alfa.a.pk})
    cadastros_services.alternar_area(alfa.a.pk, versao=1, ator=ATOR, escopo=TODAS)
    with pytest.raises(ValidationError, match="Área arquivada"):
        pessoa(alfa, {alfa.a.pk})
    assert "Objetivo da A" in titulos(antigo)
