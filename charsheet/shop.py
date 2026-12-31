"""Shop helpers for custom item creation and cart purchases."""

from __future__ import annotations

import json
import logging
import re
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction

from charsheet.constants import (
    ADDITIONAL_ARCANE_POWER,
    ARCANE_POWER,
    ARTIFACT_RANK,
    CP_BUDGET,
    DEADLY,
    DEFENSE_GW,
    DEFENSE_SR,
    DEFENSE_VW,
    INITIATIVE,
    MELEE_MANEUVERS,
    POTENTIAL,
    RULE_FLAG_TARGET_KIND,
    RULE_FLAG_CHOICES,
    TWO_HANDED,
    VERSATILE,
    RELOAD_TIME_CHOICES,
    WEAPON_DAMAGE,
    WEAPON_DAMAGE_DICE,
    WEAPON_MANEUVER_ATTRIBUTE_CHOICES,
    WEAPON_MANEUVER_ATTRIBUTE_ST,
    WEAPON_MANEUVER_DAMAGE,
    WEAPON_MASTERY_BONUS,
    WEAPON_MASTERY_EFFECT_DESCRIPTION,
    WOUND_PENALTY_MOD,
    WOUND_STAGE,
    WOUND_STAGE_POSITION_CHOICES,
    WOUND_STAGE_POSITION_METADATA_KEY,
    WOUND_STAGE_TARGET_PREFIX,
)
from charsheet.engine import ItemEngine
from charsheet.own_inventory import apply_inventory_settings
from charsheet.magic_effects import TEXT_TARGET_KIND
from charsheet.modifiers.definitions import (
    DIVISION_OPERATORS, ModifierOperator, TargetDomain,
)
from charsheet.engine.character_equipment import race_item_ids
from charsheet.models import (
    Aspect,
    ArmorStats,
    Character,
    CharacterItem,
    CharacterItemSemanticEffect,
    CharacterItemRuneSpec,
    ItemRune,
    DamageSource,
    Item,
    ItemType,
    ItemSemanticEffect,
    MagicItemStats,
    Quality,
    RangedWeaponStats,
    Rune,
    School,
    SchoolType,
    ShieldStats,
    Skill,
    SkillCategory,
    Specialization,
    Trait,
    WeaponType,
    WeaponStats,
)
from charsheet.item_transfers import has_item_permission, item_is_pending, record_item_destruction
from charsheet.models import ItemPermissionGrant
from charsheet.substances import save_substance_stats


TARGET_KIND_ATTRIBUTE = "attribute"
TARGET_KIND_STAT = "stat"
TARGET_KIND_SKILL = "skill"
TARGET_KIND_CATEGORY = "category"
TARGET_KIND_ITEM = "item"
TARGET_KIND_ITEM_CATEGORY = "item_category"
TARGET_KIND_SPECIALIZATION = "specialization"
TARGET_KIND_MOVEMENT = "movement"
CONDITIONAL_CORE_STAT_TARGETS = {
    INITIATIVE,
    DEFENSE_VW,
    DEFENSE_SR,
    DEFENSE_GW,
    ARCANE_POWER,
    POTENTIAL,
}


def _read_weapon_type(raw_value) -> WeaponType | None:
    slug = str(raw_value or "").strip().lower()
    if not slug:
        return None
    return WeaponType.objects.filter(slug=slug).first()


def apply_rune_to_item(*, item: CharacterItem, rune: Rune, crafter_level: int) -> ItemRune:
    """Apply or improve one rune assignment on a concrete owned item."""
    allowed_item_types = set(rune.allowed_item_types or [])
    if (
        allowed_item_types
        and item.effective_item_type.pk not in allowed_item_types
    ):
        raise ValidationError({"rune": "Diese Rune ist fuer diesen Gegenstandstyp nicht erlaubt."})
    if rune.allow_multiple:
        return ItemRune.objects.create(
            item=item,
            rune=rune,
            crafter_level=crafter_level,
        )

    item_rune, created = ItemRune.objects.get_or_create(
        item=item,
        rune=rune,
        defaults={
            "crafter_level": crafter_level,
            "is_active": True,
        },
    )

    if not created:
        item_rune.crafter_level = crafter_level
        item_rune.is_active = True
        item_rune.save(
            update_fields=[
                "crafter_level",
                "is_active",
                "allows_duplicate",
                "updated_at",
            ]
        )

    return item_rune


def _read_int(post_data, name: str, default: int = 0, *, minimum: int | None = None) -> int:
    """Read one integer value from POST-like data and clamp it if needed."""
    try:
        value = int(post_data.get(name, str(default)) or default)
    except (TypeError, ValueError):
        value = default
    if minimum is not None:
        value = max(minimum, value)
    return value


def _parse_cp_steps(raw_steps: object) -> list[int]:
    """Return sorted positive CP steps from a compact string like 2/4/6/8/10."""
    values: list[int] = []
    seen: set[int] = set()
    for chunk in re.split(r"[^0-9]+", str(raw_steps or "")):
        if not chunk:
            continue
        try:
            value = int(chunk)
        except ValueError:
            continue
        if value <= 0 or value in seen:
            continue
        seen.add(value)
        values.append(value)
    return sorted(values)


def _cp_matches_steps(invested_cp: int, raw_steps: object) -> bool:
    """Return whether invested CP is empty/zero or one of the configured steps."""
    steps = _parse_cp_steps(raw_steps)
    if not steps or int(invested_cp or 0) == 0:
        return True
    return int(invested_cp) in steps


def _read_quality(post_data, name: str, default: str) -> str:
    """Read one normalized quality code from POST-like data."""
    raw_quality = post_data.get(name, default) or default
    return ItemEngine.normalize_quality(raw_quality)


def _read_damage_operator(post_data, name: str, default: str = "") -> str:
    """Read one normalized damage operator from POST-like data."""
    raw_value = str(post_data.get(name, default) or default).strip()
    valid_values = {value for value, _label in WeaponStats.DamageOperator.choices}
    return raw_value if raw_value in valid_values else default


def _read_weapon_maneuver_attribute(post_data, name: str, default: str = WEAPON_MANEUVER_ATTRIBUTE_ST) -> str:
    """Read one normalized maneuver-attribute mode from POST-like data."""
    raw_value = str(post_data.get(name, default) or default).strip()
    valid_values = {value for value, _label in WEAPON_MANEUVER_ATTRIBUTE_CHOICES}
    return raw_value if raw_value in valid_values else default


def _read_decimal(post_data, name: str, default: Decimal | int | str = 0) -> Decimal:
    """Read one decimal value from POST-like data."""
    raw_value = str(post_data.get(name, default) or default).strip()
    try:
        value = Decimal(raw_value)
    except (InvalidOperation, TypeError, ValueError):
        value = Decimal(default)
    return max(Decimal("0"), value)


def _read_many_values(post_data, name: str) -> list[str]:
    """Read one POST multi-value field while also tolerating plain dict payloads."""
    if hasattr(post_data, "getlist"):
        return [str(value).strip() for value in post_data.getlist(name) if str(value).strip()]
    raw_value = post_data.get(name, [])
    if isinstance(raw_value, (list, tuple)):
        return [str(value).strip() for value in raw_value if str(value).strip()]
    if raw_value in (None, ""):
        return []
    return [str(raw_value).strip()]


def _read_skill_ids(post_data, name: str) -> list[int]:
    """Read one multi-value skill field and return deduplicated integer ids."""
    skill_ids: list[int] = []
    for raw_value in _read_many_values(post_data, name):
        try:
            skill_id = int(raw_value)
        except (TypeError, ValueError):
            continue
        if skill_id > 0 and skill_id not in skill_ids:
            skill_ids.append(skill_id)
    return skill_ids


def _positive_int_list(raw_values) -> list[int]:
    """Return deduplicated positive ids from one JSON-list value."""
    if not isinstance(raw_values, (list, tuple)):
        return []
    values: list[int] = []
    for raw_value in raw_values:
        try:
            value = int(raw_value)
        except (TypeError, ValueError):
            continue
        if value > 0 and value not in values:
            values.append(value)
    return values


MAGIC_VALUE_OPERATORS = {
    ModifierOperator.OVERRIDE.value,
    ModifierOperator.MULTIPLY.value,
    ModifierOperator.DIVIDE.value,
    ModifierOperator.FLOOR_DIVIDE.value,
    ModifierOperator.CEIL_DIVIDE.value,
    ModifierOperator.MIN_VALUE.value,
    ModifierOperator.MAX_VALUE.value,
}


