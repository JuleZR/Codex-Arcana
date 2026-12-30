"""Shared presentation order for semantic-effect and modifier editors."""

from charsheet.constants import (
    ADDITIONAL_ARCANE_POWER,
    ARTIFACT_RANK,
    CP_BUDGET,
    MELEE_MANEUVERS,
    SCHOOL_ARCANE,
    SCHOOL_COMBAT,
    SCHOOL_DIVINE,
    STAT_SLUG_CHOICES,
    RELOAD_TIME_CHOICES,
    WEAPON_DAMAGE,
    WEAPON_DAMAGE_DICE,
    WEAPON_MANEUVER_DAMAGE,
    WEAPON_MASTERY_BONUS,
    WOUND_PENALTY_MOD,
    WOUND_STAGE,
    WOUND_STAGE_POSITION_CHOICES,
    WOUND_STAGE_POSITION_METADATA_KEY,
    WOUND_STAGE_TARGET_PREFIX,
)


SEMANTIC_EFFECT_AREA_GROUPS = (
    ("Text / Anzeige", ("text", "counter")),
    ("Eigenschaften & Zustände", (
        "attribute", "derived_stat", "attribute_cap", "defense",
        "wound_stage", WOUND_PENALTY_MOD, "resource", "trait",
    )),
    ("Geld", ("economy",)),
    ("Fertigkeiten", (
        "skill", "multi_skill", "skill_exclusion", "skill_category",
        "special_skill",
        "specialization", "proficiency_group", "language",
    )),
    ("Kampf & Waffen", (
        "combat", "damage_source", "attack_type_damage",
        "choice_attack_damage", "weapon", "weapon_range", "maneuver_attribute",
    )),
    ("Bewegung", ("movement", "creature_movement", "movement_exclusion")),
    ("Gegenstände", ("item", "item_category")),
    ("Auswahl & Zuweisung", (
        "choice_binding", "choice", "creature_card", "entity",
    )),
    ("Lernen & Progression", (
        "learning_slot", "school_level", "school_level_grant",
    )),
    ("Mächte & Spezialsysteme", (
        "bonus_spell",
        "spell_focus", "daemonic_power", "disallow_schools",
    )),
    ("Sonderform", ("experience_gain",)),
    ("Regeln & Sonderlogik", ("rule_flag",)),
)

EFFECT_AREA_ALIASES = {
    "none": "choice",
    "creature_attack": "combat",
    ARTIFACT_RANK: "resource",
    CP_BUDGET: "resource",
    ADDITIONAL_ARCANE_POWER: "derived_stat",
    "stat": "derived_stat",
    "category": "skill_category",
    "creature_special_skill": "special_skill",
    "damage": "combat",
    "creature_attack_type_damage": "attack_type_damage",
    "creature_attack_damage": "choice_attack_damage",
    "weapon_maneuver": "combat",
    **dict.fromkeys(dict(RELOAD_TIME_CHOICES), "combat"),
    WEAPON_DAMAGE: "combat",
    WEAPON_DAMAGE_DICE: "combat",
    WEAPON_MANEUVER_DAMAGE: "combat",
    WEAPON_MASTERY_BONUS: "combat",
}


def school_level_target_choices(*, include_unlearned=False):
    """Shared school targets for workshop selectors and effect labels."""
    from charsheet.models import School, SchoolType

    collective_labels = {
        SCHOOL_ARCANE: "Arkane Schulen",
        SCHOOL_DIVINE: "Klerikale Schulen",
        SCHOOL_COMBAT: "Kampfschulen",
    }
    prefix = "" if include_unlearned else "erlernte "
    return [
        ("*", "Alle Schulen" if include_unlearned else "erlernte Schulen"),
        *[
            (
                f"type:{school_type.pk}",
                prefix + collective_labels.get(
                    school_type.slug, school_type.name,
                ),
            )
            for school_type in SchoolType.objects.order_by("name")
        ],
        *[
            (str(school.pk), school.name)
            for school in School.objects.order_by("name")
        ],
    ]


def semantic_effect_area_optgroups(area_choices):
    """Group supplied choices, preserving their stored values and labels."""
    choices = list(area_choices or ())
    blanks = [(value, label) for value, label in choices if value == ""]
    return blanks + [
        (name, grouped)
        for name, areas in SEMANTIC_EFFECT_AREA_GROUPS
        if (grouped := [
            (value, label)
            for area in areas for value, label in choices
            if EFFECT_AREA_ALIASES.get(value, value) == area
        ])
    ]


def is_combat_stat(key):
    return key in {
        MELEE_MANEUVERS, WEAPON_DAMAGE, WEAPON_DAMAGE_DICE,
        WEAPON_MANEUVER_DAMAGE, WEAPON_MASTERY_BONUS,
    } or str(key).startswith("dmg_")


def semantic_stat_choices(choices=STAT_SLUG_CHOICES, *, combat=False):
    """Keep generic wound stages out of every new target selection."""
    return [
        (key, label) for key, label in choices
        if key not in {WOUND_STAGE, WOUND_PENALTY_MOD}
        and is_combat_stat(key) == combat
    ]


def semantic_stat_optgroups(choices):
    """Group concrete stat keys using the same domain order as effect areas."""
    choices = list(choices or ())
    targets = {
        "derived_stat": semantic_stat_choices(choices),
        "combat": semantic_stat_choices(choices, combat=True),
    }
    return [
        (name, targets[area])
        for name, areas in SEMANTIC_EFFECT_AREA_GROUPS
        for area in areas if area in targets and targets[area]
    ]


def wound_stage_position(target_key, metadata=None):
    """Read positional and legacy wound effects without changing saved data."""
    key = str(target_key or "")
    if key != WOUND_STAGE and not key.startswith(WOUND_STAGE_TARGET_PREFIX):
        return ""
    encoded = key[len(WOUND_STAGE_TARGET_PREFIX):]
    position = (
        encoded if key.startswith(WOUND_STAGE_TARGET_PREFIX)
        else (metadata or {}).get(WOUND_STAGE_POSITION_METADATA_KEY)
    ) or "unverletzt"
    return position if position in dict(WOUND_STAGE_POSITION_CHOICES) else ""
