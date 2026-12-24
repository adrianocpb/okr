"""Une Pessoas e Usuários: o usuário passa a ter nome único e vínculos com empresas."""

import django.db.models.deletion
import django.utils.timezone
from django.contrib.auth.hashers import make_password
from django.db import migrations, models

from apps.contas.unificacao import login_da_pessoa, usuario_da_pessoa
from apps.core.texto import chave_busca


def unir(apps, schema_editor):
    Usuario = apps.get_model("contas", "Usuario")
    Vinculo = apps.get_model("contas", "VinculoUsuarioEmpresa")
    Pessoa = apps.get_model("cadastros", "Pessoa")
    VinculoAntigo = apps.get_model("cadastros", "VinculoPessoaEmpresa")

    for usuario in Usuario.objects.all():
        nome = f"{usuario.first_name} {usuario.last_name}".strip() or usuario.email
        usuario.nome = (nome or usuario.username)[:150]
        usuario.chave_nome = chave_busca(usuario.nome)[:150]
        usuario.criado_em = usuario.date_joined
        usuario.save()

    for pessoa in Pessoa.objects.order_by("pk"):
        usuario = usuario_da_pessoa(Usuario, pessoa)
        if usuario is None:
            # Sem conta até aqui: entra no sistema quando o Administrador gerar a senha.
            usuario = Usuario.objects.create(
                username=login_da_pessoa(pessoa),
                email=pessoa.email or "",
                nome=pessoa.nome,
                chave_nome=pessoa.chave_nome,
                password=make_password(None),
                is_active=pessoa.arquivado_em is None,
                deve_trocar_senha=True,
            )
            Usuario.objects.filter(pk=usuario.pk).update(criado_em=pessoa.criado_em)
        for antigo in VinculoAntigo.objects.filter(pessoa_id=pessoa.pk):
            novo = Vinculo.objects.create(usuario_id=usuario.pk, empresa_id=antigo.empresa_id)
            Vinculo.objects.filter(pk=novo.pk).update(criado_em=antigo.criado_em)


class Migration(migrations.Migration):
    dependencies = [
        ("cadastros", "0004_encerramento_com_nota"),
        ("contas", "0002_deve_trocar_senha"),
    ]

    operations = [
        migrations.AlterField(
            model_name="usuario",
            name="username",
            field=models.CharField(
                error_messages={"unique": "Já existe uma conta com este e-mail."},
                max_length=254,
                unique=True,
                verbose_name="login",
            ),
        ),
        migrations.AddField(
            model_name="usuario",
            name="nome",
            field=models.CharField(default="", max_length=150, verbose_name="nome"),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="usuario",
            name="chave_nome",
            field=models.CharField(db_index=True, default="", editable=False, max_length=150),
        ),
        migrations.AddField(
            model_name="usuario",
            name="criado_em",
            field=models.DateTimeField(
                auto_now_add=True, default=django.utils.timezone.now, verbose_name="criado em"
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="usuario",
            name="atualizado_em",
            field=models.DateTimeField(auto_now=True, verbose_name="atualizado em"),
        ),
        migrations.AddField(
            model_name="usuario",
            name="versao",
            field=models.PositiveIntegerField(default=1, editable=False, verbose_name="versão"),
        ),
        migrations.CreateModel(
            name="VinculoUsuarioEmpresa",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("criado_em", models.DateTimeField(auto_now_add=True, verbose_name="vinculado em")),
                (
                    "empresa",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="vinculos",
                        to="cadastros.empresa",
                    ),
                ),
                (
                    "usuario",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="vinculos",
                        to="contas.usuario",
                    ),
                ),
            ],
            options={
                "verbose_name": "vínculo de usuário com empresa",
                "verbose_name_plural": "vínculos de usuários com empresas",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("usuario", "empresa"), name="vinculo_usuario_empresa_unico"
                    )
                ],
            },
        ),
        migrations.AddField(
            model_name="usuario",
            name="empresas",
            field=models.ManyToManyField(
                related_name="usuarios",
                through="contas.VinculoUsuarioEmpresa",
                to="cadastros.empresa",
                verbose_name="empresas",
            ),
        ),
        migrations.RunPython(unir),
        migrations.RemoveField(model_name="usuario", name="first_name"),
        migrations.RemoveField(model_name="usuario", name="last_name"),
    ]
