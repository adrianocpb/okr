"""Owner, Sponsor e responsáveis passam de Pessoa para Usuario."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

from apps.contas.unificacao import trocar_pessoas_por_usuarios


def trocar(apps, schema_editor):
    trocar_pessoas_por_usuarios(apps, apps.get_model("okrs", "Objetivo"), ["owner", "sponsor"])
    trocar_pessoas_por_usuarios(apps, apps.get_model("okrs", "ResultadoChave"), ["responsavel"])
    trocar_pessoas_por_usuarios(apps, apps.get_model("okrs", "Iniciativa"), ["responsavel"])


class Migration(migrations.Migration):
    dependencies = [
        ("contas", "0003_cadastro_unico"),
        ("okrs", "0004_nota_prioridade_e_inicio"),
    ]

    operations = [
        migrations.RunPython(trocar),
        migrations.AlterField(
            model_name="objetivo",
            name="owner",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="objetivos_como_owner",
                to=settings.AUTH_USER_MODEL,
                verbose_name="owner",
            ),
        ),
        migrations.AlterField(
            model_name="objetivo",
            name="sponsor",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="objetivos_como_sponsor",
                to=settings.AUTH_USER_MODEL,
                verbose_name="sponsor",
            ),
        ),
        migrations.AlterField(
            model_name="resultadochave",
            name="responsavel",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="krs_como_responsavel",
                to=settings.AUTH_USER_MODEL,
                verbose_name="responsável",
            ),
        ),
        migrations.AlterField(
            model_name="iniciativa",
            name="responsavel",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="iniciativas_como_responsavel",
                to=settings.AUTH_USER_MODEL,
                verbose_name="responsável",
            ),
        ),
    ]