def _build_magic_modifier_payload(target_kind: str, raw_value, row_data) -> dict[str, object] | None:
    """Resolve one normalized magic-item modifier payload from raw row data."""
    if not target_kind:
        return None

    infinite = str(raw_value).strip().lower() == "inf"
    if infinite and (
        target_kind != TARGET_KIND_STAT
        or row_data.get("operator") != "override"
    ):
        raise ValidationError({
            "magic_modifier_payloads":
                "Unendlich gilt nur für abgeleitete Werte.",
        })
    try:
        numeric_value = Decimal(
            "0" if infinite else str(raw_value or 0).replace(",", "."),
        )
        if not numeric_value.is_finite():
            raise ValueError
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({
            "magic_modifier_payloads": "Bitte einen gültigen Wert eingeben.",
        }) from exc
    value = (
        int(numeric_value) if numeric_value == int(numeric_value)
        else format(numeric_value, "f")
    )

    payload: dict[str, object] = {
        "target_kind": target_kind,
        "operator": (
            row_data.get("operator")
            if row_data.get("operator") in MAGIC_VALUE_OPERATORS else ""
        ),
        "value": "inf" if infinite else value,
        "effect_description": str(row_data.get("effect_description") or "").strip(),
        "display_order": int(row_data.get("display_order") or 0),
        "target_slug": "",
        "target_skill": None,
        "target_skill_category": None,
        "target_item": None,
        "target_specialization": None,
    }
    raw_semantic_effect_ids = row_data.get("semantic_effect_ids") or []
    if not isinstance(raw_semantic_effect_ids, (list, tuple)):
        raw_semantic_effect_ids = []
    semantic_effect_ids = []
    for raw_id in raw_semantic_effect_ids:
        try:
            effect_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if effect_id > 0 and effect_id not in semantic_effect_ids:
            semantic_effect_ids.append(effect_id)
    if semantic_effect_ids:
        payload["semantic_effect_ids"] = semantic_effect_ids
    semantic_effect_source = str(row_data.get("semantic_effect_source") or "")
    if semantic_effect_source in {"item", "character_item"}:
        payload["semantic_effect_source"] = semantic_effect_source
    try:
        base_item_effect_id = int(row_data.get("base_item_effect_id") or 0)
    except (TypeError, ValueError):
        base_item_effect_id = 0
    if base_item_effect_id > 0:
        payload["base_item_effect_id"] = base_item_effect_id
    base_item_effect_ids = _positive_int_list(row_data.get("base_item_effect_ids"))
    if base_item_effect_ids:
        payload["base_item_effect_ids"] = base_item_effect_ids
    for condition_name in ("condition_races", "condition_schools"):
        if condition_name in row_data:
            payload[condition_name] = _positive_int_list(row_data.get(condition_name))
    try:
        display_group = int(row_data.get("display_group"))
    except (TypeError, ValueError):
        display_group = None
    if display_group is not None:
        payload["display_group"] = display_group
    if str(row_data.get("display_group_append") or "").lower() in {"1", "true", "on", "yes"}:
        payload["display_group_append"] = True
    rules_text = str(row_data.get("rules_text") or "").strip()
    if rules_text:
        payload["rules_text"] = rules_text
    if str(row_data.get("active_flag", "1")).lower() in {"0", "false", "off", "no"}:
        payload["active_flag"] = False
    if str(row_data.get("toggleable") or "").lower() in {"1", "true", "on", "yes"}:
        payload["toggleable"] = True
    if str(row_data.get("toggle_state_inverted") or "").lower() in {"1", "true", "on", "yes"}:
        payload["toggle_state_inverted"] = True
    payload["counter_enabled"] = str(
        row_data.get("counter_enabled") or ""
    ).lower() in {"1", "true", "on", "yes"}
    try:
        payload["counter_value"] = int(row_data.get("counter_value") or 0)
    except (TypeError, ValueError):
        payload["counter_value"] = 0
    for field in ("counter_min", "counter_max"):
        raw = row_data.get(field)
        try:
            payload[field] = int(raw) if raw not in (None, "") else None
        except (TypeError, ValueError):
            raise ValidationError({
                "magic_modifier_payloads": (
                    "Zählergrenzen müssen ganze Zahlen sein."
                ),
            })
    lower, upper = payload["counter_min"], payload["counter_max"]
    if lower is not None and upper is not None and lower > upper:
        raise ValidationError({
            "magic_modifier_payloads": (
                "Zähler: Minimum ist größer als Maximum."
            ),
        })
    if lower is not None:
        payload["counter_value"] = max(lower, payload["counter_value"])
    if upper is not None:
        payload["counter_value"] = min(upper, payload["counter_value"])
    scale_source = str(row_data.get("scale_source") or "").strip()
    if scale_source == "item_invested_cp":
        try:
            scale_divisor = int(row_data.get("scale_divisor") or 0)
        except (TypeError, ValueError):
            scale_divisor = 0
        if scale_divisor > 0:
            payload["scale_source"] = scale_source
            payload["scale_divisor"] = scale_divisor

    rule_flag_keys = {value for value, _label in RULE_FLAG_CHOICES}

    if target_kind == "counter":
        payload.update({
            "value": 0,
            "rules_text": str(row_data.get("rules_text") or "").strip()
            or "Zähler",
            "effect_description": "",
            "counter_enabled": True,
            "active_flag": True,
            "toggleable": False,
            "toggle_state_inverted": False,
            "display_group": None,
            "display_group_append": False,
        })
        payload.pop("scale_source", None)
        payload.pop("scale_divisor", None)
    elif target_kind == TEXT_TARGET_KIND:
        rules_text = str(row_data.get("rules_text") or "").strip()
        if not payload["effect_description"] and not rules_text:
            return None
        if rules_text:
            payload["rules_text"] = rules_text
        payload["value"] = 0
    elif target_kind == RULE_FLAG_TARGET_KIND:
        target_slug = str(row_data.get("target_rule_flag") or "").strip()
        if target_slug not in rule_flag_keys:
            return None
        payload["target_kind"] = (
            CP_BUDGET if target_slug == CP_BUDGET else TARGET_KIND_STAT
        )
        payload["target_slug"] = target_slug
        payload["value"] = 1
    elif target_kind == TARGET_KIND_ATTRIBUTE:
        target_slug = str(row_data.get("target_attribute") or "").strip()
        if not target_slug:
            return None
        payload["target_slug"] = target_slug
    elif target_kind in {TARGET_KIND_STAT, "combat"}:
        target_slug = str(row_data.get("target_stat") or "").strip()
        if (
            target_slug == WOUND_STAGE
            or target_slug.startswith(WOUND_STAGE_TARGET_PREFIX)
        ):
            raise ValidationError({
                "magic_modifier_payloads": (
                    "Bitte Wundstufe einfügen und eine konkrete "
                    "Position auswählen."
                ),
            })
        if not target_slug:
            return None
        payload["target_kind"] = TARGET_KIND_STAT
        payload["target_slug"] = target_slug
    elif target_kind == WOUND_PENALTY_MOD:
        payload["target_kind"] = TARGET_KIND_STAT
        payload["target_slug"] = WOUND_PENALTY_MOD
    elif target_kind == "wound_stage":
        position = str(row_data.get("target_wound_stage_position") or "")
        if position not in dict(WOUND_STAGE_POSITION_CHOICES):
            raise ValidationError({
                "magic_modifier_payloads": (
                    "Bitte eine konkrete Wundposition auswählen."
                ),
            })
        try:
            count = Decimal(str(raw_value))
            valid_count = (
                count.is_finite() and count >= 1 and count == int(count)
            )
        except (InvalidOperation, ValueError, OverflowError):
            valid_count = False
        if not valid_count:
            raise ValidationError({
                "magic_modifier_payloads": (
                    "Zusätzliche Wundstufen müssen eine "
                    "positive ganze Zahl sein."
                ),
            })
        payload["target_slug"] = f"{WOUND_STAGE_TARGET_PREFIX}{position}"
        payload["target_wound_stage_position"] = position
        payload["value"] = int(count)
    elif target_kind in {
        ARTIFACT_RANK, CP_BUDGET, ADDITIONAL_ARCANE_POWER,
        *dict(RELOAD_TIME_CHOICES),
    }:
        payload["target_slug"] = target_kind
    elif target_kind == TARGET_KIND_MOVEMENT:
        target_slug = str(row_data.get("target_movement") or "").strip()
        if not target_slug:
            return None
        payload["target_slug"] = target_slug
    elif target_kind == "weapon_maneuver":
        payload["target_kind"] = TARGET_KIND_STAT
        payload["target_slug"] = MELEE_MANEUVERS
    elif target_kind == "weapon_damage":
        payload["target_kind"] = TARGET_KIND_STAT
        payload["target_slug"] = WEAPON_DAMAGE
    elif target_kind == "weapon_damage_dice":
        payload["target_kind"] = TARGET_KIND_STAT
        payload["target_slug"] = WEAPON_DAMAGE_DICE
    elif target_kind == WEAPON_MANEUVER_DAMAGE:
        payload["target_kind"] = WEAPON_MANEUVER_DAMAGE
    elif target_kind == WEAPON_MASTERY_BONUS:
        payload["target_kind"] = WEAPON_MASTERY_BONUS
        payload["effect_description"] = payload["effect_description"] or WEAPON_MASTERY_EFFECT_DESCRIPTION
    elif target_kind == "bonus_spell":
        payload["target_slug"] = "bonus"
    elif target_kind == "trait":
        slug = str(row_data.get("target_trait") or "").strip()
        gender = str(row_data.get("trait_gender") or "").strip()
        if gender and gender not in Character.Gender.values:
            raise ValidationError({
                "magic_modifier_payloads": "Ungültiges Geschlecht.",
            })
        trait = Trait.objects.filter(slug=slug).first()
        if not trait:
            raise ValidationError({
                "magic_modifier_payloads": "Bitte einen Trait auswählen.",
            })
        if gender and not trait.is_available_for_gender(gender):
            raise ValidationError({
                "magic_modifier_payloads": (
                    "Das Geschlecht ist für diesen Trait nicht erlaubt."
                ),
            })
        payload["trait_gender"] = gender
        payload["target_slug"] = slug
    elif target_kind == TARGET_KIND_SKILL:
        skill_ids = _positive_int_list(row_data.get("target_skills"))
        if not skill_ids:
            skill_ids = _positive_int_list([row_data.get("target_skill")])
        skills = list(Skill.objects.filter(pk__in=skill_ids).order_by("pk"))
        if not skills:
            return None
        payload["target_skill"] = skills[0]
        payload["target_skills"] = skills
        # target_slug must stay empty when target_skill FK is set (only one selector allowed)
    elif target_kind == TARGET_KIND_CATEGORY:
        category_id = int(row_data.get("target_skill_category") or 0)
        if category_id <= 0:
            return None
        payload["target_skill_category"] = SkillCategory.objects.get(pk=category_id)
        # target_slug must stay empty when target_skill_category FK is set (only one selector allowed)
    elif target_kind == TARGET_KIND_ITEM:
        item_id = int(row_data.get("target_item") or 0)
        if item_id <= 0:
            return None
        payload["target_item"] = Item.objects.get(pk=item_id)
    elif target_kind == TARGET_KIND_ITEM_CATEGORY:
        target_slug = str(row_data.get("target_item_category") or "").strip()
        if not target_slug:
            return None
        payload["target_slug"] = target_slug
    elif target_kind == "spell_focus":
        targets = row_data.get("target_schools") or []
        school_ids = _positive_int_list(targets)
        aspect_ids = _positive_int_list([
            str(value).removeprefix("aspect:")
            for value in targets if str(value).startswith("aspect:")
        ] + list(row_data.get("target_aspects") or []))
        valid_ids = set(School.objects.filter(
            pk__in=school_ids,
        ).values_list("pk", flat=True))
        valid_aspects = set(Aspect.objects.filter(
            pk__in=aspect_ids,
        ).values_list("pk", flat=True))
        if (not (school_ids or aspect_ids) or set(school_ids) != valid_ids
                or set(aspect_ids) != valid_aspects):
            raise ValidationError({
                "magic_modifier_payloads": (
                    "Bitte gültige Fokus-Schulen oder Aspekte wählen."
                ),
            })
        payload["target_schools"] = school_ids
        payload["target_aspects"] = aspect_ids
        from charsheet.focus import normalize_focus_targets

        payload["focus_targets"] = normalize_focus_targets(
            row_data.get("focus_targets", []), school_ids,
        )
    elif target_kind in {"school_level", "school_level_grant"}:
        key = str(row_data.get("target_school_level") or "").strip()
        valid = key == "*"
        if key.startswith("type:"):
            type_id = key.removeprefix("type:")
            valid = type_id.isdecimal() and SchoolType.objects.filter(
                pk=type_id,
            ).exists()
        elif key.isdecimal():
            valid = School.objects.filter(pk=key).exists()
        if not valid:
            raise ValidationError({
                "magic_modifier_payloads": (
                    "Bitte ein gültiges Schulziel wählen."
                ),
            })
        payload["target_slug"] = key
    elif target_kind == TARGET_KIND_SPECIALIZATION:
        specialization_id = int(row_data.get("target_specialization") or 0)
        if specialization_id <= 0:
            return None
        payload["target_specialization"] = Specialization.objects.get(pk=specialization_id)
    else:
        raise ValidationError({"magic_modifier_target_kind": "Unsupported magic modifier target."})

    return payload


