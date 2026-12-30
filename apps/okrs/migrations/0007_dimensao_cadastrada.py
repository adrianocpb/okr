"""A dimensão do KR deixa de ser uma lista fixa e passa a apontar para o cadastro."""

import django.db.models.deletion
from django.db import migrations, models


def ligar_ao_cadastro(apps, schema_editor):
    ResultadoChave = apps.get_model("okrs", "ResultadoChave")
    for dimensao in apps.get_model("cadastros", "Dimensao").objects.all():
        # As opções antigas eram iguais à chave das dimensões iniciais.
        ResultadoChave.objects.filter(dimensao_antiga=dimensao.chave_nome).update(dimensao=dimensao)
    if ResultadoChave.objects.exclude(dimensao_antiga="").filter(dimensao=None).exists():
        raise RuntimeError("Há KRs com uma dimensão que não está no cadastro.")


class Migration(migrations.Migration):
    dependencies = [
        ("cadastros", "0007_dimensao"),
        ("okrs", "0006_area_e_dimensao"),
    ]

    operations = [
        migrations.RenameField("resultadochave", "dimensao", "dimensao_antiga"),
        migrations.AddField(
            model_name="resultadochave",
            name="dimensao",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="krs",
                to="cadastros.dimensao",
                verbose_name="dimensão",
            ),
        ),
        migrations.RunPython(ligar_ao_cadastro),
        migrations.RemoveField("resultadochave", "dimensao_antiga"),
    ]
