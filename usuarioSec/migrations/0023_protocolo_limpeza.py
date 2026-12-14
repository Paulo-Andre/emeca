from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("usuarioSec", "0022_inventario_retencao_wa")]
    operations = [
        migrations.AddField(
            model_name="limpezawhatsapp", name="protocolo",
            field=models.PositiveSmallIntegerField(default=1),
        ),
    ]
