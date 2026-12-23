"""Rule calculation helpers for character model instances."""

from __future__ import annotations

from collections import defaultdict
from functools import cached_property
from operator import attrgetter
from typing import DefaultDict, Mapping, TypedDict

from django.contrib.contenttypes.models import ContentType
from django.db.models import Model, Prefetch, Q

from . import character_combat, character_equipment, character_learning, character_progression
from .item_engine import ItemEngine
from . import character_carry
from charsheet.sheet_loading import sheet_input
from charsheet.constants import (
    ARTIFACT_RANK,
    ATTR_INT,
    ATTR_SPEC,
    CHARACTER_SIZE_CLASS,
    GK_AVERAGE,
    GK_CHOICES,
    GK_MODS,
    SKILL_COMBAT,
    infer_weapon_type,
)
from charsheet.modifiers import ModifierEngine, ModifierResolutionMode, TargetDomain
from charsheet.models import (
    Character,
    CharacterItem,
    ItemRune,
    CharacterLanguage,
    CharacterRaceChoice,
    CharacterSchool,
    CharacterSchoolPath,
    CharacterSpecialization,
    CharacterTechnique,
    CharacterWeaponMastery,
    CharacterWeaponMasteryArcana,
    CharacterTechniqueChoice,
    CharacterTraitChoice,
    Item,
    ItemTransfer,
    Language,
    ProgressionRule,
    RaceChoiceDefinition,
    RaceTechnique,
    Rune,
    School,
    SchoolPath,
    Skill,
    Specialization,
    Technique,
    TechniqueChoiceBlock,
    TechniqueChoiceDefinition,
    TechniqueExclusion,
    TechniqueRequirement,
    TechniqueSemanticEffect,
)


class SkillInfo(TypedDict):
    """Serialized base skill metadata used during calculations."""

    skill_id: int
    level: int
    category: str
    attribute: str


class SkillBreakdown(TypedDict):
    """Structured result for one resolved skill calculation."""

    skill_slug: str
    level: int
    base_attribute: str
    attribute_value: int
    attribute_modifier: int
    base: int
    modifiers: int
    total: int


class SkillError(TypedDict):
    """Fallback payload when a requested skill cannot be resolved."""

    skill_slug: str
    error: str


class ActiveProgressionRule(TypedDict):
    """A progression rule paired with the concrete school that activates it."""

    school_id: int
    school_name: str
    school_level: int
    rule: ProgressionRule


class TechniqueChoiceBlockState(TypedDict):
    """Resolved status data for one generic technique choice block."""

    block_id: int
    block_name: str | None
    block_description: str | None
    school_id: int
    school_name: str
    school_level: int
    level: int | None
    path_id: int | None
    path_name: str | None
    selected_path_id: int | None
    selected_path_name: str | None
    min_choices: int
    max_choices: int
    learned_choice_count: int
    available_choice_count: int
    remaining_required_choices: int
    remaining_optional_choices: int
    active: bool
    open: bool
    fulfilled: bool
    violated: bool
    technique_ids: list[int]
    learned_technique_ids: list[int]
    available_technique_ids: list[int]


class TechniqueActivationData(TypedDict):
    """Prepared activation metadata for active or situational techniques."""

    action_type: str | None
    usage_type: str | None
    activation_cost: int | None
    activation_cost_resource: str | None


class TechniqueState(TypedDict):
    """Resolved availability, learning, and activation state of one technique."""

    technique_id: int
    technique_name: str
    school_id: int
    school_name: str
    school_known: bool
    school_level: int
    required_level: int
    required_level_met: bool
    path_id: int | None
    path_name: str | None
    choice_block_id: int | None
    choice_block_name: str | None
    choice_block_description: str | None
    selected_path_id: int | None
    selected_path_name: str | None
    choice_target_kind: str
    choice_limit: int
    choice_count: int
    choices_complete: bool
    path_allowed: bool
    requirements_met: bool
    available: bool
    explicitly_learned: bool
    learned: bool
    acquisition_type: str
    technique_type: str
    specialization_slot_grants: int
    engine_resolves_effects: bool
    is_choice_placeholder: bool
    choice_group: str | None
    selection_notes: str | None
    passive_active: bool
    activation: TechniqueActivationData | None


