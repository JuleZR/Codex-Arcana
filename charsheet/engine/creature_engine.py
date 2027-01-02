"""Calculation helpers for creature templates and character-owned creatures."""

from __future__ import annotations

import copy
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import cached_property
import re
from types import SimpleNamespace
from typing import Any

from django.db.models import Q
from django.core.exceptions import ObjectDoesNotExist

from charsheet.constants import (
    ARCANE_POWER,
    CAN_ACT_WHILE_OUT_OF_ACTION,
    COMA_IGNORE,
    ATTR_CHA,
    ATTR_GE,
    ATTR_INT,
    ATTR_KON,
    ATTR_ST,
    ATTR_WA,
    ATTR_WILL,
    DEFENSE_RS,
    GK_AVERAGE,
    GK_CHOICES,
    GK_MODS,
    SKILL_COMBAT,
    POTENTIAL,
    RULE_FLAG_CHOICES,
    VAMPIRE_STATE_UI_LABELS,
    WOUND_PENALTY_IGNORE,
    WOUND_STAGE_DEFINITIONS,
)
from charsheet.models.creatures import (
    ATTRIBUTE_FIELD_MAP,
    CharacterCreature,
    CharacterCreatureItem,
    Creature,
    CreatureAttack,
    CreatureSwarmProfile,
    CreatureSourceBinding,
    CreatureTraitDefinition,
)
from charsheet.models.core import Skill
from charsheet.modifiers.rounding import (
    divide_semantic_value, round_semantic_value,
)
from charsheet.models.daemonic_powers import DaemonicPowerSemanticEffect
from charsheet.models.vampirism import VampireTraitSemanticEffect
from charsheet.models.character import CharacterItem
from charsheet.models.techniques import CharacterTechnique
from charsheet.modifiers.definitions import (
    DIVISION_OPERATORS, ModifierOperator, StackBehavior, TargetDomain,
)
from charsheet.models.items import Quality


WOUND_STAGE_LABELS = ("0", "-2", "-4", "-6", "Ausser Gefecht", "Koma")


class _EmptyRelatedRows:
    """Small queryset-like empty relation used by free character creatures."""

    def all(self):
        return self

    def select_related(self, *args):
        return self

    def prefetch_related(self, *args):
        return self

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args):
        return self

    def values_list(self, *args, **kwargs):
        return self

    def first(self):
        return None

    def exists(self):
        return False

    def count(self):
        return 0

    def __iter__(self):
        return iter(())


class _EmptyCreature:
    """In-memory base values for a CharacterCreature without a DB template."""

    pk = None
    name = "Leere Tierform"
    display_name = "Leere Tierform"
    creature_type = None
    image = None
    quality = None
    size_class = GK_AVERAGE
    initiative_override = None
    vw_override = None
    sr_override = None
    gw_override = None
    has_kp = False
    kp_override = None
    potential_override = None
    has_bp = False
    has_age_cycle = False
    fear_resistance_bonus = None
    defense_extra_label = ""
    natural_rs = 0
    wound_step_override = None
    wound_thresholds_override = ""
    combat_speed = 0
    march_speed = 0
    sprint_speed = 0
    swimming_speed = None
    combat_swimming_speed = None
    march_swimming_speed = None
    sprint_swimming_speed = None
    combat_fly_speed = None
    march_fly_speed = None
    sprint_fly_speed = None
    movement_mana_cost = None
    movement_note = ""
    climate_and_occurrence = ""
    organization = ""
    attributes = _EmptyRelatedRows()
    attacks = _EmptyRelatedRows()
    skills = _EmptyRelatedRows()
    special_skills = _EmptyRelatedRows()
    traits = _EmptyRelatedRows()
    commands = _EmptyRelatedRows()
    languages = _EmptyRelatedRows()
    daemonic_powers = _EmptyRelatedRows()
    vampire_trait_defaults = _EmptyRelatedRows()
    vampire_power_defaults = _EmptyRelatedRows()
    vampire_default_enabled = False
    vampire_age_cycle_default = 1
    vampire_blood_capacity_bonus_default = 0
    vampire_blood_capacity_override = None


EMPTY_CREATURE = _EmptyCreature()


class _ResolvedRelatedRows:
    """Small queryset-like relation for resolved, non-persisted creature rows."""

    def __init__(self, rows=()):
        self._rows = list(rows)

    def all(self):
        return self

    def select_related(self, *args):
        return self

    def prefetch_related(self, *args):
        return self

    def order_by(self, *args):
        rows = list(self._rows)
        for field in reversed(args):
            reverse = str(field).startswith("-")
            key = str(field)[1:] if reverse else str(field)
            rows.sort(key=lambda row: self._resolve_attr(row, key) or "", reverse=reverse)
        return _ResolvedRelatedRows(rows)

    def filter(self, *args, **kwargs):
        rows = [row for row in self._rows if self._matches(row, kwargs)]
        return _ResolvedRelatedRows(rows)

    def exclude(self, *args, **kwargs):
        rows = [row for row in self._rows if not self._matches(row, kwargs)]
        return _ResolvedRelatedRows(rows)

    def values_list(self, field_name, flat=False):
        values = [self._resolve_attr(row, field_name) for row in self._rows]
        if flat:
            return values
        return [(value,) for value in values]

    def first(self):
        return self._rows[0] if self._rows else None

    def exists(self):
        return bool(self._rows)

    def count(self):
        return len(self._rows)

    def __iter__(self):
        return iter(self._rows)

    def __len__(self):
        return len(self._rows)

    def __getitem__(self, index):
        return self._rows[index]

    @classmethod
    def _matches(cls, row, lookups):
        for key, expected in lookups.items():
            parts = key.split("__")
            operator = "exact"
            if parts[-1] in {"isnull", "in"}:
                operator = parts.pop()
            value = cls._resolve_attr(row, "__".join(parts))
            if operator == "isnull":
                if (value is None) != bool(expected):
                    return False
            elif operator == "in":
                if value not in expected:
                    return False
            elif value != expected:
                return False
        return True

    @staticmethod
    def _resolve_attr(row, path):
        value = row
        for part in str(path).split("__"):
            if part == "pk":
                part = "id"
            if value is None:
                return None
            value = getattr(value, part, None)
        return value


class _VirtualChoices:
    def all(self):
        return ()


class _VirtualCreatureSkill:
    def __init__(self, *, skill, level=0, deviation=0, notes="", pk=None, hide_from_creature_training=False):
        self.pk = pk
        self.id = pk
        self.skill = skill
        self.skill_id = getattr(skill, "pk", None)
        self.level = int(level or 0)
        self.deviation = int(deviation or 0)
        self.notes = notes
        self.hide_from_creature_training = hide_from_creature_training

    @property
    def value(self):
        return self.level


class _VirtualCreatureTrait:
    def __init__(self, trait, *, level=1, source="kraftbestie"):
        self.pk = f"{source}:{trait.slug}"
        self.id = self.pk
        self.trait = trait
        self.trait_id = trait.pk
        self.trait_level = int(level or 1)
        self.choices = _VirtualChoices()

    @property
    def display_name(self):
        return self.trait.name

    @property
    def level(self):
        return self.trait_level

    @property
    def description(self):
        return self.trait.description

    @property
    def order(self):
        return 0


@dataclass(frozen=True)
class CreatureArmorTotals:
    natural_rs: int
    armor_rs: int
    total_rs: int
    encumbrance: int


@dataclass(frozen=True)
class CreatureSemanticEffect:
    """Creature-only numeric effect resolved without the character modifier engine."""

    source_id: str
    target_domain: str
    target_key: str
    operator: str
    value: Any = None
    mode: str = "flat"
    value_min: int | float | None = None
    value_max: int | float | None = None
    scaling: dict[str, Any] | None = None
    stack_behavior: str = StackBehavior.STACK
    priority: int = 0
    condition_text: str = ""
    rules_text: str = ""
    notes: str = ""
    metadata: dict[str, Any] | None = None

    @property
    def display_text(self) -> str:
        return self.condition_text or self.rules_text or self.notes


