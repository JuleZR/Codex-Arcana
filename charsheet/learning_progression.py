"""Shared helpers for progression-oriented learning panel data."""

from __future__ import annotations

import json
from collections import OrderedDict

from django.db.models import Prefetch, Q

from charsheet.constants import (
    RESOURCE_KEY_CHOICES,
    is_allowed_trait_attribute_choice,
)
from charsheet.models import (
    Attribute,
    CharacterDaemonicPower,
    CharacterCreatureTraitChoice,
    CharacterRaceChoice,
    CharacterSkill,
    CharacterSpecializationChoice,
    CharacterTechniqueChoice,
    CharacterTrait,
    CharacterTraitChoice,
    Item,
    DaemonicPower,
    Rune,
    Skill,
    SkillCategory,
    Spell,
    Specialization,
    Technique,
    TraitChoiceDefinition,
    WeaponType,
)

WEAPON_MASTERY_EXCLUDED_ITEM_NAMES = {
    "Bissattacke",
    "Schwanz",
}


def weapon_mastery_weapon_type_definitions() -> list[dict[str, str]]:
    """Return weapon types used by weapon and shield definitions."""
    weapon_types = (
        WeaponType.objects.filter(
            Q(
                weapon_stats__item__item_type__in=Item.weapon_item_type_values(),
            ) | Q(
                ranged_weapon_stats__item__item_type__in=(
                    Item.weapon_item_type_values()
                ),
            ) | Q(
                shield_stats__item__item_type__in=(
                    Item.shield_stats_item_type_values()
                ),
            ),
        )
        .exclude(weapon_stats__item__name__in=WEAPON_MASTERY_EXCLUDED_ITEM_NAMES)
        .distinct()
        .order_by("sort_order", "name")
    )
    return [
        {
            "value": str(weapon_type.slug),
            "label": str(weapon_type.name),
        }
        for weapon_type in weapon_types
    ]


CHOICE_FIELD_PREFIX_BY_KIND = {
    "combined": "learn_choice_target",
    TraitChoiceDefinition.TargetKind.ATTRIBUTE: "learn_choice_attribute",
    TraitChoiceDefinition.TargetKind.RESOURCE: "learn_choice_resource",
    Technique.ChoiceTargetKind.SKILL: "learn_choice_skill",
    Technique.ChoiceTargetKind.SKILL_CATEGORY: "learn_choice_skill_category",
    Technique.ChoiceTargetKind.ITEM: "learn_choice_item",
    Technique.ChoiceTargetKind.ITEM_CATEGORY: "learn_choice_item_category",
    Technique.ChoiceTargetKind.SPECIALIZATION: "learn_choice_specialization",
    Technique.ChoiceTargetKind.TEXT: "learn_choice_text",
}

CHOICE_KIND_LABELS = {
    TraitChoiceDefinition.TargetKind.ATTRIBUTE: "Attribut",
    TraitChoiceDefinition.TargetKind.RESOURCE: "Ressource",
    Technique.ChoiceTargetKind.SKILL: "Fertigkeit",
    Technique.ChoiceTargetKind.SKILL_CATEGORY: "Fertigkeitskategorie",
    Technique.ChoiceTargetKind.ITEM: "Gegenstand",
    Technique.ChoiceTargetKind.ITEM_CATEGORY: "Gegenstandskategorie",
    Technique.ChoiceTargetKind.SPECIALIZATION: "Spezialisierung",
    Technique.ChoiceTargetKind.TEXT: "Freitext",
    Technique.ChoiceTargetKind.ENTITY: "Andere Entitaet",
}


def choice_field_name(target_kind: str, technique_id: int, definition_id: int | None = None) -> str:
    """Return the POST field name for one technique-choice target."""
    prefix = CHOICE_FIELD_PREFIX_BY_KIND.get(target_kind)
    if not prefix:
        return ""
    suffix = str(definition_id) if definition_id is not None else "legacy"
    return f"{prefix}_{technique_id}_{suffix}"


def race_choice_field_name(target_kind: str, definition_id: int) -> str:
    """Return the POST field name for one race-choice target."""
    prefix = CHOICE_FIELD_PREFIX_BY_KIND.get(target_kind)
    if not prefix:
        return ""
    return f"{prefix}_race_{definition_id}"


def trait_purchases_as_ranks(trait):
    """Identical single-rank purchases share one learning card."""
    return (
        trait.repeatable and trait.min_level == trait.effective_max_level == 1
        and not trait.has_specification
        and not any(
            choice.is_active
            and choice.target_kind in TraitChoiceDefinition.TargetKind.values
            for choice in trait.choice_definitions.all()
        )
    )


def trait_choice_field_name(target_kind: str, trait_id: int, definition_id: int) -> str:
    """Return the POST field name for one trait-choice target."""
    prefix = (
        "learn_choice_entity" if target_kind == "entity"
        else CHOICE_FIELD_PREFIX_BY_KIND.get(target_kind)
    )
    if not prefix:
        return ""
    return f"{prefix}_trait_{trait_id}_{definition_id}"


def _build_decision_option(
    *,
    option_id: str,
    label: str,
    submit_name: str,
    submit_value: str,
    grade: int | None = None,
    meta: str = "",
    description: str = "",
    badge: str = "",
    facts: list[dict[str, str]] | None = None,
    specification_submit_name: str = "",
    specification_max_length: int = 25,
    specification_label: str = "Spezifikation",
) -> dict[str, object]:
    """Return one serialized option for the choice modal payload."""
    return {
        "id": str(option_id),
        "label": label,
        "grade": "" if grade is None else str(int(grade)),
        "meta": meta,
        "badge": badge,
        "facts": facts or [],
        "description": description,
        "submit_name": submit_name,
        "submit_value": submit_value,
        "specification_submit_name": specification_submit_name,
        "specification_max_length": specification_max_length,
        "specification_label": specification_label,
    }


def _build_pending_decision(
    *,
    decision_id: str,
    kind: str,
    title: str,
    summary: str,
    prompt: str,
    description: str = "",
    input_type: str = "options",
    options: list[dict[str, str]] | None = None,
    text_submit_name: str = "",
    text_placeholder: str = "",
    supported: bool = True,
    selection_group_id: str = "",
    grade_filter_options: list[int] | None = None,
) -> dict[str, object]:
    """Return one structured pending decision for the learning modal flow."""
    return {
        "decision_id": decision_id,
        "kind": kind,
        "title": title,
        "summary": summary,
        "description": description,
        "prompt": prompt,
        "input_type": input_type,
        "options": options or [],
        "text_submit_name": text_submit_name,
        "text_placeholder": text_placeholder,
        "supported": supported,
        "selection_group_id": selection_group_id,
        "grade_filter_options": grade_filter_options or [],
    }


def _spell_within_current_level(spell: Spell, *, school_levels: dict[int, int], aspect_levels: dict[int, int]) -> bool:
    """Return whether a spell is legal for the character's current learned magic level."""
    if spell.school_id:
        return int(spell.grade) <= int(school_levels.get(spell.school_id, 0))
    if spell.aspect_id:
        return int(spell.grade) <= int(aspect_levels.get(spell.aspect_id, 0))
    return True


def _spell_unit_label(unit_display: str, number: int) -> str:
    plural_map = {
        "Aktion": "Aktionen",
        "Minute": "Minuten",
        "Stunde": "Stunden",
        "Nacht": "Nächte",
        "Person": "Personen",
        "Tag": "Tage",
        "Woche": "Wochen",
        "Jahr": "Jahre",
        "Runde": "Runden",
    }
    if number != 1 and unit_display in plural_map:
        return plural_map[unit_display]
    return unit_display


def _spell_cost_facts(spell: Spell) -> str:
    kp_cost_label = str(spell.kp_cost_label or "").strip()
    ep_cost_label = str(spell.ep_cost_label or "").strip()
    parts = [f"{int(spell.kp_cost)} KP{kp_cost_label}"]
    if spell.ep_cost:
        parts.append(f"oder {int(spell.ep_cost)} EP{ep_cost_label}")
    if spell.extra_cost_type == getattr(Spell.ExtraCostType, "WOUND_GRADE", "") and spell.extra_cost_value:
        amount = int(spell.extra_cost_value)
        parts.append(f"und {amount} {'Wundgrad' if amount == 1 else 'Wundgrade'}")
    elif spell.extra_cost_type == getattr(Spell.ExtraCostType, "SPECIAL", ""):
        parts.append(f"und {Spell.ExtraCostType.SPECIAL.label}")
    return " ".join(parts)


