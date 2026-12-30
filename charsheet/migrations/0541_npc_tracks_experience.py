from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("charsheet", "0540_npc_card"),
    ]

    operations = [
        migrations.AddField(
            model_name="character",
            name="npc_tracks_experience",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="charactercreationdraft",
            name="npc_tracks_experience",
            field=models.BooleanField(default=False),
        ),
    ]