class CharacterEngine:
    """Calculate derived character values from persisted model data."""

    def __init__(
        self,
        character: Character,
        *,
        modifier_resolution_mode: str | None = None,
        runtime_attribute_adjustments: Mapping[str, int] | None = None,
    ) -> None:
        self.character = character
        self.modifier_resolution_mode = ModifierResolutionMode.normalize(modifier_resolution_mode)
        self.runtime_attribute_adjustments = {
            str(short_name): int(adjustment)
            for short_name, adjustment in (runtime_attribute_adjustments or {}).items()
            if int(adjustment) != 0
        }
        self._technique_learned_cache: dict[int, bool] = {}
        self._technique_available_cache: dict[int, bool] = {}
        self._technique_requirement_cache: dict[int, bool] = {}
        self._technique_exclusion_cache: dict[int, bool] = {}

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _attributes_map(self) -> dict[str, int]:
        """Cache character attributes by short name."""
        qs = self.character.characterattribute_set.select_related("attribute")
        return {entry.attribute.short_name: entry.base_value for entry in qs}

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _skills_map(self) -> dict[str, SkillInfo]:
        """Cache learned skills with their category and governing attribute."""
        qs = self.character.characterskill_set.select_related(
            "skill",
            "skill__category",
            "skill__attribute",
        )
        skills: dict[str, SkillInfo] = {}
        for entry in qs:
            existing = skills.get(entry.skill.slug)
            if existing is not None and int(existing["level"]) >= int(entry.level):
                continue
            skills[entry.skill.slug] = {
                "skill_id": entry.skill_id,
                "level": entry.level,
                "category": entry.skill.category.slug,
                "attribute": getattr(
                    entry.skill.attribute, "short_name", ATTR_SPEC,
                ),
            }
        return skills

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _skill_definitions_by_slug(self) -> dict[str, Skill]:
        """Cache all skill definitions keyed by slug for unlearned-skill resolution."""
        return {
            skill.slug: skill
            for skill in Skill.objects.select_related("category", "attribute").order_by("slug")
        }

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _language_definitions_by_slug(self) -> dict[str, Language]:
        """Cache valid languages, including those without purchased ranks."""
        return {language.slug: language for language in Language.objects.all()}

    @cached_property
    def _languages_map(self) -> dict[str, CharacterLanguage]:
        """Cache learned languages keyed by language slug."""
        qs = self.character.characterlanguage_set.select_related("language")
        entries = {entry.language.slug: entry for entry in qs}
        for slug, language in self._free_languages.items():
            entries.setdefault(
                slug,
                CharacterLanguage(
                    owner=self.character, language=language, levels=0,
                ),
            )
        return entries

    def natural_intelligence_bonus(self) -> int:
        """Use only purchased INT, excluding all modifier sources."""
        return max(0, int(self._attributes_map.get(ATTR_INT, 0)) - 5)

    def free_language_slots(self) -> int:
        """Return the optional GRW 1 allowance from purchased INT."""
        settings = getattr(self.character.owner, "settings", None)
        if not getattr(settings, "int_bonus_languages_enabled", False):
            return 0
        return self.natural_intelligence_bonus()

    @cached_property
    def _free_languages(self) -> dict:
        """Resolve chosen languages within the current GRW 1 allowance."""
        slots = self.free_language_slots()
        if not slots:
            return {}
        return {
            language.slug: language
            for language in self.character.int_bonus_languages.order_by("pk")[:slots]
        }

    def free_language_level(self, language_slug: str) -> int:
        """Return free fluent proficiency without granting literacy."""
        language = self._free_languages.get(language_slug)
        return min(3, int(language.max_level)) if language is not None else 0

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _school_entries(self) -> dict[int, CharacterSchool]:
        """Cache learned schools keyed by school id."""
        qs = self.character.schools.select_related("school", "school__type")
        return {entry.school_id: entry for entry in qs}

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _selected_paths(self) -> dict[int, CharacterSchoolPath]:
        """Cache selected school paths keyed by school id."""
        qs = self.character.selected_school_paths.select_related("school", "path")
        return {entry.school_id: entry for entry in qs}

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _weapon_master_school(self) -> School | None:
        """Return the Waffenmeister school definition when it exists."""
        school = School.objects.filter(name__iexact="Waffenmeister").select_related("type").first()
        return school

    @cached_property
    def _weapon_master_school_entry(self) -> CharacterSchool | None:
        """Return the character's learned Waffenmeister school entry, if any."""
        school = self._weapon_master_school
        if school is None:
            return None
        return self._school_entries.get(school.id)

    @cached_property
    def _weapon_mastery_entries_by_type(self) -> dict[str, CharacterWeaponMastery]:
        """Cache weapon masteries keyed by weapon type."""
        school = self._weapon_master_school
        if school is None:
            return {}
        queryset = (
            self.character.weapon_masteries.filter(school=school)
            .select_related(
                "weapon_item",
                "school",
                "weapon_type",
            )
            .prefetch_related(
                "weapon_item__weapon_stats",
                "weapon_item__weapon_stats__weapon_type",
            )
            .order_by(
                "pick_order",
                "weapon_type__name",
                "weapon_item__name",
                "id",
            )
        )
        return {
            entry.effective_weapon_type(): entry
            for entry in queryset
            if entry.effective_weapon_type()
        }

    @cached_property
    def _weapon_mastery_entries_by_item_id(self) -> dict[int, CharacterWeaponMastery]:
        """Cache legacy concrete weapon masteries keyed by weapon item id."""
        school = self._weapon_master_school
        if school is None:
            return {}
        queryset = (
            self.character.weapon_masteries.filter(school=school, weapon_item__isnull=False)
            .select_related("weapon_item", "school")
            .order_by("pick_order", "weapon_item__name", "id")
        )
        return {entry.weapon_item_id: entry for entry in queryset}

    @cached_property
    def _weapon_mastery_arcana_entries(self) -> list[CharacterWeaponMasteryArcana]:
        """Cache all persisted rune/bonus-capacity arcana purchases."""
        school = self._weapon_master_school
        if school is None:
            return []
        return list(
            self.character.weapon_mastery_arcana_entries.filter(school=school)
            .select_related("rune", "school")
            .order_by("id")
        )

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _specialization_entries_by_school_id(self) -> dict[int, list[CharacterSpecialization]]:
        """Cache learned character specializations keyed by school id."""
        grouped: DefaultDict[int, list[CharacterSpecialization]] = defaultdict(list)
        queryset = (
            self.character.learned_specializations.select_related(
                "specialization",
                "specialization__school",
                "source_technique",
            )
            .order_by(
                "specialization__school__name",
                "specialization__sort_order",
                "specialization__name",
                "id",
            )
        )
        for entry in queryset:
            grouped[entry.specialization.school_id].append(entry)
        return dict(grouped)

    @cached_property
    def _learned_specialization_ids_by_school_id(self) -> dict[int, set[int]]:
        """Cache learned specialization ids per school for fast exclusion checks."""
        return {
            school_id: {entry.specialization_id for entry in entries}
            for school_id, entries in self._specialization_entries_by_school_id.items()
        }

    @cached_property
    def _specialization_definitions_by_school_id(self) -> dict[int, list[Specialization]]:
        """Cache specialization definitions of learned schools keyed by school id."""
        school_ids = list(self._school_entries.keys())
        if not school_ids:
            return {}

        grouped: DefaultDict[int, list[Specialization]] = defaultdict(list)
        queryset = (
            Specialization.objects.filter(school_id__in=school_ids)
            .select_related("school")
            .order_by("school__name", "sort_order", "name")
        )
        for specialization in queryset:
            grouped[specialization.school_id].append(specialization)
        return dict(grouped)

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _manual_learned_technique_ids(self) -> set[int]:
        """Cache explicitly learned technique ids."""
        return set(
            self.character.learned_techniques.values_list("technique_id", flat=True)
        )

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _learned_techniques_by_id(self) -> dict[int, CharacterTechnique]:
        """Cache explicit learned technique rows keyed by technique id."""
        return {
            row.technique_id: row
            for row in self.character.learned_techniques.select_related("technique")
        }

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _technique_choices_by_technique_id(self) -> dict[int, list[CharacterTechniqueChoice]]:
        """Cache persisted technique choices grouped by technique id."""
        grouped: DefaultDict[int, list[CharacterTechniqueChoice]] = defaultdict(list)
        queryset = (
            self.character.technique_choices.select_related(
                "technique",
                "definition",
                "selected_skill",
                "selected_skill_category",
                "selected_item",
                "selected_specialization",
                "selected_content_type",
            )
            .order_by("technique__school__name", "technique__level", "technique__name", "id")
        )
        for choice in queryset:
            grouped[choice.technique_id].append(choice)
        return dict(grouped)

    @cached_property
    def _technique_choices_by_definition_id(self) -> dict[int, list[CharacterTechniqueChoice]]:
        """Cache persisted technique choices grouped by explicit choice definition id."""
        grouped: DefaultDict[int, list[CharacterTechniqueChoice]] = defaultdict(list)
        for choices in self._technique_choices_by_technique_id.values():
            for choice in choices:
                if choice.definition_id is not None:
                    grouped[choice.definition_id].append(choice)
        return dict(grouped)

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _race_choices_by_definition_id(self) -> dict[int, list[CharacterRaceChoice]]:
        """Cache persisted race choices grouped by explicit race choice definition id."""
        grouped: DefaultDict[int, list[CharacterRaceChoice]] = defaultdict(list)
        queryset = (
            self.character.race_choices.select_related(
                "definition",
                "definition__race",
                "selected_skill",
                "selected_skill_category",
                "selected_item",
                "selected_specialization",
                "selected_content_type",
            )
            .order_by("definition__race__name", "definition__sort_order", "definition__name", "id")
        )
        for choice in queryset:
            grouped[choice.definition_id].append(choice)
        return dict(grouped)

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _trait_choices_by_definition_id(self) -> dict[int, list[CharacterTraitChoice]]:
        """Cache persisted trait choices grouped by explicit trait choice definition id."""
        grouped: DefaultDict[int, list[CharacterTraitChoice]] = defaultdict(list)
        queryset = (
            CharacterTraitChoice.objects.filter(character_trait__owner=self.character)
            .select_related(
                "character_trait",
                "character_trait__owner",
                "character_trait__trait",
                "definition",
                "selected_attribute",
                "selected_skill",
                "selected_skill_category",
                "selected_item",
                "selected_specialization",
                "selected_content_type",
            )
            .order_by("character_trait__trait__name", "definition__sort_order", "id")
        )
        for choice in queryset:
            grouped[choice.definition_id].append(choice)
        return dict(grouped)

    @cached_property
    def _choice_bonus_techniques(self) -> list[Technique]:
        """Cache passive techniques with explicit choice bonuses; choice_group is ignored here."""
        return [
            technique
            for technique in self._character_school_technique_list
            if technique.choice_bonus_value
            and technique.choice_target_kind != Technique.ChoiceTargetKind.NONE
        ]

    @cached_property
    def _choice_skill_bonus_by_skill_id(self) -> dict[int, int]:
        """Index fixed choice-based bonuses by selected skill id."""
        totals: DefaultDict[int, int] = defaultdict(int)
        career_totals = {}
        for technique in self._choice_bonus_techniques:
            state = self._technique_state_map.get(technique.id)
            if state is None or not (
                state["learned"]
                and state["available"]
                and state["engine_resolves_effects"]
            ):
                continue
            if technique.choice_target_kind != Technique.ChoiceTargetKind.SKILL:
                continue
            for choice in self.technique_choices(technique):
                if choice.selected_skill_id is not None:
                    step = self._career_steps_by_technique.get(technique.id)
                    if step:
                        key = (step.path.school_id, choice.selected_skill_id)
                        paths = career_totals.setdefault(key, {})
                        paths[step.path_id] = (
                            paths.get(step.path_id, 0)
                            + technique.choice_bonus_value
                        )
                    else:
                        totals[
                            choice.selected_skill_id
                        ] += technique.choice_bonus_value
        for (_, skill_id), paths in career_totals.items():
            totals[skill_id] += max(paths.values())
        return dict(totals)

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _skill_levels_by_id(self) -> dict[int, int]:
        """Cache learned skill levels keyed by skill id for requirement checks."""
        skill_levels: dict[int, int] = {}
        for entry in self.character.characterskill_set.only("skill_id", "level"):
            skill_levels[entry.skill_id] = max(skill_levels.get(entry.skill_id, 0), int(entry.level))
        return skill_levels

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _trait_levels(self) -> dict[int, int]:
        """Cache learned trait levels keyed by trait id."""
        levels = {}
        for entry in self.character.charactertrait_set.all():
            levels[entry.trait_id] = max(
                levels.get(entry.trait_id, 0), entry.trait_level,
            )
        return levels

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _trait_levels_by_slug(self) -> dict[str, int]:
        """Cache learned trait levels keyed by trait slug for semantic scaling."""
        levels = {}
        for entry in self.character.charactertrait_set.select_related("trait"):
            slug = entry.trait.slug
            levels[slug] = max(levels.get(slug, 0), entry.trait_level)
        return levels

    def effective_trait_level(self, trait) -> int:
        """Return the purchased rank plus active semantic trait effects."""
        self.modifier_engine.collect_active_modifiers()
        slug = getattr(trait, "slug", trait)
        return self.modifier_engine.effective_trait_levels.get(str(slug), 0)

    @cached_property
    def _equipped_rune_ids(self) -> set[int]:
        """Cache unique rune ids attached to equipped owned items."""
        equipped_items = CharacterItem.objects.filter(owner=self.character, equipped=True)
        extra_rune_ids = set(
            equipped_items.filter(runes__isnull=False).values_list("runes", flat=True)
        )
        assignment_rune_ids = set(self._equipped_item_runes.values_list("rune_id", flat=True))
        return {int(rune_id) for rune_id in extra_rune_ids | assignment_rune_ids if rune_id is not None}

    @cached_property
    def _equipped_item_runes(self):
        """Cache active concrete rune assignments on equipped items."""
        return (
            ItemRune.objects.filter(item__owner=self.character, item__equipped=True, is_active=True)
            .select_related("item", "item__item", "rune")
            .prefetch_related("rune__semantic_effects")
        )

    @cached_property
    def _active_item_runes_for_semantic_effects(self):
        items = CharacterItem.objects.filter(
            CharacterItem.magic_effects_active_filter(runes=True),
            owner=self.character,
        ).exclude(
            pk__in=ItemTransfer.objects.filter(
                status=ItemTransfer.Status.PENDING,
                transfer_kind=ItemTransfer.TransferKind.OWNERSHIP,
                item_id__isnull=False,
            ).values("item_id"),
        )
        return (
            ItemRune.objects.filter(item__in=items, is_active=True)
            .select_related("item", "item__item", "rune")
            .prefetch_related(
                "rune__semantic_effects__target_skills",
                "rune__semantic_effects__condition_races",
                "rune__semantic_effects__condition_schools",
            )
        )

    @cached_property
    def _equipped_items_for_semantic_effects(self):
        """Cache active item effects plus owned artefact effects."""
        return (
            CharacterItem.objects.filter(owner=self.character)
            .exclude(
                pk__in=ItemTransfer.objects.filter(
                    status=ItemTransfer.Status.PENDING,
                    transfer_kind=ItemTransfer.TransferKind.OWNERSHIP,
                    item_id__isnull=False,
                ).values("item_id")
            )
            .filter(
                CharacterItem.magic_effects_active_filter()
                | Q(
                    item__semantic_effects__target_domain="resource",
                    item__semantic_effects__target_key=ARTIFACT_RANK,
                )
                | Q(
                    semantic_effects__target_domain="resource",
                    semantic_effects__target_key=ARTIFACT_RANK,
                )
            )
            .select_related("item")
            .filter(
                Q(item__is_magic=True)
                | Q(item__item_type__in=Item.magic_item_type_values())
                | Q(is_magic=True)
                | Q(item__semantic_effects__isnull=False)
                | Q(semantic_effects__isnull=False)
            )
            .distinct()
        )

    def is_rune_equipped(self, rune: Rune | int) -> bool:
        """Return whether this rune is attached to any currently equipped owned item."""
        rune_id = rune.id if isinstance(rune, Rune) else int(rune)
        return rune_id in self._equipped_rune_ids

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _character_school_technique_list(self) -> list[Technique]:
        """Load all techniques of learned schools with required relations eagerly loaded."""
        school_ids = list(self._school_entries.keys())
        if not school_ids:
            return []
        school_names = [
            entry.school.name
            for entry in self._school_entries.values()
            if entry.school_id and entry.school.name
        ]

        requirement_queryset = TechniqueRequirement.objects.select_related(
            "required_technique__school",
            "required_technique__path",
            "required_path",
            "required_skill",
            "required_trait",
        )
        exclusions_queryset = TechniqueExclusion.objects.select_related(
            "excluded_technique__school",
            "excluded_technique__path",
        )
        excluded_by_queryset = TechniqueExclusion.objects.select_related(
            "technique__school",
            "technique__path",
        )
        choice_definition_queryset = TechniqueChoiceDefinition.objects.order_by("sort_order", "name", "id")

        return list(
            Technique.objects.filter(Q(school_id__in=school_ids) | Q(school__name__in=school_names))
            .select_related(
                "school",
                "path",
                "choice_block",
                "choice_block__path",
                "granted_daemonic_power_tier",
            )
            .prefetch_related(
                Prefetch("requirements", queryset=requirement_queryset),
                Prefetch("exclusions", queryset=exclusions_queryset),
                Prefetch("excluded_by", queryset=excluded_by_queryset),
                Prefetch("choice_definitions", queryset=choice_definition_queryset),
            )
            .order_by("school__name", "level", "name")
        )

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _computed_technique_ids(self) -> set[int]:
        """Cache technique ids whose effects may be resolved automatically."""
        techniques = (
            list(self._character_school_technique_list)
            + list(self._race_technique_list)
        )
        active_effect_ids = set(
            TechniqueSemanticEffect.objects.filter(
                technique_id__in=[technique.id for technique in techniques],
                active_flag=True,
            ).values_list("technique_id", flat=True)
        )
        return {
            technique.id
            for technique in techniques
            if technique.choice_bonus_value or technique.id in active_effect_ids
        }

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _race_technique_list(self) -> list[Technique]:
        """Load all techniques granted directly by the character's race."""
        return [
            relation.technique
            for relation in (
                RaceTechnique.objects
                .filter(race_id=self.character.race_id)
                .select_related("technique")
                .order_by("technique__name")
            )
        ]

    @cached_property
    def _race_technique_ids(self) -> set[int]:
        """Cache technique ids that come from the character's race."""
        return {technique.id for technique in self._race_technique_list}

    @cached_property
    def _techniques_by_id(self) -> dict[int, Technique]:
        """Index preloaded school techniques by id for fast reuse."""
        return {technique.id: technique for technique in self._character_school_technique_list}

    @cached_property
    def _technique_states_cache(self) -> list[TechniqueState]:
        """Build technique states once per engine instance and reuse them everywhere."""
        return [self._build_technique_state(technique) for technique in self._character_school_technique_list]

    @cached_property
    def _technique_state_map(self) -> dict[int, TechniqueState]:
        """Index cached technique states by technique id."""
        return {state["technique_id"]: state for state in self._technique_states_cache}

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _technique_choice_blocks_by_id(self) -> dict[int, TechniqueChoiceBlock]:
        """Load choice blocks of learned schools keyed by block id."""
        school_ids = list(self._school_entries.keys())
        if not school_ids:
            return {}
        return {
            block.id: block
            for block in TechniqueChoiceBlock.objects.filter(school_id__in=school_ids)
            .select_related("school", "path")
            .order_by("school__name", "level", "sort_order", "name", "id")
        }

    @cached_property
    def _techniques_by_choice_block_id(self) -> dict[int, list[Technique]]:
        """Group learned-school techniques by explicit choice block."""
        grouped: DefaultDict[int, list[Technique]] = defaultdict(list)
        for technique in self._character_school_technique_list:
            if technique.choice_block_id is not None:
                grouped[technique.choice_block_id].append(technique)
        return dict(grouped)

    @cached_property
    def _choice_block_states_cache(self) -> list[TechniqueChoiceBlockState]:
        """Build rule states for all choice blocks of learned schools."""
        return [self._build_choice_block_state(block) for block in self._technique_choice_blocks_by_id.values()]

    @cached_property
    def _specialization_slot_counts_by_school_id(self) -> dict[int, int]:
        """Cache granted specialization slots per school from explicit CharacterTechnique rows."""
        totals: DefaultDict[int, int] = defaultdict(int)
        queryset = (
            self.character.learned_techniques.select_related("technique", "technique__school")
            .order_by("technique__school__name", "technique__level", "technique__name", "id")
        )
        for learned_technique in queryset:
            if learned_technique.technique.specialization_slot_grants <= 0:
                continue
            totals[learned_technique.technique.school_id] += learned_technique.technique.specialization_slot_grants
        return dict(totals)

    @cached_property
    def _progression_rules_by_type(self) -> dict[int, list[ProgressionRule]]:
        """Group relevant progression rules by school type for reuse."""
        school_type_ids = {entry.school.type_id for entry in self._school_entries.values()}
        if not school_type_ids:
            return {}

        grouped: DefaultDict[int, list[ProgressionRule]] = defaultdict(list)
        rules = (
            ProgressionRule.objects.filter(school_type_id__in=school_type_ids)
            .select_related("school_type")
            .order_by("school_type_id", "min_level", "grant_kind", "id")
        )
        for rule in rules:
            grouped[rule.school_type_id].append(rule)
        return dict(grouped)

    def attributes(self) -> dict[str, int]:
        """Return the character's effective attributes including active modifiers."""
        return {
            short_name: (
                int(base_value)
                + int(self.resolve_attribute_bonus(short_name))
                + int(self.runtime_attribute_adjustments.get(short_name, 0))
            )
            for short_name, base_value in self._attributes_map.items()
        }

    def base_size_class(self) -> str:
        """Return the character's unmodified racial size class."""
        return getattr(self.character.race, "size_class", GK_AVERAGE) or GK_AVERAGE

    def size_class_adjustment(self) -> int:
        """Return the combined persistent and temporary size-category shift."""
        return (
            int(self.modifier_total_for_stat(CHARACTER_SIZE_CLASS))
            + int(self.runtime_attribute_adjustments.get("GK", 0))
        )

    def size_class(self) -> str:
        """Return the effective size class without changing the character's race."""
        size_classes = [value for value, _label in GK_CHOICES]
        base_size_class = self.base_size_class()
        if base_size_class not in size_classes:
            base_size_class = GK_AVERAGE
        effective_index = max(
            0,
            min(
                len(size_classes) - 1,
                size_classes.index(base_size_class) + self.size_class_adjustment(),
            ),
        )
        return size_classes[effective_index]

    def size_modifier(self) -> int:
        """Return the rules modifier derived from the character's size class."""
        return int(GK_MODS.get(self.size_class(), 0))

    def effective_size_class_delta(self) -> int:
        """Return the clamped category difference from the racial size class."""
        size_classes = [value for value, _label in GK_CHOICES]
        base_size_class = self.base_size_class()
        if base_size_class not in size_classes:
            base_size_class = GK_AVERAGE
        return size_classes.index(self.size_class()) - size_classes.index(base_size_class)

    def _skill_size_modifier(self, skill: Skill) -> int:
        """Return the GRW size modifier for one skill definition."""
        if skill.category.slug == SKILL_COMBAT:
            return self.size_modifier()
        if skill.slug in {"skill_evasion", "skill_sneak"}:
            return self.size_modifier()
        if skill.slug == "skill_hide":
            return self.size_modifier() * 2
        return 0

    def skills(self) -> dict[str, SkillInfo]:
        """Return the character's learned skills and their metadata."""
        return dict(self._skills_map)

    # Grouped domain methods live in sibling modules to keep this class readable.
    school_level = character_progression.school_level
    effective_school_level = character_progression.effective_school_level
    effective_school_entries = character_progression.effective_school_entries
    selected_school_path = character_progression.selected_school_path
    specialization_slot_count = character_progression.specialization_slot_count
    character_specializations = character_progression.character_specializations
    open_specialization_slot_count = character_progression.open_specialization_slot_count
    available_specializations = character_progression.available_specializations
    technique_choice_blocks = character_progression.technique_choice_blocks
    active_technique_choice_blocks = character_progression.active_technique_choice_blocks
    open_technique_choice_blocks = character_progression.open_technique_choice_blocks
    fulfilled_technique_choice_blocks = character_progression.fulfilled_technique_choice_blocks
    violated_technique_choice_blocks = character_progression.violated_technique_choice_blocks
    _build_choice_block_state = character_progression.build_choice_block_state
    active_progression_rules = character_progression.active_progression_rules
    build_trait_validator = character_learning.build_trait_validator
    trait_rank_cost = character_learning.trait_rank_cost
    validate_trait_target_level = character_learning.validate_trait_target_level
    trait_learning_delta_cost = character_learning.trait_learning_delta_cost
    validate_trait_selection = character_learning.validate_trait_selection
    validate_cross_type_trait_selection = character_learning.validate_cross_type_trait_selection

    auto_school_fame_points = character_combat.auto_school_fame_points
    auto_lesson_fame_points = character_combat.auto_lesson_fame_points
    fame_total = character_combat.fame_total
    calculate_initiative = character_combat.calculate_initiative
    calculate_arcane_power = character_combat.calculate_arcane_power
    calculate_potential = character_combat.calculate_potential
    wound_thresholds = character_combat.wound_thresholds
    calculate_defense = character_combat.calculate_defense
    vw = character_combat.vw
    gw = character_combat.gw
    sr = character_combat.sr
    current_wound_stage = character_combat.current_wound_stage
    current_wound_penalty = character_combat.current_wound_penalty
    current_wound_penalty_raw = character_combat.current_wound_penalty_raw
    is_wound_penalty_ignored = character_combat.is_wound_penalty_ignored
    can_act_while_out_of_action = character_combat.can_act_while_out_of_action
    is_wound_incapacitated = character_combat.is_wound_incapacitated

    equipped_weapon_items = character_equipment.equipped_weapon_items
    equipped_armor_items = character_equipment.equipped_armor_items
    equipped_clothing_items = character_equipment.equipped_clothing_items
    equipped_magic_item_items = character_equipment.equipped_magic_item_items
    equipped_shield_items = character_equipment.equipped_shield_items
    weapon_quality_skill_modifier = character_equipment.weapon_quality_skill_modifier
    equipped_weapon_rows = character_equipment.equipped_weapon_rows
    unwieldable_equipped_weapon_ids = character_equipment.unwieldable_equipped_weapon_ids
    equipped_armor_rows = character_equipment.equipped_armor_rows
    equipped_clothing_rows = character_equipment.equipped_clothing_rows
    equipped_magic_item_rows = character_equipment.equipped_magic_item_rows
    equipped_shield_rows = character_equipment.equipped_shield_rows
    armor_zone_protection = character_equipment.armor_zone_protection
    physical_armor_zones = character_equipment.physical_armor_zones
    has_magical_armor_protection = (
        character_equipment.has_magical_armor_protection
    )
    shield_protection = character_equipment.shield_protection
    get_grs = character_equipment.get_grs
    get_bel = character_equipment.get_bel
    load_penalty = character_equipment.load_penalty
    carry_penalty = character_carry.carry_penalty
    skill_load_penalties = character_carry.skill_load_penalties
    natural_flight_blocked_by_load = (
        character_carry.natural_flight_blocked_by_load
    )
    get_ms = character_equipment.get_ms
    get_dmg_modifier_sum = character_equipment.get_dmg_modifier_sum
    km_to_coins = character_equipment.km_to_coins

    def has_technique_learned(self, technique: Technique | int) -> bool:
        """Return whether a technique counts as learned for the character."""
        return self._has_technique_learned(
            self._coerce_technique(technique),
            set(),
            set(),
        )

    def are_technique_requirements_met(self, technique: Technique | int) -> bool:
        """Return whether all structured requirements of a technique are met."""
        return self._requirements_met(
            self._coerce_technique(technique),
            set(),
            set(),
        )

    def is_technique_available(self, technique: Technique | int) -> bool:
        """Return whether a technique is currently available to the character."""
        return self._is_technique_available(
            self._coerce_technique(technique),
            set(),
            set(),
        )

    def technique_state(self, technique: Technique | int) -> TechniqueState:
        """Build the full resolved state for a single technique."""
        technique_obj = self._coerce_technique(technique)
        return self._technique_state_map.get(technique_obj.id) or self._build_technique_state(technique_obj)

    def technique_states(self) -> list[TechniqueState]:
        """Return resolved state data for all techniques of learned schools."""
        return list(self._technique_states_cache)

    def available_techniques(self) -> list[Technique]:
        """Return all techniques that are currently available to learn or use."""
        return [
            self._techniques_by_id[state["technique_id"]]
            for state in self._technique_states_cache
            if state["available"]
        ]

    def effective_passive_techniques(self) -> list[Technique]:
        """Return passive techniques that are learned and currently effective."""
        return [
            self._techniques_by_id[state["technique_id"]]
            for state in self._technique_states_cache
            if state["passive_active"]
        ]

    def activatable_techniques(self) -> list[TechniqueState]:
        """Return learned non-passive techniques together with activation metadata."""
        return [
            state
            for state in self._technique_states_cache
            if state["learned"] and state["available"] and state["technique_type"] != Technique.TechniqueType.PASSIVE
        ]

    def technique_choices(self, technique: Technique | int) -> list[CharacterTechniqueChoice]:
        """Return all persisted character choices for one technique."""
        technique_obj = self._coerce_technique(technique)
        return list(self._technique_choices_by_technique_id.get(technique_obj.id, []))

    def race_choices(self, definition: RaceChoiceDefinition | int) -> list[CharacterRaceChoice]:
        """Return all persisted character race choices for one definition."""
        definition_id = definition.id if isinstance(definition, RaceChoiceDefinition) else int(definition)
        return list(self._race_choices_by_definition_id.get(definition_id, []))

    def is_technique_choice_complete(self, technique: Technique | int) -> bool:
        """Return whether a technique's persistent build choices are fully configured."""
        return self._is_technique_choice_complete(self._coerce_technique(technique))

    def is_race_choice_complete(self, definition: RaceChoiceDefinition | int) -> bool:
        """Return whether one race definition has all required persisted selections."""
        definition_obj = definition if isinstance(definition, RaceChoiceDefinition) else RaceChoiceDefinition.objects.get(pk=definition)
        selected_count = len(self.race_choices(definition_obj))
        if selected_count > definition_obj.max_choices:
            return False
        if definition_obj.is_required and selected_count < definition_obj.min_choices:
            return False
        return True

    def modifier_total_for_skill(self, skill_slug: str, *, specification: str | None = None) -> int:
        """Return all direct skill modifiers for one exact skill slug."""
        return self.modifier_engine.resolve_numeric_total(
            TargetDomain.SKILL,
            skill_slug,
            specification=specification,
        )

    def modifier_total_for_skill_category(self, category_slug: str) -> int:
        """Return all modifiers that target one whole skill category."""
        return self.modifier_engine.resolve_numeric_total(TargetDomain.SKILL_CATEGORY, category_slug)

    def modifier_skill_specifications(self, skill_id: int, skill_slug: str) -> list[str]:
        """Return skill specifications that are made visible by active modifiers."""
        return self.modifier_engine.skill_modifier_specifications(skill_id, skill_slug)

    def skill_rank_max(self, skill_slug: str, *, specification: str | None = None) -> int:
        """Return the learnable maximum rank for one skill row."""
        return self.modifier_engine.resolve_skill_rank_cap(skill_slug, specification=specification)

    def skill_rank_bonus(
        self, skill_slug: str, *, specification: str | None = None,
        learned_rank: int | None = None,
    ) -> int:
        """Return granted ranks, including the gap to a configured minimum."""
        if learned_rank is None:
            learned_rank = int(
                self._skills_map.get(skill_slug, {}).get("level", 0),
            )
        return self.modifier_engine.resolve_skill_rank_bonus(
            skill_slug, specification=specification, learned_rank=learned_rank,
        )

    def skill_rank_cap_metadata(self, skill_slug: str, *, specification: str | None = None) -> dict:
        """Return metadata for matching skill-rank-cap effects."""
        return self.modifier_engine.skill_rank_cap_metadata(skill_slug, specification=specification)

    def modifier_total_for_language(self, language_key: str) -> int:
        """Return all modifiers that target one concrete language or language grouping."""
        return self.modifier_engine.resolve_numeric_total(TargetDomain.LANGUAGE, language_key)

    def modifier_total_for_stat(self, slug: str) -> int:
        """Return all modifiers that target one derived stat slug."""
        if slug in {
            "wound_penalty_ignore",
            "can_act_while_out_of_action",
            "armor_penalty_ignore",
            "shield_penalty_ignore",
        }:
            target_domain = TargetDomain.RULE_FLAG
        elif str(slug).startswith("dmg_"):
            target_domain = TargetDomain.COMBAT
        else:
            target_domain = TargetDomain.DERIVED_STAT
        return self.modifier_engine.resolve_numeric_total(target_domain, slug)

    def modifier_total_for_item(self, item: Item | int) -> int:
        """Return all modifiers that target one specific item."""
        item_id = item.id if isinstance(item, Item) else int(item)
        return self.modifier_engine.resolve_numeric_total(TargetDomain.ITEM, str(item_id))

    def modifier_total_for_item_category(self, item_category: str) -> int:
        """Return all modifiers that target one item category key."""
        return self.modifier_engine.resolve_numeric_total(TargetDomain.ITEM_CATEGORY, item_category)

    def modifier_total_for_specialization(self, specialization: Specialization | int) -> int:
        """Return all modifiers that target one school specialization."""
        specialization_id = specialization.id if isinstance(specialization, Specialization) else int(specialization)
        return self.modifier_engine.resolve_numeric_total(TargetDomain.SPECIALIZATION, str(specialization_id))

    def modifier_total_for_entity(self, entity: Model) -> int:
        """Return all modifiers that target one arbitrary persisted game entity."""
        content_type = ContentType.objects.get_for_model(entity, for_concrete_model=False)
        return self.modifier_engine.resolve_numeric_total(TargetDomain.ENTITY, f"{content_type.id}:{entity.pk}")

    @cached_property
    def modifier_engine(self) -> ModifierEngine:
        """Return the central modifier engine bound to this character engine."""
        return ModifierEngine(self, resolution_mode=self.modifier_resolution_mode)

    def resolve_skill_value(self, skill_slug: str, context: dict | None = None) -> int:
        """Resolve one skill through the central modifier engine."""
        return self.modifier_engine.resolve_skill_value(skill_slug, context=context)

    def resolve_attribute_bonus(self, attribute_slug: str, context: dict | None = None) -> int:
        """Resolve attribute bonus modifiers through the central modifier engine."""
        return self.modifier_engine.resolve_attribute_bonus(attribute_slug, context=context)

    def resolve_attribute_cap_bonus(self, attribute_slug: str, context: dict | None = None) -> int:
        """Resolve attribute-maximum modifiers through the central modifier engine."""
        return self.modifier_engine.resolve_numeric_total(TargetDomain.ATTRIBUTE_CAP, attribute_slug, context=context)

    def resolve_language_level(self, language_slug: str) -> int:
        """Resolve the effective spoken language level after language modifiers."""
        entry = self._languages_map.get(language_slug)
        if (
            entry is None
            and language_slug not in self._language_definitions_by_slug
        ):
            return 0
        base_level = max(
            int(entry.levels) if entry is not None else 0,
            self.free_language_level(language_slug),
        )
        return self.modifier_engine.resolve_language_level(
            language_slug, base_level=base_level,
            is_mother_tongue=bool(entry and entry.is_mother_tongue),
        )

    def effective_language_write(self, language_slug: str) -> bool:
        """Return whether the character can currently write the given language."""
        entry = self._languages_map.get(language_slug)
        if entry is None:
            return False
        return bool(entry.can_write) and (
            int(entry.levels) >= 3
            or self.free_language_level(language_slug) >= 3
        )

    def resolve_derived_stat(self, stat_key: str, context: dict | None = None) -> int:
        """Resolve one derived stat through the central modifier engine."""
        return self.modifier_engine.resolve_derived_stat(stat_key, context=context)

    def resolve_resource(self, resource_key: str, context: dict | None = None) -> int:
        """Resolve one resource key through the central modifier engine."""
        return self.modifier_engine.resolve_resource(resource_key, context=context)

    def artifact_rank(self) -> int:
        """Return the rank supplied by currently active artefact effects."""
        return max(0, int(self.resolve_resource(ARTIFACT_RANK)))

    def resolve_resistances(self, context: dict | None = None):
        """Resolve resistance and immunity state through the central modifier engine."""
        return self.modifier_engine.resolve_resistances(context=context)

    def resolve_movement(
        self, context: dict | None = None, *, include_carry=True,
    ):
        """Resolve movement profile through the central modifier engine."""
        profile = self.modifier_engine.resolve_movement(context=context)
        if (
            include_carry
            and self.character.race.can_fly
            and self.natural_flight_blocked_by_load()
        ):
            profile.blocked_modes.add("fly")
        return profile

    def resolve_combat_profile(self, context: dict | None = None):
        """Resolve combat profile through the central modifier engine."""
        return self.modifier_engine.resolve_combat_profile(context=context)

    def resolve_combat_value(self, target_key: str, context: dict | None = None) -> int:
        """Resolve one numeric combat-profile target through the central modifier engine."""
        return self.modifier_engine.resolve_combat_value(target_key, context=context)

    def resolve_perception_value(self, target_key: str, context: dict | None = None) -> int:
        """Resolve one numeric perception target through the central modifier engine."""
        return self.modifier_engine.resolve_perception_value(target_key, context=context)

    def resolve_flags(self, context: dict | None = None) -> dict[str, bool]:
        """Resolve boolean rule flags through the central modifier engine."""
        return self.modifier_engine.resolve_flags(context=context)

    def resolve_learning_slots(self, target_key: str, context: dict | None = None) -> int:
        """Resolve restricted learning-slot grants through the central modifier engine."""
        return self.modifier_engine.resolve_learning_slots(target_key, context=context)

    def resolve_capabilities(self, context: dict | None = None) -> dict[str, bool]:
        """Resolve capabilities through the central modifier engine."""
        return self.modifier_engine.resolve_capabilities(context=context)

    def resolve_social_profile(self, context: dict | None = None):
        """Resolve social/legal profile through the central modifier engine."""
        return self.modifier_engine.resolve_social_profile(context=context)

    def explain_modifier_resolution(
        self,
        target_domain: str,
        target_key: str,
        context: dict | None = None,
        *,
        specification: str | None = None,
    ) -> list[dict]:
        """Return a debug breakdown for one central modifier target."""
        return self.modifier_engine.explain_resolution(
            (target_domain, target_key),
            context=context,
            specification=specification,
        )

    def modifier_resolution_comparisons(self):
        """Return compare-mode rows collected by the central modifier engine."""
        return self.modifier_engine.comparison_log()

    def attribute_modifier(self, short_name: str) -> int:
        """Convert a base attribute value into its system modifier."""
        if short_name == ATTR_SPEC:
            return 0
        value = self.attributes().get(short_name, 0)
        return value - 5

    def skill_total(self, skill_slug: str) -> int:
        """Return the final resolved value for one skill."""
        return int(self._skill_base(skill_slug)) + int(self._skill_modifiers(skill_slug))

    def weapon_mastery_for_item(self, item: Item | CharacterItem | int | None) -> CharacterWeaponMastery | None:
        """Return the mastered weapon-type entry for one item, if learned."""
        if item is None:
            return None
        if isinstance(item, int):
            item_obj = Item.objects.select_related("weaponstats").filter(pk=item).first()
        else:
            item_obj = item
        if item_obj is None:
            return None
        effective_item = item_obj.item if isinstance(item_obj, CharacterItem) else item_obj
        item_id = getattr(effective_item, "id", None)
        if item_id is None:
            return None
        weapon_type = ItemEngine(item_obj).get_weapon_type()
        if weapon_type:
            mastery = self._weapon_mastery_entries_by_type.get(weapon_type)
            if mastery is not None:
                return mastery
        inferred_weapon_type = infer_weapon_type(
            ItemEngine(item_obj).get_name() if isinstance(item_obj, CharacterItem) else getattr(effective_item, "name", "")
        )
        if inferred_weapon_type:
            mastery = self._weapon_mastery_entries_by_type.get(inferred_weapon_type)
            if mastery is not None:
                return mastery
        return self._weapon_mastery_entries_by_item_id.get(item_id)

    def weapon_mastery_bonus_for_item(self, item: Item | int | None) -> tuple[int, int]:
        """Return maneuver/damage bonuses from Waffenmeister for one concrete weapon."""
        mastery = self.weapon_mastery_for_item(item)
        return self.weapon_mastery_bonus_for_entry(mastery)

    def weapon_mastery_bonus_for_entry(self, mastery: CharacterWeaponMastery | None) -> tuple[int, int]:
        """Return maneuver/damage bonuses for one mastered weapon entry from school level progression."""
        school_entry = self._weapon_master_school_entry
        if mastery is None or school_entry is None:
            return 0, 0
        return mastery.maneuver_damage_bonus(school_entry.level)

    def weapon_mastery_quality_bonus_for_item(self, item: Item | int | None) -> int:
        """Return the crafting quality-step bonus for one mastered weapon type."""
        mastery = self.weapon_mastery_for_item(item)
        if mastery is None:
            return 0
        return mastery.quality_step_bonus()

    def weapon_mastery_arcana_bonus_capacity(self) -> int:
        """Return how many +1/+1 bonus-capacity unlocks the character learned."""
        return sum(
            1
            for entry in self._weapon_mastery_arcana_entries
            if entry.kind == CharacterWeaponMasteryArcana.ArcanaKind.BONUS_CAPACITY
        )

    def weapon_mastery_arcana_runes(self) -> list:
        """Return the runes learned through Waffenmeister arcana progression."""
        return [
            entry.rune
            for entry in self._weapon_mastery_arcana_entries
            if entry.kind == CharacterWeaponMasteryArcana.ArcanaKind.RUNE and entry.rune_id
        ]

    def skill_breakdown(self, skill_slug: str) -> SkillBreakdown | SkillError:
        """Return a detailed breakdown of a skill calculation."""
        skill_definition = self._skill_definitions_by_slug.get(skill_slug)
        if skill_definition is None:
            return {"skill_slug": skill_slug, "error": "skill not found"}

        learned_info = self.skills().get(skill_slug)
        attr_short = (
            learned_info["attribute"]
            if learned_info is not None
            else getattr(skill_definition.attribute, "short_name", ATTR_SPEC)
        )
        level = int(learned_info["level"]) if learned_info is not None else 0
        level += self.skill_rank_bonus(skill_slug, learned_rank=level)
        attr_val = int(self.attributes().get(attr_short, 0))
        attr_mod = int(self.attribute_modifier(attr_short))

        base = int(self._skill_base(skill_slug))
        mods = int(self._skill_modifiers(skill_slug)) + self._skill_size_modifier(skill_definition)
        total = base + mods

        return {
            "skill_slug": skill_slug,
            "level": level,
            "base_attribute": attr_short,
            "attribute_value": attr_val,
            "attribute_modifier": attr_mod,
            "base": base,
            "modifiers": mods,
            "total": total,
        }

    def _skill_base(self, skill_slug: str) -> int:
        """Calculate the unmodified base value of a skill."""
        skills = self.skills()
        if skill_slug in skills:
            info = skills[skill_slug]
            return (
                int(info["level"]) + self.skill_rank_bonus(skill_slug)
                + int(self.attribute_modifier(info["attribute"]))
            )

        skill_definition = self._skill_definitions_by_slug.get(skill_slug)
        if skill_definition is None:
            return 0
        return (
            self.skill_rank_bonus(skill_slug)
            + self.attribute_modifier(
                getattr(skill_definition.attribute, "short_name", ATTR_SPEC)
            )
        )

    def _build_technique_state(
        self,
        technique: Technique,
        learned_stack: set[int] | None = None,
        available_stack: set[int] | None = None,
    ) -> TechniqueState:
        """Resolve all relevant school, path, requirement, and learning flags."""
        learned_stack = set() if learned_stack is None else learned_stack
        available_stack = set() if available_stack is None else available_stack

        required_level = int(technique.level or 0)
        school_level = self.school_level(technique.school_id)
        selected_path = self.selected_school_path(technique.school_id)
        school_known = school_level > 0
        required_level_met = school_level >= required_level
        path_allowed = self._is_path_allowed(technique, selected_path=selected_path)
        requirements_met = False
        if school_known and required_level_met and path_allowed:
            requirements_met = self._requirements_met(
                technique,
                learned_stack,
                available_stack,
                school_level=school_level,
                selected_path=selected_path,
            )

        available = False
        if school_known and required_level_met and path_allowed and requirements_met:
            available = not self._is_excluded_by_learned_techniques(
                technique,
                learned_stack,
                available_stack,
            )

        explicitly_learned = self._is_technique_explicitly_learned(technique)
        learned = explicitly_learned or self._is_automatic_technique_learned(
            technique,
            learned_stack,
            available_stack,
            available=available,
        )
        choice_count = len(self.technique_choices(technique))
        choices_complete = self._is_technique_choice_complete(technique)
        engine_resolves_effects = self._technique_effect_is_computed(technique) and choices_complete

        activation: TechniqueActivationData | None = None
        if technique.technique_type != Technique.TechniqueType.PASSIVE:
            activation = {
                "action_type": technique.action_type,
                "usage_type": technique.usage_type,
                "activation_cost": technique.activation_cost,
                "activation_cost_resource": technique.activation_cost_resource or None,
            }

        return {
            "technique_id": technique.id,
            "technique_name": technique.name,
            "school_id": technique.school_id,
            "school_name": technique.school.name,
            "school_known": school_known,
            "school_level": school_level,
            "required_level": required_level,
            "required_level_met": required_level_met,
            "path_id": technique.path_id,
            "path_name": technique.path.name if technique.path_id else None,
            "choice_block_id": technique.choice_block_id,
            "choice_block_name": technique.choice_block.name if technique.choice_block_id and technique.choice_block.name else None,
            "choice_block_description": (
                technique.choice_block.description if technique.choice_block_id and technique.choice_block.description else None
            ),
            "selected_path_id": selected_path.id if selected_path else None,
            "selected_path_name": selected_path.name if selected_path else None,
            "choice_target_kind": technique.choice_target_kind,
            "choice_limit": technique.choice_limit,
            "choice_count": choice_count,
            "choices_complete": choices_complete,
            "path_allowed": path_allowed,
            "requirements_met": requirements_met,
            "available": available,
            "explicitly_learned": explicitly_learned,
            "learned": learned,
            "acquisition_type": technique.acquisition_type,
            "technique_type": technique.technique_type,
            "specialization_slot_grants": technique.specialization_slot_grants,
            "engine_resolves_effects": engine_resolves_effects,
            "is_choice_placeholder": technique.is_choice_placeholder,
            "choice_group": technique.choice_group or None,
            "selection_notes": technique.selection_notes or None,
            "passive_active": (
                learned
                and available
                and engine_resolves_effects
                and technique.technique_type == Technique.TechniqueType.PASSIVE
            ),
            "activation": activation,
        }

    def _skill_modifiers(
        self, skill_slug: str, *, specification: str | None = None,
    ) -> int:
        """Resolve wound, armor, direct skill, and category modifiers."""
        info = self.skills().get(skill_slug)
        skill_definition = self._skill_definitions_by_slug.get(skill_slug)
        category_slug = (
            info["category"]
            if info is not None
            else getattr(getattr(skill_definition, "category", None), "slug", None)
        )
        skill_id = info["skill_id"] if info is not None else getattr(skill_definition, "id", None)

        modifier_parts = [
            self.current_wound_penalty(),
            *self.skill_load_penalties(skill_slug),
            self.modifier_total_for_skill(skill_slug, specification=specification),
        ]
        if category_slug:
            modifier_parts.append(
                self.modifier_total_for_skill_category(category_slug)
            )
        if skill_id is not None:
            modifier_parts.append(self._resolve_choice_skill_bonus(skill_id))
            modifier_parts.append(self._resolve_choice_skill_modifiers(skill_id, specification=specification))
        return sum(modifier_parts)

    def _resolve_stat_modifiers(self, slug: str) -> int:
        """Resolve all stat-targeting modifiers for one stat slug."""
        return self.modifier_total_for_stat(slug)

    def _resolve_choice_skill_modifiers(self, skill_id: int, *, specification: str | None = None) -> int:
        """Resolve choice-bound skill modifiers through the central modifier engine."""
        return self.modifier_engine.resolve_choice_skill_modifier_total(skill_id, specification=specification)

    def _resolve_choice_skill_bonus(self, skill_id: int) -> int:
        """Resolve fixed computed bonuses granted by persistent technique choices."""
        return self._choice_skill_bonus_by_skill_id.get(skill_id, 0)

    def _technique_effect_is_computed(self, technique: Technique) -> bool:
        """Return whether the engine should resolve passive effects for this technique."""
        if technique.choice_bonus_value:
            return True
        if (
            technique.id in self._techniques_by_id
            or technique.id in self._race_technique_ids
        ):
            return technique.id in self._computed_technique_ids
        semantic_effects = getattr(technique, "semantic_effects", None)
        return bool(semantic_effects and semantic_effects.filter(active_flag=True).exists())

    def _is_technique_choice_complete(self, technique: Technique) -> bool:
        """Check whether the configured persistent technique choices are fully stored."""
        if self._technique_has_explicit_choice_definitions(technique):
            for definition in self._active_technique_choice_definitions(technique):
                selected_count = len(self._technique_choices_by_definition_id.get(definition.id, []))
                if selected_count > definition.max_choices:
                    return False
                if definition.is_required and selected_count < definition.min_choices:
                    return False
            return True
        if technique.choice_target_kind == Technique.ChoiceTargetKind.NONE:
            return True
        legacy_choices = [choice for choice in self.technique_choices(technique) if choice.definition_id is None]
        return len(legacy_choices) >= technique.choice_limit

    def _technique_has_explicit_choice_definitions(self, technique: Technique) -> bool:
        """Return whether a technique uses definition rows instead of the legacy single-choice fields."""
        return bool(self._active_technique_choice_definitions(technique))

    def _active_technique_choice_definitions(self, technique: Technique) -> list[TechniqueChoiceDefinition]:
        """Return active choice definitions for one technique."""
        return [definition for definition in technique.choice_definitions.all() if definition.is_active]

    def _coerce_school_id(self, school: School | Technique | CharacterSchool | int | None) -> int:
        """Normalize supported school-like inputs to a school id."""
        if isinstance(school, CharacterSchool):
            return school.school_id
        if isinstance(school, Technique):
            return school.school_id
        if isinstance(school, School):
            return school.id
        if school is None:
            raise ValueError("school must not be None")
        return int(school)

    def _coerce_technique(self, technique: Technique | int) -> Technique:
        """Normalize supported technique-like inputs to a technique instance."""
        if isinstance(technique, Technique):
            return technique
        cached = self._techniques_by_id.get(int(technique))
        if cached is not None:
            return cached
        return (
            Technique.objects.select_related("school", "path")
            .get(pk=int(technique))
        )

    def _character_school_techniques(self) -> list[Technique]:
        """Load all techniques that belong to schools the character knows."""
        return self._character_school_technique_list

    def _has_technique_learned(
        self,
        technique: Technique,
        learned_stack: set[int],
        available_stack: set[int],
    ) -> bool:
        """Resolve explicit learning plus automatic technique acquisition."""
        if technique.id in self._technique_learned_cache:
            return self._technique_learned_cache[technique.id]
        if self._is_technique_explicitly_learned(technique):
            self._technique_learned_cache[technique.id] = True
            return True

        return self._is_automatic_technique_learned(
            technique,
            learned_stack,
            available_stack,
        )

    def _is_technique_explicitly_learned(self, technique: Technique) -> bool:
        """Return whether the technique was stored as an explicit character pick."""
        return technique.id in self._manual_learned_technique_ids

    def _is_automatic_technique_learned(
        self,
        technique: Technique,
        learned_stack: set[int],
        available_stack: set[int],
        *,
        available: bool | None = None,
    ) -> bool:
        """Return whether an automatic technique counts as learned right now."""
        if technique.acquisition_type != Technique.AcquisitionType.AUTOMATIC:
            self._technique_learned_cache[technique.id] = False
            return False
        if technique.id in learned_stack:
            return False
        learned_stack.add(technique.id)
        try:
            resolved = False
            if available is not None:
                resolved = available
            else:
                resolved = self._is_technique_available(technique, learned_stack, available_stack)
            self._technique_learned_cache[technique.id] = resolved
            return resolved
        finally:
            learned_stack.remove(technique.id)

    def _is_technique_available(
        self,
        technique: Technique,
        learned_stack: set[int],
        available_stack: set[int],
    ) -> bool:
        """Check school, path, requirements, and exclusions for one technique."""
        if technique.id in self._technique_available_cache:
            return self._technique_available_cache[technique.id]
        if technique.id in available_stack:
            return False
        available_stack.add(technique.id)
        try:
            school_level = self.school_level(technique.school_id)
            selected_path = self.selected_school_path(technique.school_id)
            if school_level <= 0:
                self._technique_available_cache[technique.id] = False
                return False
            if school_level < int(technique.level or 0):
                self._technique_available_cache[technique.id] = False
                return False
            if not self._is_path_allowed(technique, selected_path=selected_path):
                self._technique_available_cache[technique.id] = False
                return False
            if not self._requirements_met(
                technique,
                learned_stack,
                available_stack,
                school_level=school_level,
                selected_path=selected_path,
            ):
                self._technique_available_cache[technique.id] = False
                return False
            resolved = not self._is_excluded_by_learned_techniques(technique, learned_stack, available_stack)
            self._technique_available_cache[technique.id] = resolved
            if not resolved:
                return False
            return True
        finally:
            available_stack.remove(technique.id)

    def _is_path_allowed(
        self,
        technique: Technique,
        *,
        selected_path: SchoolPath | None = None,
    ) -> bool:
        """Check whether the current path choice permits the technique."""
        step = self._career_steps_by_technique.get(technique.id)
        if step and (
            selected_path is None or selected_path.id != step.path_id
        ):
            if not technique.path_id:
                return True
            return (
                technique.id in self._purchased_career_technique_ids
                and self.school_level(step.path.school_id)
                >= step.path.required_school_level
            )
        if not technique.path_id:
            return True
        if selected_path is None:
            selected_path = self.selected_school_path(technique.school_id)
        return (
            selected_path is not None and selected_path.id == technique.path_id
        )

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _career_steps_by_technique(self):
        from charsheet.career_paths import synchronize_career_paths
        from charsheet.models import CareerPathTechnique

        synchronize_career_paths(self._school_entries)
        return {
            step.technique_id: step
            for step in CareerPathTechnique.objects.filter(
                path__additional_progression=True,
                path__school_id__in=self._school_entries,
            ).select_related("path")
        }

    @cached_property
    @sheet_input(key=attrgetter("character"))
    def _purchased_career_technique_ids(self):
        return set(
            self.character.career_path_purchases.filter(
                step__isnull=False,
            ).values_list("step__technique_id", flat=True)
        )

    def career_path_level(self, path):
        from charsheet.career_paths import effective_level

        return effective_level(self.character, path)

    def _requirements_met(
        self,
        technique: Technique,
        learned_stack: set[int],
        available_stack: set[int],
        *,
        school_level: int | None = None,
        selected_path: SchoolPath | None = None,
    ) -> bool:
        """Evaluate all requirement rows as a strict AND conjunction."""
        if technique.id in self._technique_requirement_cache:
            return self._technique_requirement_cache[technique.id]

        school_level = self.school_level(technique.school_id) if school_level is None else school_level
        selected_path = self.selected_school_path(technique.school_id) if selected_path is None else selected_path
        requirements = technique.requirements.all()
        step = self._career_steps_by_technique.get(technique.id)
        if step and not technique.path_id:
            for earlier in step.path.career_steps.filter(
                order__lt=step.order
            ).select_related("technique"):
                if not self._has_technique_learned(
                    earlier.technique, learned_stack, available_stack
                ):
                    self._technique_requirement_cache[technique.id] = False
                    return False
        # Each TechniqueRequirement row is one atomic requirement. All rows must pass.
        for requirement in requirements:
            if (
                requirement.minimum_school_level is not None
                and school_level < requirement.minimum_school_level
            ):
                self._technique_requirement_cache[technique.id] = False
                return False
            if requirement.required_path_id is not None:
                path_level = self.career_path_level(requirement.required_path)
                if (
                    selected_path is None
                    or selected_path.id != requirement.required_path_id
                ) and path_level <= 0:
                    self._technique_requirement_cache[technique.id] = False
                    return False
                minimum = max(
                    (row.minimum_school_level or 0 for row in requirements),
                    default=0,
                )
                if path_level < minimum and (
                    selected_path is None
                    or selected_path.id != requirement.required_path_id
                ):
                    self._technique_requirement_cache[technique.id] = False
                    return False
            if (
                requirement.required_technique_id is not None
                and not self._has_technique_learned(
                    requirement.required_technique,
                    learned_stack,
                    available_stack,
                )
            ):
                self._technique_requirement_cache[technique.id] = False
                return False
            if requirement.required_skill_id is not None:
                if self._skill_levels_by_id.get(requirement.required_skill_id, 0) < (requirement.required_skill_level or 0):
                    self._technique_requirement_cache[technique.id] = False
                    return False
            if requirement.required_trait_id is not None:
                if self._trait_levels.get(requirement.required_trait_id, 0) < (requirement.required_trait_level or 0):
                    self._technique_requirement_cache[technique.id] = False
                    return False
        self._technique_requirement_cache[technique.id] = True
        return True

    def _is_excluded_by_learned_techniques(
        self,
        technique: Technique,
        learned_stack: set[int],
        available_stack: set[int],
    ) -> bool:
        """Check whether any already learned technique excludes this one."""
        if technique.id in self._technique_exclusion_cache:
            return self._technique_exclusion_cache[technique.id]

        excluded_techniques = [
            relation.excluded_technique
            for relation in technique.exclusions.all()
        ]
        excluded_techniques.extend(
            relation.technique
            for relation in technique.excluded_by.all()
        )
        resolved = any(
            self._has_technique_learned(excluded, learned_stack, available_stack)
            for excluded in excluded_techniques
            if not self._different_career_paths(technique, excluded)
        )
        self._technique_exclusion_cache[technique.id] = resolved
        return resolved

    def _different_career_paths(self, technique, excluded):
        """Mastery permits other configured careers while retaining within-path exclusions."""
        step = self._career_steps_by_technique.get(technique.id)
        other = self._career_steps_by_technique.get(excluded.id)
        return bool(
            step
            and other
            and step.path_id != other.path_id
            and step.path.school_id == other.path.school_id
            and self.school_level(step.path.school_id)
            >= step.path.required_school_level
        )