def _spell_cast_time_facts(spell: Spell) -> str:
    parts: list[str] = []
    if spell.cast_time_number is not None and spell.cast_time_unit:
        unit = Spell.CastTimeUnit(spell.cast_time_unit).label
        parts.append(f"{spell.cast_time_number} {_spell_unit_label(unit, int(spell.cast_time_number))}")
    if spell.cast_time2_number is not None and spell.cast_time2_unit:
        unit = Spell.CastTimeUnit(spell.cast_time2_unit).label
        parts.append(f"{spell.cast_time2_number} {_spell_unit_label(unit, int(spell.cast_time2_number))}")
    return " oder ".join(parts) or str(spell.cast_time or "").strip() or "-"


def _spell_range_facts(spell: Spell) -> str:
    range_text = str(spell.range_text or "").strip()
    if spell.range_number is not None and spell.range_unit:
        unit = Spell.RangeUnit(spell.range_unit).label
        label = f"{spell.range_number} {_spell_unit_label(unit, int(spell.range_number))}"
        return f"{label} {range_text}" if range_text else label
    if spell.range_unit:
        label = Spell.RangeUnit(spell.range_unit).label
        return f"{label} {range_text}" if range_text else label
    return range_text or "-"


def _spell_duration_facts(spell: Spell) -> str:
    def _part(number, unit_key) -> str:
        if unit_key in ("sofort", "permanent", "Szene", "Konzentration"):
            return Spell.DurationUnit(unit_key).label
        if number is not None and unit_key:
            unit = Spell.DurationUnit(unit_key).label
            return f"{number} {_spell_unit_label(unit, int(number))}"
        return ""

    parts = [part for part in [
        _part(spell.duration_number, spell.duration_unit) or str(spell.duration_text or "").strip(),
        _part(spell.duration2_number, spell.duration2_unit) or str(spell.duration2_text or "").strip(),
    ] if part]
    return " oder ".join(parts) or "-"


def _spell_choice_facts(spell: Spell) -> list[dict[str, str]]:
    grade_label = f"{int(spell.grade)} + Stufe" if spell.grade_adds_level else str(int(spell.grade))
    mw_label = "-" if spell.mw is None else str(int(spell.mw))
    resistance_label = str(spell.resistance_value or "-").strip() or "-"
    return [
        {"label": "Grad", "value": grade_label},
        {"label": "MW/RW", "value": f"{mw_label}/{resistance_label}"},
        {"label": "Kosten", "value": _spell_cost_facts(spell)},
        {"label": "Zeitaufwand", "value": _spell_cast_time_facts(spell)},
        {"label": "Reichweite", "value": _spell_range_facts(spell)},
        {"label": "Wirkungsdauer", "value": _spell_duration_facts(spell)},
    ]


def _spell_grade_filter_options(spells: list[Spell]) -> list[int]:
    return sorted({int(spell.grade) for spell in spells if getattr(spell, "grade", None) is not None})


def _safe_image_url(image) -> str:
    if not image:
        return ""
    try:
        return str(image.url or "")
    except ValueError:
        return ""


def _spell_owner_symbol_data(spell: Spell) -> dict[str, str]:
    if spell.school_id:
        return {
            "owner_symbol": str(getattr(spell.school, "panel_symbol", "") or "").strip() or "*",
            "owner_symbol_image_url": _safe_image_url(getattr(spell.school, "symbol_image", None)),
        }
    if spell.aspect_id:
        return {
            "owner_symbol": str(spell.aspect.name or "?").strip()[:1] or "*",
            "owner_symbol_image_url": _safe_image_url(getattr(spell.aspect, "aspect_image", None)),
        }
    return {"owner_symbol": "*", "owner_symbol_image_url": ""}


def _current_school_grade_filter_options(current_level: int) -> list[int]:
    current_level = int(current_level or 0)
    if current_level <= 0:
        return []
    return list(range(1, current_level + 1))


def build_learning_magic_groups(
    character, *, magic_engine=None, synchronize: bool = True,
    group_by_spell_grade: bool = False,
) -> list[dict[str, object]]:
    """Build spell and aspect learning rows for the unified learning menu."""
    engine = magic_engine or character.get_magic_engine(refresh=True)
    if synchronize:
        engine.sync_character_magic()

    groups: OrderedDict[str, list[dict[str, object]]] = OrderedDict()

    for group in engine.get_spell_learning_options():
        group_rows: list[dict[str, object]] = []
        for row in group["rows"]:
            spell_id = int(row["spell_id"])
            granted_level = int(row.get("granted_level", 0))
            school_id = int(row.get("filter_source_key", "school:0").split(":")[-1]) if granted_level else 0
            cart_key = f"free:{school_id}:{granted_level}:{spell_id}" if granted_level else f"paid:{spell_id}"
            input_name = (
                f"learn_arcane_free_spell_{school_id}_{granted_level}_{spell_id}"
                if granted_level else (
                    f"learn_arcane_extra_spell_{spell_id}"
                    if str(row.get("filter_source_key", "")).startswith("school:")
                    else f"learn_magic_spell_{spell_id}"
                )
            )
            group_rows.append(
                {
                    **row,
                    "kind": "magic_spell",
                    "cart_key": cart_key,
                    "input_name": input_name,
                    "source_label": (
                        f"Kostenloser Zauber – Stufe {granted_level}" if granted_level
                        else "Arkaner Zusatzzauber" if str(row.get("filter_source_key", "")).startswith("school:")
                        else "Göttlicher Zusatzzauber"
                    ),
                    "slot_cost": row.get("slot_cost", 1),
                    "cost_label": f"{row['learning_cost']} EP" if "learning_cost" in row else "1 Slot",
                }
            )
        if group_rows:
            groups[group["name"]] = group_rows

    remaining = engine.remaining_bonus_spells()
    if remaining:
        for spell in engine.bonus_spell_options():
            owner = spell.school or spell.aspect
            kind = "school" if spell.school_id else "aspect"
            groups.setdefault("Zusatzzauber", []).append({
                "kind": "magic_spell",
                "spell_id": spell.pk,
                "name": spell.name,
                "owner_name": owner.name,
                **_spell_owner_symbol_data(spell),
                "filter_source_key": f"{kind}:{owner.pk}",
                "filter_source_name": owner.name,
                "slot_source_key": "bonus",
                "slot_source_name": "Zusatzzauber",
                "slot_source_remaining": remaining,
                "slot_source_cost": 1,
                "slot_cost": 0,
                "learning_cost": 0,
                "cost_label": "Frei",
                "grade": spell.grade,
                "grade_label": str(spell.grade),
                "description": spell.description,
                "search_tokens": (
                    f"{spell.name} {owner.name} Grad {spell.grade} "
                    "Zusatzzauber"
                ).casefold(),
                "cart_key": f"bonus:{spell.pk}",
                "input_name": f"learn_bonus_spell_{spell.pk}",
                "source_label": "Zusatzzauber",
            })

    grant_rows = list(engine.get_divine_arcane_spell_choices())
    grant_remaining_by_entity = {
        int(row["entity_id"]): sum(1 for other in grant_rows if int(other["entity_id"]) == int(row["entity_id"]))
        for row in grant_rows
    }
    for grant_row in grant_rows:
        group_name = f"{grant_row['school_name']} | Arkane Gabe"
        rows = groups.setdefault(group_name, [])
        slot_source_key = f"divine-arcane:{grant_row['entity_id']}"
        source_remaining = int(grant_remaining_by_entity.get(int(grant_row["entity_id"]), 0))
        for spell in grant_row["options"]:
            rows.append(
                {
                    "kind": "magic_spell",
                    "spell_id": spell.id,
                    "name": spell.name,
                    "owner_name": spell.school.name,
                    **_spell_owner_symbol_data(spell),
                    "filter_source_key": f"school:{spell.school_id}",
                    "filter_source_name": spell.school.name,
                    "slot_source_key": slot_source_key,
                    "slot_source_name": f"{grant_row['school_name']} Arkane Gabe",
                    "slot_source_remaining": source_remaining,
                    "slot_source_cost": 1,
                    "grade": int(spell.grade),
                    "grade_label": f"{int(spell.grade)} + Stufe" if spell.grade_adds_level else str(int(spell.grade)),
                    "description": (spell.description or "").replace("\r\n", "\n").replace("\r", "\n"),
                    "search_tokens": (
                        f"{spell.name.lower()} {spell.school.name.lower()} grad {int(spell.grade)} "
                        f"zauber arkane gabe {grant_row['entity_name'].lower()}"
                    ),
                    "cart_key": f"divine-arcane:{grant_row['granted_level']}:{spell.id}",
                    "input_name": f"learn_divine_arcane_spell_{grant_row['granted_level']}_{spell.id}",
                    "source_label": f"Arkane Gabe Grad {int(grant_row['granted_level'])}",
                    "slot_cost": 0,
                    "cost_label": "Frei",
                }
            )

    bonus_aspects = engine.get_available_bonus_aspects()
    existing_bonus_aspects = list(
        character.aspect_entries.filter(is_bonus_aspect=True)
        .select_related("aspect")
        .order_by("aspect__name", "id")
    )
    for entry in existing_bonus_aspects:
        school_level = int(bonus_aspects.get("school_level", 0) or 0)
        remaining_levels = max(0, school_level - int(entry.level))
        groups.setdefault("Aspekte", []).append(
            {
                "kind": "magic_aspect",
                "aspect_id": entry.aspect_id,
                "name": entry.aspect.name,
                "base_level": int(entry.level),
                "max_level": school_level,
                "remaining_levels": remaining_levels,
                "cost_per_level": 4,
                "description": (entry.aspect.description or "").replace("\r\n", "\n").replace("\r", "\n"),
                "search_tokens": f"{entry.aspect.name.lower()} aspekt klerikal magie bonus gekauft",
            }
        )
    for aspect in bonus_aspects["options"]:
        groups.setdefault("Aspekte", []).append(
            {
                "kind": "magic_aspect",
                "aspect_id": aspect.id,
                "name": aspect.name,
                "base_level": 0,
                "max_level": int(bonus_aspects["school_level"]),
                "remaining_levels": int(bonus_aspects["school_level"]),
                "cost_per_level": 4,
                "description": (aspect.description or "").replace("\r\n", "\n").replace("\r", "\n"),
                "search_tokens": f"{aspect.name.lower()} aspekt klerikal magie",
            }
        )

    if group_by_spell_grade:
        display_groups: OrderedDict[str, list[dict]] = OrderedDict()
        display_spells = {}
        for name, rows in groups.items():
            for row in rows:
                if not str(row.get("cart_key", "")).startswith(("free:", "paid:")) or not str(
                    row.get("filter_source_key", "")
                ).startswith("school:"):
                    display_groups.setdefault(name, []).append(row)
                    continue
                spell_id = int(row["spell_id"])
                if spell_id not in display_spells:
                    display_row = {**row, "free_sources": []}
                    display_spells[spell_id] = display_row
                    display_name = str(row["filter_source_name"])
                    display_groups.setdefault(display_name, []).append(display_row)
                if row.get("granted_level"):
                    display_spells[spell_id]["free_sources"].append({
                        "key": row["slot_source_key"],
                        "name": row["slot_source_name"],
                        "remaining": row["slot_source_remaining"],
                        "input_name": row["input_name"],
                        "label": row["source_label"],
                    })
        for row in display_spells.values():
            row["free_sources_json"] = json.dumps(row.pop("free_sources"))
        groups = display_groups

    spell_groups = [
        {
            "name": name,
            "rows": sorted(rows, key=lambda row: (
                int(row.get("grade", 0)), str(row["name"]).casefold(),
            )),
        }
        for name, rows in groups.items() if rows
    ]
    return sorted(spell_groups, key=lambda group: (
        0 if group_by_spell_grade else min(
            int(row.get("granted_level", 1000)) for row in group["rows"]
        ),
        str(group["name"]).casefold(),
    ))


