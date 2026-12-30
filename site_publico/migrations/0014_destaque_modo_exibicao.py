from django.db import migrations, models


def marcar_banners_completos(apps, schema_editor):
    DestaqueHome = apps.get_model("site_publico", "DestaqueHome")
    DestaqueHome.objects.filter(
        titulo__in=["Orgulho de ser Nota 10", "Juntos, cuidamos e acolhemos"]
    ).update(modo_exibicao="BANNER_COMPLETO")


def restaurar_modo_imagem_texto(apps, schema_editor):
    DestaqueHome = apps.get_model("site_publico", "DestaqueHome")
    DestaqueHome.objects.filter(
        titulo__in=["Orgulho de ser Nota 10", "Juntos, cuidamos e acolhemos"]
    ).update(modo_exibicao="IMAGEM_TEXTO")


class Migration(migrations.Migration):
    dependencies = [("site_publico", "0013_alunoboletim_declaracao")]

    operations = [
        migrations.AddField(
            model_name="destaquehome",
            name="modo_exibicao",
            field=models.CharField(
                choices=[
                    ("IMAGEM_TEXTO", "Imagem com texto"),
                    ("BANNER_COMPLETO", "Banner completo"),
                ],
                default="IMAGEM_TEXTO",
                max_length=20,
                verbose_name="Modo de exibição",
            ),
        ),
        migrations.RunPython(
            marcar_banners_completos,
            restaurar_modo_imagem_texto,
        ),
    ]
