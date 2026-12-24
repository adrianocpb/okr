"""A união de Pessoas e Usuários preserva responsáveis, vínculos e contas."""

from datetime import date

import pytest
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

ANTES = [
    ("contas", "0002_deve_trocar_senha"),
    ("cadastros", "0004_encerramento_com_nota"),
    ("okrs", "0004_nota_prioridade_e_inicio"),
    ("acompanhamento", "0003_atualizacaoiniciativa_iniciativa_and_more"),
]


@pytest.fixture
def banco_vazio(tmp_path, transactional_db):
    """Troca o banco de testes por um arquivo vazio: subir e descer migrações no banco
    compartilhado afetaria os outros testes."""
    original, nome = connection.connection, connection.settings_dict["NAME"]
    connection.connection = None
    connection.settings_dict["NAME"] = str(tmp_path / "migracao.sqlite3")
    try:
        yield
    finally:
        connection.close()
        connection.settings_dict["NAME"] = nome
        connection.connection = original
        ContentType.objects.clear_cache()


def test_pessoas_viram_usuarios_e_responsaveis_sao_mantidos(banco_vazio):
    folhas = MigrationExecutor(connection).loader.graph.leaf_nodes()
    executor = MigrationExecutor(connection)
    executor.migrate(ANTES)
    apps = executor.loader.project_state(ANTES).apps
    Usuario, Pessoa = apps.get_model("contas", "Usuario"), apps.get_model("cadastros", "Pessoa")
    Empresa, Ciclo = (
        apps.get_model("cadastros", "Empresa"),
        apps.get_model("cadastros", "Ciclo"),
    )
    Vinculo = apps.get_model("cadastros", "VinculoPessoaEmpresa")
    Objetivo = apps.get_model("okrs", "Objetivo")

    # Os números não coincidem de propósito: pessoa 1 é o usuário 2.
    Usuario.objects.create(username="outro@x.com", email="outro@x.com", first_name="Outro")
    Usuario.objects.create(
        username="ana@x.com",
        email="ana@x.com",
        first_name="Ana",
        last_name="Souza",
        password="hash-original",
        is_staff=True,
    )
    empresa = Empresa.objects.create(nome="Alfa", sigla="ALF", chave_nome="alfa")
    ana = Pessoa.objects.create(nome="Ana S.", email="ana@x.com", chave_nome="ana s.")
    bia = Pessoa.objects.create(nome="Bia", chave_nome="bia")
    for pessoa in (ana, bia):
        Vinculo.objects.create(pessoa=pessoa, empresa=empresa)
    ciclo = Ciclo.objects.create(
        empresa=empresa,
        tipo="anual",
        ano=2026,
        data_inicio=date(2026, 1, 1),
        data_fim=date(2026, 12, 31),
    )
    Objetivo.objects.create(
        empresa=empresa, ciclo=ciclo, titulo="O", chave_titulo="o", owner=ana, sponsor=bia
    )

    executor = MigrationExecutor(connection)
    executor.migrate(folhas)

    from apps.contas.models import Usuario as Atual
    from apps.okrs.models import Objetivo as ObjetivoAtual

    objetivo = ObjetivoAtual.objects.get()
    assert objetivo.owner.email == "ana@x.com"
    assert objetivo.owner.nome == "Ana Souza"
    assert objetivo.owner.password == "hash-original"
    assert objetivo.owner.administrador
    assert objetivo.sponsor.nome == "Bia"
    assert not objetivo.sponsor.has_usable_password()
    assert Atual.objects.count() == 3
    assert objetivo.owner.vinculos.get().empresa.sigla == "ALF"
    assert objetivo.sponsor.vinculos.get().empresa.sigla == "ALF"
    assert "cadastros_pessoa" not in connection.introspection.table_names()