def _saved_choice_decisions(character):
    """Expose persisted targets without adding an unsupported replacement action."""
    decisions = []
    sources = (
        ("technique", CharacterTechniqueChoice.objects.filter(
            character=character,
        ).select_related("technique", "definition")),
        ("race", CharacterRaceChoice.objects.filter(
            character=character, definition__race=character.race,
        ).select_related("definition", "definition__race")),
        ("specialization", CharacterSpecializationChoice.objects.filter(
            character_specialization__character=character,
        ).select_related(
            "definition", "character_specialization__specialization",
            "selected_character_skill__skill",
        )),
        ("trait", CharacterTraitChoice.objects.filter(
            character_trait__owner=character,
        ).select_related("definition", "character_trait__trait")),
        ("creature", CharacterCreatureTraitChoice.objects.filter(
            character_creature_trait__creature__owner=character,
            character_creature_trait__creature__active=True,
            character_creature_trait__active=True,
        ).select_related(
            "definition", "character_creature_trait__trait",
        )),
    )
    for scope, choices in sources:
        for choice in choices.order_by("pk"):
            if scope == "technique":
                source = choice.technique
            elif scope == "race":
                source = choice.definition.race
            elif scope == "specialization":
                source = choice.character_specialization.specialization
            elif scope == "creature":
                source = choice.character_creature_trait.trait
            else:
                source = choice.character_trait.trait
            decisions.append({
                "decision_id": f"saved-{scope}-{choice.pk}",
                "title": str(source.name),
                "summary": choice.selected_target_display(),
                "description": (
                    choice.definition.description if choice.definition else ""
                ),
            })

    # These decisions are stored as progression entries rather than generic
    # Choice records. Keep them in the history after their open offer disappears.
    for entry in character.selected_school_paths.select_related("school", "path"):
        decisions.append({
            "decision_id": f"saved-school-path-{entry.pk}",
            "title": f"Pfadwahl: {entry.school.name}",
            "summary": entry.path.name,
            "description": entry.path.description,
        })
    for entry in character.weapon_masteries.select_related(
        "school", "weapon_type", "weapon_item",
    ):
        decisions.append({
            "decision_id": f"saved-weapon-mastery-{entry.pk}",
            "title": f"{entry.school.name}: Waffentyp {entry.pick_order}",
            "summary": (
                f"{entry.weapon_type_label()}, "
                f"{entry.get_first_bonus_kind_display()}"
            ),
            "description": "",
        })
    for entry in character.weapon_mastery_arcana_entries.select_related(
        "school", "rune",
    ):
        decisions.append({
            "decision_id": f"saved-weapon-arcana-{entry.pk}",
            "title": f"{entry.school.name}: Arkane Meisterschaft",
            "summary": (
                entry.rune.name if entry.rune_id else "+1/+1 Bonuskapazität"
            ),
            "description": entry.rune.description if entry.rune_id else "",
        })
    for entry in character.learned_specializations.filter(
        source_choice__isnull=True,
    ).select_related("specialization", "specialization__school"):
        decisions.append({
            "decision_id": f"saved-specialization-pick-{entry.pk}",
            "title": f"Spezialisierung: {entry.specialization.school.name}",
            "summary": entry.specialization.name,
            "description": entry.specialization.description,
        })
    for entry in character.learned_techniques.filter(
        technique__acquisition_type=Technique.AcquisitionType.CHOICE,
        technique__is_choice_placeholder=False,
    ).select_related("technique", "technique__school"):
        decisions.append({
            "decision_id": f"saved-technique-pick-{entry.pk}",
            "title": f"Technikwahl: {entry.technique.school.name}",
            "summary": entry.technique.name,
            "description": entry.technique.selection_notes,
        })
    for entry in CharacterDaemonicPower.objects.filter(
        character=character, granting_technique__isnull=False,
    ).select_related("granting_technique", "power"):
        decisions.append({
            "decision_id": f"saved-daemonic-power-{entry.pk}",
            "title": f"Dämonische Kraft: {entry.granting_technique.name}",
            "summary": entry.power.name,
            "description": entry.power.description,
        })
    return decisions