def _read_magic_modifier_payload(post_data) -> dict[str, object] | None:
    """Read one optional legacy magic-item modifier from the shop form."""
    target_kind = str(
        post_data.get("magic_modifier_target_kind") or "",
    ).strip()
    focus_targets = []
    if target_kind == "spell_focus":
        try:
            focus_targets = json.loads(
                post_data.get("magic_modifier_focus_targets") or "[]",
            )
        except (TypeError, ValueError) as exc:
            raise ValidationError("Ungültige spirituelle Fokusziele.") from exc
    return _build_magic_modifier_payload(
        target_kind,
        post_data.get("magic_modifier_value", 0),
        {
            "target_stat": post_data.get("magic_modifier_target_stat"),
            "target_wound_stage_position": post_data.get(
                "magic_modifier_wound_stage_position"
            ),
            "target_movement": post_data.get("magic_modifier_target_movement"),
            "target_rule_flag": post_data.get("magic_modifier_target_rule_flag"),
            "target_attribute": post_data.get("magic_modifier_target_attribute"),
            "target_skill": post_data.get("magic_modifier_target_skill"),
            "target_skill_category": post_data.get("magic_modifier_target_skill_category"),
            "target_item": post_data.get("magic_modifier_target_item"),
            "target_item_category": post_data.get("magic_modifier_target_item_category"),
            "target_specialization": post_data.get("magic_modifier_target_specialization"),
            "target_school_level": post_data.get(
                "magic_modifier_target_school_level"
            ),
            "target_schools": (
                post_data.getlist("magic_modifier_target_schools")
                if hasattr(post_data, "getlist")
                else post_data.get("magic_modifier_target_schools", [])
            ),
            **({"focus_targets": focus_targets}
               if "magic_modifier_focus_targets" in post_data else {}),
            "effect_description": post_data.get("magic_modifier_effect_description"),
            "rules_text": post_data.get("magic_modifier_rules_text"),
            "toggleable": post_data.get("magic_modifier_toggleable"),
        },
    )


def _read_magic_modifier_payloads(post_data) -> list[dict[str, object]]:
    """Read zero or more magic-item modifier definitions from the shop form."""
    raw_payloads = str(post_data.get("magic_modifier_payloads") or "").strip()
    if not raw_payloads:
        legacy_payload = _read_magic_modifier_payload(post_data)
        return [legacy_payload] if legacy_payload is not None else []

    try:
        decoded_payloads = json.loads(raw_payloads)
    except json.JSONDecodeError as exc:
        raise ValidationError({"magic_modifier_payloads": "Ungültige Magie-Effekte."}) from exc

    if not isinstance(decoded_payloads, list):
        raise ValidationError({"magic_modifier_payloads": "Ungültige Magie-Effekte."})

    payloads: list[dict[str, object]] = []
    for index, entry in enumerate(decoded_payloads):
        if not isinstance(entry, dict):
            raise ValidationError({"magic_modifier_payloads": "Ungültige Magie-Effekte."})
        entry = dict(entry)
        entry["display_order"] = index
        payload = _build_magic_modifier_payload(
            str(entry.get("target_kind") or "").strip(),
            entry.get("value", 0),
            entry,
        )
        if payload is not None:
            if payload.get("target_kind") in {WEAPON_MANEUVER_DAMAGE, WEAPON_MASTERY_BONUS}:
                value = payload.get("value", 0) or 0
                effect_description = str(payload.get("effect_description") or "").strip()
                rules_text = str(payload.get("rules_text") or "").strip()
                scale_source = str(payload.get("scale_source") or "")
                scale_divisor = payload.get("scale_divisor")
                grouping_payload = {
                    key: payload[key]
                    for key in ("display_group", "display_group_append")
                    if key in payload
                }
                scale_payload = (
                    {"scale_source": scale_source, "scale_divisor": scale_divisor}
                    if scale_source and scale_divisor
                    else {}
                )
                semantic_effect_ids = [
                    int(value)
                    for value in payload.get("semantic_effect_ids", [])
                    if str(value).isdigit()
                ]
                first_effect_id = semantic_effect_ids[:1]
                second_effect_id = semantic_effect_ids[1:2]
                first_effect_payload = (
                    {"semantic_effect_ids": first_effect_id}
                    if first_effect_id
                    else {}
                )
                second_effect_payload = (
                    {"semantic_effect_ids": second_effect_id}
                    if second_effect_id
                    else {}
                )
                base_item_effect_ids = _positive_int_list(
                    payload.get("base_item_effect_ids")
                )
                single_id = payload.get("base_item_effect_id")
                if not base_item_effect_ids and single_id:
                    base_item_effect_ids = [single_id]
                if len(base_item_effect_ids) >= 2:
                    maneuver_id, damage_id = base_item_effect_ids[:2]
                    first_effect_payload["base_item_effect_id"] = maneuver_id
                    second_effect_payload["base_item_effect_id"] = damage_id
                elif base_item_effect_ids:
                    # Resolve a lone link by target when saving the instance.
                    for part in (first_effect_payload, second_effect_payload):
                        part["base_item_effect_ids"] = base_item_effect_ids
                shared_condition_payload = {
                    key: list(payload[key])
                    for key in ("condition_races", "condition_schools")
                    if key in payload
                }
                shared_condition_payload["operator"] = payload.get(
                    "operator", "",
                )
                first_effect_payload.update(shared_condition_payload)
                second_effect_payload.update(shared_condition_payload)
                if payload.get("semantic_effect_source"):
                    first_effect_payload["semantic_effect_source"] = payload[
                        "semantic_effect_source"
                    ]
                    second_effect_payload["semantic_effect_source"] = payload[
                        "semantic_effect_source"
                    ]
                payloads.extend(
                    [
                        {
                            "target_kind": TARGET_KIND_STAT,
                            "value": value,
                            "effect_description": effect_description,
                            "display_order": index,
                            "target_slug": MELEE_MANEUVERS,
                            **scale_payload,
                            "target_skill": None,
                            "target_skill_category": None,
                            "target_item": None,
                            "target_specialization": None,
                            **grouping_payload,
                            "counter_enabled": bool(
                                payload.get("counter_enabled", False)),
                            "counter_min": payload.get("counter_min"),
                            "counter_max": payload.get("counter_max"),
                            "counter_value": int(
                                payload.get("counter_value") or 0),
                            **({"active_flag": bool(payload.get("active_flag", True))} if "active_flag" in payload else {}),
                            **({"toggleable": bool(payload.get("toggleable", False))} if "toggleable" in payload else {}),
                            **({"toggle_state_inverted": bool(
                                payload.get("toggle_state_inverted", False)
                                )} if "toggle_state_inverted" in payload else {}),
                            **({"rules_text": rules_text} if rules_text else {}),
                            **first_effect_payload,
                        },
                        {
                            "target_kind": TARGET_KIND_STAT,
                            "value": value,
                            "effect_description": effect_description,
                            "display_order": index,
                            "target_slug": WEAPON_DAMAGE,
                            **scale_payload,
                            "target_skill": None,
                            "target_skill_category": None,
                            "target_item": None,
                            "target_specialization": None,
                            **grouping_payload,
                            "counter_enabled": bool(
                                payload.get("counter_enabled", False)),
                            "counter_min": payload.get("counter_min"),
                            "counter_max": payload.get("counter_max"),
                            "counter_value": int(
                                payload.get("counter_value") or 0),
                            **({"active_flag": bool(payload.get("active_flag", True))} if "active_flag" in payload else {}),
                            **({"toggleable": bool(payload.get("toggleable", False))} if "toggleable" in payload else {}),
                            **({"toggle_state_inverted": bool(
                                payload.get("toggle_state_inverted", False)
                                )} if "toggle_state_inverted" in payload else {}),
                            **({"rules_text": rules_text} if rules_text else {}),
                            **second_effect_payload,
                        },
                    ]
                )
            else:
                payloads.append(payload)
    return payloads


def _read_rune_payloads(post_data) -> list[dict[str, object]]:
    """Read rune payloads from POST data.

    Returns a list of dicts with keys: rune_id (int), specification (str), slot (int).
    Prefers the JSON ``rune_payloads`` field; falls back to legacy ``runes`` checkboxes.
    """
    raw = str(post_data.get("rune_payloads") or "").strip()
    if raw:
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if not isinstance(decoded, list):
            return []
        payloads: list[dict[str, object]] = []
        for entry in decoded:
            if not isinstance(entry, dict):
                continue
            try:
                rune_id = int(entry.get("rune_id") or 0)
            except (TypeError, ValueError):
                continue
            if rune_id <= 0:
                continue
            try:
                slot = max(1, int(entry.get("slot") or 1))
            except (TypeError, ValueError):
                slot = 1
            try:
                crafter_level = min(10, max(0, int(entry.get("crafter_level") or 0)))
            except (TypeError, ValueError):
                crafter_level = 0
            payloads.append({
                "rune_id": rune_id,
                "specification": str(entry.get("specification") or "").strip(),
                "slot": slot,
                "crafter_level": crafter_level,
            })
        return payloads

    # Legacy fallback: plain rune checkboxes, no specification, slot=1
    rune_ids: list[int] = []
    for raw_value in _read_many_values(post_data, "runes"):
        try:
            rune_ids.append(int(raw_value))
        except (TypeError, ValueError):
            continue
    return [
        {"rune_id": rune_id, "specification": "", "slot": 1, "crafter_level": 0}
        for rune_id in sorted(set(rune_ids))
    ]


