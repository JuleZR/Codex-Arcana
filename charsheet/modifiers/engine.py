"""Central modifier engine for numeric and semantic rule effects."""

from __future__ import annotations

import json
import math
import os
from copy import copy
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import Any

from charsheet.modifiers.definitions import (
    AttributeCapModifier,
    BaseModifier,
    DIVISION_OPERATORS,
    ModifierOperator,
    RuleFlagModifier,
    StackBehavior,
    TargetDomain,
)
from charsheet.constants import (
    ARTIFACT_RANK,
    MELEE_MANEUVERS,
    PROFICIENCY_GROUP_FOREIGN_LANGUAGES,
    RELOAD_TIME,
    RUNE_CRAFTER_LEVEL,
    SOURCE_ITEM_RUNE,
    WOUND_STAGE,
    WOUND_STAGE_POSITION_CHOICES,
    WOUND_STAGE_TARGET_PREFIX,
    WEAPON_DAMAGE,
    WEAPON_MANEUVER_DAMAGE,
    WEAPON_APPLY_STRENGTH,
    WEAPON_RELOAD_TIME,
)
from charsheet.modifiers.migration import ModifierResolutionMode, NumericResolutionComparison
from charsheet.modifiers.registry import build_trait_semantic_modifiers
from charsheet.modifiers.targets import TargetResolver
from charsheet.modifiers.rounding import (
    divide_semantic_value, round_semantic_value,
)
from charsheet.item_disclosure import is_character_item_effect_identified
from charsheet.sheet_loading import sheet_input
from charsheet.models import (
    CharacterDaemonicPower,
    CharacterItem,
    CharacterItemSemanticEffect,
    DaemonicPowerSemanticEffect,
    DivineEntitySemanticEffect,
    ItemSemanticEffect,
    RaceSemanticEffect,
    SchoolSemanticEffect,
    Skill,
    Technique,
    TechniqueSemanticEffect,
    Trait,
    VampireTraitSemanticEffect,
    SpecializationSemanticEffect,
)


@dataclass(slots=True)
class ResistanceProfile:
    """Resolved immunity and vulnerability state."""

    modifiers: dict[str, int] = field(default_factory=dict)
    immunities: set[str] = field(default_factory=set)
    vulnerabilities: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class MovementProfile:
    """Resolved movement data from modifiers."""

    values: dict[str, int] = field(default_factory=dict)
    multipliers: dict[str, float] = field(default_factory=dict)
    overrides: dict[str, int | float] = field(default_factory=dict)
    operations: dict[str, list[tuple[str, int | float]]] = field(
        default_factory=dict,
    )
    blocked_modes: set[str] = field(default_factory=set)


MOVEMENT_TARGET_GROUPS = {
    "ground": ("ground_combat", "ground_march", "ground_sprint"),
    "swim": ("swim", "swim_combat", "swim_march", "swim_sprint"),
    "swim_all": ("swim", "swim_combat", "swim_march", "swim_sprint"),
    "fly": ("fly_combat", "fly_march", "fly_sprint"),
}

MOVEMENT_TRIPLET_TARGETS = {
    "ground": ("ground_combat", "ground_march", "ground_sprint"),
    "swim": ("swim_combat", "swim_march", "swim_sprint"),
    "swim_all": ("swim_combat", "swim_march", "swim_sprint"),
    "fly": ("fly_combat", "fly_march", "fly_sprint"),
}

MOVEMENT_VALUE_ALIASES = {
    "combat": {"combat", "ground_combat", "swim_combat", "fly_combat"},
    "march": {"march", "ground_march", "swim_march", "fly_march"},
    "sprint": {"sprint", "ground_sprint", "swim_sprint", "fly_sprint"},
    "simple": {"simple", "base", "swim"},
}


@dataclass(slots=True)
class CombatProfile:
    """Resolved combat-affecting semantic state."""

    values: dict[str, int] = field(default_factory=dict)
    tags: set[str] = field(default_factory=set)


@dataclass(slots=True)
class SocialProfile:
    """Resolved social/legal state."""

    statuses: dict[str, Any] = field(default_factory=dict)
    tags: set[str] = field(default_factory=set)


def _sheet_character(engine):
    return getattr(engine.character_engine, "character", None)


@sheet_input()
def _item_magic_active(character, item_id):
    return CharacterItem.objects.filter(
        CharacterItem.magic_effects_active_filter(),
        pk=item_id, owner=character,
    ).exists()


@sheet_input()
def _purchased_trait_entries(character):
    return list(
        character.charactertrait_set.select_related("trait")
        .prefetch_related("choices__definition")
    )


@sheet_input()
def _power_ownerships(character):
    return (
        CharacterDaemonicPower.objects.filter(character=character)
        .select_related("power", "granting_technique")
        .order_by("granting_technique_id", "power_id", "id")
    )


@sheet_input(key=frozenset)
def _trait_definitions(slugs):
    return Trait.objects.filter(slug__in=slugs).prefetch_related(
        "semantic_effects", "semantic_effects__target_skills",
        "semantic_effects__condition_races",
        "semantic_effects__condition_schools",
    )


@sheet_input(key=tuple)
def _technique_effects(technique_ids):
    return (
        TechniqueSemanticEffect.objects.filter(
            technique_id__in=technique_ids,
            active_flag=True,
        )
        .select_related("technique", "target_choice_definition")
        .prefetch_related(
            "target_skills", "condition_races", "condition_schools",
        )
        .order_by("technique_id", "sort_order", "id")
    )


