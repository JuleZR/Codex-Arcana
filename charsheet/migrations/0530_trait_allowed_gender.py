from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("charsheet", "0529_simplify_bonus_spells")]

    operations = [
        migrations.AddField(
            model_name="trait",
            name="allowed_gender",
            field=models.CharField(
                blank=True, default="", max_length=15,
                verbose_name="Erlaubtes Geschlecht",
                choices=[
                    ("", "Alle"), ("männlich", "Männlich"),
                    ("weiblich", "Weiblich"),
                ],
            ),
        ),
    ]