def _magic_payload_to_semantic_effect_kwargs(payload: dict[str, object]) -> dict[str, object] | None:
    """Map one existing magic-effect payload into the item semantic-effect schema."""
    grouping_kwargs: dict[str, object] = {}
    try:
        display_group = int(payload.get("display_group"))
    except (TypeError, ValueError):
        display_group = None
    if display_group is not None:
        grouping_kwargs["display_group"] = display_group
    if bool(payload.get("display_group_append", False)):
        grouping_kwargs["display_group_append"] = True

    target_kind = str(payload.get("target_kind") or "")
    is_counter = target_kind == "counter"
    if target_kind in {TEXT_TARGET_KIND, "counter"}:
        rules_text = str(payload.get("rules_text") or payload.get("effect_description") or "").strip()
        if not rules_text:
            return None
        return {
            "sort_order": int(payload.get("display_order") or 0),
            "target_domain": str(TargetDomain.METADATA.value),
            "target_key": "counter" if is_counter else "rules_text",
            "operator": str(ModifierOperator.OVERRIDE.value),
            "mode": "flat",
            "value": "",
            "notes": "",
            "rules_text": rules_text,
            "active_flag": bool(payload.get("active_flag", True)),
            "counter_enabled": is_counter or bool(
                payload.get("counter_enabled", False)
            ),
            "counter_min": payload.get("counter_min"),
            "counter_max": payload.get("counter_max"),
            "counter_value": int(payload.get("counter_value") or 0),
            "toggleable": bool(payload.get("toggleable", False)),
            "toggle_state_inverted": bool(payload.get("toggle_state_inverted", False)),
            **grouping_kwargs,
            "metadata": {
                "ui_target_kind": target_kind,
                "legacy_target_kind": target_kind,
                **(
                    {"base_item_effect_id": int(payload["base_item_effect_id"])}
                    if payload.get("base_item_effect_id")
                    else {}
                ),
            },
        }

    target_kind = str(payload.get("target_kind") or "")
    target_slug = str(payload.get("target_slug") or "")
    target_domain = TargetDomain.METADATA
    target_key = target_slug
    infinite = str(payload.get("value")).lower() == "inf"
    numeric_value = Decimal(
        "0" if infinite else str(payload.get("value") or 0).replace(",", "."),
    )
    operator = (
        ModifierOperator.FLAT_SUB if numeric_value < 0
        else ModifierOperator.FLAT_ADD
    )
    value = abs(numeric_value)
    if payload.get("operator") in MAGIC_VALUE_OPERATORS:
        operator = ModifierOperator(payload["operator"])
        value = numeric_value
        if operator in DIVISION_OPERATORS and value == 0:
            raise ValidationError({
                "magic_modifier_payloads": (
                    "Division durch null ist nicht erlaubt."
                ),
            })

    if target_kind == TARGET_KIND_ATTRIBUTE:
        target_domain = TargetDomain.ATTRIBUTE
    elif target_kind == "bonus_spell":
        target_domain = TargetDomain.SPELL_GRANT
    elif target_kind == "spell_focus":
        target_domain = TargetDomain.SPELL_FOCUS
    elif target_kind in {"school_level", "school_level_grant"}:
        target_domain = TargetDomain.SCHOOL_LEVEL
    elif target_kind in {ARTIFACT_RANK, CP_BUDGET, ADDITIONAL_ARCANE_POWER}:
        target_domain = (
            TargetDomain.DERIVED_STAT
            if target_kind == ADDITIONAL_ARCANE_POWER
            else TargetDomain.RESOURCE
        )
        target_key = target_kind
    elif target_kind == "wound_stage":
        target_domain = TargetDomain.DERIVED_STAT
        operator = ModifierOperator.FLAT_ADD
    elif target_kind in dict(RELOAD_TIME_CHOICES):
        target_domain = TargetDomain.COMBAT
        target_key = target_kind
    elif target_kind == TARGET_KIND_STAT:
        if target_slug == WOUND_STAGE:
            raise ValidationError({
                "magic_modifier_payloads": (
                    "Bitte Wundstufe einfügen und eine konkrete "
                    "Position auswählen."
                ),
            })
        if target_slug in {value for value, _label in RULE_FLAG_CHOICES}:
            target_domain = TargetDomain.RULE_FLAG
            operator = (
                ModifierOperator.SET_FLAG if numeric_value
                else ModifierOperator.UNSET_FLAG
            )
            value = True if operator == ModifierOperator.SET_FLAG else False
        elif target_slug in {MELEE_MANEUVERS, WEAPON_DAMAGE, WEAPON_DAMAGE_DICE} or target_slug.startswith("dmg_"):
            target_domain = TargetDomain.COMBAT
        else:
            target_domain = TargetDomain.DERIVED_STAT
    elif target_kind == TARGET_KIND_MOVEMENT:
        target_domain = TargetDomain.MOVEMENT
    elif target_kind == "trait":
        target_domain = TargetDomain.TRAIT
    elif target_kind == TARGET_KIND_SKILL:
        target_domain = TargetDomain.SKILL
        target_skill = payload.get("target_skill")
        target_key = str(getattr(target_skill, "slug", "") or target_slug)
    elif target_kind == TARGET_KIND_CATEGORY:
        target_domain = TargetDomain.SKILL_CATEGORY
        target_category = payload.get("target_skill_category")
        target_key = str(getattr(target_category, "slug", "") or target_slug)
    elif target_kind == TARGET_KIND_ITEM_CATEGORY:
        target_domain = TargetDomain.ITEM_CATEGORY
    elif target_kind == TARGET_KIND_SPECIALIZATION:
        target_domain = TargetDomain.SPECIALIZATION
        target_specialization = payload.get("target_specialization")
        target_key = str(getattr(target_specialization, "id", "") or target_slug)
    elif target_kind == TARGET_KIND_ITEM:
        target_domain = TargetDomain.ITEM
        target_item = payload.get("target_item")
        target_key = str(getattr(target_item, "id", "") or target_slug)

    if infinite:
        if (target_domain != TargetDomain.DERIVED_STAT
                or operator != ModifierOperator.OVERRIDE):
            raise ValidationError({
                "magic_modifier_payloads":
                    "Unendlich gilt nur für abgeleitete Werte.",
            })
        operator = ModifierOperator.OVERRIDE
        value = "inf"

    metadata = {
        "ui_target_kind": target_kind,
        "target_skill_id": getattr(payload.get("target_skill"), "id", None),
        "target_skill_category_id": getattr(payload.get("target_skill_category"), "id", None),
        "target_item_id": getattr(payload.get("target_item"), "id", None),
        "target_specialization_id": getattr(payload.get("target_specialization"), "id", None),
        "legacy_target_kind": target_kind,
        "legacy_target_slug": target_slug,
        "base_item_effect_id": payload.get("base_item_effect_id"),
    }
    if target_kind == "trait":
        metadata["trait_gender"] = payload.get("trait_gender")
    if target_kind == "school_level_grant":
        metadata["include_unlearned_schools"] = True
    if target_kind == "spell_focus" and payload.get("focus_targets"):
        metadata["focus_targets"] = payload["focus_targets"]
    if payload.get("target_skills"):
        skills = payload["target_skills"]
        metadata["target_skill_ids"] = [skill.pk for skill in skills]
        metadata["target_skill_slugs"] = [skill.slug for skill in skills]
    if target_kind == "wound_stage":
        metadata[WOUND_STAGE_POSITION_METADATA_KEY] = (
            payload["target_wound_stage_position"]
        )
    effect_description = str(payload.get("effect_description") or "").strip()
    rules_text = str(payload.get("rules_text") or "").strip()
    if target_domain == TargetDomain.DERIVED_STAT and target_key in CONDITIONAL_CORE_STAT_TARGETS and effect_description:
        metadata["condition_text"] = " ".join(effect_description.split())
    return {
        "sort_order": int(payload.get("display_order") or 0),
        "target_domain": str(getattr(target_domain, "value", target_domain)),
        "target_key": str(target_key or ""),
        "operator": str(getattr(operator, "value", operator)),
        "mode": "flat",
        "value": str(value).lower() if isinstance(value, bool) else str(value),
        "scale_source": str(payload.get("scale_source") or ""),
        "scale_divisor": payload.get("scale_divisor"),
        "notes": "" if metadata.get("condition_text") else effect_description,
        "rules_text": rules_text,
        "active_flag": bool(payload.get("active_flag", True)),
        "counter_enabled": bool(payload.get("counter_enabled", False)),
        "counter_min": payload.get("counter_min"),
        "counter_max": payload.get("counter_max"),
        "counter_value": int(payload.get("counter_value") or 0),
        "toggleable": bool(payload.get("toggleable", False)),
        "toggle_state_inverted": bool(payload.get("toggle_state_inverted", False)),
        **grouping_kwargs,
        "metadata": {key: value for key, value in metadata.items() if value not in (None, "")},
    }


def _magic_effect_kwargs_signature(
    kwargs: dict[str, object],
    *,
    condition_races: list[int] | None = None,
    condition_schools: list[int] | None = None,
    target_schools: list[int] | None = None,
    target_aspects: list[int] | None = None,
) -> str:
    """Return a semantic duplicate key for persisted magic effect rows."""
    comparable = {
        key: value
        for key, value in kwargs.items()
        if key not in {"sort_order"}
    }
    if condition_races is not None:
        comparable["condition_races"] = sorted(condition_races)
    if condition_schools is not None:
        comparable["condition_schools"] = sorted(condition_schools)
    if target_schools is not None:
        comparable["target_schools"] = sorted(target_schools)
    if target_aspects is not None:
        comparable["target_aspects"] = sorted(target_aspects)
    return json.dumps(comparable, sort_keys=True, default=str)


def _semantic_effect_matches_magic_payload(
    effect: ItemSemanticEffect,
    kwargs: dict[str, object],
    *,
    condition_races: list[int],
    condition_schools: list[int],
    target_schools: list[int] | None = None,
    target_aspects: list[int] | None = None,
) -> bool:
    """Return whether one editor payload leaves a base-item effect unchanged."""
    for field_name, incoming_value in kwargs.items():
        if field_name in {"metadata", "notes", "sort_order"}:
            continue
        current_value = getattr(effect, field_name)
        if field_name in {"scale_divisor", "display_group"}:
            current_value = current_value or None
            incoming_value = incoming_value or None
        elif field_name == "value":
            current_value = str(current_value)
            incoming_value = str(incoming_value)
        if current_value != incoming_value:
            return False

    current_metadata = dict(effect.metadata or {})
    incoming_metadata = dict(kwargs.get("metadata") or {})
    if current_metadata.get("trait_gender") != incoming_metadata.get(
        "trait_gender",
    ):
        return False
    if current_metadata.get("focus_targets", []) != incoming_metadata.get(
        "focus_targets", [],
    ):
        return False
    if bool(current_metadata.get("include_unlearned_schools")) != bool(
        incoming_metadata.get("include_unlearned_schools")
    ):
        return False
    if effect.target_domain == TargetDomain.SKILL:
        current_skills = (
            current_metadata.get("target_skill_slugs") or [effect.target_key]
        )
        incoming_skills = (
            incoming_metadata.get("target_skill_slugs") or [kwargs["target_key"]]
        )
        if set(current_skills) != set(incoming_skills):
            return False
    current_description = str(
        current_metadata.get("condition_text") or effect.notes or ""
    ).strip()
    incoming_description = str(
        incoming_metadata.get("condition_text") or kwargs.get("notes") or ""
    ).strip()
    return (
        current_description == incoming_description
        and set(effect.target_schools.values_list("id", flat=True))
        == set(target_schools or [])
        and set(effect.target_aspects.values_list("id", flat=True))
        == set(target_aspects or [])
        and set(effect.condition_races.values_list("id", flat=True))
        == set(condition_races)
        and set(effect.condition_schools.values_list("id", flat=True))
        == set(condition_schools)
    )


