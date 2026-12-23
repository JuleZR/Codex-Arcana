"""Combat-, fame-, and wound-related CharacterEngine methods."""

from __future__ import annotations

from charsheet.constants import (
    ARCANE_POWER,
    CAN_ACT_WHILE_OUT_OF_ACTION,
    COMA_IGNORE,
    ATTR_GE,
    ATTR_INT,
    ATTR_KON,
    ATTR_ST,
    ATTR_WA,
    ATTR_WILL,
    DEFENSE_GW,
    DEFENSE_SR,
    DEFENSE_VW,
    INITIATIVE,
    POTENTIAL,
    WOUND_PENALTY_MOD,
    WOUND_PENALTY_IGNORE,
    WOUND_STAGE_DEFINITIONS,
)


def fame_total(engine) -> int:
    """Return the combined fame-related score used by scaling rules."""
    personal_score = (
        max(
            0, int(engine.character.personal_fame_point)
            + int(engine.resolve_resource("personal_fame_point")),
        )
        + engine.auto_school_fame_points()
        + engine.auto_lesson_fame_points()
        + max(
            0, int(engine.character.personal_fame_rank)
            + int(engine.resolve_resource("personal_fame_rank")),
        )
    )
    return (
        max(
            0,
            personal_score
            - int(engine.character.artefact_rank)
            - int(engine.character.sacrifice_rank),
        )
        + engine.character.sacrifice_rank
        + engine.artifact_rank()
    )


def auto_school_fame_points(engine) -> int:
    """Return the automatic fame points granted by learned school levels."""
    return sum(
        max(0, int(entry.level)) for entry in engine._school_entries.values()
    )


def auto_lesson_fame_points(engine) -> int:
    """Return the automatic fame point granted by each learned lesson."""
    return engine.character.learned_lessons.count()


def calculate_initiative(engine, context=None) -> int:
    """Calculate the character's initiative value."""
    contributions = engine.modifier_engine.resolve_calculation_contributions(
        "derived_stat", INITIATIVE,
        {ATTR_WA: engine.attribute_modifier(ATTR_WA)}, context=context,
    )
    return (
        contributions[ATTR_WA]
        + engine.current_wound_penalty()
        + engine._resolve_stat_modifiers(INITIATIVE)
        + engine.load_penalty()
        + engine.carry_penalty("initiative")
    )


def calculate_arcane_power(engine, context=None) -> int:
    """Calculate the character's arcane power value."""
    from charsheet.advanced_specializations import arcane_power_bonus
    from charsheet.career_paths import (
        arcane_power_bonus as career_arcane_power_bonus,
    )

    willpower = engine.attributes().get(ATTR_WILL, 0)
    school_levels = sum(
        entry.level for entry in engine._school_entries.values()
    )
    lesson_levels = engine.character.learned_lessons.count()
    advanced_runes = (
        sum(
            1 for entry in engine._weapon_mastery_arcana_entries
            if entry.paid_ep and entry.kind == "rune"
        )
        if engine._weapon_master_school_entry
        and engine._weapon_master_school_entry.level == 10
        else 0
    )
    contributions = engine.modifier_engine.resolve_calculation_contributions(
        "derived_stat", ARCANE_POWER, {ATTR_WILL: willpower},
        context=context,
    )
    return (
        contributions[ATTR_WILL] + school_levels + lesson_levels
        + advanced_runes
        + arcane_power_bonus(engine.character)
        + career_arcane_power_bonus(engine.character)
        + engine._resolve_stat_modifiers(ARCANE_POWER)
    )


