"""Pessoas foram unidas a Usuários (contas.0003); as tabelas antigas saem."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("acompanhamento", "0004_autor_e_usuario"),
        ("cadastros", "0004_encerramento_com_nota"),
        ("contas", "0003_cadastro_unico"),
        ("okrs", "0005_responsaveis_sao_usuarios"),
    ]

    operations = [
        migrations.RemoveField(model_name="pessoa", name="empresas"),
        migrations.DeleteModel(name="VinculoPessoaEmpresa"),
        migrations.DeleteModel(name="Pessoa"),
    ]