def _save_magic_modifiers(*, source_model, source_id: int, magic_modifier_payloads: list[dict[str, object]]) -> None:
    """Persist magic item semantic effects for one item source.

    The public helper name stays for compatibility with older call sites, but
    new item rules are persisted as ItemSemanticEffect rows.
    """
    if source_model is Item:
        effect_model = ItemSemanticEffect
        effect_filter = {"item_id": source_id}
    else:
        effect_model = CharacterItemSemanticEffect
        effect_filter = {"character_item_id": source_id}
    existing_effects = {
        int(effect.pk): effect
        for effect in effect_model.objects.filter(**effect_filter).prefetch_related(
            "condition_races",
            "condition_schools",
        )
    }
    existing_effects_by_base_id: dict[int, CharacterItemSemanticEffect] = {}
    base_effects: dict[int, ItemSemanticEffect] = {}
    if source_model is not Item:
        character_item = CharacterItem.objects.select_related(
            "item__item_type", "item").get(pk=source_id)
        base_effects = {
            int(effect.pk): effect
            for effect in ItemSemanticEffect.objects.filter(
                item_id=character_item.item_id
            ).prefetch_related("condition_races", "condition_schools")
        }
        for effect in existing_effects.values():
            try:
                base_id = int(dict(effect.metadata or {}).get("base_item_effect_id"))
            except (TypeError, ValueError):
                continue
            existing_effects_by_base_id[base_id] = effect
    kept_effect_ids: set[int] = set()
    seen_signatures: set[str] = set()
    for payload in magic_modifier_payloads:
        kwargs = _magic_payload_to_semantic_effect_kwargs(payload)
        if kwargs is None:
            continue
        target_schools = (
            _positive_int_list(payload.get("target_schools"))
            if kwargs["target_domain"] == "spell_focus" else []
        )
        target_aspects = (
            _positive_int_list(payload.get("target_aspects"))
            if kwargs["target_domain"] == "spell_focus" else []
        )
        condition_races = (
            _positive_int_list(payload.get("condition_races"))
            if "condition_races" in payload
            else None
        )
        condition_schools = (
            _positive_int_list(payload.get("condition_schools"))
            if "condition_schools" in payload
            else None
        )
        try:
            base_item_effect_id = int(payload.get("base_item_effect_id") or 0)
        except (TypeError, ValueError):
            base_item_effect_id = 0
        if (
            not base_item_effect_id
            and kwargs["target_key"] in {MELEE_MANEUVERS, WEAPON_DAMAGE}
        ):
            base_item_effect_id = next((
                pk for pk in payload.get("base_item_effect_ids", [])
                if pk in base_effects
                and base_effects[pk].target_key == kwargs["target_key"]
            ), 0)
        base_effect = base_effects.get(base_item_effect_id)
        counter_effect = existing_effects_by_base_id.get(base_item_effect_id)
        if counter_effect is None and (
            source_model is Item
            or payload.get("semantic_effect_source") == "character_item"
        ):
            counter_effect = next((
                existing_effects[int(effect_id)]
                for effect_id in payload.get("semantic_effect_ids", [])
                if str(effect_id).isdigit()
                and int(effect_id) in existing_effects
            ), None)
        if counter_effect is not None:
            count = counter_effect.counter_value
            if kwargs["counter_min"] is not None:
                count = max(count, kwargs["counter_min"])
            if kwargs["counter_max"] is not None:
                count = min(count, kwargs["counter_max"])
            kwargs["counter_value"] = count
        if source_model is Item or base_effect is None:
            kwargs["metadata"].pop("base_item_effect_id", None)
            base_item_effect_id = 0
        else:
            kwargs["metadata"]["base_item_effect_id"] = base_item_effect_id
            if condition_races is None:
                condition_races = list(
                    base_effect.condition_races.values_list("id", flat=True)
                )
            if condition_schools is None:
                condition_schools = list(
                    base_effect.condition_schools.values_list("id", flat=True)
                )
            if _semantic_effect_matches_magic_payload(
                base_effect,
                kwargs,
                condition_races=condition_races,
                condition_schools=condition_schools,
                target_schools=target_schools,
                target_aspects=target_aspects,
            ):
                continue
        signature = _magic_effect_kwargs_signature(
            kwargs,
            condition_races=condition_races,
            condition_schools=condition_schools,
            target_schools=target_schools,
            target_aspects=target_aspects,
        )
        payload_effect_ids = [
            int(value)
            for value in payload.get("semantic_effect_ids", [])
            if str(value).isdigit()
        ]
        if (
            source_model is not Item
            and payload.get("semantic_effect_source") == "item"
        ):
            payload_effect_ids = []
        existing_effect = next(
            (
                existing_effects[effect_id]
                for effect_id in payload_effect_ids
                if effect_id in existing_effects
                and effect_id not in kept_effect_ids
            ),
            None,
        )
        if existing_effect is None and base_item_effect_id:
            candidate = existing_effects_by_base_id.get(base_item_effect_id)
            if candidate is not None and int(candidate.pk) not in kept_effect_ids:
                existing_effect = candidate
        if (existing_effect is None and signature in seen_signatures
                and kwargs["target_domain"] != "spell_focus"):
            continue
        seen_signatures.add(signature)
        metadata_source = (
            dict(existing_effect.metadata or {})
            if existing_effect is not None
            else dict(base_effect.metadata or {}) if base_effect is not None else {}
        )
        for key in (
            "ui_target_kind",
            "focus_targets",
            "target_skill_id",
            "target_skill_ids",
            "target_skill_slugs",
            "target_skill_category_id",
            "target_item_id",
            "target_specialization_id",
            "legacy_target_kind",
            "legacy_target_slug",
            "trait_gender",
            "include_unlearned_schools",
            "base_item_effect_id",
            "condition_text",
        ):
            metadata_source.pop(key, None)
        metadata_source.update(dict(kwargs.get("metadata") or {}))
        kwargs["metadata"] = metadata_source
        if existing_effect is None:
            if base_effect is not None:
                copied_fields = {
                    field_name: getattr(base_effect, field_name)
                    for field_name in (
                        "value_min",
                        "value_max",
                        "formula",
                        "scaling",
                        "stack_behavior",
                        "condition_set",
                        "priority",
                        "visibility",
                        "hidden",
                        "sheet_relevant",
                    )
                }
                copied_fields.update(kwargs)
                effect = effect_model(**effect_filter, **copied_fields)
            else:
                effect = effect_model(**effect_filter, **kwargs)
        else:
            effect = existing_effect
            for field_name, value in kwargs.items():
                setattr(effect, field_name, value)
        effect.full_clean()
        effect.save()
        effect.target_schools.set(target_schools)
        effect.target_aspects.set(target_aspects)
        if condition_races is not None:
            effect.condition_races.set(condition_races)
        if condition_schools is not None:
            effect.condition_schools.set(condition_schools)
        kept_effect_ids.add(int(effect.pk))
    stale_ids = [
        effect_id
        for effect_id in existing_effects
        if effect_id not in kept_effect_ids
    ]
    if stale_ids:
        effect_model.objects.filter(**effect_filter, pk__in=stale_ids).delete()


def _normalize_redundant_character_item_overrides(
    character_item: CharacterItem,
    weapon: WeaponStats | RangedWeaponStats | None,
) -> None:
    """Keep concrete overrides sparse by clearing values equal to base data."""
    item = character_item.item
    comparisons = {
        "name_override": item.name,
        "price_override": item.price,
        "weight_override": item.weight,
        "size_class_override": item.size_class,
        "description": item.description or "",
    }
    if not character_item.purchased_with_cp and not hasattr(item, "cpstats"):
        comparisons["invested_cp"] = item.invested_cp
    if weapon is not None:
        comparisons.update(
            {
                "weapon_type_override": weapon.weapon_type,
                "weapon_maneuver_attribute_override": (
                    weapon.maneuver_attribute_mode
                ),
                "weapon_damage_dice_amount_override": weapon.damage_dice_amount,
                "weapon_damage_dice_faces_override": weapon.damage_dice_faces,
                "weapon_damage_flat_bonus_override": weapon.damage_flat_bonus,
                "weapon_damage_flat_operator_override": weapon.damage_flat_operator,
                "weapon_damage_type_override": weapon.damage_type,
            }
        )
    if isinstance(weapon, RangedWeaponStats):
        comparisons["weapon_min_st_override"] = weapon.minimum_strength
    elif isinstance(weapon, WeaponStats):
        comparisons.update(
            {
                "weapon_exclude_strength_modifier_override": (
                    weapon.exclude_strength_modifier
                ),
                "weapon_min_st_override": weapon.min_st,
                "weapon_damage_source_override": weapon.damage_source,
                "weapon_wield_mode_override": weapon.wield_mode,
                "weapon_h2_dice_amount_override": weapon.h2_dice_amount,
                "weapon_h2_dice_faces_override": weapon.h2_dice_faces,
                "weapon_h2_flat_bonus_override": weapon.h2_flat_bonus,
                "weapon_h2_flat_operator_override": weapon.h2_flat_operator,
                "weapon_h2_damage_type_override": weapon.h2_damage_type,
            }
        )
    armor = getattr(item, "armorstats", None)
    if armor is not None:
        comparisons.update(
            {
                "armor_rs_total_override": armor.rs_total,
                "armor_encumbrance_override": armor.encumbrance,
                "armor_min_st_override": armor.min_st,
            }
        )
    shield = getattr(item, "shieldstats", None)
    if shield is not None:
        comparisons.update(
            {
                "shield_rs_override": shield.rs,
                "shield_encumbrance_override": shield.encumbrance,
                "shield_min_st_override": shield.min_st,
                "shield_parade_bonus_override": shield.parade_bonus,
            }
        )
    for field_name, base_value in comparisons.items():
        current = getattr(character_item, field_name)
        current_id = getattr(current, "pk", current)
        base_id = getattr(base_value, "pk", base_value)
        if current_id == base_id:
            model_field = character_item._meta.get_field(field_name)
            setattr(character_item, field_name, "" if getattr(model_field, "empty_strings_allowed", False) else None)