def calculate_potential(engine, context=None) -> int:
    """Calculate the character's potential value."""
    willpower = engine.attributes().get(ATTR_WILL, 0)
    contributions = engine.modifier_engine.resolve_calculation_contributions(
        "derived_stat", POTENTIAL, {ATTR_WILL: willpower // 2},
        context=context,
    )
    return contributions[ATTR_WILL] + engine._resolve_stat_modifiers(POTENTIAL)


def wound_thresholds(engine) -> dict[int, tuple[str, int]]:
    """Build the character's ordered wound-stage thresholds."""
    constitution = engine.attributes().get(ATTR_KON, 0)
    wound_effects = engine.modifier_engine.resolve_wound_stage_effects()
    legacy_stages = int(wound_effects["legacy"])
    positional_additions = dict(wound_effects["positions"])

    base_stages = [
        (key, label, penalty)
        for key, label, penalty in WOUND_STAGE_DEFINITIONS
    ]

    # Legacy +Wundstufe adds a neutral stage before Angeschlagen.
    # Negative legacy values shorten the base track from the end.
    if legacy_stages < 0:
        base_stages = base_stages[: max(0, len(base_stages) + legacy_stages)]

    pre_angeschlagen_count = max(0, legacy_stages) + max(
        0,
        int(positional_additions.get("unverletzt", 0) or 0),
    )

    expanded_sequence: list[tuple[str, int]] = [
        ("Unverletzt", 0)
        for _index in range(pre_angeschlagen_count)
    ]

    for stage_key, stage_name, penalty in base_stages:
        expanded_sequence.append((stage_name, penalty))
        extra_count = max(0, int(positional_additions.get(stage_key, 0) or 0))
        expanded_sequence.extend(
            (stage_name, penalty)
            for _index in range(extra_count)
        )

    return {
        index * constitution: (stage_name, penalty)
        for index, (stage_name, penalty) in enumerate(
            expanded_sequence, start=1,
        )
    }


def calculate_defense(
    engine, mod1: str, mod2: str, slug: str, context=None,
) -> int:
    """Resolve one defense value from two attributes and stat modifiers."""
    contributions = engine.modifier_engine.resolve_calculation_contributions(
        "derived_stat", slug,
        {
            mod1: engine.attribute_modifier(mod1),
            mod2: engine.attribute_modifier(mod2),
        }, context=context,
    )
    return (
        14
        + sum(contributions.values())
        + engine._resolve_stat_modifiers(slug)
    )


def vw(engine, context=None) -> int:
    """Return the avoidance defense."""
    return (
        engine.calculate_defense(ATTR_GE, ATTR_WA, DEFENSE_VW, context=context)
        + engine.size_modifier()
    )


def gw(engine, context=None) -> int:
    """Return the mental resistance defense."""
    return engine.calculate_defense(
        ATTR_INT, ATTR_WILL, DEFENSE_GW, context=context,
    )


def sr(engine, context=None) -> int:
    """Return the physical resistance defense."""
    return engine.calculate_defense(
        ATTR_ST, ATTR_KON, DEFENSE_SR, context=context,
    )


def current_wound_stage(engine) -> tuple[str, int | None]:
    """Return the current wound stage and its raw penalty.

    Wound thresholds are inclusive upper bounds. A character enters the next
    wound stage only after exceeding the current stage's threshold.
    """
    wound_dict = engine.wound_thresholds()
    threshold_numbers = sorted(wound_dict.keys())
    if not threshold_numbers:
        return ("-", None)

    damage = int(engine.character.current_damage or 0)
    if damage <= 0:
        return ("-", None)
    if damage > threshold_numbers[-1]:
        return ("Tod", 0)

    for threshold in threshold_numbers:
        if damage <= threshold:
            stage_name, penalty = wound_dict[threshold]
            return (stage_name, penalty)

    return ("Tod", 0)


def modified_wound_penalty(stage, penalty, modifier):
    """Wound relief can cancel a penalty but cannot grant a bonus."""
    if stage in {"Ausser Gefecht", "Außer Gefecht", "Koma", "Tod"}:
        return penalty
    return min(0, penalty + modifier)


def current_wound_penalty(engine) -> int:
    """Return the effective wound penalty after ignore effects."""
    if engine.is_wound_penalty_ignored():
        return 0
    return current_wound_penalty_raw(engine)


def current_wound_penalty_raw(engine) -> int:
    """Return the raw wound penalty without ignore effects."""
    stage, penalty = engine.current_wound_stage()
    if penalty is None:
        return 0
    return modified_wound_penalty(
        stage, penalty, engine._resolve_stat_modifiers(WOUND_PENALTY_MOD),
    )


def is_wound_penalty_ignored(engine) -> bool:
    """Return whether wound penalties are currently ignored."""
    return bool(engine.resolve_flags().get(WOUND_PENALTY_IGNORE, False))


def can_act_while_out_of_action(engine) -> bool:
    """Return whether the out-of-action stage still permits acting."""
    return bool(engine.resolve_flags().get(CAN_ACT_WHILE_OUT_OF_ACTION, False))


def is_wound_incapacitated(engine, wound_stage: str | None = None) -> bool:
    """Resolve wound incapacitation while keeping coma unconditional."""
    stage = (
        wound_stage if wound_stage is not None
        else engine.current_wound_stage()[0]
    )
    if stage == "Koma":
        return not bool(engine.resolve_flags().get(COMA_IGNORE, False))
    if stage in {"Ausser Gefecht", "Außer Gefecht"}:
        return not engine.can_act_while_out_of_action()
    return False