def build_learning_progression_context(
    character, *, engine, synchronize=True, pending_only=False,
) -> dict[str, object]:
    """Build open progression decisions for the learning window."""
    from charsheet.advanced_specializations import learning_context

    path_groups: OrderedDict[str, list[dict]] = OrderedDict()
    technique_groups: OrderedDict[str, list[dict]] = OrderedDict()
    specialization_groups: OrderedDict[str, list[dict]] = OrderedDict()
    choice_groups: OrderedDict[str, list[dict]] = OrderedDict()
    arcane_free_spell_groups: OrderedDict[str, list[dict]] = OrderedDict()
    bonus_spell_groups: OrderedDict[str, list[dict]] = OrderedDict()
    base_spell_rows: list[dict[str, object]] = []
    divine_entity_rows: list[dict[str, object]] = []
    pending_decisions: list[dict[str, object]] = []
    magic_engine = character.get_magic_engine(refresh=synchronize)
    if synchronize:
        magic_engine.sync_character_magic()

    learned_school_entries = list(
        character.schools.select_related("school", "school__type").order_by("school__type__name", "school__name")
    )
    learned_school_ids = [entry.school_id for entry in learned_school_entries]
    technique_states = list(engine.technique_states())

    skill_definitions = list(Skill.objects.select_related("category").order_by("category__name", "name"))
    skill_categories = list(SkillCategory.objects.order_by("name"))
    item_definitions = Item.objects.filter(
        catalog_group__isnull=True,
    ).select_related("item_type").order_by("name")
    weapon_type_definitions = weapon_mastery_weapon_type_definitions()
    item_category_options = [
        {"value": value, "label": label}
        for value, label in Item.type_choices(active_only=True)
    ]
    rune_definitions = Rune.objects.order_by("name")
    attribute_definitions = Attribute.objects.order_by("name")

    for entry in learned_school_entries:
        school = entry.school
        selected_path = engine.selected_school_path(school)
        available_paths = list(school.paths.filter(additional_only=False).order_by("name"))
        if available_paths and selected_path is None:
            row = {
                "field_name": f"learn_school_path_{school.id}",
                "school_id": school.id,
                "school_name": school.name,
                "school_type_name": school.type.name,
                "school_level": entry.level,
                "options": [
                    {
                        "id": path.id,
                        "name": path.name,
                        "description": path.description or "",
                    }
                    for path in available_paths
                ],
            }
            path_groups.setdefault(school.type.name, []).append(row)
            pending_decisions.append(
                _build_pending_decision(
                    decision_id=f"school-path-{school.id}",
                    kind="school_path",
                    title=f"Pfadwahl: {school.name}",
                    summary=f"Schulstufe {entry.level} | {school.type.name}",
                    description="Lege den noch offenen Schulpfad fest.",
                    prompt="Pfad waehlen",
                    selection_group_id=f"school-path:{school.id}",
                    options=[
                        _build_decision_option(
                            option_id=str(option["id"]),
                            label=option["name"],
                            meta=school.type.name,
                            description=option["description"],
                            submit_name=row["field_name"],
                            submit_value=str(option["id"]),
                        )
                        for option in row["options"]
                    ],
                )
            )

    weapon_master_school = engine._weapon_master_school
    for entry in learned_school_entries:
        school = entry.school
        if weapon_master_school is None or school.id != weapon_master_school.id:
            continue

        mastered_entries = list(engine._weapon_mastery_entries_by_type.values())
        normal_mastered_entries = [
            mastery for mastery in mastered_entries if mastery.pick_order <= 10
        ]
        required_mastery_count = min(int(entry.level), 10)
        missing_mastery_count = max(
            0, required_mastery_count - len(normal_mastered_entries),
        )
        used_weapon_types = {mastery.effective_weapon_type() for mastery in mastered_entries}

        for slot_offset in range(missing_mastery_count):
            pick_order = len(normal_mastered_entries) + slot_offset + 1
            weapon_field_name = f"learn_weapon_mastery_weapon_{school.id}_{pick_order}"
            side_field_name = f"learn_weapon_mastery_side_{school.id}_{pick_order}"
            weapon_options = []
            for weapon_type_row in weapon_type_definitions:
                weapon_type = str(weapon_type_row["value"])
                if weapon_type in used_weapon_types:
                    continue
                weapon_options.append(
                    _build_decision_option(
                        option_id=weapon_type,
                        label=str(weapon_type_row["label"]),
                        meta="Waffentyp",
                        description="Waffentyp, den der Waffenmeister meistert.",
                        submit_name=weapon_field_name,
                        submit_value=weapon_type,
                    )
                )
            decision = _build_pending_decision(
                decision_id=f"weapon-mastery-weapon-{school.id}-{pick_order}",
                kind="weapon_mastery_weapon",
                title=f"Waffenmeister: Waffentyp {pick_order}",
                summary=f"{school.name} | Typwahl {pick_order} von {required_mastery_count}",
                description="Waehle zuerst den Startbonus und dann den Waffentyp.",
                prompt="Waffentyp waehlen",
                selection_group_id=f"weapon-mastery-weapon:{school.id}",
                options=weapon_options,
            )
            decision["side_options"] = [
                _build_decision_option(
                    option_id="maneuver",
                    label="Manöver zuerst",
                    meta="Startbonus",
                    description="Der erste Punkt geht auf den Manoeverbonus.",
                    submit_name=side_field_name,
                    submit_value="maneuver",
                ),
                _build_decision_option(
                    option_id="damage",
                    label="Schaden zuerst",
                    meta="Startbonus",
                    description="Der erste Punkt geht auf den Schadensbonus.",
                    submit_name=side_field_name,
                    submit_value="damage",
                ),
            ]
            pending_decisions.append(decision)

        required_arcana_count = min(int(entry.level), 10)
        existing_arcana_entries = list(engine._weapon_mastery_arcana_entries)
        normal_arcana_count = sum(
            1 for arcana in existing_arcana_entries if not arcana.paid_ep
        )
        missing_arcana_count = max(
            0, required_arcana_count - normal_arcana_count,
        )
        used_rune_ids = {
            entry.rune_id
            for entry in existing_arcana_entries
            if getattr(entry, "rune_id", None)
        }
        for slot_offset in range(missing_arcana_count):
            arcana_index = normal_arcana_count + slot_offset + 1
            field_name = f"learn_weapon_mastery_arcana_{school.id}_{arcana_index}"
            options = [
                _build_decision_option(
                    option_id=f"bonus-{arcana_index}",
                    label="+1/+1 Bonuskapazitaet",
                    meta="Arkane Meisterschaft",
                    description="Erhoeht die beherrschbare magische Bonuskapazitaet um +1/+1.",
                    submit_name=field_name,
                    submit_value="bonus_capacity",
                )
            ]
            for rune in rune_definitions:
                if rune.id in used_rune_ids:
                    continue
                options.append(
                    _build_decision_option(
                        option_id=f"rune-{rune.id}",
                        label=rune.name,
                        meta="Rune",
                        description=rune.description or "",
                        submit_name=field_name,
                        submit_value=f"rune:{rune.id}",
                    )
                )
            pending_decisions.append(
                _build_pending_decision(
                    decision_id=f"weapon-arcana-{school.id}-{arcana_index}",
                    kind="weapon_mastery_arcana",
                    title=f"Waffenmeister: Arkane Meisterschaft {arcana_index}",
                    summary=f"{school.name} | Arkanum {arcana_index} von {required_arcana_count}",
                    description="Waehle pro Schulstufe entweder eine neue Rune oder +1/+1 Bonuskapazitaet.",
                    prompt="Arkanum waehlen",
                    selection_group_id=f"weapon-arcana:{school.id}",
                    options=options,
                )
            )

    technique_choice_states = []
    for state in technique_states:
        if state["school_id"] not in learned_school_ids:
            continue
        if not state["available"] or state["learned"]:
            continue
        if state["acquisition_type"] != Technique.AcquisitionType.CHOICE:
            continue
        if state["is_choice_placeholder"]:
            continue
        career_step = engine._career_steps_by_technique.get(
            state["technique_id"]
        )
        if (
            career_step
            and not state["path_id"]
            and state["school_level"] >= career_step.path.required_school_level
        ):
            if (
                state["required_level"]
                < career_step.path.required_school_level
                or character.career_path_purchases.filter(
                    path_id=career_step.path_id
                ).exists()
            ):
                continue
        technique_choice_states.append(state)
        technique_groups.setdefault(state["school_name"], []).append(
            {
                "field_name": f"learn_take_technique_{state['technique_id']}",
                "technique_id": state["technique_id"],
                "technique_name": state["technique_name"],
                "school_id": state["school_id"],
                "school_name": state["school_name"],
                "required_level": state["required_level"],
                "path_name": state["path_name"],
                "choice_block_name": state["choice_block_name"],
                "selection_notes": state["selection_notes"] or "",
            }
        )

    handled_technique_ids: set[int] = set()
    technique_states_by_block_id: dict[int, list[dict[str, object]]] = {}
    for state in technique_choice_states:
        block_id = state.get("choice_block_id")
        if block_id:
            technique_states_by_block_id.setdefault(block_id, []).append(state)

    for block_state in engine.open_technique_choice_blocks():
        block_id = int(block_state["block_id"])
        available_states = technique_states_by_block_id.get(block_id, [])
        if not available_states:
            continue
        handled_technique_ids.update(int(state["technique_id"]) for state in available_states)
        for slot_index in range(int(block_state["remaining_required_choices"])):
            pending_decisions.append(
                _build_pending_decision(
                    decision_id=f"technique-block-{block_id}-{slot_index}",
                    kind="technique_pick",
                    title=block_state["block_name"] or f"Technikwahl: {block_state['school_name']}",
                    summary=(
                        f"{block_state['school_name']} | "
                        f"Pflichtwahl {slot_index + 1} von {block_state['remaining_required_choices']}"
                    ),
                    description=block_state["block_description"] or "Waehle eine Technik fuer diesen offenen Wahlblock.",
                    prompt="Technik waehlen",
                    selection_group_id=f"technique-block:{block_id}",
                    options=[
                        _build_decision_option(
                            option_id=str(state["technique_id"]),
                            label=state["technique_name"],
                            meta=(
                                f"Stufe {state['required_level']}"
                                + (f" | Pfad {state['path_name']}" if state["path_name"] else "")
                            ),
                            description=state["selection_notes"] or "",
                            submit_name=f"learn_take_technique_{state['technique_id']}",
                            submit_value="1",
                        )
                        for state in available_states
                    ],
                )
            )

    # Fulfilled and violated blocks: their remaining available techniques must not appear as
    # standalone single-technique choices, because the block requirement is already satisfied.
    for block_state in list(engine.fulfilled_technique_choice_blocks()) + list(engine.violated_technique_choice_blocks()):
        block_id = int(block_state["block_id"])
        available_states = technique_states_by_block_id.get(block_id, [])
        handled_technique_ids.update(int(state["technique_id"]) for state in available_states)

    for row in [row for rows in technique_groups.values() for row in rows]:
        if row["technique_id"] in handled_technique_ids:
            continue
        pending_decisions.append(
            _build_pending_decision(
                decision_id=f"technique-single-{row['technique_id']}",
                kind="technique_pick",
                title=f"Technikwahl: {row['technique_name']}",
                summary=(
                    f"{row['school_name']} | Stufe {row['required_level']}"
                    + (f" | Pfad {row['path_name']}" if row["path_name"] else "")
                ),
                description=row["selection_notes"] or "Diese Technik wird als eigene Auswahlentscheidung behandelt.",
                prompt="Technik bestaetigen",
                selection_group_id=f"technique-single:{row['technique_id']}",
                options=[
                    _build_decision_option(
                        option_id=str(row["technique_id"]),
                        label=row["technique_name"],
                        meta=row["school_name"],
                        description=row["selection_notes"] or "",
                        submit_name=row["field_name"],
                        submit_value="1",
                    )
                ],
            )
        )

    for entry in learned_school_entries:
        school = entry.school
        open_slots = engine.open_specialization_slot_count(school)
        available_specializations = list(engine.available_specializations(school))
        if open_slots <= 0 or not available_specializations:
            continue
        specialization_groups.setdefault(school.name, [])
        for slot_index in range(open_slots):
            row = {
                "field_name": f"learn_specialization_pick_{school.id}_{slot_index}",
                "school_id": school.id,
                "school_name": school.name,
                "slot_index": slot_index,
                "slot_number": slot_index + 1,
                "slot_count": engine.specialization_slot_count(school),
                "open_slot_count": open_slots,
                "options": [
                    {
                        "id": specialization.id,
                        "name": specialization.name,
                        "support_level": specialization.get_support_level_display(),
                        "description": specialization.description or "",
                        "allow_multiple": specialization.allow_multiple,
                    }
                    for specialization in available_specializations
                ],
            }
            specialization_groups[school.name].append(row)
            pending_decisions.append(
                _build_pending_decision(
                    decision_id=f"specialization-{school.id}-{slot_index}",
                    kind="specialization",
                    title=f"Spezialisierung: {school.name}",
                    summary=f"Freier Slot {slot_index + 1} von {engine.specialization_slot_count(school)}",
                    description="Vergib die noch offene Spezialisierung fuer diesen Slot.",
                    prompt="Spezialisierung waehlen",
                    selection_group_id=f"specialization:{school.id}",
                    options=[
                        _build_decision_option(
                            option_id=(
                                f"{option['id']}:slot:{slot_index}"
                                if option["allow_multiple"]
                                else str(option["id"])
                            ),
                            label=option["name"],
                            meta=option["support_level"],
                            description=option["description"],
                            submit_name=row["field_name"],
                            submit_value=str(option["id"]),
                        )
                        for option in row["options"]
                    ],
                )
            )

    incomplete_states = [
        state
        for state in technique_states
        if state["learned"] and state["available"] and not state["choices_complete"]
    ]
    incomplete_technique_ids = [state["technique_id"] for state in incomplete_states]
    if incomplete_technique_ids:
        technique_map = {
            technique.id: technique
            for technique in (
                Technique.objects.filter(id__in=incomplete_technique_ids)
                .select_related("school")
                .prefetch_related("choice_definitions", "choice_definitions__allowed_skill_category")
            )
        }
        for state in incomplete_states:
            technique = technique_map.get(state["technique_id"])
            if technique is None:
                continue
            existing_choices = engine.technique_choices(technique)
            active_definitions = [definition for definition in technique.choice_definitions.all() if definition.is_active]
            if active_definitions:
                for definition in active_definitions:
                    existing_count = len([choice for choice in existing_choices if choice.definition_id == definition.id])
                    required_count = (
                        definition.min_choices if definition.is_required else 0
                    )
                    missing_count = max(0, required_count - existing_count)
                    for missing_index in range(missing_count):
                        row = _build_choice_row(
                            technique=technique,
                            engine=engine,
                            target_kind=definition.target_kind,
                            label=(
                                f"{definition.name} "
                                f"({existing_count + missing_index + 1}/{required_count})"
                                if required_count > 1
                                else definition.name
                            ),
                            description=definition.description
                            or technique.selection_notes
                            or "",
                            definition_id=definition.id,
                            slot_index=existing_count + missing_index,
                            skill_definitions=skill_definitions,
                            skill_categories=skill_categories,
                            item_definitions=item_definitions,
                            item_category_options=item_category_options,
                            allowed_skill_category_id=definition.allowed_skill_category_id,
                            allowed_skill_family=definition.allowed_skill_family
                            or "",
                            allowed_skill_ids={
                                s.pk for s in definition.allowed_skills.all()
                            },
                            group_name=technique.school.name,
                        )
                        if row is not None:
                            row["choice_count"] = required_count
                            choice_groups.setdefault(technique.school.name, []).append(row)
            else:
                existing_count = len([choice for choice in existing_choices if choice.definition_id is None])
                missing_count = max(0, technique.choice_limit - existing_count)
                for missing_index in range(missing_count):
                    row = _build_choice_row(
                        technique=technique,
                        engine=engine,
                        target_kind=technique.choice_target_kind,
                        label=(
                            f"{technique.name} "
                            f"({existing_count + missing_index + 1}/{technique.choice_limit})"
                            if technique.choice_limit > 1
                            else technique.name
                        ),
                        description=technique.selection_notes or "",
                        definition_id=None,
                        slot_index=existing_count + missing_index,
                        skill_definitions=skill_definitions,
                        skill_categories=skill_categories,
                        item_definitions=item_definitions,
                        item_category_options=item_category_options,
                        allowed_skill_category_id=None,
                        allowed_skill_family="",
                        group_name=technique.school.name,
                    )
                    if row is not None:
                        row["choice_count"] = technique.choice_limit
                        choice_groups.setdefault(technique.school.name, []).append(row)

    race = character.race
    if race is not None:
        active_race_definitions = list(
            race.choice_definitions.filter(is_active=True)
            .select_related("allowed_skill_category")
            .order_by("sort_order", "name", "id")
        )
        for definition in active_race_definitions:
            existing_count = len(engine.race_choices(definition))
            required_count = definition.min_choices if definition.is_required else 0
            missing_count = max(0, required_count - existing_count)
            for missing_index in range(missing_count):
                row = _build_race_choice_row(
                    race=race,
                    target_kind=definition.target_kind,
                    label=definition.name,
                    description=definition.description or "",
                    definition_id=definition.id,
                    slot_index=missing_index,
                    skill_definitions=skill_definitions,
                    skill_categories=skill_categories,
                    item_definitions=item_definitions,
                    item_category_options=item_category_options,
                    allowed_skill_category_id=definition.allowed_skill_category_id,
                    allowed_skill_family=definition.allowed_skill_family or "",
                    allowed_skill_ids={
                        s.pk for s in definition.allowed_skills.all()
                    },
                )
                if row is not None:
                    choice_groups.setdefault(race.name, []).append(row)

    specialization_entries = character.learned_specializations.select_related(
        "specialization",
    )
    specified_skills = list(
        CharacterSkill.objects.filter(
            character=character, skill__requires_specification=True,
        ).exclude(specification__in=["", "*"])
        .select_related("skill", "skill__category")
        .order_by("skill__name", "specification", "pk")
    )
    for specialization_entry in specialization_entries:
        specialization = specialization_entry.specialization
        instance_id = specialization_entry.pk
        for definition in specialization.choice_definitions.filter(
            is_active=True
        ):
            count = specialization_entry.choices.filter(
                definition=definition
            ).count()
            required = definition.min_choices if definition.is_required else 0
            category_id = definition.allowed_skill_category_id
            unique_per_character = definition.unique_per_character
            for missing_index in range(max(0, required - count)):
                row = _build_race_choice_row(
                    race=specialization,
                    target_kind=definition.target_kind,
                    label=definition.name,
                    description=definition.description,
                    definition_id=definition.pk,
                    slot_index=missing_index,
                    skill_definitions=skill_definitions,
                    skill_categories=skill_categories,
                    item_definitions=item_definitions,
                    item_category_options=item_category_options,
                    allowed_skill_category_id=category_id,
                    allowed_skill_family=definition.allowed_skill_family,
                    allowed_skill_ids={
                        s.pk for s in definition.allowed_skills.all()
                    },
                )
                row.update(
                    {
                        "choice_scope": "specialization",
                        "specialization_name": specialization.name,
                        "character_specialization_id": specialization_entry.pk,
                        "unique_per_character": unique_per_character,
                        "field_name": (
                            "learn_choice_specialization_instance_"
                            f"{instance_id}_{definition.pk}_{missing_index}"
                        ),
                    }
                )
                if definition.target_kind == Technique.ChoiceTargetKind.SKILL:
                    allowed_ids = {
                        option["value"] for option in row["options"]
                    }
                    specified_ids = {
                        skill.id for skill in skill_definitions
                        if skill.requires_specification
                    }
                    row["options"] = [
                        option for option in row["options"]
                        if option["value"] not in specified_ids
                    ]
                    for character_skill in specified_skills:
                        if character_skill.skill_id not in allowed_ids:
                            continue
                        choice = CharacterSpecializationChoice(
                            selected_skill=character_skill.skill,
                            selected_character_skill=character_skill,
                        )
                        row["options"].append({
                            "value": f"character-skill:{character_skill.pk}",
                            "label": choice.selected_target_display(),
                            "meta": character_skill.skill.category.name,
                        })
                    used = CharacterSpecializationChoice.objects.filter(
                        definition=definition
                    )
                    if definition.unique_per_character:
                        used = used.filter(
                            character_specialization__character=character
                        )
                    else:
                        used = used.filter(
                            character_specialization=specialization_entry
                        )
                    used_ids = {
                        f"character-skill:{character_skill_id}"
                        if character_skill_id else skill_id
                        for skill_id, character_skill_id in used.values_list(
                            "selected_skill_id", "selected_character_skill_id",
                        )
                    }
                    row["options"] = [
                        option
                        for option in row["options"]
                        if option["value"] not in used_ids
                    ]
                choice_groups.setdefault(specialization.name, []).append(row)

    trait_entries = list(
        CharacterTrait.objects.filter(owner=character)
        .select_related("trait")
        .prefetch_related(Prefetch(
            "trait__choice_definitions",
            queryset=TraitChoiceDefinition.objects.filter(
                is_active=True,
            ).order_by("sort_order", "name", "id"),
            to_attr="active_choices",
        ))
        .order_by("trait__trait_type", "trait__name", "id")
    )
    for trait_entry in trait_entries:
        trait = trait_entry.trait
        for definition in trait.active_choices:
            if definition.target_kind not in {
                TraitChoiceDefinition.TargetKind.ATTRIBUTE,
                TraitChoiceDefinition.TargetKind.RESOURCE,
                TraitChoiceDefinition.TargetKind.ENTITY,
            } and not definition.uses_target_options:
                continue
            stored_choices = engine._trait_choices_by_definition_id.get(
                definition.id, [],
            )
            stored_choices = [choice for choice in stored_choices
                              if choice.character_trait_id == trait_entry.pk]
            if definition.uses_nobility_ranks:
                stored_choices = [
                    choice for choice in stored_choices
                    if choice.has_valid_title_country
                ]
            existing_count = len(stored_choices)
            required_count = definition.min_choices if definition.is_required else 0
            missing_count = max(0, required_count - existing_count)
            if definition.uses_target_options:
                missing_count = max(0, definition.max_choices - existing_count)
                selected_values = {
                    definition.selection_value(choice)
                    for choice in stored_choices
                }
                options = [
                    option for option in definition.target_options()
                    if option["value"] not in selected_values
                ]
            elif definition.target_kind == "attribute":
                options = [
                    {
                        "value": attribute.short_name,
                        "label": attribute.name,
                        "meta": attribute.short_name,
                    }
                    for attribute in attribute_definitions
                    if is_allowed_trait_attribute_choice(trait.slug, attribute.short_name)
                ]
            elif definition.target_kind == "entity":
                existing_targets = {
                    (
                        choice.selected_content_type_id,
                        choice.selected_object_id,
                    )
                    for choice in stored_choices
                }
                if definition.uses_nobility_ranks:
                    options = definition.entity_choice_options()
                elif definition.has_organization_types:
                    selected_ids = {
                        f"organization:{object_id}"
                        for _content_type, object_id in existing_targets
                    }
                    options = [
                        option for option in definition.entity_choice_options()
                        if option["value"] not in selected_ids
                    ]
                else:
                    options = [
                        {
                            "value": option.pk,
                            "label": str(option.entity),
                            "meta": "",
                        }
                        for option in definition.entity_options.all()
                        if option.entity is not None
                        and (option.content_type_id, option.object_id)
                        not in existing_targets
                    ]
            else:
                resource_options = (
                    [(definition.allowed_resource,
                      dict(RESOURCE_KEY_CHOICES).get(definition.allowed_resource, definition.allowed_resource))]
                    if definition.allowed_resource
                    else list(RESOURCE_KEY_CHOICES)
                )
                options = [
                    {
                        "value": value,
                        "label": label,
                        "meta": "",
                    }
                    for value, label in resource_options
                ]

            for missing_index in range(missing_count):
                choice_groups.setdefault(trait.name, []).append(
                    {
                        "choice_scope": "trait",
                        "trait_id": trait.id,
                        "character_trait_id": trait_entry.pk,
                        "trait_name": trait.name,
                        "trait_slug": trait.slug,
                        "definition_id": definition.id,
                        "uses_target_options": definition.uses_target_options,
                        "target_kind": definition.target_kind,
                        "target_label": CHOICE_KIND_LABELS.get(definition.target_kind, definition.target_kind),
                        "label": definition.name,
                        "description": definition.description or "",
                        "field_name": (
                            trait_choice_field_name(
                                "combined", trait_entry.pk if trait.repeatable
                                else trait.id, definition.id,
                            )
                            + f"_slot_{missing_index}"
                            if definition.uses_target_options else
                            trait_choice_field_name(
                                definition.target_kind,
                                (trait_entry.pk if trait.repeatable
                                 else trait.id),
                                definition.id,
                            )
                        ),
                        "slot_index": missing_index,
                        "supported": True,
                        "options": options,
                    }
                )

    for row in [row for rows in choice_groups.values() for row in rows]:
        input_type = "text" if row.get("allows_text_input") else "options"
        if not row["supported"]:
            input_type = "unsupported"
        choice_scope = row.get("choice_scope")
        if (
            choice_scope in {"technique", "race"}
            and row["target_kind"] == Technique.ChoiceTargetKind.SKILL
        ):
            allowed_ids = {
                option["value"] for option in row["options"]
                if option.get("requires_specification")
            }
            existing_choices = (
                character.technique_choices.filter(
                    technique_id=row["technique_id"],
                )
                if choice_scope == "technique"
                else character.race_choices.filter(
                    definition_id=row["definition_id"],
                )
            )
            used_targets = {
                (skill_id, specification.strip().casefold())
                for skill_id, specification in existing_choices.values_list(
                    "selected_skill_id", "selected_specification",
                )
            }
            for character_skill in specified_skills:
                if character_skill.skill_id not in allowed_ids or (
                    character_skill.skill_id,
                    character_skill.specification.strip().casefold(),
                ) in used_targets:
                    continue
                choice = CharacterSpecializationChoice(
                    selected_skill=character_skill.skill,
                    selected_character_skill=character_skill,
                )
                row["options"].append({
                    "value": f"character-skill:{character_skill.pk}",
                    "label": choice.selected_target_display(),
                    "meta": character_skill.skill.category.name,
                })
        if choice_scope == "specialization":
            decision_prefix = "specialization-choice"
            decision_kind = "specialization_choice"
            decision_title = row["specialization_name"]
            selection_group_id = (
                f"specialization-choice:{row['definition_id']}"
            )
            if not row["unique_per_character"]:
                selection_group_id += (
                    f":instance:{row['character_specialization_id']}"
                )
            decision_key = (
                f"{row['character_specialization_id']}-"
                f"{row['definition_id']}-{row['slot_index']}"
            )
        elif choice_scope == "race":
            decision_prefix = "race-choice"
            decision_kind = "race_choice"
            decision_title = row["race_name"]
            selection_group_id = f"race-choice:{row['definition_id']}"
            decision_key = f"{row['definition_id']}-{row['slot_index']}"
        elif choice_scope == "trait":
            decision_prefix = "trait-choice"
            decision_kind = "trait_choice"
            decision_title = row["trait_name"]
            selection_group_id = (
                f"trait-choice:{row['character_trait_id']}:"
                f"{row['definition_id']}"
            )
            decision_key = (
                f"{row['character_trait_id']}-"
                f"{row['definition_id']}-{row['slot_index']}"
            )
        else:
            decision_prefix = "technique-choice"
            decision_kind = "technique_choice"
            decision_title = row["technique_name"]
            if row.get("choice_count", 1) > 1:
                decision_title += (
                    f" ({row['slot_index'] + 1}/{row['choice_count']})"
                )
            if row["target_kind"] == Technique.ChoiceTargetKind.SPECIALIZATION:
                selection_group_id = f"technique-specialization:{row['school_id']}"
            else:
                selection_group_id = f"technique-choice:{row['technique_id']}:{row['definition_id'] or 'legacy'}"
            decision_key = f"{row['technique_id']}-{row['definition_id'] or 'legacy'}-{row['slot_index']}"
        if row.get("allows_text_input"):
            pending_decisions.append(
                _build_pending_decision(
                    decision_id=f"{decision_prefix}-{decision_key}",
                    kind=decision_kind,
                    title=decision_title,
                    summary=f"{row['label']} | {row['target_label']}",
                    description=row["description"],
                    prompt="Eintrag festlegen",
                    input_type=input_type,
                    text_submit_name=row["field_name"],
                    text_placeholder="Eintrag",
                    supported=row["supported"],
                    selection_group_id=selection_group_id,
                )
            )
            continue

        pending_decisions.append(
            _build_pending_decision(
                decision_id=f"{decision_prefix}-{decision_key}",
                kind=decision_kind,
                title=decision_title,
                summary=f"{row['label']} | {row['target_label']}",
                description=(
                    row["description"]
                    or ("Dieser Auswahltyp ist derzeit im Lernmenue noch nicht direkt belegbar." if not row["supported"] else "")
                ),
                prompt="Auswahl treffen",
                input_type=input_type,
                supported=row["supported"],
                selection_group_id=selection_group_id,
                options=[
                    _build_decision_option(
                        option_id=(
                            f"{option['value']}:{decision_key}"
                            if option.get("allow_multiple")
                            else str(option["value"])
                        ),
                        label=option["label"],
                        meta=option["meta"],
                        submit_name=row["field_name"],
                        submit_value=str(option["value"]),
                        specification_submit_name=(
                            f"{row['field_name']}_specification"
                            if option.get("requires_specification") else ""
                        ),
                        specification_max_length=option.get(
                            "specification_max_length", 25,
                        ),
                        specification_label=(
                            "Name der Organisation"
                            if str(option["value"]).startswith("custom:")
                            else "Spezifikation"
                        ),
                    )
                    for option in row["options"]
                ],
            )
        )

    daemonic_ownerships = list(
        CharacterDaemonicPower.objects.filter(character=character)
        .select_related("power", "power__tier", "granting_technique")
        .order_by("granting_technique_id", "id")
    )
    daemonic_by_technique_id = {
        ownership.granting_technique_id: ownership
        for ownership in daemonic_ownerships
    }
    owned_daemonic_power_ids = {
        ownership.power_id
        for ownership in daemonic_ownerships
    }
    techniques_by_id = {
        technique.id: technique
        for technique in engine._character_school_technique_list
    }
    for state in technique_states:
        if not state["learned"] or not state["available"]:
            continue
        technique = techniques_by_id.get(state["technique_id"])
        if technique is None or technique.granted_daemonic_power_tier_id is None:
            continue
        existing = daemonic_by_technique_id.get(technique.id)
        if (
            existing is not None
            and existing.power.tier_id == technique.granted_daemonic_power_tier_id
        ):
            continue
        excluded_power_ids = owned_daemonic_power_ids - (
            {existing.power_id} if existing is not None else set()
        )
        powers = list(
            DaemonicPower.objects.filter(
                tier_id=technique.granted_daemonic_power_tier_id,
            )
            .exclude(pk__in=excluded_power_ids)
            .select_related("tier")
            .order_by("name", "id")
        )
        field_name = f"learn_choice_daemonic_power_{technique.id}"
        pending_decisions.append(
            _build_pending_decision(
                decision_id=f"daemonic-power-{technique.id}",
                kind="daemonic_power",
                title=f"Dämonische Kraft: {technique.name}",
                summary=(
                    f"{technique.school.name} | "
                    f"Tier {technique.granted_daemonic_power_tier.name}"
                ),
                description=(
                    "Diese Technik gewährt genau eine noch nicht bekannte "
                    "dämonische Kraft aus dem angegebenen Tier."
                ),
                prompt="Dämonische Kraft wählen",
                selection_group_id=f"daemonic-power:{character.id}",
                options=[
                    _build_decision_option(
                        option_id=str(power.id),
                        label=power.name,
                        meta=f"Tier {power.tier.name}",
                        description=power.description,
                        badge="Dämonische Kraft",
                        facts=[
                            {
                                "label": "Schwäche",
                                "value": power.weakness_description or "-",
                            }
                        ],
                        submit_name=field_name,
                        submit_value=str(power.id),
                    )
                    for power in powers
                ],
            )
        )

    if pending_only:
        return {
            "learn_has_pending_choices": bool(pending_decisions),
            "learn_pending_decisions": pending_decisions,
        }
    return {
        **learning_context(character),
        "learn_school_path_groups": [{"name": name, "rows": rows} for name, rows in path_groups.items()],
        "learn_school_path_rows": [row for rows in path_groups.values() for row in rows],
        "learn_school_path_count": sum(len(rows) for rows in path_groups.values()),
        "learn_technique_groups": [{"name": name, "rows": rows} for name, rows in technique_groups.items()],
        "learn_technique_rows": [row for rows in technique_groups.values() for row in rows],
        "learn_technique_count": sum(len(rows) for rows in technique_groups.values()),
        "learn_divine_entity_rows": divine_entity_rows,
        "learn_base_spell_rows": base_spell_rows,
        "learn_arcane_free_spell_groups": [{"name": name, "rows": rows} for name, rows in arcane_free_spell_groups.items()],
        "learn_arcane_free_spell_rows": [row for rows in arcane_free_spell_groups.values() for row in rows],
        "learn_bonus_spell_groups": [{"name": name, "rows": rows} for name, rows in bonus_spell_groups.items()],
        "learn_bonus_spell_rows": [row for rows in bonus_spell_groups.values() for row in rows],
        "learn_specialization_groups": [{"name": name, "rows": rows} for name, rows in specialization_groups.items()],
        "learn_specialization_rows": [row for rows in specialization_groups.values() for row in rows],
        "learn_specialization_count": sum(len(rows) for rows in specialization_groups.values()),
        "learn_choice_groups": [{"name": name, "rows": rows} for name, rows in choice_groups.items()],
        "learn_choice_rows": [row for rows in choice_groups.values() for row in rows],
        "learn_choice_count": sum(len(rows) for rows in choice_groups.values()),
        "learn_pending_decisions": pending_decisions,
        "learn_saved_decisions": _saved_choice_decisions(character),
        "learn_pending_choice_count": len(pending_decisions),
        "learn_has_pending_choices": bool(pending_decisions),
    }


