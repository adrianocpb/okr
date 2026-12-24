"""O autor de check-ins e atualizações passa de Pessoa para Usuario."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

from apps.contas.unificacao import trocar_pessoas_por_usuarios


def trocar(apps, schema_editor):
    trocar_pessoas_por_usuarios(apps, apps.get_model("acompanhamento", "CheckIn"), ["autor_informado"])
    trocar_pessoas_por_usuarios(apps, apps.get_model("acompanhamento", "AtualizacaoIniciativa"), ["autor_informado"])


class Migration(migrations.Migration):
    dependencies = [
        ("acompanhamento", "0003_atualizacaoiniciativa_iniciativa_and_more"),
        ("contas", "0003_cadastro_unico"),
    ]

    operations = [
        migrations.RunPython(trocar),
        migrations.AlterField(
            model_name="checkin",
            name="autor_informado",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="checkins",
                to=settings.AUTH_USER_MODEL,
                verbose_name="autor informado",
            ),
        ),
        migrations.AlterField(
            model_name="atualizacaoiniciativa",
            name="autor_informado",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="atualizacoes_iniciativa",
                to=settings.AUTH_USER_MODEL,
                verbose_name="autor informado",
            ),
        ),
    ]
