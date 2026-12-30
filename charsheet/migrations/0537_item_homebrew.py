from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("charsheet", "0536_cp_purchase_origin")]

    operations = [
        migrations.AddField(
            model_name="item",
            name="homebrew",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="characteritem",
            name="homebrew_override",
            field=models.BooleanField(blank=True, null=True),
        ),
    ]
