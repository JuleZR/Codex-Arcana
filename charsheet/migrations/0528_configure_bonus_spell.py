from django.db import migrations


def configure_bonus_spell(apps, schema_editor):
    database = schema_editor.connection.alias
    traits = apps.get_model("charsheet", "Trait").objects.using(database)
    trait = traits.filter(
        slug="adv_bonus_spell", trait_type="advantage",
    ).first()
    if trait is None:
        return
    traits.filter(pk=trait.pk).update(
        repeatable=True, allow_repeated_choice_targets=False,
        min_level=1, max_level=1, points_per_level=2, points_by_level="",
    )
    choices = apps.get_model("charsheet", "TraitChoiceDefinition")
    choice, _ = choices.objects.using(database).get_or_create(
        trait=trait, target_kind="spell", defaults={"name": "Zauber"},
    )
    effects = apps.get_model("charsheet", "TraitSemanticEffect")
    effects.objects.using(database).get_or_create(
        trait=trait, target_domain="spell_grant",
        target_choice_definition=choice,
        defaults={"operator": "flat_add", "value": "1"},
    )


class Migration(migrations.Migration):
    dependencies = [("charsheet", "0527_spell_grants")]
    operations = [
        migrations.RunPython(configure_bonus_spell, migrations.RunPython.noop),
    ]