def apply_character_item_modifications(
    character_item: CharacterItem,
    post_data,
    files_data=None,
    *,
    charge_character_costs: bool = True,
    allow_catalog_flags: bool = True,
) -> bool:
    """Persist one owned-item modification including quality, runes, magic, and costs."""
    item = character_item.item
    type_slug = str(post_data.get("item_type") or "").strip()
    category = character_item.effective_item_type
    if type_slug:
        category = ItemType.objects.filter(pk=type_slug).first()
        if category is None or (
            not category.is_active
            and type_slug != character_item.effective_item_type.pk
        ):
            return False
    name = str(post_data.get("name") or "").strip() or item.name
    price = _read_int(post_data, "price", item.price, minimum=0)
    weight = _read_decimal(post_data, "weight", item.weight)
    size_class = str(post_data.get("size_class") or item.size_class).strip() or item.size_class
    quality = _read_quality(post_data, "quality", character_item.quality or character_item.item.default_quality)
    invested_cp = _read_int(post_data, "invested_cp", character_item.invested_cp or item.invested_cp or 0, minimum=0)
    invested_cp_steps = str(item.invested_cp_steps or "").strip()
    if character_item.purchased_with_cp or (
        character_item.invested_cp and hasattr(item, "cpstats")
    ):
        invested_cp = character_item.invested_cp
        invested_cp_steps = ""
    experience_cost = _read_int(post_data, "experience_cost", 0, minimum=0)
    money_cost = _read_int(post_data, "money_cost", 0, minimum=0)
    not_buyable = bool(post_data.get("not_buyable"))
    not_sellable = bool(post_data.get("not_sellable"))
    image = None if files_data is None else files_data.get("image")
    remove_image = bool(post_data.get("remove_image"))
    rune_payloads = _read_rune_payloads(post_data)
    description = str(post_data.get("description") or "").strip()
    visible_magic_effect_summary = str(post_data.get("magic_effect_summary") or "").strip()
    magic_modifier_payloads = _read_magic_modifier_payloads(post_data)
    magic_effect_summary = visible_magic_effect_summary
    is_magic = bool(magic_modifier_payloads) or bool(visible_magic_effect_summary)
    if not _cp_matches_steps(invested_cp, invested_cp_steps):
        return False
    weapon_stats = None
    if category.supports_weapon_stats and any(
        key.startswith("weapon_") for key in post_data
    ):
        engine = ItemEngine(character_item)
        weapon_stats = (
            engine._get_ranged_weapon_stats() or engine._get_weapon_stats()
        )
    armor_stats = getattr(item, "armorstats", None)
    if armor_stats is None and category.supports_armor_stats:
        armor_stats = ArmorStats()
    shield_stats = getattr(item, "shieldstats", None)
    weapon_damage_source = None
    if isinstance(weapon_stats, WeaponStats):
        damage_source_id = _read_int(post_data, "weapon_damage_source", getattr(weapon_stats.damage_source, "id", 0), minimum=0)
        if damage_source_id > 0:
            weapon_damage_source = DamageSource.objects.get(pk=damage_source_id)

    # Deduplicate (rune_id, slot) pairs
    seen_slots: set[tuple[int, int]] = set()
    filtered_payloads: list[dict[str, object]] = []
    for payload in rune_payloads:
        rune_id = int(payload["rune_id"])
        slot = int(payload["slot"])
        key = (rune_id, slot)
        if key in seen_slots:
            continue
        seen_slots.add(key)
        filtered_payloads.append(payload)

    # Fetch valid rune objects
    payload_rune_ids = list({int(p["rune_id"]) for p in filtered_payloads})
    runes_by_id = {rune.id: rune for rune in Rune.objects.filter(pk__in=payload_rune_ids)}

    # Enforce allow_multiple: drop extra slots for runes that don't allow it
    final_payloads: list[tuple[Rune, str, int, int]] = []
    for payload in filtered_payloads:
        rune = runes_by_id.get(int(payload["rune_id"]))
        if rune is None:
            continue
        allowed_item_types = set(rune.allowed_item_types or [])
        if (
            allowed_item_types
            and category.pk not in allowed_item_types
        ):
            continue
        slot = int(payload["slot"])
        if slot > 1 and not rune.allow_multiple:
            continue
        final_payloads.append((rune, str(payload["specification"]), slot, int(payload.get("crafter_level") or 0)))

    if len(final_payloads) > 5:
        return False

    unique_runes = list({rune.id: rune for rune, _spec, _slot, _level in final_payloads}.values())

    if not charge_character_costs:
        experience_cost = 0
        money_cost = 0
    if charge_character_costs and (
        character_item.owner is None
        or (
            not character_item.owner.unlimited_ep
            and experience_cost > int(character_item.owner.current_experience)
        )
        or money_cost > int(character_item.owner.money)
    ):
        return False

    try:
        with transaction.atomic():
            character_item.item_type_override = (
                category if category.pk != item.item_type_id else None
            )
            apply_inventory_settings(character_item, post_data)
            if allow_catalog_flags:
                item.not_buyable = not_buyable
                item.not_sellable = not_sellable
                if not hasattr(item, "cpstats"):
                    item.invested_cp_steps = invested_cp_steps
                item.full_clean()
                item.save(update_fields=["not_buyable", "not_sellable", "invested_cp_steps"])
            if remove_image and character_item.image_override:
                character_item.image_override.delete(save=False)
                character_item.image_override = None
                character_item.full_clean()
                character_item.save(update_fields=["image_override"])
            if image:
                character_item.image_override = image
                character_item.full_clean()
                character_item.save(update_fields=["image_override"])
            character_item.name_override = name
            character_item.price_override = price
            if "homebrew_settings" in post_data:
                character_item.effective_homebrew = bool(
                    post_data.get("homebrew")
                )
            character_item.weight_override = weight
            character_item.size_class_override = size_class
            if "size_adjustment_settings" in post_data:
                adjusted = bool(post_data.get("base_values_are_size_adjusted"))
                character_item.base_values_are_size_adjusted_override = (
                    adjusted
                    if adjusted != item.base_values_are_size_adjusted else None
                )
            character_item.quality_id = quality
            character_item.runes.set(unique_runes)
            character_item.description = description
            for field in (
                "magic_effects_without_equipping",
                "rune_effects_without_equipping",
            ):
                if "magic_effect_settings" in post_data or field in post_data:
                    without_equipping = bool(post_data.get(field))
                    setattr(character_item, f"{field}_override", (
                        without_equipping
                        if without_equipping != getattr(item, field) else None
                    ))
            character_item.is_magic = is_magic
            character_item.magic_effect_summary = magic_effect_summary
            character_item.invested_cp = invested_cp or None
            if weapon_stats is not None:
                character_item.weapon_type_override = (
                    _read_weapon_type(post_data.get("weapon_type")) or getattr(weapon_stats, "weapon_type", None)
                )
                if post_data.get("weapon_min_st"):
                    character_item.weapon_min_st_override = _read_int(
                        post_data, "weapon_min_st", minimum=1,
                    )
                character_item.weapon_maneuver_attribute_override = _read_weapon_maneuver_attribute(
                    post_data,
                    "weapon_maneuver_attribute",
                    getattr(weapon_stats, "maneuver_attribute_mode", WEAPON_MANEUVER_ATTRIBUTE_ST),
                )
                character_item.weapon_damage_dice_amount_override = _read_int(
                    post_data, "weapon_damage_dice_amount", weapon_stats.damage_dice_amount, minimum=1
                )
                character_item.weapon_damage_dice_faces_override = _read_int(
                    post_data, "weapon_damage_dice_faces", weapon_stats.damage_dice_faces, minimum=2
                )
                character_item.weapon_damage_flat_bonus_override = _read_int(
                    post_data, "weapon_damage_flat_bonus", weapon_stats.damage_flat_bonus
                )
                character_item.weapon_damage_flat_operator_override = _read_damage_operator(
                    post_data, "weapon_damage_flat_operator", weapon_stats.damage_flat_operator
                )
                character_item.weapon_damage_type_override = str(
                    post_data.get("weapon_damage_type") or weapon_stats.damage_type
                ).strip() or weapon_stats.damage_type
            if isinstance(weapon_stats, WeaponStats):
                if (
                    "weapon_strength_settings" in post_data
                    or "weapon_exclude_strength_modifier" in post_data
                ):
                    excluded = bool(
                        post_data.get("weapon_exclude_strength_modifier")
                    )
                    setattr(
                        character_item,
                        "weapon_exclude_strength_modifier_override",
                        excluded,
                    )
                character_item.weapon_damage_source_override = (
                    weapon_damage_source
                )
                character_item.weapon_wield_mode_override = str(
                    post_data.get("weapon_wield_mode") or weapon_stats.wield_mode
                ).strip() or weapon_stats.wield_mode
            if isinstance(weapon_stats, WeaponStats) and (
                "weapon_h2_dice_amount" in post_data
            ):
                character_item.weapon_h2_dice_amount_override = _read_int(
                    post_data, "weapon_h2_dice_amount", weapon_stats.h2_dice_amount or 1, minimum=1
                )
                character_item.weapon_h2_dice_faces_override = _read_int(
                    post_data, "weapon_h2_dice_faces", weapon_stats.h2_dice_faces or 2, minimum=2
                )
                character_item.weapon_h2_flat_bonus_override = _read_int(
                    post_data, "weapon_h2_flat_bonus", weapon_stats.h2_flat_bonus or 0
                )
                character_item.weapon_h2_flat_operator_override = _read_damage_operator(
                    post_data, "weapon_h2_flat_operator", weapon_stats.h2_flat_operator
                )
                character_item.weapon_h2_damage_type_override = str(
                    post_data.get("weapon_h2_damage_type") or getattr(weapon_stats, "h2_damage_type", weapon_stats.damage_type)
                ).strip() or getattr(weapon_stats, "h2_damage_type", weapon_stats.damage_type)
            if armor_stats is not None:
                character_item.armor_rs_total_override = _read_int(post_data, "armor_rs_total", armor_stats.rs_total, minimum=0)
                character_item.armor_encumbrance_override = _read_int(
                    post_data, "armor_encumbrance", armor_stats.encumbrance, minimum=0
                )
                character_item.armor_min_st_override = _read_int(post_data, "armor_min_st", armor_stats.min_st, minimum=1)
            if shield_stats is not None:
                character_item.shield_rs_override = _read_int(post_data, "shield_rs", shield_stats.rs, minimum=0)
                character_item.shield_encumbrance_override = _read_int(
                    post_data, "shield_encumbrance", shield_stats.encumbrance, minimum=0
                )
                character_item.shield_min_st_override = _read_int(post_data, "shield_min_st", shield_stats.min_st, minimum=1)
                character_item.shield_parade_bonus_override = _read_int(
                    post_data, "shield_parade_bonus",
                    shield_stats.parade_bonus,
                )
            _normalize_redundant_character_item_overrides(
                character_item, weapon_stats,
            )
            character_item.full_clean()
            character_item.save()

            # Replace rune spec records with the new payload
            character_item.rune_specs.all().delete()
            character_item.item_runes.filter(rune__allow_multiple=True).delete()
            character_item.item_runes.filter(rune__allow_multiple=False).update(is_active=False)
            for rune, specification, slot, crafter_level in final_payloads:
                CharacterItemRuneSpec.objects.create(
                    character_item=character_item,
                    rune=rune,
                    specification=specification,
                    slot=slot,
                )
                apply_rune_to_item(item=character_item, rune=rune, crafter_level=crafter_level)

            _save_magic_modifiers(
                source_model=CharacterItem,
                source_id=character_item.id,
                magic_modifier_payloads=magic_modifier_payloads if is_magic else [],
            )
            if charge_character_costs and (experience_cost or money_cost):
                character = character_item.owner
                if character.unlimited_ep:
                    character.used_experience += experience_cost
                    experience_field = "used_experience"
                else:
                    character.current_experience = max(
                        0,
                        int(character.current_experience) - experience_cost,
                    )
                    experience_field = "current_experience"
                character.money = max(0, int(character.money) - money_cost)
                character.save(update_fields=[experience_field, "money"])
    except (
        ValidationError,
        ValueError,
        Skill.DoesNotExist,
        SkillCategory.DoesNotExist,
        Specialization.DoesNotExist,
        Item.DoesNotExist,
    ) as exc:
        logging.getLogger(__name__).exception(
            "apply_character_item_modifications failed for CharacterItem pk=%s: %s",
            character_item.pk,
            exc,
        )
        return False

    return True


