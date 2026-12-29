from django.db import migrations, models


def split_urgency(apps, schema_editor):
    model = apps.get_model("charsheet", "DashboardAnnouncement")
    messages = model.objects.using(schema_editor.connection.alias)
    messages.filter(kind="warning").update(urgency="elevated")
    messages.filter(kind="critical").update(kind="warning", urgency="critical")


def merge_urgency(apps, schema_editor):
    model = apps.get_model("charsheet", "DashboardAnnouncement")
    messages = model.objects.using(schema_editor.connection.alias)
    messages.filter(urgency="critical").update(kind="critical")
    messages.filter(urgency__in=["high", "elevated"]).update(kind="warning")
    messages.exclude(kind__in=["critical", "warning"]).update(kind="update")


class Migration(migrations.Migration):

    dependencies = [
        ("charsheet", "0534_cp_label"),
    ]

    operations = [
        migrations.AddField(
            model_name="dashboardannouncement",
            name="urgency",
            field=models.CharField(
                choices=[
                    ("low", "Niedrig"),
                    ("normal", "Normal"),
                    ("elevated", "Erhöht"),
                    ("high", "Hoch"),
                    ("critical", "Kritisch"),
                ],
                default="normal",
                max_length=8,
            ),
        ),
        migrations.AlterField(
            model_name="dashboardannouncement",
            name="kind",
            field=models.CharField(
                choices=[
                    ("general", "Allgemeine Mitteilung"),
                    ("info", "Information"),
                    ("update", "Update"),
                    ("maintenance", "Wartungsarbeiten"),
                    ("warning", "Warnung"),
                    ("incident", "Störung"),
                    ("security", "Sicherheit"),
                    ("announcement", "Ankündigung"),
                ],
                max_length=16,
            ),
        ),
        migrations.RunPython(split_urgency, merge_urgency),
    ]