def _build_choice_row(
    *,
    technique,
    engine,
    target_kind: str,
    label: str,
    description: str,
    definition_id: int | None,
    slot_index: int,
    skill_definitions,
    skill_categories,
    item_definitions,
    item_category_options,
    allowed_skill_category_id: int | None,
    allowed_skill_family: str,
    group_name: str,
    allowed_skill_ids=None,
) -> dict[str, object] | None:
    """Return one rendered choice row for a still-missing technique decision."""
    field_name = choice_field_name(target_kind, technique.id, definition_id)
    if target_kind == Technique.ChoiceTargetKind.SPECIALIZATION:
        field_name += f"_{slot_index}"
    elif field_name and slot_index:
        field_name += f"_slot_{slot_index}"
    if not field_name:
        return {
            "field_name": "",
            "supported": False,
            "target_kind": target_kind,
            "target_label": CHOICE_KIND_LABELS.get(target_kind, target_kind),
            "technique_id": technique.id,
            "technique_name": technique.name,
            "school_id": technique.school_id,
            "school_name": group_name,
            "definition_id": definition_id,
            "label": label,
            "description": description,
            "slot_index": slot_index,
            "options": [],
            "choice_scope": "technique",
        }

    options: list[dict[str, object]] = []
    if target_kind == Technique.ChoiceTargetKind.SKILL:
        filtered_skills = skill_definitions
        if allowed_skill_ids:
            filtered_skills = [
                s for s in filtered_skills if s.pk in allowed_skill_ids
            ]
        if allowed_skill_category_id is not None:
            filtered_skills = [
                skill for skill in filtered_skills if skill.category_id == allowed_skill_category_id
            ]
        if allowed_skill_family:
            filtered_skills = [
                skill for skill in filtered_skills
                if skill.belongs_to_family(allowed_skill_family)
            ]
        options = [
            {
                "value": skill.id,
                "label": skill.name,
                "meta": skill.category.name,
                "requires_specification": skill.requires_specification,
                "allow_multiple": skill.requires_specification,
            }
            for skill in filtered_skills
        ]
    elif target_kind == Technique.ChoiceTargetKind.SKILL_CATEGORY:
        options = [{"value": category.id, "label": category.name, "meta": ""} for category in skill_categories]
    elif target_kind == Technique.ChoiceTargetKind.ITEM:
        options = [{"value": item.id, "label": item.name, "meta": item.get_item_type_display()} for item in item_definitions]
    elif target_kind == Technique.ChoiceTargetKind.ITEM_CATEGORY:
        options = [{"value": row["value"], "label": row["label"], "meta": ""} for row in item_category_options]
    elif target_kind == Technique.ChoiceTargetKind.SPECIALIZATION:
        used_specialization_ids = {
            choice.selected_specialization_id
            for choice in engine.character.technique_choices.filter(selected_specialization__isnull=False)
        }
        used_specialization_ids.update(
            engine.character.learned_specializations.values_list("specialization_id", flat=True)
        )
        options = [
            {
                "value": specialization.id,
                "label": specialization.name,
                "meta": specialization.get_support_level_display(),
                "allow_multiple": specialization.allow_multiple,
            }
            for specialization in (
                Specialization.objects.filter(school_id=technique.school_id, is_active=True)
                .order_by("sort_order", "name")
            )
            if specialization.allow_multiple
            or specialization.id not in used_specialization_ids
        ]
    elif target_kind == Technique.ChoiceTargetKind.TEXT:
        options = []

    selected_field = {
        Technique.ChoiceTargetKind.SKILL: "selected_skill_id",
        Technique.ChoiceTargetKind.SKILL_CATEGORY: "selected_skill_category_id",
        Technique.ChoiceTargetKind.ITEM: "selected_item_id",
        Technique.ChoiceTargetKind.ITEM_CATEGORY: "selected_item_category",
    }.get(target_kind)
    if selected_field:
        selected_values = {
            str(getattr(choice, selected_field))
            for choice in engine.technique_choices(technique)
        }
        options = [
            option
            for option in options
            if option.get("requires_specification")
            or str(option["value"]) not in selected_values
        ]

    return {
        "field_name": field_name,
        "supported": target_kind != Technique.ChoiceTargetKind.ENTITY,
        "target_kind": target_kind,
        "target_label": CHOICE_KIND_LABELS.get(target_kind, target_kind),
        "technique_id": technique.id,
        "technique_name": technique.name,
        "school_id": technique.school_id,
        "school_name": group_name,
        "definition_id": definition_id,
        "label": label,
        "description": description,
        "slot_index": slot_index,
        "options": options,
        "allows_text_input": target_kind == Technique.ChoiceTargetKind.TEXT,
        "choice_scope": "technique",
    }