def create_custom_shop_item(post_data, files_data=None, *, catalog_group=None):
    """Create one custom base item plus optional detail records."""
    name = (post_data.get("name") or "").strip()
    if not name:
        return False

    price = _read_int(post_data, "price", 0, minimum=0)
    item_type = (post_data.get("item_type") or "misc").strip()
    category = ItemType.objects.filter(pk=item_type, is_active=True).first()
    if category is None:
        return False
    description = (post_data.get("description") or "").strip()
    stackable = bool(post_data.get("stackable"))
    is_magic = bool(
        post_data.get("is_magic") or category.is_magic_equipment
        or category.forces_magic
    )
    not_buyable = bool(post_data.get("not_buyable"))
    not_sellable = bool(post_data.get("not_sellable"))
    default_quality = _read_quality(post_data, "default_quality", ItemEngine.normalize_quality(None))
    weight = _read_decimal(post_data, "weight", 0)
    invested_cp = _read_int(post_data, "invested_cp", 0, minimum=0)
    invested_cp_steps = str(post_data.get("invested_cp_steps") or "").strip()
    if not _cp_matches_steps(invested_cp, invested_cp_steps):
        return False
    size_class = str(post_data.get("size_class") or "M")
    is_consumable = (category.is_consumable)
    image = None if files_data is None else files_data.get("image")
    rune_payloads = _read_rune_payloads(post_data)
    selected_rune_ids = sorted({int(payload["rune_id"]) for payload in rune_payloads if int(payload["rune_id"]) > 0})
    selected_runes = list(Rune.objects.filter(pk__in=selected_rune_ids))
    selected_weapon_skill_ids = _read_skill_ids(post_data, "weapon_skills")
    magic_modifier_payloads = _read_magic_modifier_payloads(post_data) if is_magic else []
    magic_effect_summary = str(post_data.get("magic_effect_summary") or "").strip()

    if category.forbids_stacking:
        stackable = False
    if is_magic:
        stackable = False
    if not stackable:
        is_consumable = False

    item = Item()
    try:
        with transaction.atomic():
            item = Item(
                name=name,
                price=max(0, price),
                item_type=category,
                description=description,
                stackable=stackable,
                homebrew=bool(post_data.get("homebrew")),
                is_consumable=is_consumable,
                is_magic=is_magic,
                not_buyable=not_buyable,
                not_sellable=not_sellable,
                default_quality_id=default_quality,
                weight=weight,
                invested_cp=invested_cp or None,
                invested_cp_steps=invested_cp_steps,
                size_class=size_class,
                image=image,
                catalog_group=catalog_group,
            )
            item.full_clean()
            item.save()
            save_substance_stats(item, post_data)
            if selected_runes:
                item.runes.set(selected_runes)

            zone_fields = tuple(ArmorStats.ZONE_FIELDS)
            has_armor_coverage = any(bool(post_data.get(f"armor_covers_{zone}")) for zone in zone_fields)
            should_create_armor_stats = (
                item.item_type.supports_armor_stats
                and (item.item_type.is_armor or has_armor_coverage)
            )
            if should_create_armor_stats:
                armor_encumbrance = _read_int(post_data, "armor_encumbrance", 0, minimum=0)
                armor_min_st = _read_int(post_data, "armor_min_st", 1, minimum=1)
                has_explicit_coverage = bool(post_data.get("armor_coverage_present")) or has_armor_coverage
                coverage = {
                    f"covers_{zone}": (
                        bool(post_data.get(f"armor_covers_{zone}"))
                        if has_explicit_coverage
                        else False
                    )
                    for zone in zone_fields
                }
                armor_stats = ArmorStats(
                    item=item,
                    rs_total=_read_int(
                        post_data, "armor_rs_total", 0, minimum=0,
                    ),
                    encumbrance=armor_encumbrance,
                    min_st=armor_min_st,
                    suppress_component_generation=(
                        bool(post_data.get("armor_suppress_components"))
                        or not item.item_type.is_armor
                    ),
                    **coverage,
                )
                armor_stats.full_clean()
                armor_stats.save()
            if item.item_type.supports_weapon_stats:
                min_st = _read_int(post_data, "weapon_min_st", 1, minimum=1)
                damage_type = str(post_data.get("weapon_damage_type") or DEADLY)
                h2_damage_type = str(post_data.get("weapon_h2_damage_type") or damage_type)
                wield_mode = str(post_data.get("weapon_wield_mode") or "1h")
                h2_enabled = wield_mode in {TWO_HANDED, VERSATILE}
                damage_source_id = _read_int(post_data, "weapon_damage_source", 0, minimum=1)
                damage_source = DamageSource.objects.get(pk=damage_source_id)
                weapon_skills = list(Skill.objects.filter(pk__in=selected_weapon_skill_ids).order_by("name"))
                if len(weapon_skills) != len(selected_weapon_skill_ids):
                    raise ValidationError({"weapon_skills": "Mindestens eine ausgewaehlte Fertigkeit ist ungueltig."})
                weapon_stats = WeaponStats(
                    item=item,
                    min_st=min_st,
                    weapon_type=_read_weapon_type(post_data.get("weapon_type")),
                    exclude_strength_modifier=bool(
                        post_data.get("weapon_exclude_strength_modifier")
                    ),
                    maneuver_attribute_mode=_read_weapon_maneuver_attribute(post_data, "weapon_maneuver_attribute"),
                    damage_source=damage_source,
                    damage_dice_amount=_read_int(post_data, "weapon_damage_dice_amount", 1, minimum=1),
                    damage_dice_faces=_read_int(post_data, "weapon_damage_dice_faces", 10, minimum=2),
                    damage_flat_bonus=abs(_read_int(post_data, "weapon_damage_flat_bonus", 0)),
                    damage_flat_operator=_read_damage_operator(post_data, "weapon_damage_flat_operator", ""),
                    damage_type=damage_type,
                    wield_mode=wield_mode,
                    h2_dice_amount=_read_int(post_data, "weapon_h2_dice_amount", 0, minimum=1) if h2_enabled else None,
                    h2_dice_faces=_read_int(post_data, "weapon_h2_dice_faces", 0, minimum=2) if h2_enabled else None,
                    h2_flat_bonus=abs(_read_int(post_data, "weapon_h2_flat_bonus", 0)) if h2_enabled else None,
                    h2_flat_operator=_read_damage_operator(post_data, "weapon_h2_flat_operator", "") if h2_enabled else "",
                    h2_damage_type=h2_damage_type if h2_enabled else damage_type,
                )
                weapon_stats.full_clean()
                weapon_stats.save()
                if weapon_skills:
                    weapon_stats.skills.set(weapon_skills)
            if item.item_type.supports_shield_stats and (
                item.item_type.is_shield or any(
                    _read_int(post_data, key, 0) != 0
                    for key in (
                        "shield_rs", "shield_encumbrance",
                        "shield_parade_bonus",
                    )
                )
            ):
                shield_stats = ShieldStats(
                    item=item,
                    rs=_read_int(post_data, "shield_rs", 0, minimum=0),
                    encumbrance=_read_int(post_data, "shield_encumbrance", 0, minimum=0),
                    min_st=_read_int(post_data, "shield_min_st", 1, minimum=1),
                    parade_bonus=_read_int(post_data, "shield_parade_bonus", 0),
                )
                shield_stats.full_clean()
                shield_stats.save()
            if item.is_magic_effective:
                magic_item_stats = MagicItemStats(
                    item=item,
                    effect_summary=magic_effect_summary,
                )
                magic_item_stats.full_clean()
                magic_item_stats.save()
                _save_magic_modifiers(
                    source_model=Item,
                    source_id=item.id,
                    magic_modifier_payloads=magic_modifier_payloads,
                )
    except (
        ValidationError,
        ValueError,
        DamageSource.DoesNotExist,
        Skill.DoesNotExist,
        SkillCategory.DoesNotExist,
        Specialization.DoesNotExist,
        Item.DoesNotExist,
    ):
        if item.pk:
            item.delete()
        return False

    return item


def buy_shop_cart(character: Character, payload: dict[str, object]) -> tuple[dict[str, object], int]:
    """Buy all cart entries atomically and return JSON payload plus status code."""
    cart_items = payload.get("items") or []
    if isinstance(cart_items, list) and any(
        isinstance(row, dict) and "invested_cp" in row for row in cart_items
    ):
        return trade_shop_cart(character, {
            "buy_items": cart_items, "discount": payload.get("discount"),
        })
    discount = payload.get("discount") or 0
    try:
        discount_percent = max(-100, min(100, int(discount)))
    except (TypeError, ValueError):
        discount_percent = 0

    if not isinstance(cart_items, list) or not cart_items:
        return {"ok": False, "error": "empty_cart"}, 400

    normalized: list[tuple[Item, int, str]] = []
    subtotal = 0
    for entry in cart_items:
        try:
            item_id = int(entry.get("id"))
            qty = int(entry.get("qty"))
        except (TypeError, ValueError, AttributeError):
            return {"ok": False, "error": "invalid_item"}, 400
        if qty < 1:
            return {"ok": False, "error": "invalid_qty"}, 400

        item = Item.objects.filter(
            pk=item_id, catalog_group__isnull=True, cpstats__isnull=True,
        ).first()
        if item is None:
            return {"ok": False, "error": "item_not_found"}, 400
        if item.not_buyable:
            return {"ok": False, "error": "item_not_buyable"}, 400
        quality = ItemEngine.normalize_quality(entry.get("quality") or item.default_quality)
        if Quality.objects.filter(
            pk=quality, excluded_from_shop=True,
        ).exists():
            return {"ok": False, "error": "quality_not_buyable"}, 400
        if not item.stackable and qty != 1:
            return {"ok": False, "error": "non_stackable_qty"}, 400
        normalized.append((item, qty, quality))
        subtotal += ItemEngine.price_for_item_and_quality(item, quality) * qty

    final_price = max(0, round(subtotal * (100 - discount_percent) / 100))
    if final_price > character.money:
        return {"ok": False, "error": "insufficient_funds"}, 200

    with transaction.atomic():
        character.money -= final_price
        character.save(update_fields=["money"])
        for item, qty, quality in normalized:
            if item.stackable:
                existing = CharacterItem.objects.filter(
                    owner=character,
                    original_owner_character=character,
                    inventory_container__isnull=True,
                    item=item, quality_id=quality
                    ).exclude(transfers__status="pending").first()
                if existing:
                    existing.amount += qty
                    existing.full_clean()
                    existing.save(update_fields=["amount"])
                else:
                    created = CharacterItem(
                        owner=character,
                        original_owner_character=character,
                        item=item,
                        amount=qty,
                        equipped=False,
                        quality_id=quality
                        )
                    created.full_clean()
                    created.save()
                    for rune in item.runes.all():
                        apply_rune_to_item(item=created, rune=rune, crafter_level=0)
            else:
                for _index in range(qty):
                    created = CharacterItem(
                        owner=character,
                        original_owner_character=character,
                        item=item, amount=1,
                        equipped=False,
                        quality_id=quality
                        )
                    created.full_clean()
                    created.save()
                    for rune in item.runes.all():
                        apply_rune_to_item(item=created, rune=rune, crafter_level=0)

    return {"ok": True, "new_money": character.money, "spent": final_price}, 200


