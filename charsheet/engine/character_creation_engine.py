"""Rules engine for validating and materializing character creation drafts."""

from __future__ import annotations

from dataclasses import replace
from functools import cached_property

from django.apps import apps
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import transaction
from django.db.models import Q

from charsheet.modifiers import CharacterBuildValidator, TraitBuildRule
from charsheet.modifiers.definitions import TargetDomain
from charsheet.modifiers.engine import ModifierEngine
from charsheet.modifiers.registry import build_trait_semantic_modifiers
from charsheet.learning_progression import (
    weapon_mastery_weapon_type_definitions,
)
from charsheet.engine.item_engine import ItemEngine
from charsheet.engine.vampire_engine import VampireRules
from charsheet.models import (
    Attribute,
    Character,
    CharacterAttribute,
    CharacterTraitChoice,
    CharacterCreationDraft,
    CharacterDivineEntity,
    CharacterItem,
    CharacterStartingItemGrant,
    CharacterLanguage,
    CharacterLesson,
    CharacterSchool,
    CharacterSkill,
    CharacterTrait,
    CharacterVampirePower,
    CharacterVampireTrait,
    CharacterWeaponMastery,
    CharacterWeaponMasteryArcana,
    Country,
    Language,
    Lesson,
    Rune,
    School,
    SchoolSemanticEffect,
    RaceSemanticEffect,
    Skill,
    Technique,
    TraitChoiceDefinition,
    Trait,
    StartingItemGrant,
    VampirePower,
    VampireTrait,
    VampireTraitSemanticEffect,
    WeaponType,
)
from charsheet.religion_rules import divine_entities_for_school
from charsheet.lesson_rules import (
    LessonRequirementContext,
    lesson_queryset,
    missing_requirement_labels,
)
from charsheet.constants import (
    ATTR_INT,
    ATTR_ST,
    VAMPIRE_STRENGTH_OVER_RACE_MAXIMUM,
    VAMPIRE_ANCHOR_TRAIT_SLUG,
    LANGUAGE_LITERACY_MIN_LEVEL,
    RESOURCE_KEY_CHOICES,
    is_allowed_trait_attribute_choice,
)