def _build_race_choice_row(
    *,
    race,
    target_kind: str,
    label: str,
    description: str,
    definition_id: int,
    slot_index: int,
    skill_definitions,
    skill_categories,
    item_definitions,
    item_category_options,
    allowed_skill_category_id: int | None,
    allowed_skill_family: str,
    allowed_skill_ids=None,
) -> dict[str, object] | None:
    """Return one rendered choice row for a still-missing race decision."""
    field_name = race_choice_field_name(target_kind, definition_id)
    if not field_name:
        return {
            "field_name": "",
            "supported": False,
            "target_kind": target_kind,
            "target_label": CHOICE_KIND_LABELS.get(target_kind, target_kind),
            "definition_id": definition_id,
            "label": label,
            "description": description,
            "slot_index": slot_index,
            "options": [],
            "race_id": race.id,
            "race_name": race.name,
            "school_name": race.name,
            "choice_scope": "race",
        }

    options: list[dict[str, object]] = []
    if target_kind == Technique.ChoiceTargetKind.SKILL:
        filtered_skills = skill_definitions
        if allowed_skill_ids:
            filtered_skills = [
                s for s in filtered_skills if s.pk in allowed_skill_ids
            ]
        if allowed_skill_category_id is not None:
            filtered_skills = [
                skill for skill in filtered_skills if skill.category_id == allowed_skill_category_id
            ]
        if allowed_skill_family:
            filtered_skills = [
                skill for skill in filtered_skills
                if skill.belongs_to_family(allowed_skill_family)
            ]
        options = [
            {
                "value": skill.id,
                "label": skill.name,
                "meta": skill.category.name,
                "requires_specification": skill.requires_specification,
                "allow_multiple": skill.requires_specification,
            }
            for skill in filtered_skills
        ]
    elif target_kind == Technique.ChoiceTargetKind.SKILL_CATEGORY:
        options = [{"value": category.id, "label": category.name, "meta": ""} for category in skill_categories]
    elif target_kind == Technique.ChoiceTargetKind.ITEM:
        options = [{"value": item.id, "label": item.name, "meta": item.get_item_type_display()} for item in item_definitions]
    elif target_kind == Technique.ChoiceTargetKind.ITEM_CATEGORY:
        options = [{"value": row["value"], "label": row["label"], "meta": ""} for row in item_category_options]
    elif target_kind == Technique.ChoiceTargetKind.TEXT:
        options = []

    return {
        "field_name": field_name,
        "supported": target_kind in {
            Technique.ChoiceTargetKind.SKILL,
            Technique.ChoiceTargetKind.SKILL_CATEGORY,
            Technique.ChoiceTargetKind.ITEM,
            Technique.ChoiceTargetKind.ITEM_CATEGORY,
            Technique.ChoiceTargetKind.TEXT,
        },
        "target_kind": target_kind,
        "target_label": CHOICE_KIND_LABELS.get(target_kind, target_kind),
        "definition_id": definition_id,
        "label": label,
        "description": description,
        "slot_index": slot_index,
        "options": options,
        "allows_text_input": target_kind == Technique.ChoiceTargetKind.TEXT,
        "race_id": race.id,
        "race_name": race.name,
        "school_name": race.name,
        "choice_scope": "race",
    }