def _read_resale_percent(payload: dict[str, object]) -> int:
    """Read the adjustable resale share, defaulting to the GRW value."""
    try:
        return max(0, min(200, int(payload.get(
            "resale_percent",
            ItemEngine.DEFAULT_RESALE_PERCENT,
        ))))
    except (TypeError, ValueError):
        return ItemEngine.DEFAULT_RESALE_PERCENT


@transaction.atomic
def sell_shop_cart(character: Character, payload: dict[str, object]) -> tuple[dict[str, object], int]:
    """Sell cart entries atomically and return JSON payload plus status code."""
    cart_items = payload.get("items") or []
    resale_percent = _read_resale_percent(payload)
    if not isinstance(cart_items, list) or not cart_items:
        return {"ok": False, "error": "empty_cart"}, 400

    requested_quantities: dict[int, int] = {}
    for entry in cart_items:
        try:
            character_item_id = int(entry.get("character_item_id"))
            qty = int(entry.get("qty"))
        except (TypeError, ValueError, AttributeError):
            return {"ok": False, "error": "invalid_item"}, 400
        if character_item_id <= 0 or qty < 1:
            return {"ok": False, "error": "invalid_qty"}, 400
        requested_quantities[character_item_id] = requested_quantities.get(character_item_id, 0) + qty

    character_items = {
        item.id: item
        for item in CharacterItem.objects.select_for_update(
            of=("self",)
        ).select_related(
            "item__item_type", "item", "owner", "original_owner_character",
        ).filter(
            owner=character,
            pk__in=requested_quantities.keys(),
        )
    }
    if len(character_items) != len(requested_quantities):
        return {"ok": False, "error": "item_not_found"}, 400

    normalized: list[tuple[CharacterItem, int, int]] = []
    payout = 0
    for character_item_id, qty in requested_quantities.items():
        character_item = character_items[character_item_id]
        if character_item.item.not_sellable:
            return {"ok": False, "error": "item_not_sellable"}, 400
        if item_is_pending(character_item):
            return {"ok": False, "error": "item_pending"}, 409
        if not has_item_permission(character_item, ItemPermissionGrant.Permission.SELL, character):
            return {"ok": False, "error": "sell_permission_required"}, 403
        if qty > character_item.amount:
            return {"ok": False, "error": "invalid_qty"}, 400
        effective_price = ItemEngine(character_item).get_price()
        unit_price = ItemEngine.resale_price(effective_price, resale_percent)
        normalized.append((character_item, qty, unit_price))
        payout += unit_price * qty

    with transaction.atomic():
        character.money += payout
        character.save(update_fields=["money"])
        for character_item, qty, _unit_price in normalized:
            if qty >= character_item.amount:
                record_item_destruction(character_item, character, "sell")
                character_item.delete()
                continue
            character_item.amount -= qty
            character_item.full_clean()
            character_item.save(update_fields=["amount"])

    return {"ok": True, "new_money": character.money, "earned": payout}, 200


@transaction.atomic
def trade_shop_cart(character: Character, payload: dict[str, object]) -> tuple[dict[str, object], int]:
    """Process one mixed buy/sell cart atomically and return JSON payload plus status code."""
    buy_items = payload.get("buy_items") or []
    sell_items = payload.get("sell_items") or []
    discount = payload.get("discount") or 0
    resale_percent = _read_resale_percent(payload)

    if not isinstance(buy_items, list) or not isinstance(sell_items, list) or (not buy_items and not sell_items):
        return {"ok": False, "error": "empty_cart"}, 400

    try:
        discount_percent = max(-100, min(100, int(discount)))
    except (TypeError, ValueError):
        discount_percent = 0

    normalized_buys: list[tuple[Item, int, str, int | None]] = []
    cp_total = 0
    locked = Character.objects.select_for_update().get(pk=character.pk)
    character.money = locked.money
    buy_subtotal = 0
    for entry in buy_items:
        try:
            item_id = int(entry.get("id"))
            qty = int(entry.get("qty"))
        except (TypeError, ValueError, AttributeError):
            return {"ok": False, "error": "invalid_item"}, 400
        if qty < 1:
            return {"ok": False, "error": "invalid_qty"}, 400

        item = Item.objects.select_related("cpstats").filter(
            pk=item_id, catalog_group__isnull=True,
        ).first()
        if item is None:
            return {"ok": False, "error": "item_not_found"}, 400
        cost = entry.get("invested_cp")
        if hasattr(item, "cpstats"):
            if (
                type(cost) is not int or type(entry["qty"]) is not int
                or qty != 1 or item.pk in race_item_ids()
            ):
                return {"ok": False, "error": "invalid_cp"}, 400
            try:
                if cost not in item.cpstats.prices():
                    return {"ok": False, "error": "invalid_cp"}, 400
            except ValidationError:
                return {"ok": False, "error": "invalid_cp"}, 400
            cp_total += cost
            quality = item.default_quality_id
        elif "invested_cp" in entry:
            return {"ok": False, "error": "invalid_cp"}, 400
        else:
            if item.not_buyable:
                return {"ok": False, "error": "item_not_buyable"}, 400
            quality = ItemEngine.normalize_quality(
                entry.get("quality") or item.default_quality,
            )
            if Quality.objects.filter(
                pk=quality, excluded_from_shop=True,
            ).exists():
                return {"ok": False, "error": "quality_not_buyable"}, 400
        if not item.stackable and qty != 1:
            return {"ok": False, "error": "non_stackable_qty"}, 400
        normalized_buys.append((item, qty, quality, cost))
        if cost is None:
            buy_subtotal += ItemEngine.price_for_item_and_quality(
                item, quality,
            ) * qty

    if cp_total and cp_total > locked.available_cp:
        return {"ok": False, "error": "insufficient_cp"}, 200

    requested_sell_quantities: dict[int, int] = {}
    for entry in sell_items:
        try:
            character_item_id = int(entry.get("character_item_id"))
            qty = int(entry.get("qty"))
        except (TypeError, ValueError, AttributeError):
            return {"ok": False, "error": "invalid_item"}, 400
        if character_item_id <= 0 or qty < 1:
            return {"ok": False, "error": "invalid_qty"}, 400
        requested_sell_quantities[character_item_id] = requested_sell_quantities.get(character_item_id, 0) + qty

    character_items = {
        item.id: item
        for item in CharacterItem.objects.select_for_update(
            of=("self",)
        ).select_related(
            "item__item_type", "item", "owner", "original_owner_character",
        ).filter(
            owner=character,
            pk__in=requested_sell_quantities.keys(),
        )
    }
    if len(character_items) != len(requested_sell_quantities):
        return {"ok": False, "error": "item_not_found"}, 400

    normalized_sells: list[tuple[CharacterItem, int, int]] = []
    sell_total = 0
    for character_item_id, qty in requested_sell_quantities.items():
        character_item = character_items[character_item_id]
        if character_item.item.not_sellable:
            return {"ok": False, "error": "item_not_sellable"}, 400
        if item_is_pending(character_item):
            return {"ok": False, "error": "item_pending"}, 409
        if not has_item_permission(character_item, ItemPermissionGrant.Permission.SELL, character):
            return {"ok": False, "error": "sell_permission_required"}, 403
        if qty > character_item.amount:
            return {"ok": False, "error": "invalid_qty"}, 400
        effective_price = ItemEngine(character_item).get_price()
        unit_price = ItemEngine.resale_price(effective_price, resale_percent)
        normalized_sells.append((character_item, qty, unit_price))
        sell_total += unit_price * qty

    buy_total = max(0, round(buy_subtotal * (100 - discount_percent) / 100))
    net_total = buy_total - sell_total
    if net_total > character.money:
        return {"ok": False, "error": "insufficient_funds"}, 200

    with transaction.atomic():
        character.money = int(character.money) - buy_total + sell_total
        character.cp_spent = locked.cp_spent + cp_total
        character.save(update_fields=["money", "cp_spent"])

        for character_item, qty, _unit_price in normalized_sells:
            if qty >= character_item.amount:
                record_item_destruction(character_item, character, "trade_sell")
                character_item.delete()
            else:
                character_item.amount -= qty
                character_item.full_clean()
                character_item.save(update_fields=["amount"])

        for item, qty, quality, cost in normalized_buys:
            if item.stackable and cost is None:
                existing = CharacterItem.objects.filter(
                    owner=character,
                    original_owner_character=character,
                    inventory_container__isnull=True,
                    item=item,
                    quality_id=quality
                    ).exclude(transfers__status="pending").first()
                if existing:
                    existing.amount += qty
                    existing.full_clean()
                    existing.save(update_fields=["amount"])
                else:
                    created = CharacterItem(
                        owner=character,
                        original_owner_character=character,
                        item=item,
                        amount=qty,
                        equipped=False,
                        quality_id=quality
                        )
                    created.full_clean()
                    created.save()
                    for rune in item.runes.all():
                        apply_rune_to_item(item=created, rune=rune, crafter_level=0)
            else:
                for _index in range(qty):
                    created = CharacterItem(
                        owner=character,
                        original_owner_character=character,
                        item=item,
                        amount=1,
                        invested_cp=cost,
                        purchased_with_cp=cost is not None,
                        equipped=False,
                        quality_id=quality
                        )
                    created.full_clean()
                    created.save()
                    for rune in item.runes.all():
                        apply_rune_to_item(item=created, rune=rune, crafter_level=0)

    return {
        "ok": True,
        "new_money": character.money,
        "buy_total": buy_total,
        "sell_total": sell_total,
        "net_total": net_total,
        "spent_cp": cp_total,
    }, 200