class CreatureEngine:
    """Resolve effective creature values without mutating the creature template."""

    def __init__(
        self,
        creature: Creature | CharacterCreature,
        *,
        force_kraftbestie: bool = False,
    ):
        self.source = creature
        self.force_kraftbestie = bool(force_kraftbestie)
        self.instance = creature if isinstance(creature, CharacterCreature) else None
        self.creature = (
            creature.creature
            if self.instance and creature.creature_id
            else EMPTY_CREATURE
            if self.instance
            else creature
        )
        self._swarm_template = self.creature
        self._kraftbestie_base_creature = None
        if self._uses_kraftbestie_rules():
            self._kraftbestie_base_creature = self.creature
            self.creature = self._build_kraftbestie_profile()

    @cached_property
    def swarm_profile(self) -> CreatureSwarmProfile | None:
        if not bool(getattr(self._swarm_template, "is_swarm_creature", False)):
            return None
        try:
            return self._swarm_template.swarm_profile
        except (AttributeError, ObjectDoesNotExist):
            return None

    def swarm_mode(self) -> str | None:
        profile = self.swarm_profile
        if profile is None:
            return None
        requested = str(getattr(self.instance, "swarm_mode", "") or "")
        available = {
            CreatureSwarmProfile.DisplayMode.INDIVIDUAL: profile.individual_mode_available,
            CreatureSwarmProfile.DisplayMode.SWARM: profile.swarm_mode_available,
        }
        if requested and available.get(requested):
            return requested
        if available.get(profile.default_display_mode):
            return profile.default_display_mode
        if profile.swarm_mode_available:
            return CreatureSwarmProfile.DisplayMode.SWARM
        return CreatureSwarmProfile.DisplayMode.INDIVIDUAL

    def _swarm_profile_value(self, field_name: str, default: Any = None) -> Any:
        profile = self.swarm_profile
        mode = self.swarm_mode()
        if profile is None or mode is None:
            return default
        overrides = profile.swarm_overrides if mode == CreatureSwarmProfile.DisplayMode.SWARM else profile.individual_overrides
        value = (overrides or {}).get(field_name)
        return default if value is None or value == "" else value

    def _uses_kraftbestie_rules(self) -> bool:
        if self.force_kraftbestie:
            return bool(
                self.instance.creature_id
                if self.instance
                else getattr(self.creature, "pk", None)
            )
        binding = getattr(self.instance, "source_binding", None) if self.instance else None
        return bool(
            self.instance
            and self.instance.creature_id
            and bool(getattr(self.instance, "is_kraftbestie", False))
            and (
                not binding
                or binding.selection_mode
                == CreatureSourceBinding.SelectionMode.CHARACTER_CHOICE
            )
        )

    def _uses_creature_overlay(self) -> bool:
        binding = getattr(self.instance, "source_binding", None) if self.instance else None
        return bool(
            self.instance
            and binding
            and binding.selection_mode == CreatureSourceBinding.SelectionMode.CHARACTER_CHOICE
            and binding.use_creature_overlay
            and binding.creature_id
        )

    def _build_kraftbestie_profile(self):
        base_creature = self._kraftbestie_base_creature or self.creature
        base_engine = CreatureEngine(base_creature)
        profile = SimpleNamespace()
        for field in base_creature._meta.fields:
            setattr(profile, field.attname, getattr(base_creature, field.attname))
        profile.pk = base_creature.pk
        profile.id = base_creature.pk
        profile.name = base_creature.name
        profile.display_name = base_creature.display_name
        profile.creature_type = base_creature.creature_type
        profile.quality = base_creature.quality
        profile.image = base_creature.image
        profile.commands = base_creature.commands
        profile.daemonic_powers = base_creature.daemonic_powers
        profile.daemonic_power_values = base_creature.daemonic_power_values
        profile.vampire_trait_defaults = base_creature.vampire_trait_defaults
        profile.vampire_power_defaults = base_creature.vampire_power_defaults
        profile._kraftbestie_base_display_name = base_creature.display_name
        profile._kraftbestie = True

        attribute_deltas = {
            ATTR_ST: 4,
            ATTR_KON: 4,
            ATTR_GE: 2,
            ATTR_INT: 6,
            ATTR_WA: 2,
            ATTR_WILL: 4,
            ATTR_CHA: 3,
        }
        attribute_rows = []
        for row in base_creature.attributes.select_related("attribute"):
            resolved = copy.copy(row)
            delta = attribute_deltas.get(row.attribute.short_name, 0)
            if row.base_value is not None:
                resolved.base_value = int(row.base_value or 0) + delta
            attribute_rows.append(resolved)
        profile.attributes = _ResolvedRelatedRows(attribute_rows)

        old_size_modifier = int(GK_MODS.get(base_engine.size_class(), 0))
        profile.size_class = self._shift_kraftbestie_size_class(base_engine.size_class())
        new_size_modifier = int(GK_MODS.get(profile.size_class, 0))
        profile.size_modifier = getattr(base_creature, "size_modifier", 0)

        profile.initiative_override = int(base_engine.initiative()) + 2
        profile.vw_override = int(base_engine.vw()) + 3
        profile.sr_override = int(base_engine.sr()) + 8
        profile.gw_override = int(base_engine.gw()) + 10
        profile.natural_rs = int(base_engine.armor_totals().natural_rs or 0) + 4
        profile.has_kp = True
        profile.kp_override = int(base_engine.kp() or 0) + 100
        profile.potential_override = int(base_engine.potential() or 0) + 10
        profile.wound_thresholds_override = ",".join(
            str(int(row["threshold"]) + 4)
            for row in base_engine.wound_rows()
        )
        profile.wound_step_override = None

        for field_name in (
            "combat_speed",
            "march_speed",
            "sprint_speed",
            "swimming_speed",
            "combat_swimming_speed",
            "march_swimming_speed",
            "sprint_swimming_speed",
            "combat_fly_speed",
            "march_fly_speed",
            "sprint_fly_speed",
        ):
            value = getattr(base_creature, field_name, None)
            setattr(profile, field_name, None if value is None else value * 2)

        overlay = self.instance.source_binding.creature if self._uses_creature_overlay() else None
        self._pending_kraft_profile = profile
        profile.skills = _ResolvedRelatedRows(self._resolved_kraftbestie_skills(base_creature, overlay))
        del self._pending_kraft_profile
        profile.special_skills = _ResolvedRelatedRows(
            self._merge_overlay_rows(
                base_creature.special_skills.select_related("skill").all(),
                overlay.special_skills.select_related("skill").all() if overlay else (),
                key_func=lambda row: row.skill_id,
            )
        )
        profile.traits = _ResolvedRelatedRows(self._resolved_kraftbestie_traits(base_creature, overlay))
        profile.languages = _ResolvedRelatedRows(
            self._merge_overlay_rows(
                base_creature.languages.select_related("language").all(),
                overlay.languages.select_related("language").all() if overlay else (),
                key_func=lambda row: row.language_id,
            )
        )
        profile.attacks = _ResolvedRelatedRows(
            self._resolved_kraftbestie_attacks(base_creature, old_size_modifier, new_size_modifier)
        )
        profile.description = self._join_overlay_text(
            getattr(base_creature, "description", ""),
            getattr(overlay, "description", "") if overlay else "",
        )
        return profile

    @staticmethod
    def _shift_kraftbestie_size_class(size_class: str) -> str:
        values = [value for value, _label in GK_CHOICES]
        if size_class not in values:
            return size_class
        return values[min(values.index(size_class) + 1, len(values) - 1)]

    @staticmethod
    def _merge_overlay_rows(base_rows, overlay_rows, *, key_func):
        rows = []
        seen = set()
        for row in base_rows:
            key = key_func(row)
            seen.add(key)
            rows.append(copy.copy(row))
        for row in overlay_rows:
            key = key_func(row)
            if key in seen:
                continue
            seen.add(key)
            rows.append(copy.copy(row))
        return rows

    def _resolved_kraftbestie_skills(self, base_creature, overlay):
        rows = self._merge_overlay_rows(
            base_creature.skills.select_related("skill", "skill__attribute", "skill__category").all(),
            overlay.skills.select_related("skill", "skill__attribute", "skill__category").all() if overlay else (),
            key_func=lambda row: ("skill", row.skill_id) if row.skill_id else ("note", str(row.notes or "").casefold()),
        )
        by_slug = {row.skill.slug: row for row in rows if row.skill_id}
        bonuses = {
            "skill_attention": 2,
            "skill_stamina": 4,
            "skill_empathy": 9,
            "skill_running": 4,
            "skill_fly": 4,
            "skill_swimming": 4,
            "skill_rhetoric": 5,
            "skill_tracking": 5,
        }
        base_values = {row["name"]: row["value"] for row in CreatureEngine(base_creature).skills() if row.get("value") is not None}
        skills_by_slug = {skill.slug: skill for skill in Skill.objects.filter(slug__in=bonuses)}
        for slug, bonus in bonuses.items():
            skill = skills_by_slug.get(slug)
            if skill is None:
                continue
            effective_target = int(base_values.get(skill.name, 0) or 0) + bonus
            raw_level = effective_target - self._skill_attribute_modifier_for_profile(skill) - self._skill_size_modifier_for_profile(skill)
            if slug in by_slug:
                row = copy.copy(by_slug[slug])
                row.level = raw_level
                index = rows.index(by_slug[slug])
                rows[index] = row
                by_slug[slug] = row
            else:
                row = _VirtualCreatureSkill(skill=skill, level=raw_level)
                rows.append(row)
                by_slug[slug] = row
        return rows

    def _skill_attribute_modifier_for_profile(self, skill) -> int:
        attribute = getattr(skill, "attribute", None)
        short_name = getattr(attribute, "short_name", "")
        if not short_name:
            return 0
        profile = getattr(self, "_pending_kraft_profile", None)
        if profile is None:
            return 0
        for row in profile.attributes.select_related("attribute"):
            if row.attribute.short_name == short_name and row.base_value is not None:
                return self._attribute_modifier(row.base_value)
        return 0

    def _skill_size_modifier_for_profile(self, skill) -> int:
        profile = getattr(self, "_pending_kraft_profile", None)
        if profile is None:
            return 0
        size_modifier = int(GK_MODS.get(profile.size_class, 0))
        return self._skill_size_bonus(skill, size_modifier)

    def _resolved_kraftbestie_traits(self, base_creature, overlay):
        rows = self._merge_overlay_rows(
            base_creature.traits.select_related("trait").prefetch_related("choices").all(),
            overlay.traits.select_related("trait").prefetch_related("choices").all() if overlay else (),
            key_func=lambda row: row.trait.slug,
        )
        seen = {row.trait.slug for row in rows}
        definitions = {
            row.slug: row
            for row in CreatureTraitDefinition.objects.filter(
                slug__in=["aura_der_alten_goetter", "eisenallergie", "magieresistenz"]
            )
        }
        for slug in ("aura_der_alten_goetter", "eisenallergie", "magieresistenz"):
            definition = definitions.get(slug)
            if definition is not None and slug not in seen:
                rows.append(_VirtualCreatureTrait(definition, level=6 if slug == "magieresistenz" else 1))
                seen.add(slug)
        return rows

    @staticmethod
    def _resolved_kraftbestie_attacks(base_creature, old_size_modifier, new_size_modifier):
        rows = []
        for row in base_creature.attacks.select_related("attack_type").all():
            resolved = copy.copy(row)
            resolved.attack_value = int(row.attack_value or 0) + 3 + old_size_modifier - new_size_modifier
            resolved._kraftbestie_damage_multiplier = 2
            rows.append(resolved)
        return rows

    @staticmethod
    def _join_overlay_text(base_text, overlay_text):
        base_text = str(base_text or "").strip()
        overlay_text = str(overlay_text or "").strip()
        if not overlay_text or overlay_text == base_text:
            return base_text
        return "\n\n".join(part for part in (base_text, overlay_text) if part)

    def _override(self, field_name: str) -> Any:
        if self.instance is None:
            return None
        return getattr(self.instance, f"{field_name}_override", None)

    def _value(self, field_name: str, default: Any = 0) -> Any:
        override = self._override(field_name)
        if override is not None and override != "":
            return override
        return getattr(self.creature, field_name, default)

    def _stat_override(self, field_name: str) -> Any:
        if self.instance is not None:
            value = getattr(self.instance, field_name, None)
            if value is not None:
                return value
        return getattr(self.creature, field_name, None)

    def _instance_numeric_adjustment(self, field_name: str) -> int | float:
        if self.instance is None:
            return 0
        value = getattr(self.instance, field_name, None)
        if value in (None, ""):
            return 0
        return value

    @cached_property
    def _effective_trait_rows(self) -> list[Any]:
        """Return base traits plus active instance traits, replacing linked base rows."""
        skipped_base_trait_ids = set()
        override_rows = []
        if self.instance:
            override_rows = list(
                self.instance.trait_overrides.select_related("base_trait", "trait").prefetch_related(
                    "choices",
                    "choices__selected_creature_attack",
                    "trait__semantic_effects",
                    "trait__choice_definitions__allowed_attributes",
                    "trait__semantic_effects__target_skills",
                )
            )
            skipped_base_trait_ids = {
                row.base_trait_id
                for row in override_rows
                if row.active and row.base_trait_id is not None
            }
        base_rows = [
            row
            for row in self.creature.traits.select_related("trait").prefetch_related(
                "choices",
                "choices__selected_creature_attack",
                "trait__semantic_effects",
                "trait__choice_definitions__allowed_attributes",
                "trait__semantic_effects__target_skills",
            )
            if row.id not in skipped_base_trait_ids
        ]
        return base_rows + [row for row in override_rows if row.active]

    @cached_property
    def _effective_special_skill_rows(self) -> list[Any]:
        rows_by_skill_id = {
            row.skill_id: row
            for row in self.creature.special_skills.select_related("skill").prefetch_related(
                "skill__semantic_effects",
                "skill__semantic_effects__target_skills",
            )
        }
        if self.instance:
            for row in self.instance.special_skill_overrides.select_related("skill").prefetch_related(
                "skill__semantic_effects",
                "skill__semantic_effects__target_skills",
            ):
                rows_by_skill_id[row.skill_id] = row
        return list(rows_by_skill_id.values())

    @staticmethod
    def _effective_special_skill_row_value(row: Any) -> int:
        return int(getattr(row, "value_override", getattr(row, "value", 0)) or 0)

    @cached_property
    def _effective_daemonic_powers(self) -> list[Any]:
        """Return the union of template powers and character-creature additions."""
        powers_by_id = {
            power.id: power
            for power in self.creature.daemonic_powers.select_related("tier").prefetch_related(
                "semantic_effects",
                "semantic_effects__target_skills",
            )
        }
        if self.instance:
            for ownership in self.instance.daemonic_power_additions.select_related(
                "power",
                "power__tier",
            ).prefetch_related(
                "power__semantic_effects",
                "power__semantic_effects__target_skills",
            ):
                powers_by_id.setdefault(ownership.power_id, ownership.power)
        return sorted(
            powers_by_id.values(),
            key=lambda power: (
                int(power.tier.sort_number),
                power.tier.name.casefold(),
                power.name.casefold(),
                power.id,
            ),
        )

    @cached_property
    def _effective_vampire_traits(self) -> list[Any]:
        """Resolve template and instance vampire traits through VampireRules."""
        from charsheet.engine.vampire_engine import VampireRules

        return VampireRules(self.source).effective_traits(include_weaknesses=True)

    @cached_property
    def _effective_vampire_powers(self) -> list[Any]:
        """Resolve template and instance vampire powers through VampireRules."""
        from charsheet.engine.vampire_engine import VampireRules

        return VampireRules(self.source).effective_powers()

    @cached_property
    def _base_daemonic_power_levels(self) -> dict[int, int | None]:
        return {
            row.power_id: row.level
            for row in self.creature.daemonic_power_values.only("power_id", "level")
        }

    @cached_property
    def _trait_levels_by_slug(self) -> dict[str, int]:
        levels: dict[str, int] = {}
        for row in self._effective_trait_rows:
            slug = row.trait.slug
            levels[slug] = max(levels.get(slug, 0), int(row.trait_level or 0))
        return levels

    @cached_property
    def _choice_targets_by_definition_id(self) -> dict[int, list[tuple[str, str]]]:
        targets: dict[int, list[tuple[str, str]]] = {}
        for row in self._effective_trait_rows:
            for choice in row.choices.all():
                target = choice.resolved_modifier_target()
                if target is None:
                    continue
                targets.setdefault(choice.definition_id, []).append(target)
        return targets

    @cached_property
    def _semantic_effects(self) -> list[CreatureSemanticEffect]:
        effects: list[CreatureSemanticEffect] = []
        effects.extend(self._owner_creature_movement_effects)
        for row in self._effective_trait_rows:
            if getattr(getattr(row, "trait", None), "slug", "") == "magieresistenz" and str(getattr(row, "id", "")).startswith("kraftbestie:"):
                continue
            for effect_row in row.trait.semantic_effects.all():
                if not effect_row.active_flag:
                    continue
                effects.extend(self._effect_row_to_creature_effects(effect_row, level=int(row.trait_level or 0)))
        effects.extend(self._kraftbestie_magieresistenz_effects())
        for special_skill_row in self._effective_special_skill_rows:
            skill_value = self._effective_special_skill_row_value(special_skill_row)
            for effect_row in special_skill_row.skill.semantic_effects.all():
                if not effect_row.active_flag:
                    continue
                effects.extend(self._effect_row_to_creature_effects(effect_row, level=skill_value))
        for power in self._effective_daemonic_powers:
            for effect_row in power.semantic_effects.all():
                if (
                    not effect_row.active_flag
                    or effect_row.application_scope
                    not in {
                        DaemonicPowerSemanticEffect.ApplicationScope.CREATURE,
                        DaemonicPowerSemanticEffect.ApplicationScope.BOTH,
                    }
                ):
                    continue
                effects.extend(self._daemonic_effect_row_to_creature_effects(effect_row))
        from charsheet.engine.vampire_engine import VampireRules

        vampire_age_cycle = VampireRules(self.source).age_cycle()
        if VampireRules(self.source).is_vampire():
            effects.append(
                CreatureSemanticEffect(
                    source_id="vampire_status",
                    target_domain=TargetDomain.RULE_FLAG,
                    target_key=CAN_ACT_WHILE_OUT_OF_ACTION,
                    operator=ModifierOperator.SET_FLAG,
                    value=True,
                )
            )
        for ownership in self._effective_vampire_traits:
            for effect_row in ownership.trait.semantic_effects.all():
                if (
                    not effect_row.active_flag
                    or effect_row.application_scope
                    not in {
                        VampireTraitSemanticEffect.ApplicationScope.CREATURE,
                        VampireTraitSemanticEffect.ApplicationScope.BOTH,
                    }
                ):
                    continue
                effects.extend(
                    self._vampire_effect_row_to_creature_effects(
                        effect_row,
                        rank=ownership.rank,
                        age_cycle=vampire_age_cycle,
                    )
                )
        for ownership in self._effective_vampire_powers:
            for effect_row in ownership.power.semantic_effects.all():
                if (
                    not effect_row.active_flag
                    or (
                        effect_row.power_component
                        == VampireTraitSemanticEffect.PowerComponent.WEAKNESS
                        and not ownership.weakness_is_active
                    )
                    or effect_row.application_scope
                    not in {
                        VampireTraitSemanticEffect.ApplicationScope.CREATURE,
                        VampireTraitSemanticEffect.ApplicationScope.BOTH,
                    }
                ):
                    continue
                effects.extend(
                    self._vampire_effect_row_to_creature_effects(
                        effect_row,
                        rank=1,
                        age_cycle=vampire_age_cycle,
                    )
                )
        return self._expand_choice_bound_effects(effects)

    def _kraftbestie_magieresistenz_effects(self) -> list[CreatureSemanticEffect]:
        if not getattr(self.creature, "_kraftbestie", False):
            return []
        has_trait = any(
            getattr(getattr(row, "trait", None), "slug", "") == "magieresistenz"
            for row in self._effective_trait_rows
        )
        if not has_trait:
            return []
        return [
            CreatureSemanticEffect(
                source_id="kraftbestie:magieresistenz",
                target_domain=TargetDomain.DERIVED_STAT,
                target_key=target_key,
                operator=ModifierOperator.CONDITIONAL_BONUS,
                value=6,
                condition_text="gegen Magie",
                stack_behavior=StackBehavior.UNIQUE_BY_SOURCE,
            )
            for target_key in ("vw", "sr", "gw")
        ]

    @cached_property
    def _owner_creature_movement_effects(self) -> list[CreatureSemanticEffect]:
        """Return owner semantic effects that target this character-owned creature's movement."""
        if self.instance is None or not self.instance.owner_id:
            return []
        owner_engine = self.instance.owner.get_engine()
        modifier_engine = owner_engine.modifier_engine
        effects: list[CreatureSemanticEffect] = []
        for modifier in modifier_engine.collect_active_modifiers(context=self._owner_creature_modifier_context):
            if modifier.target_domain != TargetDomain.CREATURE_MOVEMENT:
                continue
            resolved_value = modifier_engine._resolve_numeric_modifier(modifier)
            if resolved_value is None:
                continue
            metadata = dict(modifier.metadata or {})
            metadata.setdefault(
                "semantic_effect_label",
                str(modifier.source_id or modifier.source_type or "SemanticEffect"),
            )
            effects.append(
                CreatureSemanticEffect(
                    source_id=f"{modifier.source_type}:{modifier.source_id}",
                    target_domain=TargetDomain.MOVEMENT,
                    target_key=modifier.target_key,
                    operator=modifier.operator,
                    mode="flat",
                    value=resolved_value,
                    value_min=modifier.value_min,
                    value_max=modifier.value_max,
                    stack_behavior=modifier.stack_behavior,
                    priority=int(modifier.priority),
                    condition_text=str(metadata.get("condition_text") or ""),
                    rules_text=modifier.rules_text,
                    notes=modifier.notes,
                    metadata=metadata,
                )
            )
        return effects

    @cached_property
    def _owner_creature_modifier_context(self) -> dict[str, tuple[str, ...] | str]:
        """Return context values for owner-side effects targeting creatures."""
        if self.instance is None:
            return {}
        creature_ids = [str(self.instance.id)]
        creature_template_ids = []
        creature_types = []
        if self.instance.creature_id:
            creature_template_ids.append(str(self.instance.creature_id))
        creature_type = getattr(self.creature, "creature_type", None)
        if creature_type and getattr(creature_type, "slug", ""):
            creature_types.append(str(creature_type.slug))
        return {
            "character_creature_id": str(self.instance.id),
            "creature_ids": tuple(creature_ids),
            "creature_template_ids": tuple(creature_template_ids),
            "creature_types": tuple(creature_types),
        }

    @staticmethod
    def _daemonic_effect_row_to_creature_effects(effect_row) -> list[CreatureSemanticEffect]:
        metadata = dict(effect_row.metadata or {})
        metadata["semantic_effect_key"] = f"daemonic_power_effect:{effect_row.pk}"
        metadata["semantic_effect_label"] = effect_row.power.name
        base_effect = CreatureSemanticEffect(
            source_id=f"daemonic_power:{effect_row.power_id}",
            target_domain=effect_row.target_domain,
            target_key=effect_row.target_key,
            operator=effect_row.operator,
            mode=effect_row.mode,
            value=effect_row._coerce_scalar(effect_row.value),
            value_min=effect_row.value_min,
            value_max=effect_row.value_max,
            scaling={
                **dict(effect_row.scaling or {}),
                "round_up": effect_row.round_up,
                "round_down": effect_row.round_down,
            },
            stack_behavior=effect_row.stack_behavior,
            priority=int(effect_row.priority),
            condition_text=effect_row.condition_text,
            rules_text=effect_row.rules_text,
            notes=effect_row.notes,
            metadata=metadata,
        )
        skill_slugs = list(
            effect_row.target_skills.order_by("slug").values_list("slug", flat=True)
        )
        if not skill_slugs:
            return [base_effect]
        return [
            replace(base_effect, target_domain=TargetDomain.SKILL, target_key=slug)
            for slug in skill_slugs
        ]

    @staticmethod
    def _vampire_effect_row_to_creature_effects(
        effect_row,
        *,
        rank: int,
        age_cycle: int,
    ) -> list[CreatureSemanticEffect]:
        scaling = {
            **dict(effect_row.scaling or {}),
            "round_up": effect_row.round_up,
            "round_down": effect_row.round_down,
            "_vampire_trait_rank": max(1, int(rank or 1)),
            "_vampire_age_cycle": max(1, int(age_cycle or 1)),
        }
        metadata = dict(effect_row.metadata or {})
        metadata["semantic_effect_key"] = f"vampire_effect:{effect_row.pk}"
        metadata["semantic_effect_label"] = effect_row.definition.name
        base_effect = CreatureSemanticEffect(
            source_id=f"vampire_trait:{effect_row.trait_id}",
            target_domain=effect_row.target_domain,
            target_key=effect_row.target_key,
            operator=effect_row.operator,
            mode=effect_row.mode,
            value=effect_row._coerce_scalar(effect_row.value),
            value_min=effect_row.value_min,
            value_max=effect_row.value_max,
            scaling=scaling,
            stack_behavior=effect_row.stack_behavior,
            priority=int(effect_row.priority),
            condition_text=effect_row.condition_text,
            rules_text=effect_row.rules_text,
            notes=effect_row.notes,
            metadata=metadata,
        )
        skill_slugs = list(
            effect_row.target_skills.order_by("slug").values_list("slug", flat=True)
        )
        if not skill_slugs:
            return [base_effect]
        return [
            replace(base_effect, target_domain=TargetDomain.SKILL, target_key=slug)
            for slug in skill_slugs
        ]

    def _effect_row_to_creature_effects(self, effect_row, *, level: int) -> list[CreatureSemanticEffect]:
        metadata = dict(effect_row.metadata or {})
        source_kind = "creature_trait" if getattr(effect_row, "trait_id", None) else "creature_special_skill"
        metadata["semantic_effect_key"] = f"{source_kind}_effect:{effect_row.pk}"
        source_definition = getattr(effect_row, "trait", None) or getattr(effect_row, "special_skill", None)
        metadata["semantic_effect_label"] = source_definition.name
        has_choice_target = any(field.name == "target_choice_definition" for field in effect_row._meta.fields)
        is_choice_bound = bool(has_choice_target and effect_row.target_choice_definition_id)
        if has_choice_target and effect_row.target_choice_definition_id:
            metadata["choice_binding"] = {
                "kind": "creature_trait_choice_definition",
                "id": int(effect_row.target_choice_definition_id),
            }
        source_id = getattr(getattr(effect_row, "trait", None), "slug", "") or getattr(
            getattr(
                effect_row,
                "special_skill",
                None
                ),
            "slug", "")
        condition_text = str(getattr(effect_row, "condition_text", "") or "").strip()
        base_effect = CreatureSemanticEffect(
            source_id=source_id,
            target_domain=effect_row.target_domain,
            target_key=effect_row.target_key,
            operator=effect_row.operator,
            mode=effect_row.mode,
            value=effect_row._coerce_scalar(effect_row.value),
            value_min=effect_row.value_min,
            value_max=effect_row.value_max,
            scaling={
                **dict(effect_row.scaling or {}),
                "round_up": effect_row.round_up,
                "round_down": effect_row.round_down,
                "_trait_level": 1 if is_choice_bound else level,
            },
            stack_behavior=effect_row.stack_behavior,
            priority=int(effect_row.priority),
            condition_text=condition_text,
            rules_text=effect_row.rules_text,
            notes=effect_row.notes,
            metadata=metadata,
        )
        if not effect_row.pk:
            return [base_effect]
        skill_slugs = list(effect_row.target_skills.order_by("slug").values_list("slug", flat=True))
        if not skill_slugs:
            return [base_effect]
        return [replace(base_effect, target_domain=TargetDomain.SKILL, target_key=slug) for slug in skill_slugs]

    def _expand_choice_bound_effects(self, effects: list[CreatureSemanticEffect]) -> list[CreatureSemanticEffect]:
        expanded: list[CreatureSemanticEffect] = []
        for effect in effects:
            choice_binding = (effect.metadata or {}).get("choice_binding") or {}
            if choice_binding.get("kind") != "creature_trait_choice_definition":
                expanded.append(effect)
                continue
            bound_targets = self._choice_targets_by_definition_id.get(int(choice_binding.get("id") or 0), [])
            if not bound_targets:
                expanded.append(effect)
                continue
            for target_domain, target_key in bound_targets:
                is_skill_choice_special_skill = (
                    effect.target_domain == TargetDomain.SKILL
                    and target_domain == "creature_special_skill"
                )
                is_creature_attack_damage = (
                    effect.target_domain == "creature_attack_damage"
                    and target_domain == "creature_attack"
                )
                if (
                    target_domain != effect.target_domain
                    and target_domain != "metadata"
                    and not is_skill_choice_special_skill
                    and not is_creature_attack_damage
                ):
                    continue
                expanded_domain = "creature_attack_damage" if is_creature_attack_damage else target_domain
                expanded.append(replace(effect, target_domain=expanded_domain, target_key=target_key))
        return expanded

    def _modifier_total(self, target_domain: str, target_key: str) -> int | float:
        return self._apply_creature_effects(0, target_domain, target_key, conditional=False)

    def _creature_effect_total(self, target_domain: str, target_key: str, *, conditional: bool | None = None) -> int | float:
        return self._apply_creature_effects(0, target_domain, target_key, conditional=conditional)

    def _apply_creature_effects(
        self,
        base_value: int | float,
        target_domain: str,
        target_key: str,
        *,
        conditional: bool | None = None,
    ) -> int | float:
        relevant = [
            effect
            for effect in self._semantic_effects
            if effect.target_domain == target_domain and effect.target_key == target_key
            and (conditional is None or bool(effect.display_text) is conditional)
        ]
        resolved_total = base_value
        seen_unique_sources: set[tuple[str, str, str]] = set()
        for effect in sorted(relevant, key=lambda entry: (entry.priority, entry.source_id, entry.target_domain, entry.target_key)):
            if effect.stack_behavior == StackBehavior.UNIQUE_BY_SOURCE:
                dedupe_key = (effect.source_id, effect.target_domain, effect.target_key)
                if dedupe_key in seen_unique_sources:
                    continue
                seen_unique_sources.add(dedupe_key)
            resolved_value = self._resolve_creature_effect_value(effect)
            if resolved_value is None:
                continue
            resolved_total = self._apply_effect_to_base(resolved_total, effect, resolved_value)
        return self._normalize_numeric_display_value(resolved_total)

    def _conditional_value_variants(self, target_domain: str, target_key: str, base_value: int | float) -> list[dict[str, Any]]:
        variants = []
        seen: set[tuple[int | float, str]] = set()
        relevant = [
            effect
            for effect in self._semantic_effects
            if effect.target_domain == target_domain
            and effect.target_key == target_key
            and effect.display_text
        ]
        for effect in sorted(relevant, key=lambda entry: (entry.priority, entry.source_id, entry.target_domain, entry.target_key)):
            resolved_value = self._resolve_creature_effect_value(effect)
            if resolved_value is None:
                continue
            value = self._apply_effect_to_base(base_value, effect, resolved_value)
            value = self._normalize_numeric_display_value(value)
            key = (value, effect.display_text)
            if key in seen:
                continue
            seen.add(key)
            variants.append({"value": value, "note": effect.display_text})
        return variants

    def _value_display_parts(
        self,
        target_domain: str,
        target_key: str,
        base_value: Any,
        *,
        signed: bool = False,
        compact: bool = False,
    ) -> list[dict[str, Any]]:
        if base_value is None:
            return [{"value": "-", "note": ""}]
        base_number = self._coerce_numeric(base_value, default=base_value)
        base_number = self._normalize_numeric_display_value(base_number)
        parts = [{"value": self._format_variant_value(base_number, signed=signed, compact=compact), "note": ""}]
        for variant in self._conditional_value_variants(target_domain, target_key, base_number):
            parts.append(
                {
                    "value": self._format_variant_value(variant["value"], signed=signed, compact=compact),
                    "note": variant["note"],
                }
            )
        return parts

    def _combined_value_display_parts(
        self,
        targets: list[tuple[str, str]],
        base_value: Any,
        *,
        signed: bool = False,
        compact: bool = False,
    ) -> list[dict[str, Any]]:
        if base_value is None:
            return [{"value": "-", "note": ""}]
        base_number = self._coerce_numeric(base_value, default=base_value)
        base_number = self._normalize_numeric_display_value(base_number)
        parts = [{"value": self._format_variant_value(base_number, signed=signed, compact=compact), "note": ""}]
        seen = set()
        for target_domain, target_key in targets:
            for variant in self._conditional_value_variants(target_domain, target_key, base_number):
                key = (variant["value"], variant["note"])
                if key in seen:
                    continue
                seen.add(key)
                parts.append(
                    {
                        "value": self._format_variant_value(variant["value"], signed=signed, compact=compact),
                        "note": variant["note"],
                    }
                )
        return parts

    @classmethod
    def _format_variant_value(cls, value: Any, *, signed: bool = False, compact: bool = False) -> str:
        if compact:
            return cls._compact_number(value) or ""
        number = cls._coerce_numeric(value, default=value)
        number = cls._normalize_numeric_display_value(number)
        if signed:
            if isinstance(number, int):
                return f"{number:+d}"
            return f"{number:+g}"
        return str(number)

    @staticmethod
    def _apply_effect_to_base(base_value: int | float, effect: CreatureSemanticEffect, resolved_value: int | float) -> int | float:
        if effect.operator == ModifierOperator.OVERRIDE:
            return resolved_value
        if effect.operator == ModifierOperator.MULTIPLY:
            return base_value * resolved_value
        if effect.operator in DIVISION_OPERATORS:
            if not resolved_value:
                return base_value
            return divide_semantic_value(
                base_value, resolved_value, effect.operator,
            )
        if effect.operator == ModifierOperator.MIN_VALUE:
            return max(base_value, resolved_value)
        if effect.operator == ModifierOperator.MAX_VALUE:
            return min(base_value, resolved_value)
        return base_value + resolved_value

    @staticmethod
    def _normalize_numeric_display_value(value: Any) -> Any:
        if isinstance(value, float) and value.is_integer():
            return int(value)
        return value

    def _resolve_creature_effect_value(self, effect: CreatureSemanticEffect) -> int | float | None:
        numeric_value = self._coerce_numeric(effect.value)
        if numeric_value is None:
            return None
        if str(effect.mode or "flat") == "scaled":
            scaling = dict(effect.scaling or {})
            scale_source = str(scaling.get("scale_source") or "")
            if scale_source == "trait_level":
                scale_value = int(scaling.get("_trait_level") or 0)
            elif scale_source == "vampire_trait_rank":
                scale_value = int(scaling.get("_vampire_trait_rank") or 0)
            elif scale_source == "vampire_age_cycle":
                scale_value = int(scaling.get("_vampire_age_cycle") or 0)
            else:
                scale_value = None
            if scale_value is None:
                return 0
            mul = self._coerce_numeric(scaling.get("mul"), default=1)
            div = self._coerce_numeric(scaling.get("div"), default=1)
            if not div:
                return 0
            raw_value = (scale_value * numeric_value * mul) / div
            numeric_value = round_semantic_value(raw_value, scaling)
        if effect.value_min is not None:
            numeric_value = max(numeric_value, self._coerce_numeric(effect.value_min, default=numeric_value))
        if effect.value_max is not None:
            numeric_value = min(numeric_value, self._coerce_numeric(effect.value_max, default=numeric_value))
        if effect.operator in {ModifierOperator.FLAT_SUB, ModifierOperator.CONDITIONAL_PENALTY}:
            return -abs(numeric_value)
        if effect.operator == ModifierOperator.MULTIPLY:
            return float(numeric_value)
        if effect.operator in DIVISION_OPERATORS:
            return float(numeric_value)
        return self._normalize_numeric_display_value(numeric_value)

    @staticmethod
    def _coerce_numeric(value: Any, *, default: int | float | None = None) -> int | float | None:
        if value is None or value == "":
            return default
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return value
        try:
            return float(str(value).replace(",", "."))
        except (TypeError, ValueError):
            return default

    def _effect_notes(self, target_domain: str, target_key: str) -> list[str]:
        return [
            effect.display_text
            for effect in self._semantic_effects
            if effect.target_domain == target_domain
            and effect.target_key == target_key
            and effect.display_text
        ]

    def _join_effect_notes(self, target_domain: str, target_key: str) -> str:
        seen = []
        for text in self._effect_notes(target_domain, target_key):
            if text not in seen:
                seen.append(text)
        return "; ".join(seen)

    def _join_effect_notes_for_targets(self, targets: list[tuple[str, str]]) -> str:
        seen = []
        for target_domain, target_key in targets:
            for text in self._effect_notes(target_domain, target_key):
                if text not in seen:
                    seen.append(text)
        return "; ".join(seen)

    def effect_condition_summary(self) -> list[dict[str, str]]:
        rows = []
        seen: set[tuple[str, str, str]] = set()
        for effect in self._semantic_effects:
            text = effect.display_text
            if not text:
                continue
            if self._effect_is_rendered_inline(effect):
                continue
            key = (effect.target_domain, effect.target_key, text)
            if key in seen:
                continue
            seen.add(key)
            rows.append(
                {
                    "target": self._effect_target_label(effect.target_domain, effect.target_key),
                    "text": text,
                }
            )
        return rows

    @staticmethod
    def _effect_is_rendered_inline(effect: CreatureSemanticEffect) -> bool:
        inline_targets = {
            TargetDomain.ATTRIBUTE,
            TargetDomain.MOVEMENT,
            TargetDomain.COMBAT,
            TargetDomain.SKILL,
            "creature_special_skill",
        }
        if effect.target_domain in inline_targets:
            return True
        return effect.target_domain == TargetDomain.DERIVED_STAT and effect.target_key in {
            ARCANE_POWER,
            "initiative",
            POTENTIAL,
            "vw",
            "sr",
            "gw",
            "rs",
            "natural_rs",
            "encumbrance",
        }

    def _effect_target_label(self, target_domain: str, target_key: str) -> str:
        if target_domain == TargetDomain.ATTRIBUTE:
            return target_key
        if target_domain == TargetDomain.DERIVED_STAT:
            labels = {
                ARCANE_POWER: "KP",
                "initiative": "Initiative",
                POTENTIAL: "Potential",
                "vw": "VW",
                "sr": "SR",
                "gw": "GW",
                "rs": "RS",
                "natural_rs": "RS",
                "wound_step": "Wundschwelle",
                "wound_penalty_reduction": "Wundmali reduzieren",
                "encumbrance": "BEL",
            }
            return labels.get(target_key, target_key)
        if target_domain == TargetDomain.MOVEMENT:
            labels = {
                "combat": "Bewegung Kampf",
                "march": "Bewegung Marsch",
                "sprint": "Bewegung Sprint",
                "swim": "Schwimmen",
                "swim_combat": "Schwimmen Kampf",
                "swim_march": "Schwimmen Marsch",
                "swim_sprint": "Schwimmen Sprint",
                "fly_combat": "Flug Kampf",
                "fly_march": "Flug Marsch",
                "fly_sprint": "Flug Sprint",
            }
            return labels.get(target_key, target_key)
        if target_domain == TargetDomain.COMBAT:
            labels = {"attack_value": "Angriff", "damage": "Schaden"}
            return labels.get(target_key, target_key)
        if target_domain == TargetDomain.RULE_FLAG:
            labels = dict(RULE_FLAG_CHOICES)
            return labels.get(target_key, target_key)
        if target_domain == "creature_attack":
            attack = self.creature.attacks.filter(pk=target_key).first()
            return attack.name if attack is not None else f"Angriff {target_key}"
        if target_domain == "creature_attack_damage":
            attack = self.creature.attacks.filter(pk=target_key).first()
            name = attack.name if attack is not None else f"Angriff {target_key}"
            return f"{name} Schaden"
        if target_domain == "creature_attack_type_damage":
            return f"{target_key} Schaden"
        if target_domain == "creature_special_skill":
            for row in self.creature.special_skills.select_related("skill"):
                if row.skill.slug == target_key:
                    return row.skill.name
            return target_key
        if target_domain == TargetDomain.SKILL:
            for row in self.creature.skills.select_related("skill"):
                if row.skill_id and row.skill.slug == target_key:
                    return row.skill.name
            return target_key
        if target_domain == TargetDomain.SKILL_CATEGORY:
            for row in self.creature.skills.select_related("skill__category"):
                if row.skill_id and row.skill.category.slug == target_key:
                    return row.skill.category.name
            return target_key
        return f"{target_domain}:{target_key}"

    @cached_property
    def attribute_increase_totals(self) -> dict[str, int]:
        if self.instance is None:
            return {}
        return {
            row.attribute: int(row.amount or 0)
            for row in self.instance.attribute_increases.all()
        }

    @cached_property
    def hidden_skill_note_ids(self) -> set[int]:
        if self.instance is None:
            return set()
        return {
            row.pk
            for row in self.instance.hidden_skill_notes.all()
        }

    def display_name(self) -> str:
        if self.instance:
            return self.instance.display_name
        return self.creature.display_name

    def image(self):
        default_image = self.default_image()
        if self.instance:
            if self.swarm_mode() == CreatureSwarmProfile.DisplayMode.SWARM:
                return self.instance.swarm_image_override or default_image
            return self.instance.image_override or default_image
        return default_image

    def default_image(self):
        if (
            self.swarm_profile is not None
            and self.swarm_mode() == CreatureSwarmProfile.DisplayMode.SWARM
            and self.swarm_profile.image
        ):
            return self.swarm_profile.image
        return self.creature.image

    def has_custom_image(self) -> bool:
        if self.instance is None:
            return False
        if self.swarm_mode() == CreatureSwarmProfile.DisplayMode.SWARM:
            return bool(self.instance.swarm_image_override)
        return bool(self.instance.image_override)

    def size_class(self) -> str:
        if self.instance and self.instance.size_class_override:
            return self.instance.size_class_override
        profile = self.swarm_profile
        if profile is not None:
            profile_value = (
                profile.swarm_size_class
                if self.swarm_mode() == CreatureSwarmProfile.DisplayMode.SWARM
                else profile.individual_size_class
            )
            if profile_value:
                return profile_value
        return self.creature.size_class

    def size_modifier(self) -> int:
        return int(GK_MODS.get(self.size_class(), 0))

    @cached_property
    def _base_attribute_values(self) -> dict[str, int | None]:
        values = {}
        for row in self.creature.attributes.select_related("attribute"):
            values.setdefault(row.attribute.short_name, row.base_value)
        return values

    def attribute_base_mod(self, attribute: str) -> int | None:
        field_name = ATTRIBUTE_FIELD_MAP.get(attribute)
        if not field_name:
            return 0
        override = self._override(field_name)
        if override is not None and override != "":
            value = override
        else:
            value = self._base_attribute_values.get(attribute)
        if value is None:
            return None
        return (
            self._attribute_modifier(value)
            + self._modifier_total(TargetDomain.ATTRIBUTE, attribute)
        )

    def attribute_mod(self, attribute: str) -> int | None:
        base_mod = self.attribute_base_mod(attribute)
        if base_mod is None:
            return None
        return base_mod + int(self.attribute_increase_totals.get(attribute, 0) or 0)

    @staticmethod
    def _attribute_modifier(value: Any) -> int:
        """Return the modifier derived from a stored creature attribute value."""
        return int(value or 0) - 5

    def initiative(self) -> int:
        base = self._swarm_profile_value("initiative_override", self.creature.initiative_override)
        if base is None:
            base = int(self.attribute_mod(ATTR_WA) or 0)
        return (
            int(base)
            + int(self._instance_numeric_adjustment("initiative_override"))
            + self._modifier_total(TargetDomain.DERIVED_STAT, "initiative")
            + self.current_wound_penalty()
        )

    def vw(self) -> int:
        profile_override = self._swarm_profile_value("vw_override", self.creature.vw_override)
        if profile_override is not None:
            base = int(profile_override)
        else:
            base = 14 + int(self.attribute_mod(ATTR_GE) or 0) + int(self.attribute_mod(ATTR_WA) or 0) + self.size_modifier()
        return base + int(self._instance_numeric_adjustment("vw_override")) + self._modifier_total(TargetDomain.DERIVED_STAT, "vw")

    def sr(self) -> int:
        profile_override = self._swarm_profile_value("sr_override", self.creature.sr_override)
        if profile_override is not None:
            base = int(profile_override)
        else:
            base = 14 + int(self.attribute_mod(ATTR_ST) or 0) + int(self.attribute_mod(ATTR_KON) or 0)
        return base + int(self._instance_numeric_adjustment("sr_override")) + self._modifier_total(TargetDomain.DERIVED_STAT, "sr")

    def gw(self) -> int:
        profile_override = self._swarm_profile_value("gw_override", self.creature.gw_override)
        if profile_override is not None:
            base = int(profile_override)
        else:
            base = 14 + int(self.attribute_mod(ATTR_INT) or 0) + int(self.attribute_mod(ATTR_WILL) or 0)
        return base + int(self._instance_numeric_adjustment("gw_override")) + self._modifier_total(TargetDomain.DERIVED_STAT, "gw")

    def kp(self) -> int | None:
        if not self.creature.has_kp:
            return None
        if self.creature.kp_override is not None:
            base = int(self.creature.kp_override)
        else:
            base = int(self.attribute_mod(ATTR_WILL) or 0) + 5
        return base + self._modifier_total(TargetDomain.DERIVED_STAT, ARCANE_POWER)

    def potential(self) -> int | None:
        if not self.creature.has_kp:
            return None
        if self.creature.potential_override is not None:
            base = int(self.creature.potential_override)
        else:
            willpower = int(self.attribute_mod(ATTR_WILL) or 0) + 5
            base = willpower // 2
        return base + self._modifier_total(TargetDomain.DERIVED_STAT, POTENTIAL)

    def bp(self) -> int | None:
        """Return the creature's blood-point capacity when BP are enabled."""

        if not self.creature.has_bp:
            return None
        from charsheet.engine.vampire_engine import VampireRules

        return VampireRules(self.source).blood_capacity()

    def bp_potential(self) -> int | None:
        """Return potential for a creature whose BP resource is enabled."""

        if not self.creature.has_bp:
            return None
        if self.creature.potential_override is not None:
            base = int(self.creature.potential_override)
        else:
            from charsheet.engine.vampire_engine import VampireRules

            base = VampireRules(self.source).potential()
        return base + self._modifier_total(TargetDomain.DERIVED_STAT, POTENTIAL)

    def age_cycle(self) -> int | None:
        """Return the effective age cycle when it is enabled on the card."""

        if not self.creature.has_age_cycle:
            return None
        from charsheet.engine.vampire_engine import VampireRules

        return VampireRules(self.source).age_cycle()

    def fear_resistance_bonus(self) -> int:
        return int(self._value("fear_resistance_bonus", 0) or 0)

    def defense_extra_label(self) -> str:
        return str(self._value("defense_extra_label", "") or "").strip()

    def defense_extra_value(self) -> int | None:
        value = self.creature.fear_resistance_bonus
        adjustment = self._instance_numeric_adjustment("fear_resistance_bonus_override")
        if value is None and not adjustment:
            return None
        value = int(value or 0) + int(adjustment or 0)
        if value is None or value == "":
            return None
        return int(value)

    def gw_against_fear(self) -> int:
        return int(self.defense_extra_value() or 0)

    def wound_step(self) -> int:
        if self.creature.wound_step_override is not None:
            base = int(self.creature.wound_step_override)
        else:
            base = 5 + int(self.attribute_mod(ATTR_KON) or 0)
        return max(1, base + int(self._instance_numeric_adjustment("wound_step_override"))
                   + self._modifier_total(TargetDomain.DERIVED_STAT, "wound_step"))

    def wound_penalty_reduction(self) -> int:
        return max(0, int(self._modifier_total(TargetDomain.DERIVED_STAT, "wound_penalty_reduction") or 0))

    def is_wound_penalty_ignored(self) -> bool:
        """Return whether semantic effects suppress all numeric wound penalties."""
        return bool(
            self._modifier_total(
                TargetDomain.RULE_FLAG,
                WOUND_PENALTY_IGNORE,
            )
        )

    def can_act_while_out_of_action(self) -> bool:
        """Return whether out of action does not incapacitate this creature."""
        return bool(
            self._modifier_total(
                TargetDomain.RULE_FLAG,
                CAN_ACT_WHILE_OUT_OF_ACTION,
            )
        )

    def has_capability(self, target_key: str) -> bool:
        """Resolve one semantic ability grant or removal."""
        enabled = False
        relevant = [
            effect
            for effect in self._semantic_effects
            if effect.target_domain == TargetDomain.CAPABILITY and effect.target_key == target_key
        ]
        for effect in sorted(
            relevant,
            key=lambda entry: (entry.priority, entry.source_id, entry.target_domain, entry.target_key),
        ):
            resolved_value = self._resolve_creature_effect_value(effect)
            enabled = bool(resolved_value) and effect.operator != ModifierOperator.REMOVE_CAPABILITY
        return enabled

    def is_wound_incapacitated(self, wound_stage: str | None = None) -> bool:
        """Resolve wound incapacitation while keeping coma unconditional."""
        stage = wound_stage if wound_stage is not None else str(self.current_wound_zone()["label"] or "")
        if stage == "Koma":
            return not bool(self._modifier_total(TargetDomain.RULE_FLAG, COMA_IGNORE))
        if stage in {"Ausser Gefecht", "Außer Gefecht"}:
            return not self.can_act_while_out_of_action()
        return False

    def wound_rows(self) -> list[dict[str, Any]]:
        instance_thresholds = ""
        if self.instance is not None:
            instance_thresholds = getattr(self.instance, "wound_thresholds_override", "") or ""
        if instance_thresholds:
            thresholds = self._parse_wound_thresholds(instance_thresholds)
            if thresholds:
                return [
                    {"label": label, "threshold": threshold, "penalty": self._wound_penalty_for_label(label)}
                    for label, threshold in zip(WOUND_STAGE_LABELS, thresholds)
                ]
        profile = self.swarm_profile
        if profile is not None:
            is_swarm = self.swarm_mode() == CreatureSwarmProfile.DisplayMode.SWARM
            life_points = profile.swarm_life_points if is_swarm else profile.individual_life_points
            profile_thresholds = profile.swarm_wound_thresholds if is_swarm else profile.individual_wound_thresholds
            if life_points is not None:
                return [{"label": "LP", "threshold": int(life_points), "penalty": 0}]
            if profile_thresholds:
                thresholds = self._parse_wound_thresholds(profile_thresholds)
                if thresholds:
                    return [
                        {"label": label, "threshold": threshold, "penalty": self._wound_penalty_for_label(label)}
                        for label, threshold in zip(WOUND_STAGE_LABELS, thresholds)
                    ]
        explicit_thresholds = self._wound_thresholds_override()
        if explicit_thresholds:
            return [
                {"label": label, "threshold": threshold, "penalty": self._wound_penalty_for_label(label)}
                for label, threshold in zip(WOUND_STAGE_LABELS, explicit_thresholds)
            ]
        step = max(1, self.wound_step())
        return [
            {"label": label, "threshold": step * index, "penalty": self._wound_penalty_for_label(label)}
            for index, label in enumerate(WOUND_STAGE_LABELS, start=1)
        ]

    def _wound_thresholds_override(self) -> list[int]:
        raw_value = ""
        if self.instance is not None:
            raw_value = getattr(self.instance, "wound_thresholds_override", "") or ""
        if not raw_value:
            raw_value = getattr(self.creature, "wound_thresholds_override", "") or ""
        return self._parse_wound_thresholds(raw_value)

    @staticmethod
    def _parse_wound_thresholds(raw_value) -> list[int]:
        raw = str(raw_value or "").strip()
        if not raw:
            return []
        thresholds: list[int] = []
        for token in re.split(r"[,;/\s]+", raw):
            if not token:
                continue
            try:
                threshold = int(token)
            except (TypeError, ValueError):
                continue
            if threshold > 0:
                thresholds.append(threshold)
        return thresholds[: len(WOUND_STAGE_LABELS)]

    def current_wound_zone(self) -> dict[str, Any]:
        damage = int(getattr(self.instance, "current_damage", 0) or 0)
        rows = self.wound_rows()
        if rows and damage > int(rows[-1]["threshold"]):
            return {
                "label": "Tod",
                "threshold": int(rows[-1]["threshold"]) + 1,
                "penalty": 0,
            }
        current = {"label": "-", "threshold": 0, "penalty": 0}
        for row in rows:
            if damage >= int(row["threshold"]):
                current = {
                    "label": row["label"],
                    "threshold": row["threshold"],
                    "penalty": row["penalty"],
                }
            else:
                break
        return current

    def current_wound_penalty(self) -> int:
        return int(self.current_wound_zone()["penalty"] or 0)

    def movement(self) -> dict[str, Any]:
        movement = {
            "combat": self._movement_value("combat_speed", "combat", 0),
            "march": self._movement_value("march_speed", "march", 0),
            "sprint": self._movement_value("sprint_speed", "sprint", 0),
            "swim": self._movement_value("swimming_speed", "swim", 0),
            "swim_combat": self._movement_value("combat_swimming_speed", "swim_combat", None),
            "swim_march": self._movement_value("march_swimming_speed", "swim_march", None),
            "swim_sprint": self._movement_value("sprint_swimming_speed", "swim_sprint", None),
            "fly_combat": self._movement_value("combat_fly_speed", "fly_combat", None),
            "fly_march": self._movement_value("march_fly_speed", "fly_march", None),
            "fly_sprint": self._movement_value("sprint_fly_speed", "fly_sprint", None),
        }
        blocked_modes = {
            effect.target_key
            for effect in self._semantic_effects
            if effect.target_domain == TargetDomain.MOVEMENT
            and effect.operator == ModifierOperator.UNSET_FLAG
        }
        mode_keys = {
            "ground": ("combat", "march", "sprint"),
            "swim": ("swim", "swim_combat", "swim_march", "swim_sprint"),
            "fly": ("fly_combat", "fly_march", "fly_sprint"),
        }
        for mode in blocked_modes:
            for key in mode_keys.get(mode, (mode,)):
                if key in movement:
                    movement[key] = None
        return movement

    def _movement_value(self, field_name: str, target_key: str, default: Any) -> Any:
        value = self._swarm_profile_value(field_name, getattr(self.creature, field_name, default))
        adjustment = self._instance_numeric_adjustment(f"{field_name}_override")
        if value is None and adjustment:
            value = 0
        if value is not None:
            value += adjustment
        if value is None:
            resolved_value = self._apply_creature_effects(0, TargetDomain.MOVEMENT, target_key, conditional=False)
            return None if not resolved_value else max(0, resolved_value)
        return max(
            0,
            self._apply_creature_effects(value, TargetDomain.MOVEMENT, target_key, conditional=False),
        )

    def movement_display(self) -> dict[str, str | None]:
        movement = self.movement()
        return {key: self._compact_number(value) for key, value in movement.items()}

    def movement_display_parts(self) -> dict[str, list[dict[str, Any]]]:
        movement = self.movement()
        return {
            key: self._value_display_parts(TargetDomain.MOVEMENT, key, value, compact=True)
            for key, value in movement.items()
        }

    def movement_display_text(self) -> dict[str, str | None]:
        return {
            key: self._display_parts_text(parts)
            for key, parts in self.movement_display_parts().items()
        }

    def movement_tooltip_text(self) -> dict[str, str | None]:
        return {
            key: self._display_parts_text(parts, include_notes=True, mana_tokens=True)
            for key, parts in self.movement_display_parts().items()
        }

    @staticmethod
    def _display_parts_text(
        parts: list[dict[str, Any]],
        *,
        include_notes: bool = False,
        mana_tokens: bool = False,
    ) -> str | None:
        if not parts:
            return None
        rendered = []
        for part in parts:
            value = str(part.get("value", ""))
            if mana_tokens:
                value = f"[[MANA:{value}]]"
            note = str(part.get("note", "") or "")
            rendered.append(f"{value} ({note})" if include_notes and note else value)
        return " ".join(rendered) if mana_tokens else "/".join(rendered)

    def movement_notes(self) -> dict[str, str]:
        return {
            "combat": self._join_effect_notes(TargetDomain.MOVEMENT, "combat"),
            "march": self._join_effect_notes(TargetDomain.MOVEMENT, "march"),
            "sprint": self._join_effect_notes(TargetDomain.MOVEMENT, "sprint"),
            "swim": self._join_effect_notes(TargetDomain.MOVEMENT, "swim"),
            "swim_combat": self._join_effect_notes(TargetDomain.MOVEMENT, "swim_combat"),
            "swim_march": self._join_effect_notes(TargetDomain.MOVEMENT, "swim_march"),
            "swim_sprint": self._join_effect_notes(TargetDomain.MOVEMENT, "swim_sprint"),
            "fly_combat": self._join_effect_notes(TargetDomain.MOVEMENT, "fly_combat"),
            "fly_march": self._join_effect_notes(TargetDomain.MOVEMENT, "fly_march"),
            "fly_sprint": self._join_effect_notes(TargetDomain.MOVEMENT, "fly_sprint"),
        }

    def equipped_items(self):
        if self.instance is None:
            return CharacterCreatureItem.objects.none()
        return (
            self.instance.items.filter(equipped=True)
            .select_related("item", "item__default_quality", "quality", "item__armorstats")
            .order_by("item__name")
        )

    def _armor_rs(self, creature_item: CharacterCreatureItem) -> int:
        stats = getattr(creature_item.item, "armorstats", None)
        if stats is None:
            return 0
        if creature_item.armor_rs_total_override is not None:
            return int(creature_item.armor_rs_total_override)
        return int(stats.rs_total)

    def _armor_encumbrance(self, creature_item: CharacterCreatureItem) -> int:
        stats = getattr(creature_item.item, "armorstats", None)
        if stats is None:
            return 0
        encumbrance = (
            creature_item.armor_encumbrance_override
            if creature_item.armor_encumbrance_override is not None
            else stats.encumbrance
        )
        effective_quality = Quality.resolve(
            creature_item.quality,
            use_default=True,
        )
        base_quality = Quality.resolve(
            creature_item.item.default_quality,
            use_default=True,
        )
        encumbrance += (
            int(effective_quality.armor_encumbrance_modifier or 0)
            - int(base_quality.armor_encumbrance_modifier or 0)
        )
        return max(0, int(encumbrance))

    def armor_totals(self) -> CreatureArmorTotals:
        natural_rs = (
            int(self._swarm_profile_value("natural_rs", self.creature.natural_rs) or 0)
            + int(self._instance_numeric_adjustment("natural_rs_override"))
            + self._modifier_total(TargetDomain.DERIVED_STAT, DEFENSE_RS)
            + self._modifier_total(TargetDomain.DERIVED_STAT, "natural_rs")
        )
        natural_rs = max(0, natural_rs)
        armor_rs = 0
        encumbrance = 0
        for creature_item in self.equipped_items():
            armor_rs += self._armor_rs(creature_item)
            encumbrance += self._armor_encumbrance(creature_item)
        return CreatureArmorTotals(
            natural_rs=natural_rs,
            armor_rs=armor_rs,
            total_rs=natural_rs + armor_rs,
            encumbrance=encumbrance,
        )

    def attacks(self) -> list[dict[str, Any]]:
        attack_value_bonus = (
            int(self.attribute_increase_totals.get(ATTR_GE, 0) or 0)
            + self.size_modifier()
            + self._modifier_total(TargetDomain.COMBAT, "attack_value")
            + self.current_wound_penalty()
        )
        damage_bonus = (
            int(self.attribute_increase_totals.get(ATTR_ST, 0) or 0)
            + self._modifier_total(TargetDomain.COMBAT, "damage")
        )
        override_rows = []
        if self.instance:
            override_rows = list(
                self.instance.attack_overrides.select_related(
                    "attack_type",
                    "base_attack",
                )
            )
        overrides_by_base_id = {
            row.base_attack_id: row
            for row in override_rows
            if row.base_attack_id
        }
        attack_rows = []
        swarm_attack_overrides = {}
        if self.swarm_profile is not None and self.swarm_mode() == CreatureSwarmProfile.DisplayMode.SWARM:
            swarm_attack_overrides = {
                row.base_attack_id: row
                for row in self.swarm_profile.attack_overrides.select_related("base_attack", "base_attack__attack_type")
            }
        for attack in self.creature.attacks.select_related("attack_type").all():
            swarm_override = swarm_attack_overrides.get(attack.pk)
            if swarm_override is not None:
                attack = self._resolved_swarm_attack(attack, swarm_override)
            override = overrides_by_base_id.get(attack.pk)
            if override is not None and not override.active:
                continue
            attack_rows.append(
                (
                    override or attack,
                    str(attack.pk),
                )
            )
        attack_rows.extend(
            (override, f"character:{override.pk}")
            for override in override_rows
            if not override.base_attack_id and override.active
        )
        return [
            self._attack_context(
                attack,
                attack_value_bonus,
                damage_bonus,
                attack_target_key=attack_target_key,
            )
            for attack, attack_target_key in attack_rows
        ]

    @staticmethod
    def _resolved_swarm_attack(attack, override):
        resolved = copy.copy(attack)
        field_map = {
            "name": "name_override",
            "attack_value": "attack_value_override",
            "damage_dice_amount": "damage_dice_amount_override",
            "damage_dice_faces": "damage_dice_faces_override",
            "damage_flat_operator": "damage_flat_operator_override",
            "damage_flat_bonus": "damage_flat_bonus_override",
            "damage_type": "damage_type_override",
        }
        for target, source in field_map.items():
            value = getattr(override, source)
            if value is not None and (source != "name_override" or value != ""):
                setattr(resolved, target, value)
        if override.notes:
            resolved.notes = override.notes
        return resolved

    def swarm_count_effects(self) -> list[dict[str, Any]]:
        profile = self.swarm_profile
        if profile is None or self.swarm_mode() != CreatureSwarmProfile.DisplayMode.SWARM:
            return []
        count = getattr(self.instance, "current_swarm_count", None) if self.instance else None
        rows = []
        for effect in profile.count_effects.all():
            bonus = None if count is None else (int(count) // int(effect.interval)) * int(effect.value_per_interval)
            rows.append({
                "label": effect.label,
                "target_key": effect.target_key,
                "interval": effect.interval,
                "value_per_interval": effect.value_per_interval,
                "unit": effect.unit,
                "notes": effect.notes,
                "bonus": bonus,
            })
        return rows

    def normal_weapon_damage_divisor(self) -> int | None:
        profile = self.swarm_profile
        if profile is None or not profile.individual_size_class:
            return None
        return {"W": 2, "F": 4, "S": 8}.get(profile.individual_size_class)

    def _attack_context(
        self,
        attack,
        attack_value_bonus: int,
        damage_bonus: int,
        attack_target_key: str | None = None,
    ) -> dict[str, Any]:
        attack_target_key = attack_target_key or str(attack.pk)
        attack_specific_bonus = self._modifier_total("creature_attack", attack_target_key)
        attack_value = attack.attack_value + attack_value_bonus + attack_specific_bonus
        attack_specific_damage_bonus = self._modifier_total("creature_attack_damage", attack_target_key)
        attack_type_key = getattr(getattr(attack, "attack_type", None), "slug", "")
        attack_type_damage_bonus = (
            self._modifier_total("creature_attack_type_damage", attack_type_key)
            if attack_type_key
            else 0
        )
        total_damage_bonus = damage_bonus + attack_specific_damage_bonus + attack_type_damage_bonus
        damage = self._format_damage(attack)
        damage_multiplier = int(getattr(attack, "_kraftbestie_damage_multiplier", 1) or 1)
        if damage_multiplier != 1:
            damage = self._multiply_damage_expression(damage, damage_multiplier)
        damage = self._apply_damage_bonus(damage, total_damage_bonus)
        notes = str(attack.notes or "")
        show_notes_as_damage = bool(getattr(attack, "show_notes_as_damage", False) and notes)
        append_notes_to_damage = bool(getattr(attack, "append_notes_to_damage", False) and notes and not show_notes_as_damage)
        damage_display = damage
        if show_notes_as_damage:
            damage_display = notes
        elif append_notes_to_damage:
            damage_display = self._append_notes_to_damage_display(damage, notes, attack.damage_type)
        return {
            "name": attack.name,
            "attack_value": attack_value,
            "attack_value_parts": self._combined_value_display_parts(
                [
                    (TargetDomain.COMBAT, "attack_value"),
                    ("creature_attack", attack_target_key),
                ],
                attack_value,
            ),
            "attack_value_note": "; ".join(
                note
                for note in (
                    self._join_effect_notes(TargetDomain.COMBAT, "attack_value"),
                    self._join_effect_notes("creature_attack", attack_target_key),
                )
                if note
            ),
            "damage": damage,
            "damage_variants": [
                {
                    "value": self._apply_damage_bonus(damage, variant["value"] - int(damage_bonus or 0)),
                    "note": variant["note"],
                }
                for variant in self._conditional_value_variants(TargetDomain.COMBAT, "damage", int(total_damage_bonus or 0))
            ] + [
                {
                    "value": self._apply_damage_bonus(damage, variant["value"] - int(total_damage_bonus or 0)),
                    "note": variant["note"],
                }
                for variant in self._conditional_value_variants(
                    "creature_attack_damage",
                    attack_target_key,
                    int(total_damage_bonus or 0),
                )
            ] + [
                {
                    "value": self._apply_damage_bonus(damage, variant["value"] - int(total_damage_bonus or 0)),
                    "note": variant["note"],
                }
                for variant in self._conditional_value_variants(
                    "creature_attack_type_damage",
                    attack_type_key,
                    int(total_damage_bonus or 0),
                )
                if attack_type_key
            ],
            "damage_display": damage_display,
            "notes": "" if show_notes_as_damage or append_notes_to_damage else notes,
            "show_notes_as_damage": show_notes_as_damage,
            "append_notes_to_damage": append_notes_to_damage,
        }

    @staticmethod
    def _append_notes_to_damage_display(damage: str, notes: str, damage_type: str) -> str:
        damage = str(damage or "").strip()
        notes = str(notes or "").strip()
        damage_type = str(damage_type or "").strip()
        if not notes:
            return damage
        if not damage:
            return notes
        if damage_type and damage == damage_type:
            return f"{notes} {damage_type}".strip()
        type_suffix = f" {damage_type}" if damage_type else ""
        if type_suffix and damage.endswith(type_suffix):
            damage_without_type = damage[: -len(type_suffix)].rstrip()
            return f"{damage_without_type} {notes}{type_suffix}".strip()
        return f"{damage} {notes}".strip()

    def skills(self) -> list[dict[str, Any]]:
        def display_name(skill, specification=""):
            if not skill.requires_specification:
                return skill.name
            return f"{skill.name}: {str(specification or '').strip() or '*'}"

        overrides = {}
        if self.instance:
            overrides = {
                entry.skill_id: entry
                for entry in self.instance.skill_overrides.select_related("skill", "skill__attribute", "skill__category")
            }
        base_rows = []
        seen = set()
        wound_penalty = self.current_wound_penalty()
        for row in self.creature.skills.select_related("skill", "skill__attribute", "skill__category"):
            if row.skill_id is None:
                if row.pk in self.hidden_skill_note_ids:
                    continue
                note = str(row.notes or "").strip()
                if note:
                    base_rows.append(
                        {
                            "name": note,
                            "value": None,
                            "value_parts": [],
                            "deviation": 0,
                            "attribute": "",
                            "attribute_modifier": 0,
                            "effect_note": "",
                            "notes": "",
                            "is_note": True,
                        }
                    )
                continue
            override = overrides.get(row.skill_id)
            seen.add(row.skill_id)
            value = override.value_override if override else row.value
            deviation = int(row.deviation or 0) + (int(override.deviation or 0) if override else 0)
            attribute_modifier = self._skill_attribute_modifier(row.skill)
            category_slug = row.skill.category.slug
            effective_value = (
                value
                + deviation
                + attribute_modifier
                + self._skill_size_modifier(row.skill)
                + self._modifier_total(TargetDomain.SKILL_CATEGORY, category_slug)
                + self._modifier_total(TargetDomain.SKILL, row.skill.slug)
                + wound_penalty
            )
            base_rows.append(
                {
                    "skill_id": row.skill_id,
                    "name": display_name(
                        row.skill,
                        override.specification if override else "",
                    ),
                    "value": effective_value,
                    "value_parts": self._combined_value_display_parts(
                        [
                            (TargetDomain.SKILL_CATEGORY, category_slug),
                            (TargetDomain.SKILL, row.skill.slug),
                        ],
                        effective_value,
                    ),
                    "deviation": deviation,
                    "attribute": row.skill.attribute.short_name,
                    "attribute_modifier": attribute_modifier,
                    "effect_note": self._join_effect_notes_for_targets(
                            [
                                (TargetDomain.SKILL_CATEGORY, category_slug),
                                (TargetDomain.SKILL, row.skill.slug),
                            ]
                        ),
                    "notes": override.notes if override and override.notes else row.notes or row.skill.description,
                }
            )
        for skill_id, override in overrides.items():
            if skill_id not in seen:
                deviation = int(override.deviation or 0)
                attribute_modifier = self._skill_attribute_modifier(override.skill)
                category_slug = override.skill.category.slug
                effective_value = (
                    override.value_override
                    + deviation
                    + attribute_modifier
                    + self._skill_size_modifier(override.skill)
                    + self._modifier_total(TargetDomain.SKILL_CATEGORY, category_slug)
                    + self._modifier_total(TargetDomain.SKILL, override.skill.slug)
                    + wound_penalty
                )
                base_rows.append(
                    {
                        "skill_id": override.skill_id,
                        "name": display_name(
                            override.skill,
                            override.specification,
                        ),
                        "value": effective_value,
                        "value_parts": self._combined_value_display_parts(
                            [
                                (TargetDomain.SKILL_CATEGORY, category_slug),
                                (TargetDomain.SKILL, override.skill.slug),
                            ],
                            effective_value,
                        ),
                        "deviation": deviation,
                        "attribute": override.skill.attribute.short_name,
                        "attribute_modifier": attribute_modifier,
                        "effect_note": self._join_effect_notes_for_targets(
                            [
                                (TargetDomain.SKILL_CATEGORY, category_slug),
                                (TargetDomain.SKILL, override.skill.slug),
                            ]
                        ),
                        "notes": override.notes or override.skill.description,
                    }
                )
        return base_rows

    def languages(self) -> list[dict[str, Any]]:
        rows_by_language_id = {
            row.language_id: {
                "language_id": row.language_id,
                "name": row.language.name,
                "level": int(row.levels or 1),
                "can_write": bool(row.can_write),
            }
            for row in self.creature.languages.select_related("language")
        }
        if self.instance:
            language_overrides = (
                self.instance.language_overrides.select_related("language")
            )
            for override in language_overrides:
                language_row = rows_by_language_id.get(override.language_id)
                if language_row is not None:
                    language_row["can_write"] = bool(override.can_write)
                    continue
                rows_by_language_id[override.language_id] = {
                    "language_id": override.language_id,
                    "name": override.language.name,
                    "level": min(3, int(override.language.max_level or 1)),
                    "can_write": bool(override.can_write),
                }
        rows = []
        sorted_rows = sorted(
            rows_by_language_id.values(),
            key=lambda value: value["name"].casefold(),
        )
        for row in sorted_rows:
            level = int(row["level"])
            rows.append(
                {
                    "language_id": row["language_id"],
                    "name": row["name"],
                    "level": level,
                    "can_write": row["can_write"],
                    "display": row["name"],
                    "tooltip": "[[LANGUAGE:{}|{}|{}]]".format(
                        row["name"],
                        level,
                        int(row["can_write"]),
                    ),
                }
            )
        return rows

    def _skill_attribute_modifier(self, skill) -> int:
        attribute = getattr(skill, "attribute", None)
        short_name = getattr(attribute, "short_name", "")
        if not short_name:
            return 0
        return int(self.attribute_mod(short_name) or 0)

    @staticmethod
    def _skill_size_bonus(skill, size_modifier) -> int:
        category = getattr(skill, "category", None)
        category_slug = getattr(category, "slug", "")
        if category_slug == SKILL_COMBAT:
            return size_modifier
        if getattr(skill, "slug", "") in ("skill_evasion", "skill_sneak"):
            return size_modifier
        if getattr(skill, "slug", "") == "skill_hide":
            return size_modifier * 2
        return 0

    def _skill_size_modifier(self, skill) -> int:
        return self._skill_size_bonus(skill, self.size_modifier())

    def special_skills(self) -> list[dict[str, Any]]:
        overrides = {}
        if self.instance:
            overrides = {
                entry.skill_id: entry
                for entry in self.instance.special_skill_overrides.select_related("skill")
            }
        rows = []
        seen = set()
        for row in self.creature.special_skills.select_related("skill"):
            override = overrides.get(row.skill_id)
            seen.add(row.skill_id)
            value = (override.value_override if override else row.value) + self._modifier_total("creature_special_skill", row.skill.slug)
            rows.append(
                {
                    "skill_id": row.skill_id,
                    "name": row.skill.name,
                    "value": value,
                    "value_parts": self._value_display_parts("creature_special_skill", row.skill.slug, value, signed=True),
                    "effect_note": self._join_effect_notes("creature_special_skill", row.skill.slug),
                    "notes": override.notes if override and override.notes else row.notes or row.skill.description,
                    "kind": "creature",
                }
            )
        for skill_id, override in overrides.items():
            if skill_id not in seen:
                value = override.value_override + self._modifier_total("creature_special_skill", override.skill.slug)
                rows.append(
                    {
                        "skill_id": override.skill_id,
                        "name": override.skill.name,
                        "value": value,
                        "value_parts": self._value_display_parts("creature_special_skill", override.skill.slug, value, signed=True),
                        "effect_note": self._join_effect_notes("creature_special_skill", override.skill.slug),
                        "notes": override.notes,
                        "kind": "creature",
                    }
                )
        return rows

    def traits(self) -> list[dict[str, Any]]:
        def choice_summary(trait_row) -> str:
            choices = []
            for choice in trait_row.choices.all():
                display = choice.selected_target_display()
                if display and display != "-":
                    choices.append(f"{choice.definition.name}: {display}")
            return ", ".join(choices)

        rows = [
            {
                "trait_id": trait.trait_id,
                "name": trait.display_name,
                "level": trait.level,
                "description": trait.description,
                "choice_summary": choice_summary(trait),
            }
            for trait in self._effective_trait_rows
        ]
        return rows

    def commands(self) -> list[dict[str, Any]]:
        rows = [
            {
                "command_id": reference.command_id,
                "name": reference.command.name,
                "slug": reference.command.slug,
                "ep_cost": reference.command.ep_cost,
                "difficulty": reference.command.difficulty,
                "prerequisites": self._serialize_command_prerequisites(reference.command),
                "prerequisite_display": reference.command.prerequisite_display,
                "training_days": reference.command.training_days,
                "description": reference.command.description,
            }
            for reference in self.creature.commands.select_related("command")
        ]
        if self.instance:
            base_command_ids = {reference.command_id for reference in self.creature.commands.all()}
            for command_row in self.instance.commands.select_related("command").prefetch_related(
                "prerequisite_links__prerequisite__command"
            ):
                if command_row.command_id in base_command_ids:
                    continue
                rows.append(
                    {
                        "command_id": command_row.command_id,
                        "name": command_row.name,
                        "slug": command_row.slug,
                        "ep_cost": command_row.ep_cost,
                        "difficulty": command_row.difficulty,
                        "prerequisites": [
                            [{"name": prerequisite.name, "slug": prerequisite.slug} for prerequisite in group]
                            for group in command_row.prerequisite_groups
                        ],
                        "prerequisite_display": command_row.prerequisite_display,
                        "training_days": command_row.training_days,
                        "description": command_row.description,
                    }
                )
        return rows

    def daemonic_powers(self) -> list[dict[str, Any]]:
        """Return effective daemonic powers in stable tier/name order."""
        rows = []
        for power in self._effective_daemonic_powers:
            modifier = self._modifier_total(
                TargetDomain.DAEMONIC_POWER,
                power.slug,
            )
            level = self._base_daemonic_power_levels.get(power.id)
            rows.append({
                "id": power.id,
                "name": power.name,
                "slug": power.slug,
                "tier": power.tier.name,
                "tier_slug": power.tier.slug,
                "tier_sort_number": power.tier.sort_number,
                "description": power.description,
                "weakness_description": power.weakness_description,
                "level": level,
                "has_level": level is not None,
                "modifier": modifier,
                "modifier_display": (
                    self._format_variant_value(modifier, signed=True)
                    if modifier
                    else ""
                ),
            })
        return rows

    def card_context(self) -> dict[str, Any]:
        from charsheet.engine.vampire_engine import VampireRules

        vampire_rules = VampireRules(self.source)
        is_vampire = vampire_rules.is_vampire()
        vampire_resource = vampire_rules.resource_state() if is_vampire else None
        armor = self.armor_totals()
        defense_extra_value = self.defense_extra_value()
        defense_extra_label = self.defense_extra_label()
        wound_rows = self.wound_rows()
        wound_zone = self.current_wound_zone()
        wound_label = str(wound_zone["label"] or "")
        wound_names = dict(zip(
            WOUND_STAGE_LABELS,
            (name for _key, name, _penalty in WOUND_STAGE_DEFINITIONS),
        ))
        for row in wound_rows:
            row["display_label"] = wound_names.get(row["label"], row["label"])
        wound_zone["display_label"] = wound_names.get(wound_label, wound_label)
        if wound_label == "Tod":
            wound_state = "dead"
        elif wound_label == "Koma":
            wound_state = "coma"
        elif self.is_wound_incapacitated(wound_label):
            wound_state = "incapacitated"
        else:
            wound_state = "active"
        quality = Quality.resolve(
            self.instance.quality if self.instance else self.creature.quality,
            use_default=True,
        )
        normalized_quality = quality.code
        movement = self.movement()
        movement_notes = self.movement_notes()
        kp = vampire_resource.intelligent if vampire_resource else self.kp()
        potential = (
            vampire_resource.potential
            if vampire_resource
            else self.potential()
            if self.creature.has_kp
            else self.bp_potential()
        )
        bp = vampire_resource.intelligent if vampire_resource else self.bp()
        bp_max = vampire_resource.maximum if vampire_resource else bp
        age_cycle = vampire_rules.age_cycle() if is_vampire else self.age_cycle()
        vampire_powers = [
            {
                "id": entry.power.pk,
                "name": entry.power.name,
                "level": entry.rank,
                "description": entry.power.description,
                "weakness": entry.power.weakness if entry.weakness_is_active else "",
                "blood_cost": entry.power.blood_cost,
            }
            for entry in vampire_rules.configured_powers()
        ]
        creature_type = getattr(self.creature.creature_type, "name", "")
        has_ground = all(movement.get(key) is not None for key in ("combat", "march", "sprint"))
        has_single_swim = movement.get("swim") not in (None, "", 0, 0.0)
        has_swim = all(movement.get(key) is not None for key in ("swim_combat", "swim_march", "swim_sprint"))
        has_flight = any(movement.get(key) is not None for key in ("fly_combat", "fly_march", "fly_sprint"))
        swarm_profile = self.swarm_profile
        swarm_mode = self.swarm_mode()
        swarm_count = getattr(self.instance, "current_swarm_count", None) if self.instance else None
        quality_choices = [
            {
                "value": row.code,
                "label": row.name,
                "color": row.hex_color,
                "selected": row.code == normalized_quality,
                "advantage_points": row.creature_training_advantage_points,
                "disadvantage_points": row.creature_training_disadvantage_points,
            }
            for row in Quality.objects.all()
        ]
        context = {
            "id": self.instance.pk if self.instance else self.creature.pk,
            "name": self.display_name(),
            "custom_name": self.instance.name_override if self.instance else "",
            "original_card_name": self.instance.original_card_name if self.instance else self.creature.display_name,
            "creature_name": (
                self.instance.original_card_name
                if self.instance else self.creature.display_name
            ),
            "creature_type": creature_type,
            "typebar_label": f"Kreatur - {creature_type}" if creature_type else "Kreatur",
            "image": self.image(),
            "default_image": self.default_image(),
            "has_custom_image": self.has_custom_image(),
            "image_mode": swarm_mode or CreatureSwarmProfile.DisplayMode.INDIVIDUAL,
            "image_mode_label": (
                "Schwarmbild"
                if swarm_mode == CreatureSwarmProfile.DisplayMode.SWARM
                else "Einzeltierbild"
                if swarm_profile is not None
                else "Bild"
            ),
            "quality": normalized_quality,
            "quality_label": quality.name,
            "quality_color": quality.hex_color,
            "quality_choices": quality_choices,
            "holo": bool(quality.holographic_style),
            "holo_kind": quality.holographic_style,
            "creature_kind_label": quality.creature_kind_label or "Kreatur",
            "size_class": self.size_class(),
            "size_modifier": self.size_modifier(),
            "initiative": self.initiative(),
            "initiative_note": self._join_effect_notes(TargetDomain.DERIVED_STAT, "initiative"),
            "initiative_variants": self._conditional_value_variants(TargetDomain.DERIVED_STAT, "initiative", self.initiative()),
            "vw": self.vw(),
            "vw_note": self._join_effect_notes(TargetDomain.DERIVED_STAT, "vw"),
            "vw_variants": self._conditional_value_variants(TargetDomain.DERIVED_STAT, "vw", self.vw()),
            "sr": self.sr(),
            "sr_note": self._join_effect_notes(TargetDomain.DERIVED_STAT, "sr"),
            "sr_variants": self._conditional_value_variants(TargetDomain.DERIVED_STAT, "sr", self.sr()),
            "gw": self.gw(),
            "gw_note": self._join_effect_notes(TargetDomain.DERIVED_STAT, "gw"),
            "gw_variants": self._conditional_value_variants(TargetDomain.DERIVED_STAT, "gw", self.gw()),
            "has_kp": bool(self.creature.has_kp and not is_vampire),
            "has_bp": bool(self.creature.has_bp or is_vampire),
            "has_resources": bool(self.creature.has_kp or self.creature.has_bp or is_vampire),
            "has_age_cycle": bool(self.creature.has_age_cycle or is_vampire),
            "kp": kp,
            "current_kp": (
                max(0, min(int(kp or 0), int(self.instance.current_kp)))
                if self.instance and self.instance.current_kp is not None
                else max(0, int(kp or 0))
            ),
            "bp": bp,
            "bp_max": bp_max,
            "age_cycle": age_cycle,
            "kp_note": self._join_effect_notes(TargetDomain.DERIVED_STAT, ARCANE_POWER),
            "kp_variants": (
                self._conditional_value_variants(TargetDomain.DERIVED_STAT, ARCANE_POWER, kp)
                if kp is not None
                else []
            ),
            "potential": potential,
            "potential_note": self._join_effect_notes(TargetDomain.DERIVED_STAT, POTENTIAL),
            "potential_variants": (
                self._conditional_value_variants(TargetDomain.DERIVED_STAT, POTENTIAL, potential)
                if potential is not None
                else []
            ),
            "gw_extra": defense_extra_value if defense_extra_value else None,
            "gw_extra_label": defense_extra_label,
            "gw_fear": self.gw_against_fear() if defense_extra_value else None,
            "fear_bonus": defense_extra_value,
            "rs_natural": armor.natural_rs,
            "rs_armor": armor.armor_rs,
            "rs_total": armor.total_rs,
            "rs_note": self._join_effect_notes(TargetDomain.DERIVED_STAT, "rs") or self._join_effect_notes(
                TargetDomain.DERIVED_STAT, "natural_rs"
                ),
            "rs_variants": (
                self._conditional_value_variants(TargetDomain.DERIVED_STAT, "rs", armor.total_rs)
                + self._conditional_value_variants(TargetDomain.DERIVED_STAT, "natural_rs", armor.total_rs)
            ),
            "encumbrance": armor.encumbrance,
            "encumbrance_note": self._join_effect_notes(TargetDomain.DERIVED_STAT, "encumbrance"),
            "encumbrance_variants": self._conditional_value_variants(TargetDomain.DERIVED_STAT, "encumbrance", armor.encumbrance),
            "current_damage": int(getattr(self.instance, "current_damage", 0) or 0),
            "current_aggravated_damage": int(getattr(self.instance, "current_aggravated_damage", 0) or 0),
            "wounds": wound_rows,
            "wound_max": wound_rows[-1]["threshold"] if wound_rows else 0,
            "wound_zone": wound_zone,
            "wound_state": wound_state,
            "wound_penalty": wound_zone["penalty"],
            "can_act_while_out_of_action": self.can_act_while_out_of_action(),
            "movement": movement,
            "movement_display": self.movement_display(),
            "movement_display_text": self.movement_display_text(),
            "movement_tooltip_text": self.movement_tooltip_text(),
            "movement_notes": movement_notes,
            "movement_mana_cost": (
                None
                if self.creature.movement_mana_cost is None and not self._instance_numeric_adjustment("movement_mana_cost_override")
                else max(0, int(self.creature.movement_mana_cost or 0) + int(self._instance_numeric_adjustment(
                    "movement_mana_cost_override"
                    )))
            ),
            "movement_note": self._value("movement_note", ""),
            "has_ground_movement": has_ground,
            "has_single_swim": has_single_swim,
            "has_swim": has_swim,
            "has_flight": has_flight,
            "attributes": self.attribute_rows(),
            "attacks": self.attacks(),
            "skills": self.skills(),
            "special_skills": self.special_skills(),
            "languages": self.languages(),
            "commands": self.commands(),
            "traits": self.traits(),
            "daemonic_powers": self.daemonic_powers(),
            "vampire_powers": vampire_powers,
            "is_vampire": is_vampire,
            "vampire": (
                {
                    "age_cycle": vampire_rules.age_cycle(),
                    "intelligent_blood": vampire_resource.intelligent,
                    "animal_blood": vampire_resource.animal,
                    "capacity": vampire_resource.maximum,
                    "potential": vampire_resource.potential,
                    "state": getattr(self.instance, "vampire_state", "active"),
                    "state_label": VAMPIRE_STATE_UI_LABELS.get(
                        getattr(self.instance, "vampire_state", "active"),
                        getattr(self.instance, "vampire_state", "active"),
                    ),
                    "warnings": vampire_rules.warnings(),
                    "traits": [
                        {
                            "id": entry.trait.pk,
                            "name": entry.trait.name,
                            "rank": entry.rank,
                            "type": entry.trait.trait_type,
                            "description": entry.trait.description,
                        }
                        for entry in vampire_rules.effective_traits(include_weaknesses=True)
                    ],
                }
                if is_vampire
                else None
            ),
            "effect_conditions": self.effect_condition_summary(),
            "climate_and_occurrence": self.creature.climate_and_occurrence,
            "organization": self.instance.trigger_label if self.instance and self.instance.trigger_label else self.creature.organization,
            "is_swarm_creature": swarm_profile is not None,
            "swarm_mode": swarm_mode,
            "swarm_mode_label": dict(CreatureSwarmProfile.DisplayMode.choices).get(swarm_mode, ""),
            "swarm_individual_available": bool(swarm_profile and swarm_profile.individual_mode_available),
            "swarm_available": bool(swarm_profile and swarm_profile.swarm_mode_available),
            "swarm_has_mode_switch": bool(
                swarm_profile
                and swarm_profile.individual_mode_available
                and swarm_profile.swarm_mode_available
            ),
            "individual_size_class": swarm_profile.individual_size_class if swarm_profile else "",
            "swarm_size_class": swarm_profile.swarm_size_class if swarm_profile else "",
            "min_swarm_count": swarm_profile.min_swarm_count if swarm_profile else None,
            "max_swarm_count": swarm_profile.max_swarm_count if swarm_profile else None,
            "current_swarm_count": swarm_count,
            "normal_weapon_damage_divisor": self.normal_weapon_damage_divisor(),
            "swarm_notes": swarm_profile.notes if swarm_profile else "",
            "swarm_count_effects": self.swarm_count_effects(),
        }
        if getattr(self.creature, "_kraftbestie", False):
            base_name = getattr(self.creature, "_kraftbestie_base_display_name", self.creature.display_name)
            context["is_kraftbestie"] = True
            context["kraftbestie_base_name"] = base_name
            if not (self.instance and self.instance.name_override):
                context["name"] = self.kraftbestie_display_name(base_name)
        if (
            self.instance
            and self.instance.source_binding_id
            and self.instance.source_binding.selection_mode == CreatureSourceBinding.SelectionMode.CHARACTER_CHOICE
        ):
            choice_label = (self.instance.source_binding.choice_label or "Tiergestalt").strip()
            context["creature_kind_label"] = choice_label
            context["typebar_label"] = (
                f"{choice_label} - {context['creature_name']}"
            )
            if choice_label.casefold() == "tiergestalt":
                context["name_suffix"] = "Tiergestalt"
            if getattr(self.creature, "_kraftbestie", False):
                context["creature_kind_label"] = "Kraftbestie"
                context["typebar_label"] = f"Kraftbestie - {context['kraftbestie_base_name']}"
                context["name_suffix"] = ""
        from charsheet.creature_builder_service import card_creation_context

        context.update(card_creation_context(self))
        return context

    @staticmethod
    def kraftbestie_display_name(base_name: str) -> str:
        base_name = str(base_name or "").strip()
        if not base_name:
            return "Kraftbestie"
        if base_name.casefold().startswith("kraft"):
            return base_name
        return f"Kraft{base_name[:1].casefold()}{base_name[1:]}"

    def attribute_rows(self) -> list[dict[str, Any]]:
        labels = (
            (ATTR_ST, "ST"),
            (ATTR_KON, "KON"),
            (ATTR_GE, "GE"),
            (ATTR_INT, "INT"),
            (ATTR_WA, "WA"),
            (ATTR_WILL, "WILL"),
            (ATTR_CHA, "CHA"),
        )
        rows = []
        for code, label in labels:
            value = self.attribute_mod(code)
            rows.append(
                {
                    "label": label,
                    "value": value,
                    "display": "-" if value is None else self._format_variant_value(value, signed=True),
                    "display_parts": self._value_display_parts(TargetDomain.ATTRIBUTE, code, value, signed=True),
                    "effect_note": self._join_effect_notes(TargetDomain.ATTRIBUTE, code),
                }
            )
        return rows

    @staticmethod
    def _serialize_command_prerequisites(command) -> list[list[dict[str, Any]]]:
        return [
            [{"name": prerequisite.name, "slug": prerequisite.slug} for prerequisite in group]
            for group in command.prerequisite_groups
        ]

    @staticmethod
    def _format_damage(attack) -> str:
        flat_bonus = int(attack.damage_flat_bonus or 0)
        flat_operator = str(getattr(attack, "damage_flat_operator", "") or "")
        damage_type = f" {attack.damage_type}" if attack.damage_type else ""
        if not attack.damage_dice_amount or not attack.damage_dice_faces:
            if flat_bonus:
                return f"{abs(flat_bonus)}{damage_type}"
            return damage_type.strip()
        bonus = ""
        if flat_bonus:
            if flat_operator == CreatureAttack.DamageOperator.DIVIDE:
                bonus = f"/{abs(flat_bonus)}"
            elif flat_operator == CreatureAttack.DamageOperator.SUBTRACT:
                bonus = f"-{abs(flat_bonus)}"
            elif flat_operator == CreatureAttack.DamageOperator.ADD:
                bonus = f"+{abs(flat_bonus)}"
            else:
                bonus = f"{flat_bonus:+d}"
        return f"{attack.damage_dice_amount}w{attack.damage_dice_faces}{bonus}{damage_type}"

    @staticmethod
    def _multiply_damage_expression(damage: str, multiplier: int | float) -> str:
        damage = str(damage or "").strip()
        if not damage:
            return damage
        multiplier = CreatureEngine._normalize_numeric_display_value(multiplier)
        match = re.match(r"^(?P<body>.*?)(?P<tail>\s+\S+)?$", damage)
        if not match:
            return f"({damage})*{multiplier}"
        body = str(match.group("body") or "").strip()
        tail = str(match.group("tail") or "")
        if not body:
            return damage
        return f"({body})*{multiplier}{tail}"

    @staticmethod
    def _apply_damage_bonus(damage: str, bonus: int | float) -> str:
        if not damage or not bonus:
            return damage
        match = re.match(r"^(?P<head>\s*\d+w\d+)(?P<flat>[+-]\d+)?(?P<tail>.*)$", str(damage))
        if not match:
            wrapped = re.match(r"^(?P<body>.*\*\s*\d+(?:\.\d+)?)(?P<tail>\s+\S+)?$", str(damage))
            if not wrapped:
                return damage
            bonus = CreatureEngine._normalize_numeric_display_value(bonus)
            bonus_display = CreatureEngine._format_variant_value(bonus, signed=True) if bonus else ""
            return f"{wrapped.group('body')}{bonus_display}{wrapped.group('tail') or ''}"
        flat = int(match.group("flat") or 0) + bonus
        flat = CreatureEngine._normalize_numeric_display_value(flat)
        flat_display = CreatureEngine._format_variant_value(flat, signed=True) if flat else ""
        return f"{match.group('head')}{flat_display}{match.group('tail')}"

    @staticmethod
    def _compact_number(value: Any) -> str | None:
        if value is None or value == "":
            return None
        try:
            number = float(str(value).replace(",", "."))
        except (TypeError, ValueError):
            return str(value)
        if number.is_integer():
            return str(int(number))
        fraction = Fraction(number).limit_denominator(16)
        whole, remainder = divmod(fraction.numerator, fraction.denominator)
        if remainder == 0:
            return str(whole)
        unicode_fraction = {
            (1, 2): "\u00bd",
            (1, 3): "\u2153",
            (2, 3): "\u2154",
            (1, 4): "\u00bc",
            (3, 4): "\u00be",
            (1, 5): "\u2155",
            (2, 5): "\u2156",
            (3, 5): "\u2157",
            (4, 5): "\u2158",
            (1, 6): "\u2159",
            (5, 6): "\u215a",
            (1, 7): "\u2150",
            (1, 8): "\u215b",
            (3, 8): "\u215c",
            (5, 8): "\u215d",
            (7, 8): "\u215e",
            (1, 9): "\u2151",
            (1, 10): "\u2152",
        }.get((remainder, fraction.denominator))
        if unicode_fraction:
            return f"{whole}{unicode_fraction}" if whole else unicode_fraction
        if whole:
            return f"{whole} {remainder}/{fraction.denominator}"
        return f"{remainder}/{fraction.denominator}"

    def _wound_penalty_for_label(self, label: str) -> int:
        penalty = self._base_wound_penalty_for_label(label)
        if penalty >= 0:
            return penalty
        if self.is_wound_penalty_ignored():
            return 0
        return min(0, penalty + self.wound_penalty_reduction())

    @staticmethod
    def _base_wound_penalty_for_label(label: str) -> int:
        if label in {"-2", "-4", "-6"}:
            return int(label)
        return 0


def creature_kind_label(quality: Any) -> str:
    """Return the creature-card rank label configured on the quality."""
    quality_obj = Quality.resolve(
        quality,
        use_default=True,
    )
    return quality_obj.creature_kind_label or "Kreatur"


def _creature_card_snapshot_values(creature: Creature, *, quality: Any | None = None) -> dict[str, Any]:
    engine = CreatureEngine(creature)
    armor = engine.armor_totals()
    movement = engine.movement()
    return {
        "name": creature.display_name,
        "creature_type": getattr(creature.creature_type, "name", ""),
        "image": creature.image,
        "description": creature.description,
        "source_reference": creature.climate_and_occurrence,
        "quality": quality if quality is not None else creature.quality,
        "initiative": engine.initiative(),
        "vw": engine.vw(),
        "sr": engine.sr(),
        "gw": engine.gw(),
        "defense_extra_label": engine.defense_extra_label(),
        "fear_resistance_bonus": engine.defense_extra_value(),
        "rs": armor.natural_rs,
        "wound_step": engine.wound_step(),
        "size_class": engine.size_class(),
        "size_modifier": engine.size_modifier(),
        "combat_speed": movement["combat"],
        "march_speed": movement["march"],
        "sprint_speed": movement["sprint"],
        "swimming_speed": movement["swim"],
        "combat_swimming_speed": movement["swim_combat"],
        "march_swimming_speed": movement["swim_march"],
        "sprint_swimming_speed": movement["swim_sprint"],
        "combat_fly_speed": movement["fly_combat"],
        "march_fly_speed": movement["fly_march"],
        "sprint_fly_speed": movement["fly_sprint"],
        "movement_mana_cost": creature.movement_mana_cost,
        "movement_note": creature.movement_note,
        "strength_mod": engine.attribute_mod(ATTR_ST),
        "constitution_mod": engine.attribute_mod(ATTR_KON),
        "dexterity_mod": engine.attribute_mod(ATTR_GE),
        "intelligence_mod": engine.attribute_mod(ATTR_INT),
        "perception_mod": engine.attribute_mod(ATTR_WA),
        "willpower_mod": engine.attribute_mod(ATTR_WILL),
        "charisma_mod": engine.attribute_mod(ATTR_CHA),
    }


def sync_character_creatures(character) -> list[CharacterCreature]:
    """Create/reactivate/deactivate concrete creature instances for one character."""
    from charsheet.advanced_specializations import purchases

    character_items = list(
        CharacterItem.objects.filter(owner=character, amount__gt=0, stored=False)
        .exclude(transfers__status="pending")
        .select_related("item", "quality")
        .order_by("id")
    )
    items_by_item_id = {}
    for character_item in character_items:
        items_by_item_id.setdefault(character_item.item_id, []).append(character_item)

    character_techniques = list(
        CharacterTechnique.objects.filter(character=character)
        .select_related("technique")
        .order_by("id")
    )
    techniques_by_technique_id = {
        character_technique.technique_id: character_technique
        for character_technique in character_techniques
    }
    engine = character.get_engine(refresh=True)
    active_technique_ids = {
        int(state["technique_id"])
        for state in engine.technique_states()
        if state["learned"] and state["available"]
    }
    bindings = list(
        CreatureSourceBinding.objects.filter(active=True).filter(
            Q(creature__isnull=False)
            | Q(selection_mode=CreatureSourceBinding.SelectionMode.CHARACTER_CHOICE)
        )
        .select_related(
            "creature", "creature__quality", "quality", "item_trigger",
            "technique_trigger", "trait_trigger",
        )
        .prefetch_related(
            "creature__attacks",
            "creature__skills__skill",
            "creature__traits__trait",
            "creature__commands__command",
            "creature__commands__command__prerequisite_links__prerequisite",
        )
    )
    active_creature_ids = set()
    for binding in bindings:
        source_rows = []
        if binding.trigger_type == CreatureSourceBinding.TriggerType.ITEM:
            for character_item in items_by_item_id.get(binding.item_trigger_id, []):
                if binding.selection_mode == CreatureSourceBinding.SelectionMode.CHARACTER_CHOICE:
                    existing = CharacterCreature.objects.filter(
                        owner=character,
                        source_binding=binding,
                        source_character_item=character_item,
                        semantic_effect_key="",
                    ).first()
                    if existing is not None:
                        active_creature_ids.add(existing.pk)
                        if not existing.active:
                            existing.active = True
                            existing.save(update_fields=["active"])
                        continue
                    source_rows.append({
                        "source_character_item": character_item,
                        "source_character_technique": None,
                        "quality": character_item.quality,
                        "creature": None,
                    })
                else:
                    source_rows.append({
                        "source_character_item": character_item,
                        "source_character_technique": None,
                        "quality": character_item.quality,
                        "creature": binding.creature,
                    })
        elif binding.trigger_type == CreatureSourceBinding.TriggerType.TRAIT:
            if (
                binding.trait_trigger_id
                and engine.effective_trait_level(binding.trait_trigger) > 0
            ):
                fixed = CreatureSourceBinding.SelectionMode.FIXED
                source_rows.append({
                    "source_character_item": None,
                    "source_character_technique": None,
                    "quality": binding.quality,
                    "creature": (
                        binding.creature
                        if binding.selection_mode == fixed else None
                    ),
                })
        elif binding.trigger_type == CreatureSourceBinding.TriggerType.TECHNIQUE:
            if binding.technique_trigger_id in active_technique_ids:
                source_technique = techniques_by_technique_id.get(binding.technique_trigger_id)
                if binding.selection_mode == CreatureSourceBinding.SelectionMode.CHARACTER_CHOICE:
                    existing = CharacterCreature.objects.filter(
                        owner=character,
                        source_binding=binding,
                        source_character_technique=source_technique,
                        semantic_effect_key="",
                    ).first()
                    if existing is not None:
                        active_creature_ids.add(existing.pk)
                        if not existing.active:
                            existing.active = True
                            existing.save(update_fields=["active"])
                        continue
                    source_rows = [{
                        "source_character_item": None,
                        "source_character_technique": source_technique,
                        "quality": binding.quality,
                        "creature": None,
                    }]
                else:
                    source_rows = [{
                        "source_character_item": None,
                        "source_character_technique": source_technique,
                        "quality": binding.quality,
                        "creature": binding.creature,
                    }]
        if not source_rows:
            continue
        for source in source_rows:
            budgets = CharacterCreature.training_budget_defaults(source["quality"])
            source_creature = source.get("creature", binding.creature)
            vampire_defaults = {}
            if source_creature is not None and source_creature.vampire_default_enabled:
                vampire_defaults = {
                    "vampire_intelligent_blood": int(source_creature.vampire_intelligent_blood_default or 0),
                    "vampire_animal_blood": int(source_creature.vampire_animal_blood_default or 0),
                }
            instance, created = CharacterCreature.objects.get_or_create(
                owner=character,
                source_binding=binding,
                source_character_item=source["source_character_item"],
                source_character_technique=source["source_character_technique"],
                semantic_effect_key="",
                defaults={
                    "creature": source_creature,
                    "quality": source["quality"],
                    "active": True,
                    **budgets,
                    **vampire_defaults,
                },
            )
            active_creature_ids.add(instance.pk)
            update_fields = []
            if not instance.active:
                instance.active = True
                update_fields.append("active")
            if (
                binding.selection_mode == CreatureSourceBinding.SelectionMode.FIXED
                and instance.creature_id != binding.creature_id
            ):
                instance.creature = binding.creature
                update_fields.append("creature")
            if (instance.npc_id and binding.selection_mode
                    == CreatureSourceBinding.SelectionMode.FIXED):
                instance.npc = None
                instance.source_selection_completed = False
                update_fields.extend(("npc", "source_selection_completed"))
            if update_fields:
                instance.save(update_fields=sorted(set(update_fields)))

    # Semantic effects can grant either one fixed creature template or one
    # placeholder card on which the character chooses/creates the creature.
    card_grants = {}
    for modifier in engine.modifier_engine.collect_active_modifiers():
        domain = getattr(modifier.target_domain, "value", modifier.target_domain)
        operator = getattr(modifier.operator, "value", modifier.operator)
        if domain != "creature_card" or operator != "grant_capability":
            continue
        metadata = dict(modifier.metadata or {})
        effect_key = str(metadata.get("semantic_effect_key") or "").strip()
        if not effect_key:
            effect_key = ":".join(
                (
                    str(modifier.source_type),
                    str(modifier.source_id),
                    "creature_card",
                    str(modifier.target_key),
                )
            )
        card_grants[effect_key[:160]] = {
            "target": str(modifier.target_key or "").strip(),
            "label": str(metadata.get("semantic_effect_label") or "Semantic Effect")[:160],
        }

    # Creature-scoped effects use the same grant semantics. Prefixing the
    # effect identity with the owning card keeps identical creature traits on
    # different cards independent.
    source_cards = CharacterCreature.objects.filter(
        owner=character,
        active=True,
        creature__isnull=False,
    ).filter(
        Q(source_binding__isnull=False)
        | Q(semantic_effect_key__in=set(card_grants))
    )
    for source_card in source_cards.select_related("creature", "quality"):
        for effect in CreatureEngine(source_card)._semantic_effects:
            domain = getattr(effect.target_domain, "value", effect.target_domain)
            operator = getattr(effect.operator, "value", effect.operator)
            if domain != "creature_card" or operator != "grant_capability":
                continue
            metadata = dict(effect.metadata or {})
            effect_identity = str(metadata.get("semantic_effect_key") or effect.source_id)
            target = str(effect.target_key or "").strip()
            if target.isdecimal() and int(target) == source_card.creature_id:
                continue
            effect_key = f"creature:{source_card.pk}:{effect_identity}"[:160]
            card_grants[effect_key] = {
                "target": target,
                "label": str(metadata.get("semantic_effect_label") or source_card.display_name)[:160],
            }

    bindings_by_id = {binding.pk: binding for binding in bindings}
    for entry, data in purchases(character):
        binding = bindings_by_id.get(data.get("creature_source_binding_id"))
        if binding is None or binding.technique_trigger_id not in active_technique_ids:
            continue
        card_grants[f"advanced-specialization:{entry.pk}"] = {
            "target": "choice", "label": entry.specialization.name,
            "source_binding": binding,
        }

    fixed_creature_ids = {
        int(grant["target"])
        for grant in card_grants.values()
        if grant["target"].isdecimal()
    }
    fixed_creatures = Creature.objects.select_related("quality").in_bulk(fixed_creature_ids)
    default_quality = Quality.get_default() if card_grants else None
    active_semantic_keys = set()
    for effect_key, grant in card_grants.items():
        is_choice = grant["target"] == "choice"
        source_creature = None if is_choice else fixed_creatures.get(int(grant["target"])) if grant["target"].isdecimal() else None
        if not is_choice and source_creature is None:
            continue
        source_binding = grant.get("source_binding")
        quality = (
            source_binding.quality if source_binding is not None
            else source_creature.quality if source_creature is not None
            else default_quality
        )
        budgets = CharacterCreature.training_budget_defaults(quality)
        instance, created = CharacterCreature.objects.get_or_create(
            owner=character,
            semantic_effect_key=effect_key,
            defaults={
                "creature": source_creature,
                "quality": quality,
                "active": True,
                "semantic_effect_label": grant["label"],
                "semantic_effect_is_choice": is_choice,
                "source_binding": source_binding,
                **budgets,
            },
        )
        active_semantic_keys.add(effect_key)
        active_creature_ids.add(instance.pk)
        update_fields = []
        if not instance.active:
            instance.active = True
            update_fields.append("active")
        if instance.semantic_effect_label != grant["label"]:
            instance.semantic_effect_label = grant["label"]
            update_fields.append("semantic_effect_label")
        if instance.semantic_effect_is_choice != is_choice:
            instance.semantic_effect_is_choice = is_choice
            instance.npc = None
            update_fields.append("npc")
            instance.source_selection_completed = False
            update_fields.extend(("semantic_effect_is_choice", "source_selection_completed"))
        if not is_choice and instance.creature_id != source_creature.pk:
            instance.creature = source_creature
            update_fields.append("creature")
        if update_fields:
            instance.save(update_fields=sorted(set(update_fields)))

    existing_creatures = CharacterCreature.objects.filter(owner=character, source_binding__isnull=False)
    stale_choice_creatures = existing_creatures.filter(
        source_binding__selection_mode=CreatureSourceBinding.SelectionMode.CHARACTER_CHOICE,
    ).exclude(pk__in=active_creature_ids)
    stale_choice_creatures.delete()
    existing_creatures.exclude(pk__in=active_creature_ids).filter(active=True).update(active=False)
    semantic_creatures = CharacterCreature.objects.filter(owner=character).exclude(semantic_effect_key="")
    semantic_creatures.filter(semantic_effect_is_choice=True).exclude(
        semantic_effect_key__in=active_semantic_keys
    ).delete()
    semantic_creatures.exclude(semantic_effect_key__in=active_semantic_keys).filter(active=True).update(active=False)
    cards = list(
        CharacterCreature.objects.filter(owner=character, active=True).filter(
            Q(source_binding__isnull=False) | ~Q(semantic_effect_key="")
        )
        .select_related(
            "creature",
            "quality",
            "source_binding",
            "source_binding__quality",
            "source_binding__item_trigger",
            "source_binding__technique_trigger",
            "source_binding__trait_trigger",
            "source_character_item",
            "source_character_item__quality",
            "source_character_technique",
        )
        .prefetch_related(
            "creature__attacks",
            "skill_overrides__skill",
            "special_skill_overrides__skill",
            "trait_overrides__trait",
            "commands__command",
            "commands__prerequisite_links__prerequisite",
            "attribute_increases",
            "hidden_skill_notes",
        )
        .order_by("name_override", "creature__name", "id")
    )
    for card in cards:
        if card.npc_id and (
            card.npc.owner_id != character.owner_id or not card.npc.is_npc
        ):
            card.npc = None
            card.source_selection_completed = False
            card.save(update_fields=["npc", "source_selection_completed"])
    return cards