class ModifierEngine:
    """Collect, resolve, and explain character modifiers in one place."""

    def __init__(
        self,
        character_engine=None,
        modifiers: list[BaseModifier] | None = None,
        *,
        resolution_mode: str | None = None,
        trait_levels_by_slug: dict[str, int] | None = None,
    ):
        self.character_engine = character_engine
        self._injected_modifiers = list(modifiers or [])
        self.trait_levels_by_slug = dict(trait_levels_by_slug or {})
        self.resolution_mode = ModifierResolutionMode.normalize(
            resolution_mode or os.getenv("CODEX_MODIFIER_MODE")
        )
        self._comparison_log: list[NumericResolutionComparison] = []
        self._active_modifiers_cache: list[BaseModifier] | None = None
        self._effective_trait_modifiers_cache: list[BaseModifier] | None = None

    @cached_property
    @sheet_input(key=_sheet_character)
    def _active_race_semantic_modifiers(self) -> list[BaseModifier]:
        """Build semantic modifiers from the character's race."""
        if self.character_engine is None or not self.character_engine.character.race_id:
            return []
        effects = (
            RaceSemanticEffect.objects.filter(
                race_id=self.character_engine.character.race_id,
                active_flag=True,
            )
            .select_related("race")
            .prefetch_related("condition_races", "condition_schools")
            .order_by("race_id", "sort_order", "id")
        )
        return [effect.to_modifier() for effect in effects]

    @cached_property
    @sheet_input(key=_sheet_character)
    def _active_school_semantic_modifiers(self) -> list[BaseModifier]:
        """Build semantic modifiers from learned schools."""
        if self.character_engine is None:
            return []
        school_ids = list(self.character_engine._school_entries.keys())
        if not school_ids:
            return []
        effects = (
            SchoolSemanticEffect.objects.filter(
                school_id__in=school_ids,
                active_flag=True,
            )
            .select_related("school")
            .prefetch_related("condition_races", "condition_schools")
            .order_by("school_id", "sort_order", "id")
        )
        return [effect.to_modifier() for effect in effects]

    @cached_property
    @sheet_input(key=_sheet_character)
    def _active_divine_entity_semantic_modifiers(self) -> list[BaseModifier]:
        """Apply entity effects only while its clerical binding is active."""
        if self.character_engine is None:
            return []
        from charsheet.religion_rules import locked_religion_entity

        entity = locked_religion_entity(self.character_engine.character)
        if entity is None:
            return []
        effects = (
            DivineEntitySemanticEffect.objects.filter(
                entity=entity, active_flag=True,
            )
            .select_related("entity")
            .prefetch_related("condition_races", "condition_schools")
        )
        return [effect.to_modifier() for effect in effects]

    @cached_property
    @sheet_input(key=_sheet_character)
    def _active_specialization_semantic_modifiers(self) -> list[BaseModifier]:
        """Build semantic modifiers from learned specializations."""
        if self.character_engine is None:
            return []

        entries = [
            entry
            for entries in self.character_engine._specialization_entries_by_school_id.values()
            for entry in entries
            if entry.specialization.is_active and entry.choices_complete()
        ]
        specialization_ids = {entry.specialization_id for entry in entries}

        if not specialization_ids:
            return []

        effects = (
            SpecializationSemanticEffect.objects.filter(
                specialization_id__in=specialization_ids,
                active_flag=True,
            )
            .select_related("specialization")
            .prefetch_related("condition_races", "condition_schools")
            .order_by("specialization_id", "sort_order", "id")
        )

        modifiers = []
        for effect in effects:
            for entry in entries:
                if entry.specialization_id != effect.specialization_id:
                    continue
                modifier = effect.to_modifier()
                modifier.scaling.setdefault(
                    "scale_school_id", entry.specialization.school_id
                )
                modifier.metadata[
                    "semantic_effect_key"
                ] += f":instance:{entry.pk}"
                if not effect.target_choice_definition_id:
                    modifiers.append(modifier)
                    continue
                for choice in entry.choices.filter(
                    definition_id=effect.target_choice_definition_id
                ):
                    kind = choice.definition.target_kind
                    target = {
                        "skill": lambda: choice.selected_skill.slug,
                        "skill_category": lambda: (
                            choice.selected_skill_category.slug
                        ),
                        "item": lambda: str(choice.selected_item_id),
                        "item_category": lambda: choice.selected_item_category,
                        "specialization": lambda: str(
                            choice.selected_specialization_id
                        ),
                        "text": lambda: choice.selected_text,
                        "entity": lambda: (
                            f"{choice.selected_content_type_id}:"
                            f"{choice.selected_object_id}"
                        ),
                    }[kind]()
                    metadata = dict(modifier.metadata)
                    metadata.pop("choice_binding", None)
                    metadata["semantic_effect_key"] += f":choice:{choice.pk}"
                    if kind == "skill" and choice.selected_character_skill_id:
                        metadata["skill_specification"] = (
                            choice.selected_character_skill.specification
                        )
                    modifiers.append(
                        replace(modifier, target_key=target, metadata=metadata)
                    )
        return modifiers

    def _trait_instance_modifiers(self, entry, level):
        """Bind a definition effect to its purchased source and rank."""
        for effect in build_trait_semantic_modifiers(
            trait_slug=entry.trait.slug, level=level, trait=entry.trait,
        ):
            metadata = dict(effect.metadata)
            metadata["character_trait_id"] = entry.pk
            metadata["trait_slug"] = entry.trait.slug
            metadata["trait_definition_id"] = entry.trait_id
            metadata["semantic_effect_key"] = (
                f'{metadata.get("semantic_effect_key", "trait")}'
                f":instance:{entry.pk}"
            )
            specification = " ".join(str(entry.specification or "").split())
            if entry.trait.has_specification and specification:
                condition_text = str(metadata.get("condition_text") or "")
                metadata["condition_text"] = condition_text.replace(
                    "@", specification,
                )
            yield replace(
                effect, metadata=metadata,
                scaling={**effect.scaling, "_effective_trait_level": level},
                source_id=(f"{effect.source_id}:instance:{entry.pk}"
                           if entry.trait.repeatable else effect.source_id),
            )

    @cached_property
    def _active_trait_modifiers(self) -> list[BaseModifier]:
        """Build semantic trait modifiers from purchased character traits."""
        if self.character_engine is None:
            return []
        modifiers: list[BaseModifier] = []
        trait_entries = (
            self.character_engine.character.charactertrait_set.select_related("trait")
            .prefetch_related(
                "trait__semantic_effects",
                "trait__semantic_effects__condition_races",
                "trait__semantic_effects__condition_schools",
                )
            .order_by("trait__slug")
        )
        for entry in trait_entries:
            modifiers.extend(self._trait_instance_modifiers(
                entry, int(entry.trait_level),
            ))
        return modifiers

    @cached_property
    @sheet_input(key=_sheet_character)
    def _active_item_rune_modifiers(self) -> list[BaseModifier]:
        """Resolve active ItemRune assignments into semantic modifiers."""
        if self.character_engine is None:
            return []
        modifiers: list[BaseModifier] = []
        first_item_id_by_rune_id: dict[int, int] = {}
        for item_rune in (
            self.character_engine._active_item_runes_for_semantic_effects
        ):
            rune = item_rune.rune
            first_item_id = first_item_id_by_rune_id.get(rune.id)
            if first_item_id is None:
                first_item_id_by_rune_id[rune.id] = item_rune.item_id
            elif first_item_id != item_rune.item_id:
                continue
            for effect in rune.semantic_effects.all():
                if not effect.active_flag:
                    continue
                modifier = effect.to_modifier()
                scaling = dict(modifier.scaling)
                mode = modifier.mode
                if rune.is_level_scaled and str(mode or "flat") == "scaled":
                    scaling["scale_source"] = RUNE_CRAFTER_LEVEL
                elif scaling.get("scale_source") == RUNE_CRAFTER_LEVEL:
                    scaling["scale_source"] = None
                if not rune.is_level_scaled and scaling.get("cap_source") == RUNE_CRAFTER_LEVEL:
                    scaling["cap_source"] = None
                modifiers.append(
                    replace(
                        modifier,
                        source_type=SOURCE_ITEM_RUNE,
                        source_id=str(item_rune.id),
                        scaling=scaling,
                        metadata={
                            **modifier.metadata,
                            "rune_id": rune.id,
                            "rune_slug": rune.slug,
                            "rune_name": rune.name,
                            "item_rune_id": item_rune.id,
                            "character_item_id": item_rune.item_id,
                            "crafter_level": item_rune.crafter_level,
                        },
                    )
                )
        return modifiers

    @cached_property
    @sheet_input(key=_sheet_character)
    def _active_item_semantic_modifiers(self) -> list[BaseModifier]:
        """Build active item effects plus owned artefact effects."""
        if self.character_engine is None:
            return []
        equipped_items = list(
            self.character_engine._equipped_items_for_semantic_effects
        )
        if not equipped_items:
            return []
        item_ids = {int(entry.item_id) for entry in equipped_items}
        character_item_ids = {int(entry.id) for entry in equipped_items}
        base_effects = (
            ItemSemanticEffect.objects.filter(
                item_id__in=item_ids,
                active_flag=True,
            )
            .select_related("item__item_type")
            .prefetch_related("condition_races", "condition_schools")
            .order_by("item_id", "sort_order", "id")
        )
        instance_effects = (
            CharacterItemSemanticEffect.objects.filter(
                character_item_id__in=character_item_ids,
            )
            .select_related(
                "character_item__owner", "character_item__item__item_type",
            )
            .prefetch_related("condition_races", "condition_schools")
            .order_by("character_item_id", "sort_order", "id")
        )

        instance_base_effect_ids: set[tuple[int, int]] = set()

        for effect in instance_effects:
            base_effect_id = dict(effect.metadata or {}).get("base_item_effect_id")
            try:
                base_effect_id = int(base_effect_id)
            except (TypeError, ValueError):
                continue

            instance_base_effect_ids.add(
                (int(effect.character_item_id), base_effect_id)
            )

        base_effects_by_item_id: dict[int, list[ItemSemanticEffect]] = {}

        for effect in base_effects:
            base_effects_by_item_id.setdefault(int(effect.item_id), []).append(effect)

        base_modifiers = []

        for character_item in equipped_items:
            for effect in base_effects_by_item_id.get(int(character_item.item_id), []):
                if not character_item.equipped and not (
                    character_item.magic_effects_without_equipping
                    or (
                        effect.target_domain == "resource"
                        and effect.target_key == ARTIFACT_RANK
                    )
                ):
                    continue
                if (int(character_item.id), int(effect.id)) in instance_base_effect_ids:
                    continue
                if not is_character_item_effect_identified(character_item, effect):
                    continue

                modifier = effect.to_modifier(
                    invested_cp=character_item.invested_cp
                )

                base_modifiers.append(
                    replace(
                        modifier,
                        metadata={
                            **modifier.metadata,
                            "character_item_id": int(character_item.id),
                        },
                    )
                )

        return [
            *base_modifiers,
            *(
                effect.to_modifier()
                for effect in instance_effects
                if effect.active_flag
                and is_character_item_effect_identified(effect.character_item, effect)
                and (
                    effect.character_item.equipped
                    or effect.character_item.magic_effects_without_equipping
                    or (
                        effect.target_domain == "resource"
                        and effect.target_key == ARTIFACT_RANK
                    )
                )
            ),
        ]

    @cached_property
    def _active_technique_semantic_modifiers(self) -> list[BaseModifier]:
        """Build semantic modifiers from learned, available passive techniques."""
        if self.character_engine is None:
            return []

        technique_ids = [
            technique.id
            for technique in (
                list(self.character_engine._character_school_technique_list)
                + list(self.character_engine._race_technique_list)
            )
        ]
        if not technique_ids:
            return []

        learned_stack: set[int] = set()
        available_stack: set[int] = set()
        effects = _technique_effects(technique_ids)
        modifiers = []
        for effect in effects:
            if not self._technique_semantic_effect_source_is_active(
                effect,
                learned_stack,
                available_stack,
            ):
                continue
            modifiers.append(self._materialize_technique_modifier(effect))
        return modifiers

    def _technique_semantic_effect_source_is_active(
        self,
        effect: TechniqueSemanticEffect,
        learned_stack: set[int],
        available_stack: set[int],
    ) -> bool:
        """Return whether a technique semantic effect may be exposed."""
        if self.character_engine is None:
            return True
        technique = effect.technique
        if self._modifier_source_is_active(
            BaseModifier(
                source_type="technique",
                source_id=str(effect.technique_id),
                target_domain=TargetDomain.METADATA,
                target_key="active",
            ),
            learned_stack,
            available_stack,
        ):
            return True
        if not self._technique_is_learned_and_available(
            technique,
            learned_stack,
            available_stack,
        ):
            return False
        if technique.technique_type == technique.TechniqueType.PASSIVE:
            return False
        return bool(self._semantic_effect_condition_text(effect))

    def _technique_is_learned_and_available(
        self,
        technique: Technique,
        learned_stack: set[int],
        available_stack: set[int],
    ) -> bool:
        """Return whether the character has access to a technique source."""
        if self.character_engine is None:
            return True
        if not self.character_engine._technique_effect_is_computed(technique):
            return False
        if not self.character_engine._is_technique_choice_complete(technique):
            return False
        available = self.character_engine._is_technique_available(
            technique,
            learned_stack,
            available_stack,
        )
        if not available:
            return False
        if technique.id in self.character_engine._race_technique_ids:
            return True
        if self.character_engine._is_technique_explicitly_learned(technique):
            return True
        return self.character_engine._is_automatic_technique_learned(
            technique,
            learned_stack,
            available_stack,
            available=available,
        )

    @staticmethod
    def _semantic_effect_condition_text(effect: TechniqueSemanticEffect) -> str:
        """Return player-facing condition text from a persisted effect."""
        metadata = dict(getattr(effect, "metadata", None) or {})
        return " ".join(
            str(
                metadata.get("condition_text")
                or ""
            ).split()
        )

    def _materialize_technique_modifier(
        self,
        effect: TechniqueSemanticEffect,
    ) -> BaseModifier:
        """Build a technique modifier with character-specific spec metadata."""
        modifier = effect.to_modifier()
        if self.character_engine is None:
            return modifier

        learned_technique = (
            self.character_engine._learned_techniques_by_id.get(
                effect.technique_id
            )
        )
        specification = " ".join(
            str(
                getattr(learned_technique, "specification_value", "") or ""
            ).split()
        )
        if not effect.technique.has_specification:
            specification = ""
        metadata = dict(modifier.metadata or {})
        if specification and specification != "*":
            metadata["technique_specification"] = specification
        condition_text = " ".join(
            str(metadata.get("condition_text") or "").split()
        )
        if "@" in condition_text:
            replacement = specification if specification != "*" else ""
            if not replacement:
                replacement = ", ".join(dict.fromkeys(
                    choice.selected_target_display()
                    for choice in self.character_engine.technique_choices(
                        effect.technique_id,
                    )
                ))
            if replacement:
                metadata["condition_text"] = condition_text.replace(
                    "@", replacement,
                )

        return replace(modifier, metadata=metadata)

    @cached_property
    def _active_daemonic_power_modifiers(self) -> list[BaseModifier]:
        """Build modifiers from valid power choices whose granting techniques are active."""
        if self.character_engine is None:
            return []
        active_power_ids: set[int] = set()
        for ownership in _power_ownerships(self.character_engine.character):
            technique = ownership.granting_technique
            if (
                technique.granted_daemonic_power_tier_id != ownership.power.tier_id
            ):
                continue
            state = self.character_engine.technique_state(technique)
            if state["learned"] and state["available"]:
                active_power_ids.add(ownership.power_id)
        if not active_power_ids:
            return []
        effects = (
            DaemonicPowerSemanticEffect.objects.filter(
                power_id__in=active_power_ids,
                active_flag=True,
                application_scope__in=(
                    DaemonicPowerSemanticEffect.ApplicationScope.CHARACTER,
                    DaemonicPowerSemanticEffect.ApplicationScope.BOTH,
                ),
            )
            .select_related("power")
            .prefetch_related("target_skills", "condition_races", "condition_schools")
            .order_by("power_id", "sort_order", "id")
        )
        return [effect.to_modifier() for effect in effects]

    @cached_property
    def _active_vampire_trait_modifiers(self) -> list[BaseModifier]:
        """Build passive modifiers from the shared vampire-trait catalogue."""
        if self.character_engine is None:
            return []
        from charsheet.engine.vampire_engine import VampireRules

        rules = VampireRules(self.character_engine.character)
        if not rules.is_vampire():
            return []
        modifiers: list[BaseModifier] = []
        age_cycle = rules.age_cycle()
        modifiers.append(
            RuleFlagModifier(
                source_type="vampire_status",
                source_id=str(self.character_engine.character.pk),
                target_key="can_act_while_out_of_action",
                operator=ModifierOperator.SET_FLAG,
                value=True,
            )
        )
        if rules.can_exceed_strength_race_maximum():
            modifiers.append(
                AttributeCapModifier(
                    source_type="vampire_status",
                    source_id=str(self.character_engine.character.pk),
                    target_key="ST",
                    operator=ModifierOperator.FLAT_ADD,
                    value=age_cycle,
                )
            )
        for ownership in rules.effective_traits(include_weaknesses=True):
            for effect in ownership.trait.semantic_effects.all():
                if (
                    effect.active_flag
                    and effect.application_scope
                    in {
                        VampireTraitSemanticEffect.ApplicationScope.CHARACTER,
                        VampireTraitSemanticEffect.ApplicationScope.BOTH,
                    }
                ):
                    modifiers.append(effect.to_modifier(rank=ownership.rank, age_cycle=age_cycle))
        for ownership in rules.effective_powers():
            for effect in ownership.power.semantic_effects.all():
                if (
                    effect.active_flag
                    and (
                        effect.power_component != VampireTraitSemanticEffect.PowerComponent.WEAKNESS
                        or ownership.weakness_is_active
                    )
                    and effect.application_scope
                    in {
                        VampireTraitSemanticEffect.ApplicationScope.CHARACTER,
                        VampireTraitSemanticEffect.ApplicationScope.BOTH,
                    }
                ):
                    effect_rank = (
                        1
                        if effect.power_component == VampireTraitSemanticEffect.PowerComponent.WEAKNESS
                        else ownership.rank
                    )
                    modifiers.append(effect.to_modifier(rank=effect_rank, age_cycle=age_cycle))
        return modifiers

    def collect_active_modifiers(self, character=None, context: dict[str, Any] | None = None) -> list[BaseModifier]:
        """Collect all active typed modifiers for the current character and context."""
        if not context:
            if self._active_modifiers_cache is not None:
                return self._active_modifiers_cache
        context = context or {}
        collected = list(self._injected_modifiers)
        if self.character_engine is not None:
            collected.extend(self._active_race_semantic_modifiers)
            collected.extend(self._active_school_semantic_modifiers)
            collected.extend(self._active_divine_entity_semantic_modifiers)
            collected.extend(self._active_specialization_semantic_modifiers)
            collected.extend(self._active_technique_semantic_modifiers)
            from charsheet.advanced_bonus_specializations import modifiers

            collected.extend(modifiers(self.character_engine))
            collected.extend(self._active_daemonic_power_modifiers)
            collected.extend(self._active_vampire_trait_modifiers)
            collected.extend(self._active_item_semantic_modifiers)
            collected.extend(self._active_item_rune_modifiers)
            collected.extend(self._effective_trait_modifiers(collected))
        expanded = self._expand_choice_bound_modifiers(collected)
        result = [
            modifier
            for modifier in expanded
            if modifier is not None and modifier.applies(context) and TargetResolver.matches_context(modifier, context)
            and self._matches_trait_gender(modifier)
            and self._modifier_matches_race_condition(modifier, context)
            and self._modifier_matches_school_condition(modifier, context)
        ]
        result = self._career_max_modifiers(result, context=context)
        if not context:
            self._active_modifiers_cache = result
        return result

    def _matches_trait_gender(self, modifier):
        if modifier.target_domain != TargetDomain.TRAIT:
            return True
        if self.character_engine is None:
            return True
        gender = self.character_engine.character.gender
        required = modifier.metadata.get("trait_gender")
        if required and required != gender:
            return False
        trait = self.effective_trait_definitions.get(modifier.target_key)
        return trait is None or trait.is_available_for_gender(gender)

    def _effective_trait_modifiers(self, base_modifiers):
        """Resolve temporary trait ranks without changing purchased traits."""
        if self._effective_trait_modifiers_cache is not None:
            return self._effective_trait_modifiers_cache
        entries = _purchased_trait_entries(self.character_engine.character)
        purchased = {}
        for entry in entries:
            slug = entry.trait.slug
            purchased[slug] = max(purchased.get(slug, 0), entry.trait_level)
        definitions = {}
        effects = {}
        pending = set(purchased) | {
            modifier.target_key for modifier in base_modifiers
            if modifier.target_domain == TargetDomain.TRAIT
        }
        while pending:
            rows = _trait_definitions(pending)
            pending = set()
            for trait in rows:
                definitions[trait.slug] = trait
                for entry in entries:
                    if entry.trait_id == trait.pk:
                        entry.trait = trait
                effects[trait.slug] = build_trait_semantic_modifiers(
                    trait_slug=trait.slug, level=1, trait=trait,
                )
                pending.update(
                    modifier.target_key for modifier in effects[trait.slug]
                    if modifier.target_domain == TargetDomain.TRAIT
                    and modifier.target_key not in definitions
                )
            pending.difference_update(definitions)

        self.effective_trait_definitions = definitions
        levels = {}
        resolving = set()
        resolvers = {}

        def at_level(modifier, level):
            return replace(modifier, scaling={
                **modifier.scaling, "_effective_trait_level": level,
            })

        def level_of(entry):
            return max(0, resolvers[entry.trait.slug].resolve_numeric_total(
                TargetDomain.TRAIT, entry.trait.slug,
                base_value=entry.trait_level,
            ))

        def resolve(slug):
            if slug in levels:
                return levels[slug]
            resolving.add(slug)
            candidates = list(base_modifiers)
            for source, source_effects in effects.items():
                grants = [
                    effect for effect in source_effects
                    if effect.target_domain == TargetDomain.TRAIT
                    and effect.target_key == slug
                ]
                # Cyclic grants never feed their own rank back into scaling.
                if not grants or source in resolving:
                    continue
                level = resolve(source)
                if level > 0:
                    instances = [entry for entry in entries
                                 if entry.trait.slug == source]
                    if instances:
                        for entry in instances:
                            instance_effects = self._trait_instance_modifiers(
                                entry, level_of(entry),
                            )
                            candidates.extend(
                                effect for effect in instance_effects
                                if effect.target_domain == TargetDomain.TRAIT
                                and effect.target_key == slug
                            )
                    else:
                        candidates.extend(
                            at_level(effect, level) for effect in grants
                        )
            resolver = ModifierEngine(self.character_engine)
            candidates = [
                effect for effect in candidates
                if effect.applies({})
                and self._matches_trait_gender(effect)
                and resolver._modifier_matches_race_condition(effect)
                and resolver._modifier_matches_school_condition(effect)
            ]
            resolver._active_modifiers_cache = (
                resolver._expand_choice_bound_modifiers(candidates)
            )
            resolvers[slug] = resolver
            levels[slug] = max(0, resolver.resolve_numeric_total(
                TargetDomain.TRAIT, slug, base_value=purchased.get(slug, 0),
            ))
            resolving.remove(slug)
            return levels[slug]

        modifiers = []
        instance_levels = {}
        for slug, trait in definitions.items():
            level = resolve(slug)
            instances = [entry for entry in entries
                         if entry.trait.slug == slug]
            if instances:
                for entry in instances:
                    instance_level = level_of(entry)
                    instance_levels[entry.pk] = instance_level
                    if instance_level > 0 or entry.trait.min_level == 0:
                        modifiers.extend(self._trait_instance_modifiers(
                            entry, instance_level,
                        ))
            elif level > 0:
                modifiers.extend(
                    at_level(effect, level)
                    for effect in build_trait_semantic_modifiers(
                        trait_slug=slug, level=level, trait=trait,
                    )
                )
        self.effective_trait_levels = levels
        self.effective_trait_instance_levels = instance_levels
        self._effective_trait_modifiers_cache = modifiers
        return modifiers

    def _career_max_modifiers(self, modifiers, *, context=None):
        """Keep the higher applicable bonus across careers."""
        if self.character_engine is None:
            return modifiers
        groups = {}
        for modifier in modifiers:
            if (
                modifier.source_type != "technique"
                or modifier.operator != ModifierOperator.FLAT_ADD
            ):
                continue
            if not self._modifier_matches_condition_text(
                modifier, context or {}
            ):
                continue
            if not self._modifier_matches_item_context(
                modifier,
                target_domain=modifier.target_domain,
                context=context,
            ):
                continue
            step = self.character_engine._career_steps_by_technique.get(
                int(modifier.source_id)
            )
            if step is None:
                continue
            value = self._resolve_numeric_modifier(modifier)
            if value is None or value <= 0:
                continue
            key = (
                step.path.school_id,
                modifier.target_domain,
                modifier.target_key,
                modifier.metadata.get("technique_specification"),
                modifier.metadata.get("skill_specification"),
            )
            groups.setdefault(key, {}).setdefault(step.path_id, []).append(
                (modifier, value)
            )
        excluded = set()
        for careers in groups.values():
            if len(careers) < 2:
                continue
            best = max(
                careers,
                key=lambda path_id: sum(
                    value for _, value in careers[path_id]
                ),
            )
            for path_id, entries in careers.items():
                if path_id != best:
                    excluded.update(id(modifier) for modifier, _ in entries)
        return [
            modifier for modifier in modifiers if id(modifier) not in excluded
        ]

    def resolve_numeric_total(
        self,
        target_domain: str,
        target_key: str,
        context: dict[str, Any] | None = None,
        *,
        specification: str | None = None,
        base_value: int = 0,
    ) -> int:
        """Resolve the summed numeric result for one target."""
        new_value = self._migrated_numeric_total(
            target_domain,
            target_key,
            context=context,
            specification=specification,
            initial_value=base_value,
        )
        return new_value

    def resolve_calculation_contributions(
        self, target_domain: str, target_key: str,
        contributions: dict[str, int],
        context: dict[str, Any] | None = None,
    ) -> dict[str, int]:
        """Resolve named inputs locally, without changing their source values.

        Component effects use the normal numeric operators and conditions.
        Their metadata selects inputs instead of modifying the target total.
        Callers supply the contribution after any formula-specific weighting.
        """
        return {
            key: self._migrated_numeric_total(
                target_domain, target_key, context=context,
                initial_value=value, contribution_key=key,
            )
            for key, value in contributions.items()
        }

    def resolve_wound_stage_effects(self) -> dict[str, object]:
        """Resolve legacy and position-specific additions to the wound track."""
        legacy_total = self.resolve_numeric_total(
            TargetDomain.DERIVED_STAT,
            WOUND_STAGE,
        )
        positions: dict[str, int] = {}
        for position, _label in WOUND_STAGE_POSITION_CHOICES:
            value = self.resolve_numeric_total(
                TargetDomain.DERIVED_STAT,
                f"{WOUND_STAGE_TARGET_PREFIX}{position}",
            )
            if value:
                positions[position] = max(0, int(value))

        return {
            "legacy": int(legacy_total),
            "positions": positions,
        }

    def resolve_choice_skill_modifier_total(
        self,
        skill_id: int,
        context: dict[str, Any] | None = None,
        *,
        specification: str | None = None,
    ) -> int:
        """Resolve choice-bound skill modifiers according to the active debug mode."""
        new_value = self._migrated_choice_skill_modifier_total(skill_id, context=context, specification=specification)
        return new_value

    def resolve_content_exclusion(
        self, target_domain, target_key, *, specification=None, context=None,
    ):
        """Resolve nonnumeric learning/use restrictions and their sources.

        Targets use persisted slugs. A skill target covers all of its free
        specifications unless the effect explicitly selects one specification.
        """
        sources = {"learning": [], "use": []}
        context = dict(context or {})
        if target_domain == "skill":
            context.setdefault("skill_slugs", (target_key,))
        for modifier in self.collect_active_modifiers(context=context):
            mode = modifier.metadata.get("content_exclusion")
            if mode not in {"learning", "use", "both"}:
                continue
            if modifier.target_domain != target_domain:
                continue
            targets = modifier.metadata.get("target_skill_slugs") or []
            if target_key not in [modifier.target_key, *targets]:
                continue
            if not self._modifier_matches_condition_text(modifier, context):
                continue
            if not self._modifier_matches_skill_specification(
                modifier, target_domain=target_domain,
                specification=specification,
            ):
                continue
            label = str(
                modifier.metadata.get("semantic_effect_label")
                or f"{modifier.source_type}: {modifier.source_id}"
            )
            reason = modifier.rules_text or modifier.notes
            source = f"{label}: {reason}" if reason else label
            for action in sources:
                if mode in {action, "both"} and source not in sources[action]:
                    sources[action].append(source)
        return {
            "learning": bool(sources["learning"]),
            "use": bool(sources["use"]),
            "sources": sources,
            "reason": "; ".join(dict.fromkeys(
                sources["learning"] + sources["use"],
            )),
        }

    def skill_exclusion(self, skill_slug, **kwargs):
        """Shared interface for creation, learning and skill actions."""
        return self.resolve_content_exclusion("skill", skill_slug, **kwargs)

    def require_skill_available(self, skill_slug, *, action="use", **kwargs):
        """Reject direct requests without changing purchased ranks or EP."""
        from django.core.exceptions import ValidationError

        exclusion = self.skill_exclusion(skill_slug, **kwargs)
        if exclusion[action]:
            raise ValidationError(
                "Fertigkeit gesperrt: "
                + "; ".join(exclusion["sources"][action]),
                code="skill_excluded",
            )

    def resolve_skill_rank_cap(
        self,
        skill_slug: str,
        context: dict[str, Any] | None = None,
        *,
        specification: str | None = None,
    ) -> int:
        """Resolve the learnable maximum rank for one skill row."""
        extra_cap = self._migrated_numeric_total(
            TargetDomain.SKILL_RANK_CAP,
            skill_slug,
            context=context,
            specification=specification,
        )
        return max(10, 10 + int(extra_cap))

    def resolve_skill_rank_bonus(
        self,
        skill_slug: str,
        context: dict[str, Any] | None = None,
        *,
        specification: str | None = None,
        learned_rank: int = 0,
    ) -> int:
        """Resolve granted ranks and the gap to a configured minimum rank."""
        return int(
            self._migrated_numeric_total(
                TargetDomain.SKILL_RANK,
                skill_slug,
                context=context,
                specification=specification,
                minimum_base=learned_rank,
            )
        )

    def skill_rank_cap_metadata(
        self,
        skill_slug: str,
        context: dict[str, Any] | None = None,
        *,
        specification: str | None = None,
    ) -> dict[str, Any]:
        """Return metadata for matching skill-rank-cap modifiers."""
        metadata: dict[str, Any] = {}
        for modifier in self.collect_active_modifiers(context=context):
            if modifier.target_domain != TargetDomain.SKILL_RANK_CAP:
                continue
            if not self._modifier_matches_target_key(
                modifier,
                target_domain=TargetDomain.SKILL_RANK_CAP,
                target_key=skill_slug,
            ):
                continue
            if not self._modifier_matches_skill_specification(
                modifier,
                target_domain=TargetDomain.SKILL_RANK_CAP,
                specification=specification,
            ):
                continue
            metadata.update(modifier.metadata or {})
        return metadata

    def resolve_language_level(
        self, language_slug: str, *, base_level: int,
        is_mother_tongue: bool = False,
    ) -> int:
        """Apply language bonuses and floors to independent learned ranks."""
        group_keys = (
            () if is_mother_tongue else (PROFICIENCY_GROUP_FOREIGN_LANGUAGES,)
        )
        bonus = self._migrated_numeric_total(
            TargetDomain.LANGUAGE,
            language_slug,
            minimum_base=base_level,
            additional_target_keys=group_keys,
        )
        return max(0, base_level + bonus)

    def skill_modifier_specifications(self, skill_id: int, skill_slug: str, context: dict[str, Any] | None = None) -> list[str]:
        """Return non-generic skill specifications made visible by active skill modifiers."""
        if self.character_engine is None:
            return []

        specifications: set[str] = set()
        display_values: dict[str, str] = {}
        for modifier in self.collect_active_modifiers(context=context):
            if modifier.metadata.get("content_exclusion"):
                continue
            if modifier.target_domain not in {TargetDomain.SKILL, TargetDomain.SKILL_RANK, TargetDomain.SKILL_RANK_CAP}:
                continue

            expected = self._expected_skill_specification(modifier)
            binding = modifier.metadata.get("choice_binding") or {}
            choice_map = {
                "technique_choice_definition": (
                    self.character_engine._technique_choices_by_definition_id
                ),
                "race_choice_definition": (
                    self.character_engine._race_choices_by_definition_id
                ),
            }.get(binding.get("kind"), {})
            for choice in choice_map.get(binding.get("id"), []):
                if choice.selected_skill_id != skill_id:
                    continue
                selected = choice.selected_specification
                normalized = self._normalize_skill_specification(selected)
                if selected and (expected is None or expected == normalized):
                    specifications.add(normalized)
                    display_values.setdefault(normalized, selected)
            if not expected:
                continue

            if self._modifier_matches_target_key(
                modifier,
                target_domain=modifier.target_domain,
                target_key=skill_slug,
            ):
                specifications.add(expected)
                display_values.setdefault(expected, self._display_skill_specification(modifier))
                continue

            choice_binding = modifier.metadata.get("choice_binding")
            if not choice_binding:
                continue
            if choice_binding["kind"] == "technique_choice_definition":
                choices = self.character_engine._technique_choices_by_definition_id.get(choice_binding["id"], [])
            else:
                choices = self.character_engine._race_choices_by_definition_id.get(choice_binding["id"], [])
            if any(choice.selected_skill_id == skill_id for choice in choices):
                specifications.add(expected)
                display_values.setdefault(expected, self._display_skill_specification(modifier))

        return sorted((display_values.get(specification) or specification for specification in specifications), key=str.casefold)

    def resolve_skill_value(self, skill_slug: str, context: dict[str, Any] | None = None) -> int:
        """Resolve one full skill value through the existing engine facade."""
        self.require_skill_available(skill_slug, context=context)
        if self.character_engine is None:
            return self.resolve_numeric_total(TargetDomain.SKILL, skill_slug, context=context)
        return self.character_engine.skill_total(skill_slug)

    def resolve_spell_focus(
        self, school_id, context=None, *, aspect_id=None, bindings=None,
    ):
        """Resolve focus using shared activation and stacking rules."""
        from charsheet.focus import focus_target_kind
        from charsheet.models import School

        school = School.objects.select_related("type").filter(
            pk=school_id,
        ).first() if school_id is not None else None
        if bindings is None:
            from charsheet.focus import active_focus_binding, focus_binding_key

            binding = active_focus_binding(
                getattr(self.character_engine, "character", None), school_id,
            )
            bindings = [focus_binding_key(binding)] if binding else []
        return self.resolve_numeric_total(
            TargetDomain.SPELL_FOCUS, str(school_id),
            context={
                **(context or {}), "spell_aspect_id": aspect_id,
                "focus_bindings": bindings,
                "focus_spiritual_school": bool(
                    school and focus_target_kind(school)
                ),
            },
        )

    def resolve_attribute_bonus(self, attribute_slug: str, context: dict[str, Any] | None = None) -> int:
        """Resolve attribute bonus modifiers that target one base attribute."""
        return self.resolve_numeric_total(TargetDomain.ATTRIBUTE, attribute_slug, context=context)

    def resolve_derived_stat(self, stat_key: str, context: dict[str, Any] | None = None) -> int:
        """Resolve one derived stat from the central engine."""
        if self.character_engine is None:
            return self.resolve_numeric_total(TargetDomain.DERIVED_STAT, stat_key, context=context)
        if stat_key == "initiative":
            return self.character_engine.calculate_initiative(context=context)
        if stat_key == "arcane_power":
            return self.character_engine.calculate_arcane_power(
                context=context,
            )
        if stat_key == "potential":
            return self.character_engine.calculate_potential(context=context)
        if stat_key == "vw":
            return self.character_engine.vw(context=context)
        if stat_key == "gw":
            return self.character_engine.gw(context=context)
        if stat_key == "sr":
            return self.character_engine.sr(context=context)
        if stat_key == "rs":
            return self.character_engine.get_grs()
        return self.resolve_numeric_total(TargetDomain.DERIVED_STAT, stat_key, context=context)

    def resolve_resource(self, resource_key: str, context: dict[str, Any] | None = None) -> int:
        """Resolve resource modifiers for one resource key."""
        return self.resolve_numeric_total(TargetDomain.RESOURCE, resource_key, context=context)

    def resolve_experience_gain(self, amount: int, uses: dict[str, int]) -> int:
        """Consume one use per applicable effect on a positive award."""
        if amount <= 0:
            return amount
        return self._migrated_numeric_total(
            TargetDomain.RESOURCE, "experience_gain",
            initial_value=amount, experience_uses=uses,
        )

    def resolve_separate_stores(self, target_domain, target_key):
        """Resolve each granting effect independently with normal rule math."""
        stores = []
        for modifier in self.collect_active_modifiers():
            if (modifier.target_domain != target_domain
                    or modifier.target_key != target_key):
                continue
            resolver = copy(self)
            resolver._active_modifiers_cache = [modifier]
            capacity = max(0, resolver.resolve_numeric_total(
                target_domain, target_key,
            ))
            if capacity:
                stores.append((modifier, capacity))
        return stores

    def resolve_resistances(self, context: dict[str, Any] | None = None) -> ResistanceProfile:
        """Resolve immunities, vulnerabilities, and numeric resistance modifiers."""
        profile = ResistanceProfile()
        for modifier in self.collect_active_modifiers(context=context):
            if modifier.target_domain != TargetDomain.RESISTANCE:
                continue
            if modifier.operator == ModifierOperator.GRANT_IMMUNITY:
                profile.immunities.add(modifier.target_key)
            elif modifier.operator == ModifierOperator.GRANT_VULNERABILITY:
                profile.vulnerabilities[modifier.target_key] = abs(int(self._resolve_numeric_modifier(modifier) or 0))
            else:
                profile.modifiers[modifier.target_key] = (
                    profile.modifiers.get(modifier.target_key, 0) + int(self._resolve_numeric_modifier(modifier) or 0)
                )
        return profile

    def resolve_movement(self, context: dict[str, Any] | None = None) -> MovementProfile:
        """Resolve movement values and blocked movement modes."""
        profile = MovementProfile()
        for modifier in self.collect_active_modifiers(context=context):
            if modifier.target_domain != TargetDomain.MOVEMENT:
                continue
            if modifier.operator == ModifierOperator.UNSET_FLAG:
                profile.blocked_modes.add(modifier.target_key)
                continue
            target_keys = MOVEMENT_TARGET_GROUPS.get(modifier.target_key, (modifier.target_key,))
            if modifier.operator == ModifierOperator.MULTIPLY:
                for target_key, resolved_value in self._resolve_movement_target_values(modifier, target_keys, default=1.0):
                    profile.multipliers[target_key] = profile.multipliers.get(target_key, 1.0) * resolved_value
                continue
            if modifier.operator == ModifierOperator.OVERRIDE:
                for target_key, resolved_value in self._resolve_movement_target_values(modifier, target_keys, default=0):
                    profile.overrides[target_key] = resolved_value
                continue
            if modifier.operator in DIVISION_OPERATORS | {
                ModifierOperator.MIN_VALUE, ModifierOperator.MAX_VALUE,
            }:
                target_values = self._resolve_movement_target_values(
                    modifier, target_keys, default=0,
                )
                for target_key, resolved_value in target_values:
                    profile.operations.setdefault(target_key, []).append(
                        (modifier.operator, resolved_value),
                    )
                continue
            for target_key, resolved_value in self._resolve_movement_target_values(modifier, target_keys, default=0):
                profile.values[target_key] = profile.values.get(target_key, 0) + resolved_value
        return profile

    def _resolve_movement_target_values(
        self,
        modifier: BaseModifier,
        target_keys: tuple[str, ...],
        *,
        default: int | float,
    ) -> list[tuple[str, int | float]]:
        raw_value = self._coerce_movement_value(modifier.value)
        if isinstance(raw_value, (list, tuple)) and modifier.target_key in MOVEMENT_TRIPLET_TARGETS:
            triplet_targets = MOVEMENT_TRIPLET_TARGETS[modifier.target_key]
            return [
                (target_key, self._resolve_numeric_modifier(replace(modifier, value=value)) or default)
                for target_key, value in zip(triplet_targets, raw_value)
            ]
        if isinstance(raw_value, dict):
            entries: list[tuple[str, int | float]] = []
            for target_key in target_keys:
                value = self._movement_value_for_target(raw_value, target_key)
                if value is None:
                    continue
                entries.append((target_key, self._resolve_numeric_modifier(replace(modifier, value=value)) or default))
            return entries
        resolved_value = self._resolve_numeric_modifier(modifier)
        if resolved_value is None:
            return []
        return [(target_key, resolved_value) for target_key in target_keys]

    @staticmethod
    def _movement_value_for_target(values: dict[str, Any], target_key: str) -> Any:
        if target_key in values:
            return values[target_key]
        for alias, matching_keys in MOVEMENT_VALUE_ALIASES.items():
            if target_key in matching_keys and alias in values:
                return values[alias]
        return None

    @staticmethod
    def _coerce_movement_value(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        text = value.strip()
        if not text:
            return value
        try:
            return json.loads(text)
        except (TypeError, ValueError, json.JSONDecodeError):
            pass
        if text.startswith("[") and text.endswith("}"):
            try:
                return json.loads(f"{text[:-1]}]")
            except (TypeError, ValueError, json.JSONDecodeError):
                pass
        if text.startswith("[") and text.endswith("]"):
            parts = [part.strip() for part in text[1:-1].split(",")]
            if len(parts) == 3:
                try:
                    return [float(part.replace(",", ".")) for part in parts]
                except (TypeError, ValueError):
                    pass
        return value

    def resolve_combat_profile(self, context: dict[str, Any] | None = None) -> CombatProfile:
        """Resolve semantic combat effects."""
        profile = CombatProfile()
        for modifier in self.collect_active_modifiers(context=context):
            if modifier.target_domain != TargetDomain.COMBAT:
                continue
            if modifier.operator == ModifierOperator.ADD_TAG:
                profile.tags.add(str(modifier.value))
                continue
            profile.values[modifier.target_key] = (
                profile.values.get(modifier.target_key, 0) + int(self._resolve_numeric_modifier(modifier) or 0)
            )
        return profile

    def resolve_combat_value(self, target_key: str, context: dict[str, Any] | None = None) -> int:
        """Resolve one numeric combat-profile value."""
        return int(self.resolve_combat_profile(context=context).values.get(target_key, 0))

    def resolve_weapon_range_value(
        self,
        range_key: str,
        base_value: int | float | None,
        context: dict[str, Any] | None = None,
    ) -> int | None:
        """Resolve one effective weapon range band from a base value and range modifiers."""
        normalized_key = self._normalize_weapon_range_key(range_key)
        if normalized_key not in {"short", "medium", "long"}:
            return int(base_value) if base_value is not None else None

        total = int(base_value or 0)
        matched = False
        seen_unique_sources: set[tuple[str, str, str, str]] = set()
        relevant_modifiers = [
            modifier
            for modifier in self.collect_active_modifiers(context=context)
            if modifier.target_domain == TargetDomain.WEAPON_RANGE
            and self._modifier_matches_target_key(
                modifier,
                target_domain=TargetDomain.WEAPON_RANGE,
                target_key=normalized_key,
                context=context,
            )
            and self._modifier_matches_item_context(
                modifier,
                target_domain=TargetDomain.WEAPON_RANGE,
                context=context,
            )
            and self._modifier_matches_condition_text(modifier, context)
            and TargetResolver.matches_context(modifier, context)
        ]
        for modifier in sorted(
            self._career_max_modifiers(relevant_modifiers),
            key=lambda entry: (entry.priority, entry.source_type, entry.source_id),
        ):
            if modifier.stack_behavior == StackBehavior.UNIQUE_BY_SOURCE:
                dedupe_key = (modifier.source_type, modifier.source_id, modifier.target_domain, modifier.target_key)
                if dedupe_key in seen_unique_sources:
                    continue
                seen_unique_sources.add(dedupe_key)

            resolved_value = self._resolve_numeric_modifier(modifier)
            if resolved_value is None:
                continue

            matched = True
            if modifier.operator == ModifierOperator.OVERRIDE:
                total = int(resolved_value)
                continue
            if modifier.operator == ModifierOperator.MULTIPLY:
                total = int(total * resolved_value)
                continue
            if modifier.operator in DIVISION_OPERATORS:
                if not resolved_value:
                    continue
                total = divide_semantic_value(
                    total, resolved_value, modifier.operator,
                )
                continue
            if modifier.operator == ModifierOperator.MIN_VALUE:
                total = max(total, int(resolved_value))
                continue
            if modifier.operator == ModifierOperator.MAX_VALUE:
                total = min(total, int(resolved_value))
                continue

            total += int(resolved_value)

        if base_value is None and not matched:
            return None
        return max(0, int(total))

    @staticmethod
    def _normalize_weapon_range_key(range_key: object) -> str:
        """Normalize persisted and German range keys to the engine keys."""
        key = str(range_key or "").strip()
        return {
            "range_short": "short",
            "short_range": "short",
            "kurz": "short",
            "range_medium": "medium",
            "medium_range": "medium",
            "mittel": "medium",
            "range_long": "long",
            "long_range": "long",
            "weit": "long",
        }.get(key, key)

    def resolve_perception_value(self, target_key: str, context: dict[str, Any] | None = None) -> int:
        """Resolve one numeric perception-related modifier value."""
        return self.resolve_numeric_total(TargetDomain.PERCEPTION, target_key, context=context)

    def _item_modifier_source_is_equipped(
        self,
        modifier: BaseModifier,
    ) -> bool:
        """Return whether an item-bound modifier belongs to currently equipped gear."""
        if self.character_engine is None:
            return True

        source_type = str(modifier.source_type or "").lower()

        if source_type == "characteritem":
            source = modifier.source_id
        elif source_type == "item":
            source = (modifier.metadata or {}).get("character_item_id")
        else:
            return True

        try:
            item_id = int(source)
        except (TypeError, ValueError):
            return False
        return _item_magic_active(self.character_engine.character, item_id)

    def resolve_flags(
        self,
        context: dict[str, Any] | None = None,
    ) -> dict[str, bool]:
        """Resolve boolean rule flags."""
        flags: dict[str, bool] = {}

        for modifier in self.collect_active_modifiers(context=context):
            if modifier.target_domain != TargetDomain.RULE_FLAG:
                continue

            if modifier.target_key == WEAPON_APPLY_STRENGTH:
                item_id = (context or {}).get("character_item_id")
                if not item_id or not self._modifier_matches_condition_text(
                    modifier, context
                ):
                    continue
                if modifier.source_type in {
                    "item", "characteritem", SOURCE_ITEM_RUNE,
                }:
                    source = (
                        modifier.source_id
                        if modifier.source_type == "characteritem"
                        else modifier.metadata.get("character_item_id")
                    )
                    if str(source) != str(item_id):
                        continue

            if not self._item_modifier_source_is_equipped(modifier):
                continue

            if modifier.operator == ModifierOperator.SET_FLAG:
                flags[modifier.target_key] = True
                continue

            if modifier.operator == ModifierOperator.UNSET_FLAG:
                flags[modifier.target_key] = False
                continue

            resolved_value = self._resolve_numeric_modifier(modifier)
            flags[modifier.target_key] = bool(resolved_value)

        return flags

    def resolve_learning_slots(self, target_key: str, context: dict[str, Any] | None = None) -> int:
        """Resolve restricted learning-slot grants for one slot bucket."""
        return max(0, int(self.resolve_numeric_total(TargetDomain.LEARNING_SLOT, target_key, context=context)))

    def resolve_capabilities(self, context: dict[str, Any] | None = None) -> dict[str, bool]:
        """Resolve capability grants and removals."""
        capabilities: dict[str, bool] = {}
        for modifier in self.collect_active_modifiers(context=context):
            if modifier.target_domain != TargetDomain.CAPABILITY:
                continue
            resolved_value = self._resolve_numeric_modifier(modifier)
            if modifier.operator == ModifierOperator.REMOVE_CAPABILITY or resolved_value == 0:
                capabilities[modifier.target_key] = False
            else:
                capabilities[modifier.target_key] = True
        return capabilities

    def resolve_social_profile(self, context: dict[str, Any] | None = None) -> SocialProfile:
        """Resolve social statuses and tags."""
        profile = SocialProfile()
        for modifier in self.collect_active_modifiers(context=context):
            if modifier.target_domain != TargetDomain.SOCIAL:
                continue
            if modifier.operator == ModifierOperator.ADD_TAG:
                profile.tags.add(str(modifier.value))
            else:
                profile.statuses[modifier.target_key] = modifier.value
        return profile

    def explain_resolution(
        self,
        target: tuple[str, str],
        context: dict[str, Any] | None = None,
        *,
        specification: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return a debuggable breakdown for one target."""
        target_domain, target_key = target
        rows: list[dict[str, Any]] = []
        layer_entries = [("new", self.collect_active_modifiers(context=context))]

        for layer_name, modifiers in layer_entries:
            for modifier in modifiers:
                if modifier.target_domain != target_domain:
                    continue
                if not self._modifier_matches_target_key(
                    modifier,
                    target_domain=target_domain,
                    target_key=target_key,
                    context=context,
                ):
                    continue
                if not self._modifier_matches_skill_specification(
                    modifier,
                    target_domain=target_domain,
                    specification=specification,
                ):
                    continue
                if not self._modifier_matches_item_context(modifier, target_domain=target_domain, context=context):
                    continue
                if not self._modifier_matches_condition_text(modifier, context):
                    continue
                if not TargetResolver.matches_context(modifier, context):
                    continue
                rows.append(
                    {
                        "layer": layer_name,
                        "source_type": modifier.source_type,
                        "source_id": modifier.source_id,
                        "operator": modifier.operator,
                        "value": modifier.value,
                        "resolved_value": self._resolve_numeric_modifier(modifier),
                        "notes": modifier.notes,
                        "condition_text": str(modifier.metadata.get("condition_text") or ""),
                        "requires_manual_review": bool(modifier.metadata.get("requires_manual_review", False)),
                    }
                )
        return rows

    def comparison_log(self) -> list[NumericResolutionComparison]:
        """Return collected compare-mode rows."""
        return list(self._comparison_log)

    def reset_comparison_log(self) -> None:
        """Clear accumulated compare-mode rows."""
        self._comparison_log.clear()

    def _resolve_numeric_modifier(self, modifier: BaseModifier) -> int | float | None:
        """Resolve the numeric contribution of one modifier from typed metadata only."""
        numeric_value = self._resolve_numeric_value(modifier)
        if numeric_value is None:
            return None
        if math.isinf(numeric_value):
            return numeric_value

        if modifier.operator in {
            ModifierOperator.SET_FLAG,
            ModifierOperator.GRANT_CAPABILITY,
        }:
            return int(bool(numeric_value))
        if modifier.operator in {
            ModifierOperator.UNSET_FLAG,
            ModifierOperator.REMOVE_CAPABILITY,
        }:
            return 0
        if modifier.operator in {
            ModifierOperator.FLAT_SUB,
            ModifierOperator.CONDITIONAL_PENALTY,
        }:
            return -abs(int(numeric_value))
        if modifier.operator == ModifierOperator.MULTIPLY:
            return float(numeric_value)
        if modifier.operator in DIVISION_OPERATORS:
            return float(numeric_value)
        return int(numeric_value)

    def _resolve_numeric_value(self, modifier: BaseModifier) -> int | float | None:
        """Resolve the numeric magnitude of one typed modifier before the operator sign is applied."""
        numeric_value = self._coerce_numeric(modifier.value)
        if numeric_value is None:
            return None
        if not math.isfinite(numeric_value):
            if (numeric_value == math.inf
                    and modifier.target_domain == TargetDomain.DERIVED_STAT
                    and modifier.operator == ModifierOperator.OVERRIDE):
                return math.inf
            return None

        if str(modifier.mode or "flat") == "scaled":
            scale_source = str(modifier.scaling.get("scale_source") or "")
            scale_value = self._resolve_scale_value(modifier, scale_source)
            if scale_value is None:
                return 0
            mul = self._coerce_numeric(modifier.scaling.get("mul"), default=1)
            div = self._coerce_numeric(modifier.scaling.get("div"), default=1)
            if not div:
                return 0

            raw_value = (scale_value * numeric_value * mul) / div
            resolved_value = round_semantic_value(raw_value, modifier.scaling)

            cap_mode = str(modifier.scaling.get("cap_mode") or "none")
            if cap_mode != "none":
                cap_source = str(modifier.scaling.get("cap_source") or "")
                cap_value = self._resolve_scale_value(modifier, cap_source)
                if cap_value is not None:
                    if cap_mode == "min":
                        resolved_value = max(resolved_value, int(cap_value))
                    elif cap_mode == "max":
                        resolved_value = min(resolved_value, int(cap_value))
            numeric_value = resolved_value

        if modifier.value_min is not None:
            numeric_value = max(numeric_value, self._coerce_numeric(modifier.value_min, default=numeric_value))
        if modifier.value_max is not None:
            numeric_value = min(numeric_value, self._coerce_numeric(modifier.value_max, default=numeric_value))
        return numeric_value

    def _migrated_numeric_total(
        self,
        target_domain: str,
        target_key: str,
        context: dict[str, Any] | None = None,
        *,
        specification: str | None = None,
        minimum_base: int = 0,
        additional_target_keys: tuple[str, ...] = (),
        initial_value: int = 0,
        contribution_key: str | None = None,
        experience_uses: dict[str, int] | None = None,
    ) -> int:
        """Resolve one numeric target from migrated typed modifiers."""
        skill = (
            self.character_engine._skill_definitions_by_slug.get(target_key)
            if target_domain == TargetDomain.SKILL_RANK
            and self.character_engine is not None else None
        )
        relevant_modifiers = [
            modifier
            for modifier in self.collect_active_modifiers(context=context)
            if modifier.target_domain == target_domain
            and not modifier.metadata.get("content_exclusion")
            and (
                contribution_key in modifier.metadata.get(
                    "calculation_contributions", (),
                )
                if contribution_key is not None
                else not modifier.metadata.get("calculation_contributions")
            )
            and (
                self._modifier_matches_target_key(
                    modifier,
                    target_domain=target_domain,
                    target_key=target_key,
                    context=context,
                )
                or (
                    skill is not None
                    and modifier.target_key == skill.category.slug
                )
                or modifier.target_key in additional_target_keys
            )
            and self._modifier_matches_skill_specification(
                modifier,
                target_domain=target_domain,
                specification=specification,
            )
            and self._modifier_matches_item_context(modifier, target_domain=target_domain, context=context)
            and self._modifier_matches_condition_text(modifier, context)
            and TargetResolver.matches_context(modifier, context)
        ]

        if target_domain == TargetDomain.DERIVED_STAT and any(
            modifier.operator == ModifierOperator.OVERRIDE
            and str(modifier.value).lower() in {"inf", "infinity", "∞"}
            for modifier in relevant_modifiers
        ):
            return math.inf

        resolved_total = int(initial_value)
        rank_minimum = None
        seen_unique_sources: set[tuple[str, str, str, str]] = set()
        for modifier in sorted(
            self._career_max_modifiers(relevant_modifiers),
            key=lambda entry: (
                entry.priority,
                entry.source_type,
                entry.source_id,
            ),
        ):
            if modifier.stack_behavior == StackBehavior.UNIQUE_BY_SOURCE:
                dedupe_key = (
                    modifier.source_type,
                    modifier.source_id,
                    modifier.target_domain,
                    modifier.target_key,
                )
                if dedupe_key in seen_unique_sources:
                    continue
                seen_unique_sources.add(dedupe_key)

            resolved_value = self._resolve_numeric_modifier(modifier)
            if resolved_value is None:
                continue

            if experience_uses is not None:
                key = modifier.metadata.get("semantic_effect_key")
                limit = modifier.metadata.get("experience_gain_limit", 0)
                if not key or experience_uses.get(key, 0) >= limit:
                    continue
                experience_uses[key] = experience_uses.get(key, 0) + 1

            if modifier.operator == ModifierOperator.OVERRIDE:
                resolved_total = int(resolved_value)
                continue
            if modifier.operator == ModifierOperator.MULTIPLY:
                resolved_total = int(resolved_total * resolved_value)
                continue
            if modifier.operator in DIVISION_OPERATORS:
                if not resolved_value:
                    continue
                resolved_total = divide_semantic_value(
                    resolved_total, resolved_value, modifier.operator,
                )
                continue
            if modifier.operator == ModifierOperator.MIN_VALUE:
                if target_domain in {
                    TargetDomain.SKILL_RANK, TargetDomain.LANGUAGE,
                }:
                    rank_minimum = max(
                        rank_minimum or 0, int(resolved_value),
                    )
                else:
                    resolved_total = max(resolved_total, int(resolved_value))
                continue
            if modifier.operator == ModifierOperator.MAX_VALUE:
                resolved_total = min(resolved_total, int(resolved_value))
                continue

            resolved_total += int(resolved_value)
        if rank_minimum is not None:
            resolved_total = max(resolved_total, rank_minimum - minimum_base)
        return int(resolved_total)

    def _modifier_matches_target_key(
        self,
        modifier: BaseModifier,
        *,
        target_domain: str,
        target_key: str,
        context: dict[str, Any] | None = None,
    ) -> bool:
        """Match direct target_key or concrete skill selections stored in metadata."""
        if target_domain == TargetDomain.SPELL_FOCUS:
            targets = modifier.metadata.get("focus_targets") or []
            scoped_school_ids = {
                str(target["school_id"]) for target in targets
            }
            school_matches = str(target_key) in {
                str(pk)
                for pk in modifier.metadata.get("target_school_ids", [])
            } and str(target_key) not in scoped_school_ids
            if (school_matches
                    and (context or {}).get("focus_spiritual_school")):
                school_matches = any(
                    str(binding["school_id"]) == str(target_key)
                    for binding in (context or {}).get("focus_bindings", [])
                )
            binding_matches = any(
                target in (context or {}).get("focus_bindings", [])
                for target in targets
            )
            aspect_matches = str((context or {}).get("spell_aspect_id")) in {
                str(pk)
                for pk in modifier.metadata.get("target_aspect_ids", [])
            }
            return school_matches or aspect_matches or binding_matches
        if target_domain == TargetDomain.SCHOOL_LEVEL:
            context = context or {}
            if context.get("unlearned_school") and not modifier.metadata.get(
                "include_unlearned_schools"
            ):
                return False
            if modifier.target_key == target_key:
                return True
            if modifier.target_key == "*":
                return True
            if context.get("school_type_id"):
                return modifier.target_key == (
                    f"type:{context['school_type_id']}"
                )
            if self.character_engine is not None:
                entry = self.character_engine._school_entries.get(
                    self._coerce_source_id(target_key),
                )
                if entry is not None:
                    type_key = f"type:{entry.school.type_id}"
                    return modifier.target_key == type_key
        if modifier.target_key == target_key:
            return True
        if (
            target_domain == TargetDomain.COMBAT and target_key == RELOAD_TIME
            and modifier.target_key == WEAPON_RELOAD_TIME
        ):
            return True
        if self._modifier_matches_weapon_maneuver_damage_alias(
            modifier,
            target_domain=target_domain,
            target_key=target_key,
            context=context,
        ):
            return True
        if target_domain not in {TargetDomain.SKILL, TargetDomain.SKILL_RANK, TargetDomain.SKILL_RANK_CAP}:
            return False
        selected_skill_slugs = modifier.metadata.get("target_skill_slugs") or []
        if target_key in selected_skill_slugs:
            return True
        parent_slugs = self._specified_skill_parent_slugs.get(target_key, set())
        return bool(parent_slugs.intersection(
            [modifier.target_key, *selected_skill_slugs],
        ))

    @cached_property
    def _specified_skill_parent_slugs(self) -> dict[str, set[str]]:
        """Link named variants such as Handwerk: Rüstungsmacher to Handwerk."""
        skills = list(Skill.objects.values_list(
            "slug", "name", "requires_specification",
        ))
        parents: dict[str, set[str]] = {}
        for slug, name, requires_specification in skills:
            if requires_specification:
                key = name.rstrip(" :").strip().casefold()
                parents.setdefault(key, set()).add(slug)
        return {
            slug: parents[name.partition(":")[0].strip().casefold()]
            for slug, name, _requires_specification in skills
            if ":" in name and name.partition(":")[2].strip()
            and name.partition(":")[0].strip().casefold() in parents
        }

    @staticmethod
    def _modifier_matches_weapon_maneuver_damage_alias(
        modifier: BaseModifier,
        *,
        target_domain: str,
        target_key: str,
        context: dict[str, Any] | None = None,
    ) -> bool:
        """Expand +X/+X only for non-local weapon-context effects."""
        if target_domain != TargetDomain.COMBAT:
            return False
        if modifier.target_key != WEAPON_MANEUVER_DAMAGE or target_key not in {MELEE_MANEUVERS, WEAPON_DAMAGE}:
            return False
        if str(modifier.source_type or "") in {SOURCE_ITEM_RUNE, "item", "characteritem"}:
            return False
        context = context or {}
        return bool(
            context.get("weapon_ids")
            or context.get("weapon_types")
            or context.get("weapon_skill_slugs")
            or context.get("weapon_categories")
        )

    def _modifier_matches_item_context(
        self,
        modifier: BaseModifier,
        *,
        target_domain: str,
        context: dict[str, Any] | None,
    ) -> bool:
        """Keep concrete item combat effects out of global combat totals."""
        source_type = str(modifier.source_type or "")
        if target_domain == TargetDomain.COMBAT:
            if modifier.target_key == RELOAD_TIME:
                return True
            if modifier.target_key == WEAPON_RELOAD_TIME:
                source = (
                    modifier.source_id if source_type == "characteritem"
                    else modifier.metadata.get("character_item_id")
                )
                expected = self._coerce_source_id(source)
                actual = (context or {}).get("character_item_id")
                return expected is not None and (
                    self._coerce_source_id(actual) == expected
                )
        if target_domain == TargetDomain.WEAPON_RANGE and source_type == "item":
            return True
        if (
            target_domain not in {TargetDomain.COMBAT, TargetDomain.WEAPON_RANGE}
            or source_type not in {"characteritem", "item"}
        ):
            return True
        if source_type == "item":
            metadata_character_item_id = (modifier.metadata or {}).get("character_item_id")
            if metadata_character_item_id is None:
                return True
            expected_item_id = self._coerce_source_id(metadata_character_item_id)
        else:
            expected_item_id = self._coerce_source_id(modifier.source_id)
        if expected_item_id is None:
            return False
        actual_item_id = self._coerce_source_id((context or {}).get("character_item_id"))
        return actual_item_id == expected_item_id

    @staticmethod
    def _normalize_condition_text(value: object) -> str:
        """Normalize a player-facing free-text restriction for stable matching."""
        return " ".join(str(value or "").split()).casefold()

    def _modifier_matches_condition_text(
        self,
        modifier: BaseModifier,
        context: dict[str, Any] | None,
    ) -> bool:
        """Apply free-text restrictions only in their explicit sheet context."""
        expected = self._normalize_condition_text(modifier.metadata.get("condition_text"))
        if not expected:
            return True
        actual = self._normalize_condition_text((context or {}).get("condition_text"))
        return bool(actual) and actual == expected

    def _modifier_matches_race_condition(
        self, modifier: BaseModifier, context=None,
    ) -> bool:
        """Return whether the current character satisfies an optional race condition."""
        expected_race_ids = modifier.metadata.get("condition_race_ids") or ()
        if not expected_race_ids:
            return True
        if self.character_engine is None:
            return (context or {}).get("race_id") in expected_race_ids
        character_race_id = self.character_engine.character.race_id
        if character_race_id is None:
            return False
        return int(character_race_id) in {int(race_id) for race_id in expected_race_ids}

    def _modifier_matches_school_condition(
        self, modifier: BaseModifier, context=None,
    ) -> bool:
        """Return whether the current character satisfies an optional school condition."""
        expected_school_ids = modifier.metadata.get("condition_school_ids") or ()

        if not expected_school_ids:
            return True

        if self.character_engine is None:
            selected = set((context or {}).get("school_ids", ()))
            return bool(selected.intersection(expected_school_ids))

        character_school_ids = {
            int(school_id)
            for school_id in self.character_engine._school_entries.keys()
        }

        expected_school_ids = {
            int(school_id)
            for school_id in expected_school_ids
        }

        return bool(character_school_ids.intersection(expected_school_ids))

    def _migrated_choice_skill_modifier_total(
        self,
        skill_id: int,
        context: dict[str, Any] | None = None,
        *,
        specification: str | None = None,
    ) -> int:
        """Resolve choice-bound skill modifiers from migrated typed modifiers."""
        return sum(
            int(entry["resolved_value"] or 0)
            for entry in self.explain_choice_skill_modifiers(
                skill_id, context=context, specification=specification,
            )
        )

    def explain_choice_skill_modifiers(
        self,
        skill_id: int,
        context: dict[str, Any] | None = None,
        *,
        specification: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return the sources used to resolve choice-bound skill modifiers."""
        if self.character_engine is None:
            return []

        rows: list[dict[str, Any]] = []
        for modifier in self.collect_active_modifiers(context=context):
            if modifier.target_domain != TargetDomain.SKILL:
                continue
            choice_binding = modifier.metadata.get("choice_binding")
            if not choice_binding:
                continue

            if choice_binding["kind"] == "technique_choice_definition":
                choices = self.character_engine._technique_choices_by_definition_id.get(choice_binding["id"], [])
            else:
                choices = self.character_engine._race_choices_by_definition_id.get(choice_binding["id"], [])

            if any(
                choice.selected_skill_id == skill_id
                and (
                    not choice.selected_specification
                    or self._normalize_skill_specification(
                        choice.selected_specification,
                    ) == self._normalize_skill_specification(specification)
                )
                and self._choice_skill_modifier_matches_specification(
                    modifier,
                    specification=specification,
                )
                for choice in choices
            ):
                rows.append({
                    "source_type": modifier.source_type,
                    "source_id": modifier.source_id,
                    "resolved_value": self._resolve_numeric_modifier(modifier),
                    "notes": modifier.notes,
                })
        return rows

    def _modifier_matches_skill_specification(
        self,
        modifier: BaseModifier,
        *,
        target_domain: str,
        specification: str | None,
    ) -> bool:
        """Return whether a direct skill modifier applies to the current skill specification."""
        if target_domain not in {TargetDomain.SKILL, TargetDomain.SKILL_RANK, TargetDomain.SKILL_RANK_CAP}:
            return True
        expected = self._expected_skill_specification(modifier)
        if expected is None:
            return True
        return self._normalize_skill_specification(specification) == expected

    def _choice_skill_modifier_matches_specification(
        self,
        modifier: BaseModifier,
        *,
        specification: str | None,
    ) -> bool:
        """Return whether a choice-bound skill modifier applies to the current skill specification."""
        expected = self._expected_skill_specification(modifier)
        if expected is None:
            return True
        return self._normalize_skill_specification(specification) == expected

    def _expected_skill_specification(self, modifier: BaseModifier) -> str | None:
        """Resolve the optional skill specification gate for a choice-bound modifier."""
        metadata = modifier.metadata or {}
        fixed_specification = metadata.get("skill_specification")
        if fixed_specification not in (None, ""):
            return self._normalize_skill_specification(fixed_specification)

        source = str(metadata.get("skill_specification_source") or "").strip()
        if source != "technique_specification":
            return None

        source_id = self._coerce_source_id(modifier.source_id)
        if source_id is None or self.character_engine is None:
            return None
        learned_technique = self.character_engine._learned_techniques_by_id.get(source_id)
        if learned_technique is None:
            return None
        normalized = self._normalize_skill_specification(learned_technique.specification_value)
        return normalized or None

    def _normalize_skill_specification(self, value: Any) -> str:
        """Normalize skill specification text for exact matching."""
        text = " ".join(str(value or "").strip().split())
        return "" if text == "*" else text.casefold()

    def _display_skill_specification(self, modifier: BaseModifier) -> str:
        """Return the configured skill specification with original display casing when available."""
        metadata = modifier.metadata or {}
        fixed_specification = metadata.get("skill_specification")
        if fixed_specification not in (None, ""):
            return " ".join(str(fixed_specification or "").strip().split())

        source_id = self._coerce_source_id(modifier.source_id)
        if source_id is None or self.character_engine is None:
            return ""
        learned_technique = self.character_engine._learned_techniques_by_id.get(source_id)
        if learned_technique is None:
            return ""
        return " ".join(str(learned_technique.specification_value or "").strip().split())

    def _modifier_source_is_active(
        self,
        modifier: BaseModifier,
        learned_stack: set[int],
        available_stack: set[int],
    ) -> bool:
        """Check whether one typed modifier source currently contributes effects."""
        if self.character_engine is None:
            return True

        source_type = str(modifier.source_type or "").lower()
        source_id = self._coerce_source_id(modifier.source_id)

        if source_type == "race":
            return source_id is not None and self.character_engine.character.race_id == source_id
        if source_type == "school":
            return source_id is not None and self.character_engine.school_level(source_id) > 0
        if source_type == "trait":
            if modifier.metadata.get("character_trait_id"):
                entries = self.character_engine.character.charactertrait_set
                return entries.filter(
                    pk=modifier.metadata["character_trait_id"],
                ).exists()
            return source_id is not None and source_id in self.character_engine._trait_levels
        if source_type == SOURCE_ITEM_RUNE:
            return source_id is not None and any(
                item_rune.id == source_id for item_rune in
                self.character_engine._active_item_runes_for_semantic_effects
            )
        if source_type == "rune":
            return source_id is not None and self.character_engine.is_rune_equipped(source_id)
        if source_type != "technique" or source_id is None:
            return True

        technique = self.character_engine._coerce_technique(source_id)
        if technique.id in self.character_engine._race_technique_ids:
            return (
                self.character_engine._technique_effect_is_computed(technique)
                and self.character_engine._is_technique_choice_complete(technique)
                and technique.technique_type == technique.TechniqueType.PASSIVE
            )

        if (
            not self.character_engine._technique_effect_is_computed(technique)
            or not self.character_engine._is_technique_choice_complete(technique)
            or technique.technique_type != technique.TechniqueType.PASSIVE
        ):
            return False
        available = self.character_engine._is_technique_available(technique, learned_stack, available_stack)
        if not available:
            return False
        if self.character_engine._is_technique_explicitly_learned(technique):
            return True
        return self.character_engine._is_automatic_technique_learned(
            technique,
            learned_stack,
            available_stack,
            available=available,
        )

    def _modifier_school_gate_is_open(self, modifier: BaseModifier) -> bool:
        """Check optional minimum school-level gating for one typed modifier."""
        if self.character_engine is None:
            return True
        min_school_level = modifier.scaling.get("min_school_level")
        if min_school_level in (None, ""):
            return True
        gate_school_id = self._modifier_gate_school_id(modifier)
        if gate_school_id is None:
            return False
        if modifier.source_type == "technique":
            step = self.character_engine._career_steps_by_technique.get(
                int(modifier.source_id)
            )
            if step:
                return self.character_engine.career_path_level(
                    step.path
                ) >= int(min_school_level)
        return self.character_engine.school_level(gate_school_id) >= int(
            min_school_level
        )

    def _expand_choice_bound_modifiers(self, modifiers: list[BaseModifier]) -> list[BaseModifier]:
        """Expand choice-bound modifiers into concrete target-key instances."""
        expanded: list[BaseModifier] = []
        for modifier in modifiers:
            bound_targets = self._resolve_choice_bound_targets(modifier)
            if not bound_targets:
                expanded.append(modifier)
                continue
            for target_domain, target_key in bound_targets:
                expanded.append(
                    replace(
                        modifier,
                        target_domain=target_domain,
                        target_key=target_key,
                    )
                )
        return expanded

    def _resolve_choice_bound_targets(self, modifier: BaseModifier) -> list[tuple[str, str]]:
        """Resolve concrete targets for one choice-bound modifier, if any."""
        if self.character_engine is None:
            return []
        choice_binding = modifier.metadata.get("choice_binding") or {}
        if choice_binding.get("kind") != "trait_choice_definition":
            return []
        choices = self.character_engine._trait_choices_by_definition_id.get(int(choice_binding["id"]), [])
        resolved_targets: list[tuple[str, str]] = []
        for choice in choices:
            instance_id = modifier.metadata.get("character_trait_id")
            if instance_id and choice.character_trait_id != instance_id:
                continue
            target = choice.resolved_modifier_target()
            if target is None:
                continue
            if target[0] == TargetDomain.PROFICIENCY_GROUP:
                resolved_targets.extend(self._expand_proficiency_group_target(target[1]))
                continue
            if target[0] == TargetDomain.ATTRIBUTE and modifier.target_domain == TargetDomain.ATTRIBUTE_CAP:
                resolved_targets.append((TargetDomain.ATTRIBUTE_CAP, target[1]))
                continue
            resolved_targets.append(target)
        # A collective language target already includes every non-native
        # language, including languages learned after this choice was stored.
        language_group = (
            TargetDomain.LANGUAGE, PROFICIENCY_GROUP_FOREIGN_LANGUAGES,
        )
        if language_group in resolved_targets:
            native_slugs = {
                slug for slug, entry in (
                    self.character_engine._languages_map.items()
                )
                if entry.is_mother_tongue
            }
            resolved_targets = [
                target for target in resolved_targets
                if target[0] != TargetDomain.LANGUAGE
                or target[1] == PROFICIENCY_GROUP_FOREIGN_LANGUAGES
                or target[1] in native_slugs
            ]
        category_keys = {
            key for domain, key in resolved_targets
            if domain == TargetDomain.SKILL_CATEGORY
        }
        if category_keys:
            skills = self.character_engine._skill_definitions_by_slug
            resolved_targets = [
                target for target in resolved_targets
                if target[0] != TargetDomain.SKILL
                or target[1] not in skills
                or skills[target[1]].category.slug not in category_keys
            ]
        return list(dict.fromkeys(resolved_targets))

    def _expand_proficiency_group_target(self, group_key: str) -> list[tuple[str, str]]:
        """Map one proficiency-group key to concrete central modifier targets."""
        if group_key == PROFICIENCY_GROUP_FOREIGN_LANGUAGES:
            return [(TargetDomain.LANGUAGE, PROFICIENCY_GROUP_FOREIGN_LANGUAGES)]
        return [(TargetDomain.SKILL_CATEGORY, group_key)]

    def _modifier_gate_school_id(self, modifier: BaseModifier) -> int | None:
        """Resolve which school drives school-level scaling or gating."""
        if self.character_engine is None:
            return None
        scale_school_id = modifier.scaling.get("scale_school_id")
        if scale_school_id:
            return int(scale_school_id)

        source_type = str(modifier.source_type or "").lower()
        source_id = self._coerce_source_id(modifier.source_id)
        if source_type == "school":
            return source_id
        if source_type == "technique" and source_id is not None:
            return self.character_engine._coerce_technique(source_id).school_id
        return None

    def _resolve_scale_value(self, modifier: BaseModifier, scale_source: str | None) -> int | None:
        """Resolve the raw numeric input used for scaled typed modifier math."""
        if not scale_source:
            return None
        if (scale_source == "trait_level"
                and "_effective_trait_level" in modifier.scaling):
            return modifier.scaling["_effective_trait_level"]
        if scale_source == "vampire_trait_rank":
            return int(modifier.scaling.get("_vampire_trait_rank") or 0)
        if scale_source == "vampire_age_cycle":
            return int(modifier.scaling.get("_vampire_age_cycle") or 0)
        if scale_source == "item_invested_cp":
            return int(modifier.metadata.get("item_invested_cp") or 0)
        if scale_source == "trait_level" and self.character_engine is None:
            return self.trait_levels_by_slug.get(str(modifier.source_id or ""))
        if self.character_engine is None:
            return None
        if scale_source == "school_level":
            if modifier.source_type == "technique":
                step = self.character_engine._career_steps_by_technique.get(
                    int(modifier.source_id)
                )
                if step:
                    return self.character_engine.career_path_level(step.path)
            gate_school_id = self._modifier_gate_school_id(modifier)
            if not gate_school_id:
                return None
            # A school bonus scales from purchased ranks to avoid self-scaling.
            level_resolver = (
                self.character_engine.school_level
                if modifier.target_domain == TargetDomain.SCHOOL_LEVEL
                else self.character_engine.effective_school_level
            )
            exact_level = level_resolver(gate_school_id)
            if exact_level:
                return exact_level
            gate_school = getattr(
                self.character_engine._coerce_technique(modifier.source_id),
                "school",
                None
                ) if str(modifier.source_type or "").lower() == "technique" else None
            if gate_school is None and gate_school_id:
                from charsheet.models import School

                gate_school = School.objects.filter(pk=gate_school_id).first()
            gate_school_name = str(getattr(gate_school, "name", "") or "").casefold()
            if not gate_school_name:
                return exact_level
            matching_levels = [
                int(entry.level or 0)
                for entry in self.character_engine._school_entries.values()
                if str(entry.school.name or "").casefold() == gate_school_name
            ]
            return max(matching_levels, default=exact_level)
        if scale_source == "fame_total":
            return self.character_engine.fame_total()
        if scale_source == "trait_level":
            source_id = self._coerce_source_id(modifier.source_id)
            if source_id is not None:
                return self.character_engine._trait_levels.get(source_id)
            return self.character_engine._trait_levels_by_slug.get(str(modifier.source_id or ""))
        if scale_source == RUNE_CRAFTER_LEVEL:
            item_rune_id = self._coerce_source_id(modifier.source_id)
            if item_rune_id is None:
                return None
            for item_rune in (
                self.character_engine._active_item_runes_for_semantic_effects
            ):
                if int(item_rune.id) == item_rune_id:
                    return int(item_rune.crafter_level)
            return None
        if scale_source == "skill_level":
            skill_id = modifier.scaling.get("scale_skill_id")
            if not skill_id:
                return None
            scale_skill = self.character_engine.skills().get(self._scale_skill_slug(int(skill_id)))
            return int(scale_skill["level"]) if scale_skill else 0
        if scale_source == "skill_total":
            skill_id = modifier.scaling.get("scale_skill_id")
            if not skill_id:
                return None
            return self.character_engine.skill_total(self._scale_skill_slug(int(skill_id)))
        return None

    def _scale_skill_slug(self, skill_id: int) -> str:
        """Resolve a skill slug from a persisted skill id."""
        if self.character_engine is None:
            return ""
        for slug, info in self.character_engine.skills().items():
            if int(info["skill_id"]) == int(skill_id):
                return slug
        return str(Skill.objects.only("slug").get(pk=int(skill_id)).slug)

    def _coerce_numeric(self, value: Any, *, default: int | float | None = None) -> int | float | None:
        """Convert supported values into a numeric payload."""
        if value is None or value == "":
            return default
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return value
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def _coerce_source_id(self, value: Any) -> int | None:
        """Normalize a source id into an integer when possible."""
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