class CharacterCreationEngine:
    """
    Rules engine for validating and materializing character creation drafts.
    """

    FREE_LOCAL_KNOWLEDGE_SKILL_SLUG = "knw_local_knowledge"
    FREE_LOCAL_KNOWLEDGE_LEVEL = 5
    BASE_STARTING_FUNDS = 2000  # KM, the wallet's internal unit.
    STARTING_EXPERIENCE_LEVELS = (
        (0, "Angehender Held"),
        (25, "Weitgereist"),
        (50, "Erfahrener Held"),
        (75, "Berühmter Held"),
        (150, "Legende"),
    )

    def __init__(self, draft: CharacterCreationDraft):
        self.draft = draft
        self.race = draft.race
        self.state = draft.state or {}

    def get_phase(self, phase: str) -> dict:
        """Return one phase payload from the persisted draft state."""
        return self.state.get(phase, {}) or {}

    @classmethod
    def resolve_starting_experience(cls, value: object) -> int:
        """Return a supported GRW starting EP value, otherwise zero."""
        resolved = cls._to_int(value, 0)
        valid_values = {
            points for points, _label in cls.STARTING_EXPERIENCE_LEVELS
        }
        return resolved if resolved in valid_values else 0

    @property
    def gender(self):
        return (self.state.get("meta") or {}).get("gender") or ""

    def starting_experience(self) -> int:
        meta = self.state.get("meta", {}) or {}
        return self.resolve_starting_experience(
            meta.get("starting_experience")
        )

    @staticmethod
    def _to_int(value: object, default: int = 0) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    # Phase 1
    def phase_1_attributes(self) -> dict[str, int]:
        attrs = self.get_phase("phase_1").get("attributes", {}) or {}
        return {str(k): max(0, self._to_int(v, 0)) for k, v in attrs.items()}

    def calc_attribute_cost(self, target_level: int, max_value: int) -> int:
        threshold = max_value - 2
        if target_level <= threshold:
            return target_level
        cost = threshold
        for _ in range(threshold + 1, target_level + 1):
            cost += 2
        return cost

    def attribute_min_max_limits(self) -> dict[str, dict[str, int]]:
        return {
            limit.attribute.short_name: {
                "min": int(limit.min_value),
                "max": int(limit.max_value)
                + self.creation_attribute_cap_bonus(
                    limit.attribute.short_name
                ),
                "original_max": int(limit.max_value),
            }
            for limit in self.race.raceattributelimit_set.select_related(
                "attribute"
            )
        }

    def _normalize_trait_choices(
        self, phase_key: str
    ) -> dict[str, dict[int, list[str]]]:
        """
        Return normalized draft-time trait choice selections keyed by trait
        slug and definition id.
        """
        raw_choices = self.get_phase(phase_key).get("trait_choices", {}) or {}
        normalized: dict[str, dict[int, list[str]]] = {}
        for trait_slug, payload in raw_choices.items():
            definition_map: dict[int, list[str]] = {}
            for raw_definition_id, raw_values in (payload or {}).items():
                definition_id = self._to_int(raw_definition_id, 0)
                if definition_id <= 0:
                    continue
                if isinstance(raw_values, (list, tuple)):
                    values = [
                        str(value).strip()
                        for value in raw_values
                        if str(value).strip()
                    ]
                else:
                    single_value = str(raw_values or "").strip()
                    values = [single_value] if single_value else []
                if values:
                    definition_map[definition_id] = values
            if definition_map:
                normalized[str(trait_slug)] = definition_map
        return normalized

    def phase_3_trait_choices(self) -> dict[str, dict[int, list[str]]]:
        """
        Return normalized draft-time trait choices for selected phase-3
        disadvantages.
        """
        return self._normalize_trait_choices("phase_3")

    def phase_4_trait_choices(self) -> dict[str, dict[int, list[str]]]:
        """
        Return normalized draft-time trait choices for selected phase-4
        advantages.
        """
        return self._normalize_trait_choices("phase_4")

    def _relevant_choice_definitions(
        self, trait: Trait, level: int
    ) -> list[TraitChoiceDefinition]:
        """
        Return the ordered trait choice definitions relevant for the selected
        rank.
        """
        definitions = list(
            trait.choice_definitions.filter(is_active=True).order_by(
                "sort_order", "id"
            )
        )
        if level < trait.min_level:
            return []
        if len(definitions) > level:
            ranked_definitions = [
                definition for definition in definitions
                if definition.target_kind != "entity"
            ][:level]
            return [
                definition for definition in definitions
                if definition.target_kind == "entity"
                or definition in ranked_definitions
            ]
        return definitions

    def vampire_semantic_flag(self, target_key: str) -> bool:
        """
        Resolve character-scoped vampire flags selected in the creation draft.
        """
        if not self.has_vampire_anchor():
            return False
        config = self.phase_4_vampire()
        trait_definitions = list(
            VampireTrait.objects.filter(
                slug__in=config["traits"].keys()
            ).prefetch_related("semantic_effects")
        )
        power_definitions = list(
            VampirePower.objects.filter(
                slug__in=config["powers"].keys()
            ).prefetch_related("semantic_effects")
        )
        effects = [
            effect
            for definition in trait_definitions
            for effect in definition.semantic_effects.all()
        ]
        for definition in power_definitions:
            without_weakness = bool(
                config["powers"]
                .get(definition.slug, {})
                .get("without_weakness")
            )
            effects.extend(
                effect
                for effect in definition.semantic_effects.all()
                if effect.power_component
                != VampireTraitSemanticEffect.PowerComponent.WEAKNESS
                or not without_weakness
            )
        enabled = False
        for effect in sorted(
            effects, key=lambda row: (int(row.priority), int(row.id or 0))
        ):
            if (
                not effect.active_flag
                or effect.application_scope not in {"character", "both"}
                or effect.target_domain != "rule_flag"
                or effect.target_key != target_key
            ):
                continue
            enabled = effect.operator != "unset_flag" and bool(
                effect._coerce_scalar(effect.value)
            )
        return enabled

    def creation_attribute_cap_bonus(self, attribute_slug: str) -> int:
        """
        Resolve draft-time maximum-attribute modifiers from selected phase-4
        advantages.
        """
        total = (
            int(self.phase_4_vampire()["age_cycle"])
            if (
                attribute_slug == ATTR_ST
                and self.vampire_semantic_flag(
                    VAMPIRE_STRENGTH_OVER_RACE_MAXIMUM
                )
            )
            else 0
        )
        advantages = self.phase_4_advantages()
        modifiers = [
            modifier for modifier in self._creation_trait_semantic_modifiers()
            if modifier.source_id in advantages
        ]
        resolver = ModifierEngine(modifiers=modifiers)
        total += resolver.resolve_numeric_total(
            TargetDomain.ATTRIBUTE_CAP, attribute_slug,
            context={
                "during_character_creation": True,
                "race_id": self.race.pk,
                "school_ids": [self._to_int(key)
                               for key in self.phase_4_schools()],
            },
        )
        return int(total)

    def vampire_disallowed_school_ids(self) -> set[int]:
        if not self.has_vampire_anchor():
            return set()
        config = self.phase_4_vampire()
        trait_definitions = list(
            VampireTrait.objects.filter(
                slug__in=config["traits"].keys()
            ).prefetch_related("semantic_effects__target_schools")
        )
        power_definitions = list(
            VampirePower.objects.filter(
                slug__in=config["powers"].keys()
            ).prefetch_related("semantic_effects__target_schools")
        )
        blocked: set[int] = set()
        effect_groups = [
            (definition.semantic_effects.all(), True)
            for definition in trait_definitions
        ]
        effect_groups.extend(
            (
                definition.semantic_effects.all(),
                not bool(
                    config["powers"]
                    .get(definition.slug, {})
                    .get("without_weakness")
                ),
            )
            for definition in power_definitions
        )
        for effects, weakness_is_active in effect_groups:
            for effect in effects:
                if (
                    effect.active_flag
                    and (
                        effect.power_component
                        != VampireTraitSemanticEffect.PowerComponent.WEAKNESS
                        or weakness_is_active
                    )
                    and effect.application_scope in {"character", "both"}
                    and effect.target_domain == "metadata"
                    and effect.target_key == "disallow_schools"
                ):
                    blocked.update(
                        effect.target_schools.values_list("id", flat=True)
                    )
        return blocked

    @staticmethod
    def _draft_trait_choice(definition, value):
        payload = {"definition": definition}
        if definition.uses_target_options:
            payload.update(definition.target_selection_payload(value))
        elif definition.target_kind == "entity":
            payload.update(definition.entity_selection_payload(value))
        elif definition.target_kind == "attribute":
            payload["selected_attribute"] = Attribute.objects.get(
                short_name=value,
            )
        else:
            payload[f"selected_{definition.target_kind}"] = value
        return CharacterTraitChoice(**payload)

    def _trait_choices_are_valid(
        self, phase_key: str, trait_type: str
    ) -> bool:
        """
        Validate required draft-time attribute choices for selected traits in
        one phase.
        """
        selected_traits = (
            self.phase_3_disadvantages()
            if phase_key == "phase_3"
            else self.phase_4_advantages()
        )
        choice_map = (
            self.phase_3_trait_choices()
            if phase_key == "phase_3"
            else self.phase_4_trait_choices()
        )
        used_targets = {}
        for slug, level in selected_traits.items():
            trait = Trait.objects.filter(
                slug=slug.split(":instance:", 1)[0], trait_type=trait_type
            ).first()
            if trait is None:
                return False
            if slug != trait.slug and not trait.repeatable:
                return False
            selected = choice_map.get(slug, {})
            for definition in self._relevant_choice_definitions(trait, level):
                for value in selected.get(definition.pk, []):
                    try:
                        choice = self._draft_trait_choice(definition, value)
                        maximum = choice.maximum_trait_level
                        if maximum is not None and level > maximum:
                            return False
                        target = choice.target_identity
                        previous = used_targets.setdefault(trait.pk, {})
                        if (not trait.allow_repeated_choice_targets
                                and target in previous
                                and previous[target] != slug):
                            return False
                        previous[target] = slug
                    except (ValidationError, ValueError, ObjectDoesNotExist):
                        return False
            for definition in self._relevant_choice_definitions(trait, level):
                if definition.uses_target_options:
                    values = selected.get(definition.id, [])
                    if (
                        len(values) > definition.max_choices
                        or len(values) != len(set(values))
                        or (definition.is_required
                            and len(values) < definition.min_choices)
                    ):
                        return False
                    targets = set()
                    for value in values:
                        try:
                            payload = definition.target_selection_payload(
                                value,
                            )
                            choice = CharacterTraitChoice(**payload)
                            target = choice.resolved_modifier_target()
                            if target and target[0] == "proficiency_group":
                                target = (
                                    "language"
                                    if target[1] == "foreign_languages"
                                    else "skill_category", target[1],
                                )
                            if target in targets:
                                return False
                            targets.add(target)
                        except ValidationError:
                            return False
                    continue
                if definition.target_kind not in {
                    "attribute", "resource", "entity",
                }:
                    continue
                values = selected.get(definition.id, [])
                if definition.target_kind == "entity" and (
                    len(values) > definition.max_choices
                    or len(values) != len(set(values))
                ):
                    return False
                if definition.is_required and len(values) < int(
                    definition.min_choices
                ):
                    return False
                for value in values:
                    if definition.target_kind == "entity":
                        try:
                            definition.entity_selection_payload(value)
                        except ValidationError:
                            return False
                    if (
                        definition.target_kind
                        == TraitChoiceDefinition.TargetKind.ATTRIBUTE
                    ):
                        if not Attribute.objects.filter(
                            short_name=value
                        ).exists():
                            return False
                        if not is_allowed_trait_attribute_choice(
                            trait.slug, value
                        ):
                            return False
                    elif (
                        definition.target_kind
                        == TraitChoiceDefinition.TargetKind.RESOURCE
                    ):
                        valid_resources = {
                            choice for choice, _label in RESOURCE_KEY_CHOICES
                        }
                        if value not in valid_resources:
                            return False
        return True

    def _phase_3_trait_choices_are_valid(self) -> bool:
        return self._trait_choices_are_valid("phase_3", Trait.TraitType.DIS)

    def _phase_4_trait_choices_are_valid(self) -> bool:
        return self._trait_choices_are_valid("phase_4", Trait.TraitType.ADV)

    def _legendary_and_pitiful_attributes_conflict(self) -> bool:
        """
        Block selecting the same attribute for legendary and pitiful attribute
        traits.
        """
        pitiful_choices = self.phase_3_trait_choices().get(
            "dis_pitiful_attribute", {}
        )
        legendary_choices = self.phase_4_trait_choices().get(
            "adv_legendary_attribute", {}
        )
        if not pitiful_choices or not legendary_choices:
            return False
        pitiful_values = {
            value
            for values in pitiful_choices.values()
            for value in values
            if value
        }
        legendary_values = {
            value
            for values in legendary_choices.values()
            for value in values
            if value
        }
        return bool(pitiful_values & legendary_values)

    def _pitiful_attribute_choices_are_valid(self) -> bool:
        """Validate the special creation rules for Erbaermliche Eigenschaft."""
        pitiful_level = self.phase_3_disadvantages().get(
            "dis_pitiful_attribute", 0
        )
        if pitiful_level <= 0:
            return True
        race_limits = {
            limit.attribute.short_name: int(limit.min_value)
            for limit in self.race.raceattributelimit_set.select_related(
                "attribute"
            )
        }
        base_attributes = self.phase_1_attributes()
        relevant_choices = self.phase_3_trait_choices().get(
            "dis_pitiful_attribute", {}
        )
        selected_attributes: list[str] = []
        for values in relevant_choices.values():
            for value in values:
                if value:
                    selected_attributes.append(str(value))
        if len(selected_attributes) != pitiful_level:
            return False
        if len(set(selected_attributes)) != len(selected_attributes):
            return False
        for attribute_slug in selected_attributes:
            race_min = race_limits.get(attribute_slug)
            base_value = base_attributes.get(attribute_slug)
            if race_min is None or base_value is None:
                return False
            if base_value != race_min:
                return False
            if base_value - 1 <= 0:
                return False
        return True

    def _fame_resource_choice_is_valid(self) -> bool:
        """Require exactly one fame path choice for the Ruhm advantage."""
        fame_level = self.phase_4_advantages().get("adv_fame", 0)
        if fame_level <= 0:
            return True
        selected_choices = self.phase_4_trait_choices().get("adv_fame", {})
        selected_values = [
            value
            for values in selected_choices.values()
            for value in values
            if value
        ]
        return len(selected_values) == 1

    def _has_cross_type_trait_exclusion(self) -> bool:
        """
        Return whether selected advantages and disadvantages exclude each
        other.
        """
        selected_advantages = {
            slug.split(":instance:", 1)[0]
            for slug, level in self.phase_4_advantages().items()
        }
        selected_disadvantages = {
            slug.split(":instance:", 1)[0]
            for slug, level in self.phase_3_disadvantages().items()
        }
        if not selected_advantages or not selected_disadvantages:
            return False
        selected_slugs = selected_advantages | selected_disadvantages
        trait_rows = Trait.objects.filter(
            slug__in=selected_slugs
        ).prefetch_related(
            "exclusions__excluded_trait",
            "excluded_by__trait",
        )
        for trait in trait_rows:
            opposing_selection = (
                selected_disadvantages
                if trait.trait_type == Trait.TraitType.ADV
                else selected_advantages
            )
            excluded_slugs = {
                relation.excluded_trait.slug
                for relation in trait.exclusions.all()
            }
            excluded_slugs.update(
                relation.trait.slug for relation in trait.excluded_by.all()
            )
            if excluded_slugs & opposing_selection:
                return True
        return False

    def is_phase_1_attribute_in_range(self) -> bool:
        attrs = self.phase_1_attributes()
        limits = self.attribute_min_max_limits()
        if not attrs:
            return False
        for short_name, value in attrs.items():
            if short_name not in limits:
                return False
            if (
                value < limits[short_name]["min"]
                or value > limits[short_name]["original_max"]
            ):
                return False
        return True

    def sum_phase_1_attribute_costs(self) -> int:
        attrs = self.phase_1_attributes()
        limits = self.attribute_min_max_limits()
        return sum(
            self.calc_attribute_cost(value, limits[name]["original_max"])
            for name, value in attrs.items()
            if name in limits
        )

    def validate_phase_1(self) -> bool:
        return self.is_phase_1_attribute_in_range() and (
            self.sum_phase_1_attribute_costs() <= self.race.phase_1_points
        )

    # Phase 2
    def phase_2_free_skills(self) -> dict[str, int]:
        """
        Return free phase-2 base skills that do not consume creation points.
        """
        return {
            self.FREE_LOCAL_KNOWLEDGE_SKILL_SLUG: (
                self.FREE_LOCAL_KNOWLEDGE_LEVEL
            ),
        }

    def phase_2_skills(self) -> dict[str, int]:
        normalized: dict[str, int] = {}
        for entry in self.phase_2_skill_entries(include_free=False):
            slug = str(entry["slug"])
            normalized[slug] = max(
                normalized.get(slug, 0), int(entry["level"])
            )
        for slug, free_level in self.phase_2_free_skills().items():
            normalized[slug] = max(free_level, normalized.get(slug, 0))
        return normalized

    def phase_2_skill_entries(
        self, *, include_free: bool = True
    ) -> list[dict[str, object]]:
        """
        Return normalized phase-2 skill rows, including separate
        specifications.
        """
        raw_skills = self.get_phase("phase_2").get("skills", {}) or {}
        entries: list[dict[str, object]] = []
        if isinstance(raw_skills, list):
            for raw_entry in raw_skills:
                if not isinstance(raw_entry, dict):
                    continue
                slug = str(raw_entry.get("slug") or "").strip()
                level = max(0, self._to_int(raw_entry.get("level"), 0))
                if slug and level > 0:
                    entries.append(
                        {
                            "slug": slug,
                            "level": level,
                            "specification": " ".join(
                                str(
                                    raw_entry.get("specification") or ""
                                ).split()
                            ),
                        }
                    )
        else:
            for slug, level in raw_skills.items():
                normalized_level = max(0, self._to_int(level, 0))
                if normalized_level > 0:
                    entries.append(
                        {
                            "slug": str(slug),
                            "level": normalized_level,
                            "specification": "",
                        }
                    )

        if include_free:
            country_id = self._to_int(
                (self.state.get("meta", {}) or {}).get("country_of_origin"),
                0,
            )
            country = Country.objects.filter(pk=country_id).first()
            country_of_origin = country.name if country else ""
            existing_keys = {
                (str(entry["slug"]), str(entry.get("specification") or ""))
                for entry in entries
            }
            for slug, free_level in self.phase_2_free_skills().items():
                skill = Skill.objects.filter(slug=slug).first()
                specification = (
                    country_of_origin
                    if skill
                    and skill.requires_specification
                    and country_of_origin
                    else ""
                )
                if (
                    skill
                    and skill.requires_specification
                    and not specification
                ):
                    specification = "*"
                key = (str(slug), specification)
                if key not in existing_keys:
                    entries.append(
                        {
                            "slug": str(slug),
                            "level": int(free_level),
                            "specification": specification,
                        }
                    )
                else:
                    for entry in entries:
                        if (
                            str(entry["slug"]),
                            str(entry.get("specification") or ""),
                        ) == key:
                            entry["level"] = max(
                                int(entry["level"]), int(free_level)
                            )
                            break
        return entries

    def calc_skill_cost(self, target_level: int) -> int:
        if target_level <= 5:
            return target_level
        cost = 5
        for _ in range(6, target_level + 1):
            cost += 2
        return cost

    def calc_phase_2_skill_cost(
        self, skill_slug: str, target_level: int
    ) -> int:
        """
        Return the phase-2 purchase cost after subtracting free starting ranks.
        """
        target = max(0, int(target_level))
        free_level = int(self.phase_2_free_skills().get(str(skill_slug), 0))
        return max(
            0, self.calc_skill_cost(target) - self.calc_skill_cost(free_level)
        )

    def sum_phase_2_skill_cost(self) -> int:
        return sum(
            self.calc_phase_2_skill_cost(
                str(entry["slug"]), int(entry["level"])
            )
            for entry in self.phase_2_skill_entries()
        )

    def phase_2_languages(self) -> dict[str, dict]:
        languages = self.get_phase("phase_2").get("languages", {}) or {}
        normalized: dict[str, dict] = {}
        for slug, data in languages.items():
            payload = data or {}
            normalized[str(slug)] = {
                "level": max(0, self._to_int(payload.get("level"), 0)),
                "write": bool(payload.get("write")),
                "mother": bool(payload.get("mother")),
            }
        return normalized

    def calc_language_cost(self, level: int, write: bool, mother: bool) -> int:
        base = 0 if mother else level
        return base + (1 if write else 0)

    @property
    def int_languages_enabled(self) -> bool:
        owner = getattr(self.draft, "owner", None)
        settings = getattr(owner, "settings", None)
        return bool(getattr(settings, "int_bonus_languages_enabled", False))

    def int_language_slots(self, *, phase_four=False) -> int:
        if not self.int_languages_enabled:
            return 0
        intelligence = self.phase_1_attributes().get(ATTR_INT, 0)
        if phase_four:
            intelligence += self.phase_4_attribute_adds().get(ATTR_INT, 0)
        return max(0, intelligence - 5)

    def bonus_languages(self, *, phase_four=False) -> set[str]:
        """Apply remaining slots to new fluent languages in the final phase."""
        slots = self.int_language_slots(phase_four=phase_four)
        if not slots:
            return set()
        base = self.phase_2_languages()
        if phase_four:
            slots -= len(self.bonus_languages())
            candidates = [
                slug for slug, add in self.phase_4_language_adds().items()
                if add >= 3 and not base.get(slug, {}).get("level")
            ]
        else:
            candidates = [
                slug for slug, data in base.items()
                if data["level"] >= 3 and not data["mother"]
            ]
        return set(sorted(candidates)[:slots])

    def sum_phase_2_language_cost(self) -> int:
        total = 0
        for lang in self.phase_2_languages().values():
            total += self.calc_language_cost(
                lang["level"], lang["write"], lang["mother"]
            )
        return total - 3 * len(self.bonus_languages())

    def validate_phase_2(self) -> bool:
        seen_skill_specs: set[tuple[str, str]] = set()
        for entry in self.phase_2_skill_entries():
            slug = str(entry["slug"])
            skill = Skill.objects.filter(slug=slug).first()
            if skill is None:
                return False
            specification = " ".join(
                str(entry.get("specification") or "").split()
            )
            if self.skill_exclusion(
                slug, specification=specification,
            )["learning"]:
                return False
            if skill.requires_specification and not specification:
                return False
            if not skill.requires_specification and specification:
                return False
            if int(entry["level"]) > 10:
                return False
            key = (slug, specification)
            if key in seen_skill_specs:
                return False
            seen_skill_specs.add(key)

        has_mother_tongue = False
        for slug, data in self.phase_2_languages().items():
            language = Language.objects.filter(slug=slug).first()
            if language is None:
                return False
            level = data["level"]
            if level > language.max_level:
                return False
            if data["write"] and level < LANGUAGE_LITERACY_MIN_LEVEL:
                return False
            mother_level = min(3, language.max_level)
            if data["mother"] and level != mother_level:
                return False
            if data["mother"]:
                has_mother_tongue = True
        if not has_mother_tongue:
            return False
        total = (
            self.sum_phase_2_skill_cost() + self.sum_phase_2_language_cost()
        )
        return total <= self.race.phase_2_points

    # Phase 3
    def phase_3_disadvantages(self) -> dict[str, int]:
        disadvantages = (
            self.get_phase("phase_3").get("disadvantages", {}) or {}
        )
        return {
            str(k): max(0, self._to_int(v, 0))
            for k, v in disadvantages.items()
        }

    def phase_3_trait_specifications(self) -> dict[str, dict[str, object]]:
        return self.get_phase("phase_3").get("trait_specifications", {}) or {}

    def calc_disadvantage_cost(self, slug: str, level: int) -> int:
        trait = Trait.objects.filter(
            slug=slug.split(":instance:", 1)[0],
            trait_type=Trait.TraitType.DIS
        ).first()
        if trait is None:
            return 0
        if level < trait.min_level or (
            trait.effective_max_level is not None
            and level > trait.effective_max_level
        ):
            return 0
        return trait.cost_for_level(level)

    def sum_phase_3_disadvantage_cost(self) -> int:
        return sum(
            self.calc_disadvantage_cost(slug, level)
            for slug, level in self.phase_3_disadvantages().items()
        )

    def validate_phase_3(self) -> bool:
        for slug, level in self.phase_3_disadvantages().items():
            trait = Trait.objects.filter(
                slug=slug.split(":instance:", 1)[0],
                trait_type=Trait.TraitType.DIS
            ).first()
            if trait is None:
                return False
            if level < trait.min_level or (
                trait.effective_max_level is not None
                and level > trait.effective_max_level
            ):
                return False
        validator = self._build_trait_validator(
            Trait.TraitType.DIS, max_disadvantage_cp=self.race.phase_3_points
        )
        return (
            self.sum_phase_3_disadvantage_cost() <= self.race.phase_3_points
            and self._trait_specifications_are_valid(
                "phase_3", Trait.TraitType.DIS
            )
            and self._phase_3_trait_choices_are_valid()
            and self._pitiful_attribute_choices_are_valid()
            and not validator.validate(self.phase_3_disadvantages())
        )

    # Phase 4
    def phase_4_advantages(self) -> dict[str, int]:
        advantages = self.get_phase("phase_4").get("advantages", {}) or {}
        return {
            str(k): max(0, self._to_int(v, 0)) for k, v in advantages.items()
        }

    def phase_4_trait_specifications(self) -> dict[str, dict[str, object]]:
        return self.get_phase("phase_4").get("trait_specifications", {}) or {}

    def _trait_specifications_are_valid(self, phase_key, trait_type) -> bool:
        selected = (
            self.phase_3_disadvantages()
            if phase_key == "phase_3"
            else self.phase_4_advantages()
        )
        specifications = (
            self.phase_3_trait_specifications()
            if phase_key == "phase_3"
            else self.phase_4_trait_specifications()
        )
        from charsheet.models import TraitSpecificationOption

        used_specifications = set()
        for slug, level in selected.items():
            trait = Trait.objects.filter(
                slug=slug.split(":instance:", 1)[0], trait_type=trait_type,
            ).first()
            if trait is None:
                return False
            has_options = trait.specification_options.exists()
            payload = specifications.get(slug, {}) or {}
            option_id = self._to_int(payload.get("option_id"), 0)
            text = " ".join(str(payload.get("text") or "").split())
            if has_options:
                if not TraitSpecificationOption.objects.filter(
                    pk=option_id, trait=trait
                ).exists():
                    return False
                if text:
                    return False
            elif option_id:
                return False
            elif text and not trait.has_specification:
                return False
            if option_id or text:
                target = (trait.pk, option_id or text.casefold())
                if (not trait.allow_repeated_choice_targets
                        and target in used_specifications):
                    return False
                used_specifications.add(target)
        return True

    def phase_4_vampire(self) -> dict[str, object]:
        """
        Return vampire creation options, including every active base trait.
        """
        raw = self.get_phase("phase_4").get("vampire", {}) or {}
        traits = {str(slug): {} for slug in (raw.get("traits", {}) or {})}
        if self.phase_4_advantages().get(VAMPIRE_ANCHOR_TRAIT_SLUG, 0) > 0:
            traits = {
                slug: {}
                for slug in VampireTrait.objects.filter(
                    is_active=True
                ).values_list("slug", flat=True)
            }
        powers: dict[str, dict[str, object]] = {}
        for slug, payload in (raw.get("powers", {}) or {}).items():
            payload = payload or {}
            powers[str(slug)] = {
                "without_weakness": bool(payload.get("without_weakness"))
            }
        return {
            "age_cycle": max(1, self._to_int(raw.get("age_cycle"), 1)),
            "capacity_bonus": max(
                0, self._to_int(raw.get("capacity_bonus"), 0)
            ),
            "intelligent_blood": max(
                0, self._to_int(raw.get("intelligent_blood"), 0)
            ),
            "animal_blood": max(0, self._to_int(raw.get("animal_blood"), 0)),
            "traits": traits,
            "powers": powers,
        }

    def has_vampire_anchor(self) -> bool:
        return self.phase_4_advantages().get(VAMPIRE_ANCHOR_TRAIT_SLUG, 0) > 0

    def vampire_creation_cost(self) -> int:
        if not self.has_vampire_anchor():
            return 0
        config = self.phase_4_vampire()
        total = VampireRules.age_cycle_cost(config["age_cycle"])
        total += VampireRules.capacity_bonus_cost(config["capacity_bonus"])
        power_definitions = {
            power.slug: power
            for power in VampirePower.objects.filter(
                slug__in=config["powers"].keys()
            )
        }
        for slug, payload in config["powers"].items():
            if slug in power_definitions:
                total += VampireRules.power_cost(
                    without_weakness=payload["without_weakness"]
                )
        return total

    def vampire_weakness_refund(self) -> int:
        """
        Base vampire disadvantages are automatic and grant no creation points.
        """
        return 0

    def vampire_configuration_is_valid(self) -> bool:
        config = self.phase_4_vampire()
        if not self.has_vampire_anchor():
            return (
                config["age_cycle"] == 1
                and config["capacity_bonus"] == 0
                and config["intelligent_blood"] == 0
                and config["animal_blood"] == 0
                and not config["traits"]
                and not config["powers"]
            )
        trait_definitions = {
            trait.slug: trait
            for trait in VampireTrait.objects.filter(
                slug__in=config["traits"].keys(), is_active=True
            )
        }
        power_definitions = {
            power.slug: power
            for power in VampirePower.objects.filter(
                slug__in=config["powers"].keys(), is_active=True
            )
            .exclude(weakness="")
            .exclude(weakness__isnull=True)
        }
        if len(trait_definitions) != len(config["traits"]):
            return False
        if len(power_definitions) != len(config["powers"]):
            return False
        return (
            self.sum_phase_3_disadvantage_cost()
            + self.vampire_weakness_refund()
            <= self.race.phase_3_points
        )

    def calc_advantage_cost(self, slug: str, level: int) -> int:
        trait = Trait.objects.filter(
            slug=slug.split(":instance:", 1)[0],
            trait_type=Trait.TraitType.ADV
        ).first()
        if trait is None:
            return 0
        if level < trait.min_level or (
            trait.effective_max_level is not None
            and level > trait.effective_max_level
        ):
            return 0
        return trait.cost_for_level(level)

    def sum_phase_4_advantages_cost(self) -> int:
        return self.vampire_creation_cost() + sum(
            self.calc_advantage_cost(slug, level)
            for slug, level in self.phase_4_advantages().items()
        )

    def calculate_phase_4_budget(self) -> int:
        return self.race.phase_4_points + self.sum_phase_3_disadvantage_cost()

    def calculate_phase_4_rest_budget(self) -> int:
        return (
            self.calculate_phase_4_budget()
            - self.sum_phase_4_advantages_cost()
        )

    def phase_4_attribute_adds(self) -> dict[str, int]:
        adds = self.get_phase("phase_4").get("attribute_adds", {}) or {}
        return {str(k): max(0, self._to_int(v, 0)) for k, v in adds.items()}

    def calc_attribute_add_cost(
        self,
        target_level: int,
        max_value: int,
        *,
        premium_threshold: int | None = None,
    ) -> int:
        threshold = (
            max_value - 2
            if premium_threshold is None
            else int(premium_threshold)
        )
        if target_level <= threshold:
            return target_level * 10
        cost = threshold * 10
        for _ in range(threshold + 1, target_level + 1):
            cost += 20
        return cost

    def sum_phase_4_attribute_cost(self) -> int:
        base_attrs = self.phase_1_attributes()
        attr_adds = self.phase_4_attribute_adds()
        limits = self.attribute_min_max_limits()
        total = 0
        for name, add in attr_adds.items():
            if name not in limits:
                continue
            start = base_attrs.get(name, limits[name]["min"])
            end = start + add
            max_value = limits[name]["max"]
            premium_threshold = None
            if name == ATTR_ST and self.vampire_semantic_flag(
                VAMPIRE_STRENGTH_OVER_RACE_MAXIMUM
            ):
                premium_threshold = (
                    max_value - int(self.phase_4_vampire()["age_cycle"]) - 2
                )
            total += self.calc_attribute_add_cost(
                end,
                max_value,
                premium_threshold=premium_threshold,
            ) - self.calc_attribute_add_cost(
                start,
                max_value,
                premium_threshold=premium_threshold,
            )
        return total

    def phase_4_skill_adds(self) -> dict[str, int]:
        normalized: dict[str, int] = {}
        for entry in self.phase_4_skill_add_entries():
            slug = str(entry["slug"])
            normalized[slug] = max(normalized.get(slug, 0), int(entry["add"]))
        return normalized

    def phase_4_skill_add_entries(self) -> list[dict[str, object]]:
        """
        Return normalized phase-4 skill increase rows, including
        specifications.
        """
        raw_adds = self.get_phase("phase_4").get("skill_adds", {}) or {}
        entries: list[dict[str, object]] = []
        if isinstance(raw_adds, list):
            for raw_entry in raw_adds:
                if not isinstance(raw_entry, dict):
                    continue
                slug = str(raw_entry.get("slug") or "").strip()
                add = max(0, self._to_int(raw_entry.get("add"), 0))
                if slug and add > 0:
                    entries.append(
                        {
                            "slug": slug,
                            "add": add,
                            "specification": " ".join(
                                str(
                                    raw_entry.get("specification") or ""
                                ).split()
                            ),
                        }
                    )
        else:
            for slug, add in raw_adds.items():
                normalized_add = max(0, self._to_int(add, 0))
                if normalized_add > 0:
                    entries.append(
                        {
                            "slug": str(slug),
                            "add": normalized_add,
                            "specification": "",
                        }
                    )
        return entries

    def sum_phase_4_skill_cost(self) -> int:
        base_by_key = {
            (str(entry["slug"]), str(entry.get("specification") or "")): int(
                entry["level"]
            )
            for entry in self.phase_2_skill_entries()
        }
        total = 0
        for entry in self.phase_4_skill_add_entries():
            slug = str(entry["slug"])
            specification = str(entry.get("specification") or "")
            start = base_by_key.get((slug, specification), 0)
            end = start + int(entry["add"])
            total += self.calc_skill_cost(end) - self.calc_skill_cost(start)
        return total

    def phase_4_language_adds(self) -> dict[str, int]:
        adds = self.get_phase("phase_4").get("language_adds", {}) or {}
        return {str(k): max(0, self._to_int(v, 0)) for k, v in adds.items()}

    def phase_4_language_write_adds(self) -> dict[str, bool]:
        write_adds = (
            self.get_phase("phase_4").get("language_write_adds", {}) or {}
        )
        return {str(k): bool(v) for k, v in write_adds.items() if bool(v)}

    def sum_phase_4_language_adds(self) -> int:
        base_languages = self.phase_2_languages()
        write_adds = self.phase_4_language_write_adds()
        total = 0
        language_slugs = (
            set(base_languages.keys())
            | set(self.phase_4_language_adds().keys())
            | set(write_adds.keys())
        )
        for slug in language_slugs:
            add = self.phase_4_language_adds().get(slug, 0)
            base = base_languages.get(slug, {})
            start = self._to_int(base.get("level"), 0)
            end = start + add
            base_write = bool(base.get("write"))
            write = base_write or write_adds.get(slug, False)
            mother = bool(base.get("mother"))
            total += self.calc_language_cost(
                end, write, mother
            ) - self.calc_language_cost(start, base_write, mother)
        return total - 3 * len(self.bonus_languages(phase_four=True))

    def phase_4_schools(self) -> dict[str, int]:
        schools = self.get_phase("phase_4").get("schools", {}) or {}
        return {str(k): max(0, self._to_int(v, 0)) for k, v in schools.items()}

    @cached_property
    def kami_choices(self):
        schools = School.objects.filter(
            allowed_divine_entity_types__slug="kami",
        )
        return {
            school_id: list(
                divine_entities_for_school(school_id)
                .filter(entity_type__slug="kami")
                .prefetch_related("aspects__aspect")
            )
            for school_id in schools.values_list("pk", flat=True)
        }

    def phase_4_kami(self):
        selected = self._to_int(self.get_phase("phase_4").get("kami_id"), 0)
        levels = self.phase_4_schools()
        for school_id, choices in self.kami_choices.items():
            if levels.get(str(school_id), 0) > 0:
                return next((e for e in choices if e.pk == selected), None)
        return None

    def phase_4_kami_valid(self):
        levels = self.phase_4_schools()
        if not any(levels.values()):
            return True
        return not any(
            levels.get(str(key), 0) > 0 for key in self.kami_choices
        ) or self.phase_4_kami() is not None

    def phase_4_lessons(self) -> set[int]:
        """Return normalized lesson ids selected during phase 4."""
        raw_values = self.get_phase("phase_4").get("lessons", []) or []
        return {
            self._to_int(value, 0)
            for value in raw_values
            if self._to_int(value, 0) > 0
        }

    def phase_4_weapon_masteries(self) -> list[dict[str, object]]:
        """
        Return normalized Waffenmeister weapon-type picks stored during phase
        4.
        """
        rows = self.get_phase("phase_4").get("weapon_masteries", []) or []
        normalized: list[dict[str, object]] = []
        for row in rows:
            payload = row or {}
            weapon_type = str(payload.get("weapon_type") or "").strip().lower()
            first_bonus_kind = (
                str(payload.get("first_bonus_kind") or "").strip().lower()
            )
            if not weapon_type:
                continue
            normalized.append(
                {
                    "weapon_type": weapon_type,
                    "first_bonus_kind": first_bonus_kind,
                }
            )
        return normalized

    def phase_4_weapon_mastery_arcana(self) -> list[dict[str, object]]:
        """
        Return normalized Waffenmeister arcana picks stored during phase 4.
        """
        rows = self.get_phase("phase_4").get("weapon_arcana", []) or []
        normalized: list[dict[str, object]] = []
        for row in rows:
            payload = row or {}
            kind = str(payload.get("kind") or "").strip()
            rune_id = self._to_int(payload.get("rune_id"), 0)
            normalized.append(
                {
                    "kind": kind,
                    "rune_id": rune_id,
                }
            )
        return normalized

    def _phase_4_waffenmeister_school(self):
        """
        Return the Waffenmeister school referenced during creation when
        present.
        """
        return School.objects.filter(name__iexact="Waffenmeister").first()

    def _required_weapon_mastery_choice_count(self) -> int:
        """
        Return how many mandatory Waffenmeister choices the draft currently
        needs.
        """
        school = self._phase_4_waffenmeister_school()
        if school is None:
            return 0
        return min(self.phase_4_schools().get(str(school.id), 0), 10)

    def _phase_4_weapon_mastery_choices_are_valid(self) -> bool:
        """
        Validate concrete weapon and arcana selections for Waffenmeister in
        phase 4.
        """
        required_count = self._required_weapon_mastery_choice_count()
        weapon_rows = self.phase_4_weapon_masteries()
        arcana_rows = self.phase_4_weapon_mastery_arcana()
        if required_count <= 0:
            return not weapon_rows and not arcana_rows
        if (
            len(weapon_rows) != required_count
            or len(arcana_rows) != required_count
        ):
            return False

        allowed_weapon_types = {
            str(row["value"])
            for row in weapon_mastery_weapon_type_definitions()
        }
        seen_weapon_types: set[str] = set()
        for row in weapon_rows:
            weapon_type = str(row.get("weapon_type") or "")
            if weapon_type in seen_weapon_types:
                return False
            if row.get("first_bonus_kind") not in {
                CharacterWeaponMastery.FirstBonusKind.MANEUVER,
                CharacterWeaponMastery.FirstBonusKind.DAMAGE,
            }:
                return False
            if weapon_type not in allowed_weapon_types:
                return False
            seen_weapon_types.add(weapon_type)

        seen_rune_ids: set[int] = set()
        for row in arcana_rows:
            kind = row.get("kind")
            rune_id = int(row.get("rune_id") or 0)
            if kind == CharacterWeaponMasteryArcana.ArcanaKind.BONUS_CAPACITY:
                if rune_id:
                    return False
                continue
            if kind != CharacterWeaponMasteryArcana.ArcanaKind.RUNE:
                return False
            if rune_id in seen_rune_ids or rune_id <= 0:
                return False
            if not Rune.objects.filter(pk=rune_id).exists():
                return False
            seen_rune_ids.add(rune_id)
        return True

    def sum_phase_4_school_cost(self) -> int:
        return sum(level * 8 for level in self.phase_4_schools().values())

    def sum_phase_4_lesson_cost(self) -> int:
        return sum(
            int(cost)
            for cost in Lesson.objects.filter(
                pk__in=self.phase_4_lessons()
            ).values_list("purchase_cost", flat=True)
        )

    def _phase_4_lessons_are_valid(self) -> bool:
        selected_ids = self.phase_4_lessons()
        if (
            len(selected_ids)
            != Lesson.objects.filter(pk__in=selected_ids).count()
        ):
            return False
        context = self.lesson_requirement_context()
        return all(
            lesson.requirements_satisfied_by(None, context=context)
            for lesson in lesson_queryset().filter(pk__in=selected_ids)
        )

    def lesson_requirement_context(self):
        """Resolve lesson prerequisites from the current creation draft."""
        school_levels = {
            int(school_id): int(level)
            for school_id, level in self.phase_4_schools().items()
        }
        learned_technique_ids = {
            int(technique.id)
            for technique in Technique.objects.filter(
                acquisition_type=Technique.AcquisitionType.AUTOMATIC,
                school_id__in=school_levels,
            )
            if (
                technique.level is not None
                and school_levels.get(int(technique.school_id), 0)
                >= int(technique.level)
                and technique.path_id is None
            )
        }
        skill_ids = dict(Skill.objects.values_list("slug", "id"))
        skill_values: dict[tuple[str, str], int] = {}
        for entry in self.phase_2_skill_entries():
            key = (
                str(entry["slug"]),
                str(entry.get("specification") or ""),
            )
            skill_values[key] = max(
                skill_values.get(key, 0), int(entry["level"])
            )
        for entry in self.phase_4_skill_add_entries():
            key = (
                str(entry["slug"]),
                str(entry.get("specification") or ""),
            )
            skill_values[key] = skill_values.get(key, 0) + int(entry["add"])
        skill_levels: dict[int, int] = {}
        for (slug, _specification), level in skill_values.items():
            skill_id = skill_ids.get(slug)
            if skill_id:
                skill_levels[skill_id] = max(
                    skill_levels.get(skill_id, 0), level
                )
        trait_states: dict[int, tuple[int, int | None, str]] = {}
        trait_instances = {}
        organization_levels: dict[int, int] = {}
        for values, specs, choices, trait_type in (
            (
                self.phase_3_disadvantages(),
                self.phase_3_trait_specifications(),
                self.phase_3_trait_choices(),
                Trait.TraitType.DIS,
            ),
            (
                self.phase_4_advantages(),
                self.phase_4_trait_specifications(),
                self.phase_4_trait_choices(),
                Trait.TraitType.ADV,
            ),
        ):
            for key, level in values.items():
                trait = Trait.objects.filter(
                    slug=key.split(":instance:", 1)[0], trait_type=trait_type,
                ).first()
                if trait is None:
                    continue
                payload = specs.get(key, {}) or {}
                instance_state = (
                    int(level),
                    self._to_int(payload.get("option_id"), 0) or None,
                    str(payload.get("text") or "").strip().casefold(),
                )
                trait_instances.setdefault(trait.pk, []).append(instance_state)
                if level >= trait_states.get(trait.id, (0,))[0]:
                    trait_states[trait.id] = instance_state
                level = int(level)
                for definition in self._relevant_choice_definitions(
                    trait, level,
                ):
                    if definition.target_kind != "entity":
                        continue
                    for value in choices.get(key, {}).get(
                        definition.pk, [],
                    ):
                        try:
                            selection = definition.entity_selection_payload(
                                value,
                            )
                        except ValidationError:
                            continue
                        content_type = selection.get("selected_content_type")
                        if (
                            content_type is None
                            or content_type.app_label != "charsheet"
                            or content_type.model != "organization"
                        ):
                            continue
                        organization_id = selection["selected_object_id"]
                        organization_levels[organization_id] = max(
                            organization_levels.get(organization_id, 0), level,
                        )
        return LessonRequirementContext.from_state(
            school_levels,
            learned_technique_ids,
            skill_levels=skill_levels,
            aspect_levels={
                self._to_int(aspect_id, 0): int(level)
                for aspect_id, level in self.phase_4_aspects().items()
            },
            trait_states=trait_states,
            trait_instances=trait_instances,
            organization_levels=organization_levels,
        )

    def phase_4_aspects(self) -> dict[str, int]:
        aspects = self.get_phase("phase_4").get("aspects", {}) or {}
        return {str(k): max(0, self._to_int(v, 0)) for k, v in aspects.items()}

    def sum_phase_4_aspect_cost(self) -> int:
        return sum(level * 4 for level in self.phase_4_aspects().values())

    def sum_phase_4_total_cost(self) -> int:
        return (
            self.sum_phase_4_advantages_cost()
            + self.sum_phase_4_attribute_cost()
            + self.sum_phase_4_skill_cost()
            + self.sum_phase_4_language_adds()
            + self.sum_phase_4_school_cost()
            + self.sum_phase_4_lesson_cost()
            + self.sum_phase_4_aspect_cost()
        )

    def sum_phase_4_rest_cost(self) -> int:
        return (
            self.sum_phase_4_attribute_cost()
            + self.sum_phase_4_skill_cost()
            + self.sum_phase_4_language_adds()
            + self.sum_phase_4_school_cost()
            + self.sum_phase_4_lesson_cost()
            + self.sum_phase_4_aspect_cost()
        )

    def validate_phase_4(self) -> bool:
        limits = self.attribute_min_max_limits()
        base_attrs = self.phase_1_attributes()
        for name, add in self.phase_4_attribute_adds().items():
            if name not in limits:
                return False
            if (
                base_attrs.get(name, limits[name]["min"]) + add
                > limits[name]["max"]
            ):
                return False

        for slug, level in self.phase_4_advantages().items():
            trait = Trait.objects.filter(
                slug=slug.split(":instance:", 1)[0],
                trait_type=Trait.TraitType.ADV
            ).first()
            if trait is None:
                return False
            if level < trait.min_level or (
                trait.effective_max_level is not None
                and level > trait.effective_max_level
            ):
                return False

        base_by_key = {
            (str(entry["slug"]), str(entry.get("specification") or "")): int(
                entry["level"]
            )
            for entry in self.phase_2_skill_entries()
        }
        seen_skill_specs: set[tuple[str, str]] = set()
        for entry in self.phase_4_skill_add_entries():
            slug = str(entry["slug"])
            skill = Skill.objects.filter(slug=slug).first()
            if skill is None:
                return False
            specification = " ".join(
                str(entry.get("specification") or "").split()
            )
            if self.skill_exclusion(
                slug, specification=specification,
            )["learning"]:
                return False
            if skill.requires_specification and not specification:
                return False
            if not skill.requires_specification and specification:
                return False
            key = (slug, specification)
            if key in seen_skill_specs:
                return False
            seen_skill_specs.add(key)
            if base_by_key.get(key, 0) + int(entry["add"]) > 10:
                return False

        for slug, add in self.phase_4_language_adds().items():
            language = Language.objects.filter(slug=slug).first()
            if language is None:
                return False
            base_level = self.phase_2_languages().get(slug, {}).get("level", 0)
            if base_level + add > language.max_level:
                return False
        for slug in self.phase_4_language_write_adds().keys():
            language = Language.objects.filter(slug=slug).first()
            if language is None:
                return False
            base_level = self._to_int(
                self.phase_2_languages().get(slug, {}).get("level"), 0
            )
            if (
                base_level + self.phase_4_language_adds().get(slug, 0)
                < LANGUAGE_LITERACY_MIN_LEVEL
            ):
                return False

        disallowed_school_ids = self.vampire_disallowed_school_ids()
        for school_id in self.phase_4_schools().keys():
            numeric_school_id = self._to_int(school_id, -1)
            if (
                numeric_school_id in disallowed_school_ids
                or not School.objects.filter(pk=numeric_school_id).exists()
            ):
                return False

        if not self.phase_4_kami_valid():
            return False
        validator = self._build_trait_validator(Trait.TraitType.ADV)
        if validator.validate(self.phase_4_advantages()):
            return False
        if not self._trait_specifications_are_valid(
            "phase_4", Trait.TraitType.ADV
        ):
            return False
        if not self._phase_4_trait_choices_are_valid():
            return False
        if self._legendary_and_pitiful_attributes_conflict():
            return False
        if not self._fame_resource_choice_is_valid():
            return False
        if self._has_cross_type_trait_exclusion():
            return False
        if not self.vampire_configuration_is_valid():
            return False
        return (
            self.sum_phase_4_total_cost() <= self.calculate_phase_4_budget()
            and self._phase_4_weapon_mastery_choices_are_valid()
            and self._phase_4_lessons_are_valid()
        )

    def _build_trait_validator(
        self, trait_type: str, *, max_disadvantage_cp: int = 20
    ) -> CharacterBuildValidator:
        """
        Build a creation-time trait validator from persisted trait definitions.
        """
        rules: dict[str, TraitBuildRule] = {}
        trait_rows = Trait.objects.filter(
            trait_type=trait_type
        ).prefetch_related(
            "allowed_races",
            "exclusions__excluded_trait",
            "excluded_by__trait",
        )
        for trait in trait_rows:
            mutually_exclusive = {
                relation.excluded_trait.slug
                for relation in trait.exclusions.all()
                if relation.excluded_trait.trait_type == trait_type
            }
            mutually_exclusive.update(
                relation.trait.slug
                for relation in trait.excluded_by.all()
                if relation.trait.trait_type == trait_type
            )
            rules[trait.slug] = TraitBuildRule(
                slug=trait.slug,
                available_for_race=trait.is_available_for_race(self.race.pk),
                available_for_gender=trait.is_available_for_gender(
                    self.gender,
                ),
                cp_cost=(
                    int(trait.points_per_level)
                    if trait_type == Trait.TraitType.ADV
                    else 0
                ),
                cp_refund=(
                    int(trait.points_per_level)
                    if trait_type == Trait.TraitType.DIS
                    else 0
                ),
                cp_cost_by_rank=(
                    trait.progression_cost_curve()
                    if trait_type == Trait.TraitType.ADV
                    else ()
                ),
                cp_refund_by_rank=(
                    trait.progression_cost_curve()
                    if trait_type == Trait.TraitType.DIS
                    else ()
                ),
                min_rank=int(trait.min_level),
                max_rank=trait.effective_max_level,
                repeatable=(
                    trait.effective_max_level is None
                    or trait.effective_max_level > 1
                ),
                mutually_exclusive_with=tuple(sorted(mutually_exclusive)),
            )
        selection = (self.phase_3_disadvantages()
                     if trait_type == Trait.TraitType.DIS
                     else self.phase_4_advantages())
        repeatable = set(trait_rows.filter(repeatable=True).values_list(
            "slug", flat=True,
        ))
        for key in selection:
            slug = key.split(":instance:", 1)[0]
            if key != slug and slug in repeatable and slug in rules:
                rules[key] = replace(rules[slug], slug=key)
        for key, rule in list(rules.items()):
            rules[key] = replace(rule, mutually_exclusive_with=tuple(
                candidate for candidate in rules
                if candidate.split(":instance:", 1)[0]
                in rule.mutually_exclusive_with
            ))
        return CharacterBuildValidator(
            rules=rules, max_disadvantage_cp=max_disadvantage_cp
        )

    def _creation_trait_semantic_modifiers(self) -> list:
        """
        Build semantic trait modifiers for creation-only resolution before
        CharacterTrait rows exist.
        """
        modifiers = []
        expand_group = ModifierEngine()._expand_proficiency_group_target
        for values, choices, trait_type in (
            (self.phase_3_disadvantages(), self.phase_3_trait_choices(),
             Trait.TraitType.DIS),
            (self.phase_4_advantages(), self.phase_4_trait_choices(),
             Trait.TraitType.ADV),
        ):
            for key, level in values.items():
                trait = Trait.objects.filter(
                    slug=key.split(":instance:", 1)[0], trait_type=trait_type,
                ).first()
                if trait is None:
                    continue
                definitions = {row.pk: row for row in
                               trait.choice_definitions.all()}
                for effect in build_trait_semantic_modifiers(
                    trait_slug=trait.slug, level=level, trait=trait,
                ):
                    metadata = dict(effect.metadata)
                    metadata["semantic_effect_key"] = (
                        f'{metadata.get("semantic_effect_key", "trait")}:{key}'
                    )
                    effect = replace(
                        effect, source_id=key, metadata=metadata,
                        scaling={**effect.scaling,
                                 "_effective_trait_level": level},
                    )
                    binding = metadata.get("choice_binding")
                    if not binding:
                        modifiers.append(effect)
                        continue
                    definition_id = int(binding["id"])
                    definition = definitions.get(definition_id)
                    if definition is None:
                        continue
                    targets = set()
                    for value in choices.get(key, {}).get(definition_id, []):
                        choice = self._draft_trait_choice(definition, value)
                        target = choice.resolved_modifier_target()
                        if target is None:
                            continue
                        if target[0] == TargetDomain.PROFICIENCY_GROUP:
                            targets.update(expand_group(target[1]))
                        else:
                            targets.add(target)
                    for domain, target_key in targets:
                        if (domain == TargetDomain.ATTRIBUTE
                                and effect.target_domain
                                == TargetDomain.ATTRIBUTE_CAP):
                            domain = TargetDomain.ATTRIBUTE_CAP
                        modifiers.append(replace(
                            effect, target_domain=domain,
                            target_key=target_key,
                        ))
        return modifiers

    @cached_property
    def _skill_exclusion_resolver(self):
        """Build the shared rules once for this draft snapshot."""
        schools = list(School.objects.filter(
            pk__in=[
                self._to_int(key)
                for key, level in self.phase_4_schools().items()
                if level > 0
            ],
        ).values_list("pk", flat=True))
        effects = [
            *RaceSemanticEffect.objects.filter(race=self.race),
            *SchoolSemanticEffect.objects.filter(school_id__in=schools),
        ]
        engine = ModifierEngine(
            modifiers=[
                *self._creation_trait_semantic_modifiers(),
                *(effect.to_modifier() for effect in effects),
            ],
            trait_levels_by_slug={
                **self.phase_3_disadvantages(), **self.phase_4_advantages(),
            },
        )
        return engine, schools

    def skill_exclusion(self, skill_slug, *, specification=None):
        """Evaluate selections from every phase through the shared resolver."""
        engine, schools = self._skill_exclusion_resolver
        return engine.skill_exclusion(
            skill_slug, specification=specification,
            context={
                "during_character_creation": True,
                "race_id": self.race.pk, "school_ids": schools,
            },
        )

    def resolve_creation_starting_funds(self) -> int:
        """Add creation-only economy modifiers to the standard funds in KM."""
        engine = ModifierEngine(
            modifiers=self._creation_trait_semantic_modifiers(),
            trait_levels_by_slug={
                **self.phase_3_disadvantages(), **self.phase_4_advantages(),
            },
        )
        return self.BASE_STARTING_FUNDS + engine.resolve_numeric_total(
            TargetDomain.ECONOMY,
            "starting_funds",
            context={"during_character_creation": True},
        )

    @staticmethod
    @transaction.atomic
    def grant_starting_items(character):
        """Materialize owned sources once, retaining each grant's settings."""
        Character.objects.select_for_update().get(pk=character.pk)
        owned = Q(race_id=character.race_id)
        source_ownership = (
            ("school", "CharacterSchool", "character", "school",
             {"level__gt": 0}),
            ("trait", "CharacterTrait", "owner", "trait",
             {"trait_level__gte": 0}),
            ("divine_entity", "CharacterDivineEntity", "character",
             "entity", {}),
            ("shaman_patron", "CharacterShamanPatron", "character",
             "patron", {}),
            ("druid_cult", "CharacterDruidCult", "character", "cult", {}),
        )
        for source, model, owner, field, filters in source_ownership:
            entries = apps.get_model("charsheet", model).objects.filter(
                **{owner: character}, **filters,
            )
            owned |= Q(**{f"{source}_id__in": entries.values_list(
                f"{field}_id", flat=True,
            )})
        # Resolve computed race/school techniques through the rules engine.
        engine = character.get_engine(refresh=True)
        technique_ids = [
            technique.pk
            for technique in Technique.objects.filter(
                starting_items__isnull=False,
            ).distinct()
            if engine.has_technique_learned(technique)
        ]
        owned |= Q(technique_id__in=technique_ids)
        starters = StartingItemGrant.objects.filter(owned).select_related(
            "item", "item__item_type", "item__default_quality", "quality",
        )
        for starter in starters:
            receipts = CharacterStartingItemGrant.objects
            receipt, created = receipts.get_or_create(
                character=character, grant=starter,
            )
            if not created:
                continue
            starter.full_clean()
            receipt.character_item = CharacterItem.objects.create(
                owner=character,
                item=starter.item,
                amount=starter.amount,
                quality_id=ItemEngine.normalize_quality(
                    starter.quality or starter.item.default_quality,
                ),
                equipped=starter.equipped,
                equip_locked=starter.equip_locked,
                stored=starter.stored,
            )
            receipt.save(update_fields=["character_item"])

    grant_race_starting_items = grant_starting_items

    def finalize_character(self) -> Character:
        if not (
            self.validate_phase_1()
            and self.validate_phase_2()
            and self.validate_phase_3()
            and self.validate_phase_4()
        ):
            raise ValueError("Character creation is not valid")

        meta = self.state.get("meta", {}) or {}
        name = (meta.get("name") or "").strip()
        if not name:
            raise ValueError("Character name is required")
        gender = (meta.get("gender") or "").strip() or None
        country_of_origin = Country.objects.filter(
            pk=self._to_int(meta.get("country_of_origin"), 0)
        ).first()

        available_ep = 0
        if not self.draft.unlimited_ep:
            remaining_cp = (
                self.calculate_phase_4_budget() - self.sum_phase_4_total_cost()
            )
            available_ep = self.starting_experience() + remaining_cp

        with transaction.atomic():
            character = Character.objects.create(
                owner=self.draft.owner,
                name=name,
                race=self.race,
                gender=gender,
                country_of_origin=country_of_origin,
                is_npc=self.draft.is_npc,
                npc_tracks_experience=self.draft.npc_tracks_experience,
                current_experience=available_ep,
            )

            limits = self.attribute_min_max_limits()
            attr_adds = self.phase_4_attribute_adds()
            for short_name, base in self.phase_1_attributes().items():
                if short_name not in limits:
                    continue
                final_value = base + attr_adds.get(short_name, 0)
                final_value = min(final_value, limits[short_name]["max"])
                attribute = Attribute.objects.filter(
                    short_name=short_name
                ).first()
                if attribute:
                    CharacterAttribute.objects.create(
                        character=character,
                        attribute=attribute,
                        base_value=final_value,
                    )

            skill_adds_by_key = {
                (
                    str(entry["slug"]),
                    str(entry.get("specification") or ""),
                ): int(entry["add"])
                for entry in self.phase_4_skill_add_entries()
            }
            created_skill_keys: set[tuple[str, str]] = set()
            for entry in self.phase_2_skill_entries():
                slug = str(entry["slug"])
                base = int(entry["level"])
                specification = str(entry.get("specification") or "").strip()
                key = (slug, specification)
                skill = Skill.objects.filter(slug=slug).first()
                if skill:
                    CharacterSkill.objects.create(
                        character=character,
                        skill=skill,
                        level=base + skill_adds_by_key.get(key, 0),
                        specification=specification or "*",
                    )
                    created_skill_keys.add(key)
            for entry in self.phase_4_skill_add_entries():
                slug = str(entry["slug"])
                specification = str(entry.get("specification") or "").strip()
                key = (slug, specification)
                if key in created_skill_keys:
                    continue
                skill = Skill.objects.filter(slug=slug).first()
                if skill:
                    CharacterSkill.objects.create(
                        character=character,
                        skill=skill,
                        level=int(entry["add"]),
                        specification=specification or "*",
                    )

            bonus_languages = self.bonus_languages() | self.bonus_languages(
                phase_four=True,
            )
            lang_adds = self.phase_4_language_adds()
            lang_write_adds = self.phase_4_language_write_adds()
            base_languages = self.phase_2_languages()
            language_slugs = (
                set(base_languages.keys())
                | set(lang_adds.keys())
                | set(lang_write_adds.keys())
            )
            for slug in language_slugs:
                data = base_languages.get(slug, {})
                language = Language.objects.filter(slug=slug).first()
                if not language:
                    continue
                levels = self._to_int(data.get("level"), 0) + lang_adds.get(
                    slug, 0
                )
                levels = min(levels, language.max_level)
                if levels < 1:
                    continue
                base_write = data.get("write", False)
                if slug in bonus_languages:
                    character.int_bonus_languages.add(language)
                    if levels == 3:
                        levels = 0
                        if not (base_write or lang_write_adds.get(slug)):
                            continue
                CharacterLanguage.objects.create(
                    owner=character,
                    language=language,
                    levels=levels,
                    can_write=bool(
                        base_write or lang_write_adds.get(slug, False)
                    ),
                    is_mother_tongue=data.get("mother", False),
                )

            for slug, level in self.phase_3_disadvantages().items():
                trait = Trait.objects.filter(
                    slug=slug.split(":instance:", 1)[0],
                    trait_type=Trait.TraitType.DIS
                ).first()
                if trait and level >= trait.min_level:
                    spec = (
                        self.phase_3_trait_specifications().get(slug, {}) or {}
                    )
                    character_trait = CharacterTrait.objects.create(
                        owner=character,
                        trait=trait,
                        trait_level=level,
                        specification_option_id=(
                            self._to_int(spec.get("option_id"), 0) or None
                        ),
                        specification=str(spec.get("text") or ""),
                    )
                    draft_choice_map = self.phase_3_trait_choices().get(
                        slug, {}
                    )
                    if draft_choice_map:
                        definitions = {
                            definition.id: definition
                            for definition in trait.choice_definitions.all()
                        }
                        for (
                            definition_id,
                            selected_values,
                        ) in draft_choice_map.items():
                            definition = definitions.get(definition_id)
                            if definition is None:
                                continue
                            for selected_value in selected_values:
                                payload = {
                                    "character_trait": character_trait,
                                    "definition": definition,
                                }
                                if definition.uses_target_options:
                                    payload.update(
                                        definition.target_selection_payload(
                                            selected_value,
                                        )
                                    )
                                elif (
                                    definition.target_kind
                                    ==
                                    TraitChoiceDefinition.TargetKind.ATTRIBUTE
                                ):
                                    payload["selected_attribute"] = (
                                        Attribute.objects.filter(
                                            short_name=selected_value
                                        ).first()
                                    )
                                elif (
                                    definition.target_kind
                                    ==
                                    TraitChoiceDefinition.TargetKind.RESOURCE
                                ):
                                    payload["selected_resource"] = (
                                        selected_value
                                    )
                                elif definition.target_kind == "entity":
                                    payload.update(
                                        definition.entity_selection_payload(
                                            selected_value
                                        )
                                    )
                                else:
                                    continue
                                if (
                                    not definition.uses_target_options
                                    and
                                    definition.target_kind
                                    ==
                                    TraitChoiceDefinition.TargetKind.ATTRIBUTE
                                    and payload.get("selected_attribute")
                                    is None
                                ):
                                    continue
                                choice = CharacterTraitChoice(**payload)
                                if (
                                    definition.target_kind == "entity"
                                    or definition.uses_target_options
                                ):
                                    choice.full_clean()
                                choice.save()

            for slug, level in self.phase_4_advantages().items():
                trait = Trait.objects.filter(
                    slug=slug.split(":instance:", 1)[0],
                    trait_type=Trait.TraitType.ADV
                ).first()
                if trait and level >= trait.min_level:
                    spec = (
                        self.phase_4_trait_specifications().get(slug, {}) or {}
                    )
                    character_trait = CharacterTrait.objects.create(
                        owner=character,
                        trait=trait,
                        trait_level=level,
                        specification_option_id=(
                            self._to_int(spec.get("option_id"), 0) or None
                        ),
                        specification=str(spec.get("text") or ""),
                    )
                    draft_choice_map = self.phase_4_trait_choices().get(
                        slug, {}
                    )
                    if draft_choice_map:
                        definitions = {
                            definition.id: definition
                            for definition in trait.choice_definitions.all()
                        }
                        for (
                            definition_id,
                            selected_values,
                        ) in draft_choice_map.items():
                            definition = definitions.get(definition_id)
                            if definition is None:
                                continue
                            for selected_value in selected_values:
                                payload = {
                                    "character_trait": character_trait,
                                    "definition": definition,
                                }
                                if definition.uses_target_options:
                                    payload.update(
                                        definition.target_selection_payload(
                                            selected_value,
                                        )
                                    )
                                elif (
                                    definition.target_kind
                                    ==
                                    TraitChoiceDefinition.TargetKind.ATTRIBUTE
                                ):
                                    payload["selected_attribute"] = (
                                        Attribute.objects.filter(
                                            short_name=selected_value
                                        ).first()
                                    )
                                elif (
                                    definition.target_kind
                                    ==
                                    TraitChoiceDefinition.TargetKind.RESOURCE
                                ):
                                    payload["selected_resource"] = (
                                        selected_value
                                    )
                                elif definition.target_kind == "entity":
                                    payload.update(
                                        definition.entity_selection_payload(
                                            selected_value
                                        )
                                    )
                                else:
                                    continue
                                if (
                                    not definition.uses_target_options
                                    and
                                    definition.target_kind
                                    ==
                                    TraitChoiceDefinition.TargetKind.ATTRIBUTE
                                    and payload.get("selected_attribute")
                                    is None
                                ):
                                    continue
                                choice = CharacterTraitChoice(**payload)
                                if (
                                    definition.target_kind == "entity"
                                    or definition.uses_target_options
                                ):
                                    choice.full_clean()
                                choice.save()

            for school_id, level in self.phase_4_schools().items():
                school = School.objects.filter(
                    pk=self._to_int(school_id, -1)
                ).first()
                if school and level > 0:
                    CharacterSchool.objects.create(
                        character=character, school=school, level=level
                    )

            kami = self.phase_4_kami()
            if kami is not None:
                CharacterDivineEntity.objects.update_or_create(
                    character=character, defaults={"entity": kami},
                )
                character.religion = kami.name
                character.save(update_fields=["religion"])

            selected_lesson_ids = self.phase_4_lessons()
            selected_lessons = list(
                lesson_queryset().filter(pk__in=selected_lesson_ids)
            )
            lesson_context = LessonRequirementContext.from_character(character)
            for lesson in selected_lessons:
                if not lesson.requirements_satisfied_by(
                        character, context=lesson_context):
                    missing = ", ".join(
                        missing_requirement_labels(
                            lesson,
                            context=lesson_context,
                        )
                    )
                    raise ValueError(
                        f"{lesson.name}: "
                        f"Voraussetzungen nicht erfüllt ({missing})."
                    )
            CharacterLesson.objects.bulk_create(
                CharacterLesson(
                    character=character,
                    lesson=lesson,
                    acquisition_type=CharacterLesson.AcquisitionType.CREATION,
                    paid_ep=0,
                )
                for lesson in selected_lessons
            )

            weapon_master_school = self._phase_4_waffenmeister_school()
            if (
                weapon_master_school
                and self.phase_4_schools().get(str(weapon_master_school.id), 0)
                > 0
            ):
                for index, row in enumerate(
                    self.phase_4_weapon_masteries(), start=1
                ):
                    weapon_type = WeaponType.objects.filter(
                        slug=str(row["weapon_type"])
                    ).first()
                    if weapon_type is None:
                        continue
                    CharacterWeaponMastery.objects.create(
                        character=character,
                        school=weapon_master_school,
                        weapon_type=weapon_type,
                        pick_order=index,
                        first_bonus_kind=str(row["first_bonus_kind"]),
                    )
                for row in self.phase_4_weapon_mastery_arcana():
                    payload = {
                        "character": character,
                        "school": weapon_master_school,
                        "kind": str(row["kind"]),
                    }
                    if (
                        str(row["kind"])
                        == CharacterWeaponMasteryArcana.ArcanaKind.RUNE
                    ):
                        payload["rune_id"] = int(row["rune_id"])
                    CharacterWeaponMasteryArcana.objects.create(**payload)

            if character.is_vampire:
                vampire_config = self.phase_4_vampire()
                trait_definitions = {
                    trait.slug: trait
                    for trait in VampireTrait.objects.filter(
                        slug__in=vampire_config["traits"].keys()
                    )
                }
                for slug in vampire_config["traits"]:
                    ownership = CharacterVampireTrait(
                        character=character,
                        trait=trait_definitions[slug],
                    )
                    ownership.full_clean()
                    ownership.save()
                power_definitions = {
                    power.slug: power
                    for power in VampirePower.objects.filter(
                        slug__in=vampire_config["powers"].keys()
                    )
                }
                for slug, payload in vampire_config["powers"].items():
                    ownership = CharacterVampirePower(
                        character=character,
                        power=power_definitions[slug],
                        purchased_without_weakness=payload["without_weakness"],
                    )
                    ownership.full_clean()
                    ownership.save()
                character.vampire_age_cycle = vampire_config["age_cycle"]
                character.vampire_blood_capacity_bonus = vampire_config[
                    "capacity_bonus"
                ]
                character.vampire_intelligent_blood = vampire_config[
                    "intelligent_blood"
                ]
                character.vampire_animal_blood = vampire_config["animal_blood"]
                character.save(
                    update_fields=[
                        "vampire_age_cycle",
                        "vampire_blood_capacity_bonus",
                        "vampire_intelligent_blood",
                        "vampire_animal_blood",
                    ]
                )
                resource = VampireRules(character).resource_state()
                if resource.total > resource.maximum:
                    raise ValueError(
                        f"Der gewählte Startblutvorrat ({resource.total}) "
                        f"überschreitet die Kapazität ({resource.maximum})."
                    )

            starting_funds_delta = self.resolve_creation_starting_funds()
            if starting_funds_delta:
                character.money = max(
                    0, int(character.money) + int(starting_funds_delta)
                )
                character.save(update_fields=["money"])

            self.grant_starting_items(character)
            arcane_power = (
                character.get_engine(refresh=True).calculate_arcane_power()
            )
            character.current_arcane_power = (
                None if arcane_power == float("inf")
                else max(0, int(arcane_power))
            )
            character.save(update_fields=["current_arcane_power"])
            # Validate again after all sources and choices have materialized.
            modifiers = character.get_engine(refresh=True).modifier_engine
            for entry in character.characterskill_set.select_related("skill"):
                try:
                    modifiers.require_skill_available(
                        entry.skill.slug, action="learning",
                        specification=entry.specification,
                        context={"during_character_creation": True},
                    )
                except ValidationError as error:
                    raise ValueError(" ".join(error.messages)) from error
            self.draft.delete()

            return character
