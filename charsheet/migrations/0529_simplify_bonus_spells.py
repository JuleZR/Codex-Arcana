from django.db import migrations, models


def check_spell_choices(apps, schema_editor):
    choices = apps.get_model("charsheet", "CharacterTraitChoice")
    if choices.objects.using(schema_editor.connection.alias).filter(
        selected_spell__isnull=False,
    ).exists():
        raise RuntimeError(
            "Gespeicherte Zauberauswahlen vor dem Entfernen der Spalte "
            "prüfen und übernehmen."
        )


class Migration(migrations.Migration):

    dependencies = [
        ("charsheet", "0528_configure_bonus_spell"),
    ]

    operations = [
        migrations.RunPython(check_spell_choices, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name="charactertraitchoice",
            name="selected_spell",
        ),
        migrations.AlterField(
            model_name="characterspell",
            name="source_kind",
            field=models.CharField(
                choices=[
                    ("bonus", "Zusatzzauber"),
                    ("arcane_free", "Arcane Free Choice"),
                    ("arcane_extra", "Arcane Extra Spell"),
                    ("arcane_bonus", "Arcane Bonus Spell"),
                    ("divine_granted", "Divine Granted"),
                    ("divine_arcane_granted", "Divine Arcane Granted"),
                    ("divine_extra", "Divine Extra Spell"),
                    ("divine_bonus", "Divine Bonus Spell"),
                    ("base", "Base Spell"),
                    ("manual", "Manual"),
                ],
                default="manual",
                max_length=30,
            ),
        ),
        migrations.AlterField(
            model_name="traitchoicedefinition",
            name="target_kind",
            field=models.CharField(
                choices=[
                    ("attribute", "Attribute"),
                    ("skill", "Skill"),
                    ("skill_category", "Skill Category"),
                    ("language", "Sprache"),
                    ("derived_stat", "Derived Stat"),
                    ("resource", "Resource"),
                    ("proficiency_group", "Proficiency Group"),
                    ("item", "Item"),
                    ("item_category", "Item Category"),
                    ("specialization", "Specialization"),
                    ("text", "Free Text"),
                    ("entity", "Other Entity"),
                ],
                help_text=(
                    "What kind of thing must be selected "
                    "for this trait decision."
                ),
                max_length=20,
            ),
        ),
    ]
