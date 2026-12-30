"""Shared lesson requirements, costs, display, and activation rules."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import math
from typing import Iterable, Mapping

from django.db import transaction
from django.db.models import Max, Prefetch

from charsheet.fame import spend_personal_fame_rank
from charsheet.models.lessons import (
    CharacterLesson,
    Lesson,
    LessonCost,
    LessonRequirement,
    is_arcane_lesson_school,
)


class LessonRuleError(Exception):
    """Raised when a lesson rule expression or activation is invalid."""


class LessonCostHandler:
    """Extension point for one automatically managed application-cost type."""

    cost_type = ""

    def display(self, cost: LessonCost) -> str:
        return f"{int(cost.value)} {cost.type_label}"

    def is_available(
        self, character, costs: list[LessonCost], context: dict
    ) -> tuple[bool, str]:
        return True, ""

    def deduct(
        self, character, costs: list[LessonCost], context: dict
    ) -> None:
        return None


class ArcanePowerLessonCostHandler(LessonCostHandler):
    cost_type = LessonCost.CostType.ARCANE_POWER

    def is_available(
        self, character, costs: list[LessonCost], context: dict
    ) -> tuple[bool, str]:
        amount = sum(int(cost.value) for cost in costs)
        label = (
            "Blut intelligenter Wesen"
            if context.get("resource_type") == "blood"
            else "KP"
        )
        return (
            context["current_arcane_power"] >= amount,
            f"Nicht genug {label} für diese Lektion.",
        )

    def deduct(
        self, character, costs: list[LessonCost], context: dict
    ) -> None:
        if math.isinf(context["current_arcane_power"]):
            return
        amount = sum(int(cost.value) for cost in costs)
        context["current_arcane_power"] = (
            int(context["current_arcane_power"]) - amount
        )
        if context.get("resource_type") == "blood":
            character.vampire_intelligent_blood = int(
                context["current_arcane_power"]
            )
        else:
            character.current_arcane_power = int(
                context["current_arcane_power"]
            )


class ExperienceLessonCostHandler(LessonCostHandler):
    cost_type = LessonCost.CostType.EXPERIENCE

    def is_available(self, character, costs, context):
        amount = sum(int(cost.value) for cost in costs)
        return (
            character.unlimited_ep or character.current_experience >= amount,
            "Nicht genug EP für diese Lektion.",
        )

    def deduct(self, character, costs, context):
        amount = sum(int(cost.value) for cost in costs)
        if character.unlimited_ep:
            character.used_experience += amount
            character.save(update_fields=["used_experience"])
        else:
            character.current_experience -= amount
            character.save(update_fields=["current_experience"])


class FameLessonCostHandler(LessonCostHandler):
    cost_type = LessonCost.CostType.FAME

    def display(self, cost: LessonCost) -> str:
        return f"{int(cost.value)} RP"

    def is_available(self, character, costs, context):
        amount = sum(int(cost.value) for cost in costs)
        available = (
            character.personal_fame_rank * 10 + character.personal_fame_point
        )
        return available >= amount, "Nicht genug RP für diese Lektion."

    def deduct(self, character, costs, context):
        manual_total = (
            character.personal_fame_rank * 10 + character.personal_fame_point
        )
        category_total = sum(getattr(character, name) for name in (
            "reputation_personal_points",
            "reputation_group_points",
        ))
        if category_total < manual_total:
            character.reputation_personal_points += (
                manual_total - category_total
            )
        cost = sum(int(cost.value) for cost in costs)
        for name in (
            "reputation_personal_points",
            "reputation_group_points",
        ):
            deducted = min(getattr(character, name), cost)
            setattr(character, name, getattr(character, name) - deducted)
            cost -= deducted
        remaining = (
            character.personal_fame_rank * 10 + character.personal_fame_point
            - sum(int(cost.value) for cost in costs)
        )
        character.personal_fame_rank, character.personal_fame_point = divmod(
            remaining, 10
        )
        character.save(
            update_fields=[
                "personal_fame_rank", "personal_fame_point",
                "reputation_personal_points", "reputation_group_points",
            ]
        )


class PersonalFameRankLessonCostHandler(LessonCostHandler):
    cost_type = LessonCost.CostType.PERSONAL_FAME_RANK

    def display(self, cost: LessonCost) -> str:
        amount = int(cost.value)
        unit = (
            "Persönlicher Ruhmrang" if amount == 1
            else "Persönliche Ruhmränge"
        )
        return f"{amount} {unit}"

    def is_available(self, character, costs, context):
        from charsheet.sheet_context import build_fame_partial_context

        amount = sum(int(cost.value) for cost in costs)
        point_cost = int(context.get("fame_point_cost", 0))
        available = build_fame_partial_context(character)[
            "effective_personal_fame_rank"
        ]
        if point_cost:
            remaining = (
                character.personal_fame_rank * 10
                + character.personal_fame_point - point_cost
            )
            engine = context["engine"]
            base_rank = max(
                0, remaining // 10
                + int(engine.resolve_resource("personal_fame_rank")),
            )
            points = max(
                0, remaining % 10
                + int(engine.resolve_resource("personal_fame_point")),
            )
            available = max(
                0,
                base_rank + (
                    points + engine.auto_school_fame_points()
                    + engine.auto_lesson_fame_points()
                ) // 10 - character.artefact_rank - character.sacrifice_rank,
            )
        return available >= amount, "Nicht genug freier Persönlicher Ruhmrang."

    def deduct(self, character, costs, context):
        for _ in range(sum(int(cost.value) for cost in costs)):
            if not spend_personal_fame_rank(character):
                raise LessonRuleError(
                    "Nicht genug freier Persönlicher Ruhmrang."
                )


LESSON_COST_HANDLERS: dict[str, LessonCostHandler] = {}


def register_lesson_cost_handler(handler: LessonCostHandler) -> None:
    """Register or replace the automatic handler for one cost type."""
    if not handler.cost_type:
        raise ValueError("Ein Kosten-Handler benötigt eine Kostenart.")
    LESSON_COST_HANDLERS[str(handler.cost_type)] = handler


register_lesson_cost_handler(ArcanePowerLessonCostHandler())
register_lesson_cost_handler(ExperienceLessonCostHandler())
register_lesson_cost_handler(FameLessonCostHandler())
register_lesson_cost_handler(PersonalFameRankLessonCostHandler())


def format_requirement(requirement: LessonRequirement) -> str:
    kind = requirement.requirement_type
    types = LessonRequirement.RequirementType
    if kind == types.SCHOOL_TECHNIQUE:
        return (
            f"{requirement.required_school.name} – "
            f"{requirement.required_technique.name}"
        )
    if kind == types.SCHOOL_SPECIALISATION:
        return (
            f"{requirement.required_school.name} – "
            f"{requirement.specialisation.name}"
        )
    if kind == types.MAGIC_SCHOOL_LEVEL:
        school = (
            requirement.magic_school.name
            if requirement.magic_school_id
            else "Magieschule"
        )
        return f"{school} {requirement.minimum_value}"
    if kind == types.CLERICAL_MAGIC_LEVEL:
        return f"Klerikale Magie {requirement.minimum_value}"
    if kind == types.DRUID_CIRCLE_LEVEL:
        return f"{requirement.druid_circle.name} {requirement.minimum_value}"
    if kind == types.SPECIFIC_CREATURE:
        return requirement.creature.name
    if kind == types.SCHOOL_LEVEL:
        return (
            f"{requirement.required_school.name} {requirement.minimum_value}"
        )
    if kind == types.SKILL_LEVEL:
        return f"{requirement.required_skill.name} {requirement.minimum_value}"
    if kind == types.LESSON:
        return requirement.required_lesson.name
    if kind == types.ASPECT_LEVEL:
        return f"{requirement.aspect.name} {requirement.minimum_value}"
    if kind == types.ORGANIZATION_LEVEL:
        return (
            f"{requirement.required_organization.name} "
            f"{requirement.minimum_value}"
        )
    if kind == types.TRAIT_LEVEL:
        specification = (
            f": {requirement.required_trait_specification.name}"
            if requirement.required_trait_specification_id
            else ""
        )
        return (
            f"{requirement.required_trait.name}{specification} "
            f"{requirement.minimum_value}"
        )
    return "Ungültige Voraussetzung"


def format_lesson_requirements(lesson: Lesson) -> str:
    grouped = _group_requirements(lesson.requirements.all())
    if not grouped:
        return "Keine"
    packages = [
        " und ".join(format_requirement(row) for row in grouped[number])
        for number in sorted(grouped)
    ]
    if len(packages) == 1:
        return packages[0]
    return " oder ".join(packages)


def lesson_queryset():
    """Load definitions and display targets in a fixed number of queries."""
    requirements = LessonRequirement.objects.select_related(
        "required_school__type",
        "required_technique",
        "specialisation",
        "magic_school__type",
        "druid_circle__school",
        "creature",
        "required_skill",
        "required_lesson",
        "aspect",
        "required_trait",
        "required_trait_specification",
        "required_organization",
    )
    return Lesson.objects.prefetch_related(
        "costs",
        Prefetch("requirements", queryset=requirements),
    ).order_by("name", "id")


def format_cost(cost: LessonCost) -> str:
    suffix = f" – {cost.description}" if cost.description.strip() else ""
    handler = LESSON_COST_HANDLERS.get(str(cost.cost_type))
    label = (
        handler.display(cost)
        if handler is not None
        else f"{int(cost.value)} {cost.type_label}"
    )
    return f"{label}{suffix}"


def validate_cost_groups(
    costs: Iterable[LessonCost],
) -> dict[int, list[LessonCost]]:
    grouped: dict[int, list[LessonCost]] = defaultdict(list)
    for cost in costs:
        number = int(cost.cost_group or 0)
        if number < 1:
            raise LessonRuleError("Kostengruppen müssen mindestens 1 sein.")
        grouped[number].append(cost)
    return grouped


def format_lesson_costs(lesson: Lesson) -> str:
    costs = list(lesson.costs.all())
    if not costs:
        return "Keine"
    grouped = validate_cost_groups(costs)
    packages = [
        " & ".join(format_cost(cost) for cost in grouped[number])
        for number in sorted(grouped)
    ]
    if len(packages) == 1:
        return packages[0]
    return " oder ".join(packages)


@dataclass
class LessonRequirementContext:
    """Request-local snapshot; rebuild after progression changes."""

    school_levels: Mapping[int, int] = field(default_factory=dict)
    learned_technique_ids: set[int] = field(default_factory=set)
    specialization_ids: set[int] = field(default_factory=set)
    creature_ids: set[int] = field(default_factory=set)
    druid_cult_id: int | None = None
    arcane_level: int = 0
    clerical_level: int = 0
    skill_levels: Mapping[int, int] = field(default_factory=dict)
    learned_lesson_ids: set[int] = field(default_factory=set)
    aspect_levels: Mapping[int, int] = field(default_factory=dict)
    organization_levels: Mapping[int, int] = field(default_factory=dict)
    trait_states: Mapping[int, tuple[int, int | None, str]] = field(
        default_factory=dict
    )
    trait_instances: Mapping[int, list[tuple[int, int | None, str]]] = field(
        default_factory=dict,
    )

    @classmethod
    def from_state(
        cls,
        school_levels,
        learned_technique_ids,
        *,
        skill_levels=None,
        learned_lesson_ids=None,
        aspect_levels=None,
        trait_states=None,
        trait_instances=None,
        organization_levels=None,
    ):
        from charsheet.models import School
        from charsheet.religion_rules import is_clerical_school

        schools = (
            School.objects.filter(pk__in=school_levels)
            .select_related("type")
            .prefetch_related(
                "druid_cults",
                "shaman_patrons",
            )
        )
        return cls(
            school_levels=school_levels,
            learned_technique_ids=learned_technique_ids,
            skill_levels=skill_levels or {},
            learned_lesson_ids=learned_lesson_ids or set(),
            aspect_levels=aspect_levels or {},
            trait_states=trait_states or {},
            trait_instances=trait_instances or {},
            organization_levels=organization_levels or {},
            arcane_level=max(
                (
                    school_levels[school.pk]
                    for school in schools
                    if is_arcane_lesson_school(school)
                ),
                default=0,
            ),
            clerical_level=max(
                (
                    school_levels[school.pk]
                    for school in schools
                    if is_clerical_school(school)
                ),
                default=0,
            ),
        )

    @classmethod
    def from_character(cls, character, *, engine=None):
        levels = dict(character.schools.values_list("school_id", "level"))
        engine = engine or character.get_engine(refresh=True)
        context = cls.from_state(
            levels,
            {
                row["technique_id"]
                for row in engine.technique_states()
                if row["learned"]
            },
        )
        context.specialization_ids = set(
            character.learned_specializations.values_list(
                "specialization_id", flat=True
            )
        )
        context.creature_ids = set(
            character.creatures.exclude(creature_id=None).values_list(
                "creature_id", flat=True
            )
        )
        skill_levels: dict[int, int] = {}
        for skill_id, level in character.characterskill_set.values_list(
            "skill_id", "level"
        ):
            skill_levels[int(skill_id)] = max(
                skill_levels.get(int(skill_id), 0), int(level)
            )
        context.skill_levels = skill_levels
        context.learned_lesson_ids = set(
            character.learned_lessons.values_list("lesson_id", flat=True)
        )
        context.aspect_levels = dict(
            character.aspect_entries.values_list("aspect_id", "level")
        )
        instances = {}
        for entry in character.charactertrait_set.only(
            "trait_id", "trait_level", "specification_option_id",
            "specification",
        ):
            instances.setdefault(int(entry.trait_id), []).append((
                int(entry.trait_level),
                entry.specification_option_id,
                str(entry.specification or "").strip().casefold(),
            ))
        context.trait_instances = instances
        context.trait_states = {
            trait_id: max(rows, key=lambda row: row[0])
            for trait_id, rows in instances.items()
        }
        from charsheet.models import CharacterDruidCult, CharacterTraitChoice

        context.organization_levels = dict(
            CharacterTraitChoice.objects.filter(
                character_trait__owner=character,
                definition__target_kind="entity",
                definition__is_active=True,
                selected_content_type__app_label="charsheet",
                selected_content_type__model="organization",
                selected_object_id__isnull=False,
            ).values("selected_object_id").annotate(
                level=Max("character_trait__trait_level"),
            ).values_list("selected_object_id", "level")
        )

        context.druid_cult_id = (
            CharacterDruidCult.objects.filter(character=character)
            .values_list(
                "cult_id",
                flat=True,
            )
            .first()
        )
        return context


def _requirement_context(
    character=None,
    context=None,
    engine=None,
    school_levels=None,
    learned_technique_ids=None,
):
    if context is not None:
        return context
    if character is not None:
        return LessonRequirementContext.from_character(
            character, engine=engine
        )
    return LessonRequirementContext.from_state(
        school_levels or {}, learned_technique_ids or set()
    )


def requirement_met(
    requirement: LessonRequirement,
    *,
    character=None,
    context=None,
    engine=None,
    school_levels=None,
    learned_technique_ids=None,
) -> bool:
    state = _requirement_context(
        character,
        context,
        engine,
        school_levels,
        learned_technique_ids,
    )
    kind = requirement.requirement_type
    types = LessonRequirement.RequirementType
    if kind == types.SCHOOL_TECHNIQUE:
        return (
            state.school_levels.get(requirement.required_school_id, 0) > 0
            and requirement.required_technique.school_id
            == requirement.required_school_id
            and requirement.required_technique_id
            in state.learned_technique_ids
        )
    if kind == types.SCHOOL_SPECIALISATION:
        return (
            state.school_levels.get(requirement.required_school_id, 0) > 0
            and requirement.specialisation.school_id
            == requirement.required_school_id
            and requirement.specialisation_id in state.specialization_ids
        )
    if kind == types.MAGIC_SCHOOL_LEVEL:
        if requirement.magic_school_id is None:
            return state.arcane_level >= requirement.minimum_value
        return (
            state.school_levels.get(requirement.magic_school_id, 0)
            >= requirement.minimum_value
        )
    if kind == types.CLERICAL_MAGIC_LEVEL:
        return state.clerical_level >= requirement.minimum_value
    if kind == types.DRUID_CIRCLE_LEVEL:
        return (
            state.druid_cult_id == requirement.druid_circle_id
            and state.school_levels.get(requirement.druid_circle.school_id, 0)
            >= requirement.minimum_value
        )
    if kind == types.SPECIFIC_CREATURE:
        return requirement.creature_id in state.creature_ids
    if kind == types.SCHOOL_LEVEL:
        return (
            state.school_levels.get(requirement.required_school_id, 0)
            >= requirement.minimum_value
        )
    if kind == types.SKILL_LEVEL:
        return (
            state.skill_levels.get(requirement.required_skill_id, 0)
            >= requirement.minimum_value
        )
    if kind == types.LESSON:
        return requirement.required_lesson_id in state.learned_lesson_ids
    if kind == types.ASPECT_LEVEL:
        return (
            state.aspect_levels.get(requirement.aspect_id, 0)
            >= requirement.minimum_value
        )
    if kind == types.ORGANIZATION_LEVEL:
        return (
            state.organization_levels.get(
                requirement.required_organization_id, 0,
            ) >= requirement.minimum_value
        )
    if kind == types.TRAIT_LEVEL:
        instances = state.trait_instances.get(
            requirement.required_trait_id,
            [state.trait_states.get(
                requirement.required_trait_id, (0, None, ""),
            )],
        )
        for level, option_id, legacy_value in instances:
            if level < requirement.minimum_value:
                continue
            if requirement.required_trait_specification_id is None:
                return True
            if option_id == requirement.required_trait_specification_id:
                return True
            if option_id is None and legacy_value == str(
                requirement.required_trait_specification.normalized_name,
            ):
                return True
        return False
    return False


def lesson_requirements_met(
    lesson: Lesson,
    *,
    character=None,
    context=None,
    engine=None,
    school_levels=None,
    learned_technique_ids=None,
) -> bool:
    state = _requirement_context(
        character,
        context,
        engine,
        school_levels,
        learned_technique_ids,
    )
    grouped = _group_requirements(lesson.requirements.all())
    return not grouped or any(
        all(requirement_met(row, context=state) for row in rows)
        for rows in grouped.values()
    )


def missing_requirement_labels(lesson: Lesson, **state) -> list[str]:
    context = _requirement_context(**state)
    grouped = _group_requirements(lesson.requirements.all())
    missing = {
        number: [
            format_requirement(row)
            for row in rows
            if not requirement_met(row, context=context)
        ]
        for number, rows in grouped.items()
    }
    if not missing or any(not rows for rows in missing.values()):
        return []
    if len(missing) == 1:
        return next(iter(missing.values()))
    return [
        " ODER ".join(
            f"({' UND '.join(missing[number])})" for number in sorted(missing)
        )
    ]


def _group_requirements(
    requirements: Iterable[LessonRequirement],
) -> dict[int, list[LessonRequirement]]:
    grouped: dict[int, list[LessonRequirement]] = defaultdict(list)
    for requirement in requirements:
        grouped[int(requirement.requirement_group)].append(requirement)
    return grouped


def potential_budget_guard(character, kp_cost: int) -> dict[str, object]:
    """Future extension hook: no per-round KP ledger exists yet."""
    return {
        "supported": False,
        "allowed": True,
        "required_kp": max(0, int(kp_cost)),
        "remaining_potential": None,
    }


def resolve_activation_costs(
    lesson: Lesson,
    selected_cost_group: int | None = None,
) -> tuple[list[LessonCost], list[LessonCost]]:
    costs = list(lesson.costs.all())
    grouped = validate_cost_groups(costs)
    if not grouped:
        if selected_cost_group is not None:
            raise LessonRuleError("Diese Lektion besitzt keine Kostengruppe.")
        selected = []
    elif len(grouped) == 1:
        only_group = next(iter(grouped))
        if selected_cost_group not in {None, only_group}:
            raise LessonRuleError("Ungültige Kostengruppe.")
        selected = grouped[only_group]
    else:
        if selected_cost_group not in grouped:
            raise LessonRuleError(
                "Es muss genau eine Kostengruppe gewählt werden."
            )
        selected = grouped[selected_cost_group]
    automatic = [
        cost
        for cost in selected
        if str(cost.cost_type) in LESSON_COST_HANDLERS
    ]
    manual = [
        cost
        for cost in selected
        if str(cost.cost_type) not in LESSON_COST_HANDLERS
    ]
    return automatic, manual


@transaction.atomic
def activate_lesson(
    character,
    lesson_id: int,
    selected_cost_group: int | None = None,
    *,
    manual_costs_confirmed: bool = False,
) -> dict:
    character = (
        type(character).objects.select_for_update().get(pk=character.pk)
    )
    entry = (
        CharacterLesson.objects.select_related("lesson")
        .filter(character=character, lesson_id=lesson_id)
        .first()
    )
    if entry is None:
        return {
            "ok": False,
            "error": "unknown_lesson",
            "message": "Diese Lektion wurde nicht erlernt.",
        }
    try:
        automatic, manual = resolve_activation_costs(
            entry.lesson, selected_cost_group
        )
    except LessonRuleError as exc:
        return {
            "ok": False,
            "error": "invalid_cost_selection",
            "message": str(exc),
        }
    if manual and not manual_costs_confirmed:
        return {
            "ok": False,
            "error": "manual_confirmation_required",
            "message": (
                "Manuelle Kosten müssen vor der Aktivierung bestätigt werden."
            ),
            "manual_costs": [format_cost(cost) for cost in manual],
        }
    automatic_by_type: dict[str, list[LessonCost]] = defaultdict(list)
    for cost in automatic:
        automatic_by_type[str(cost.cost_type)].append(cost)
    kp_cost = sum(
        int(cost.value)
        for cost in automatic_by_type.get(LessonCost.CostType.ARCANE_POWER, [])
    )
    potential_check = potential_budget_guard(character, kp_cost)
    if potential_check.get("supported") and not potential_check.get("allowed"):
        return {
            "ok": False,
            "error": "potential_exceeded",
            "message": (
                "Die KP-Kosten überschreiten das verbleibende "
                "Potential dieser Runde."
            ),
            "potential_check": potential_check,
        }
    engine = character.get_engine(refresh=True)
    from charsheet.engine.vampire_engine import VampireRules

    vampire_rules = VampireRules(character)
    if vampire_rules.is_vampire():
        blood = vampire_rules.resource_state()
        current_max = blood.maximum
        current = blood.intelligent
        resource_type = "blood"
        if kp_cost > blood.potential:
            return {
                "ok": False,
                "error": "potential_exceeded",
                "message": (
                    "Die Blutkosten überschreiten das Potential "
                    "dieser Handlung."
                ),
            }
    else:
        current_max = max(0, engine.calculate_arcane_power())
        current = (
            current_max
            if (character.current_arcane_power is None
                or math.isinf(current_max))
            else max(0, int(character.current_arcane_power))
        )
        resource_type = "arcane_power"
    if current < kp_cost:
        return {
            "ok": False,
            "error": "not_enough_kp",
            "message": "Nicht genug KP für diese Lektion.",
        }
    handler_context = {
        "engine": engine,
        "current_arcane_power": current,
        "current_arcane_power_max": current_max,
        "resource_type": resource_type,
        "fame_point_cost": sum(
            int(cost.value)
            for cost in automatic_by_type.get(LessonCost.CostType.FAME, [])
        ),
    }
    for cost_type, costs in automatic_by_type.items():
        handler = LESSON_COST_HANDLERS[cost_type]
        available, message = handler.is_available(
            character, costs, handler_context
        )
        if not available:
            error = (
                "not_enough_kp"
                if cost_type == LessonCost.CostType.ARCANE_POWER
                else "cost_unavailable"
            )
            return {
                "ok": False,
                "error": error,
                "message": message or "Kosten nicht verfügbar.",
            }
    for cost_type, costs in automatic_by_type.items():
        LESSON_COST_HANDLERS[cost_type].deduct(
            character, costs, handler_context
        )
    if LessonCost.CostType.ARCANE_POWER in automatic_by_type:
        update_field = (
            "vampire_intelligent_blood"
            if resource_type == "blood"
            else "current_arcane_power"
        )
        character.save(update_fields=[update_field])
    return {
        "ok": True,
        "lesson_id": int(entry.lesson_id),
        "lesson_name": entry.lesson.name,
        "spent_kp": kp_cost,
        "current_arcane_power": (
            "∞" if math.isinf(current_max)
            else int(handler_context["current_arcane_power"])
        ),
        "current_arcane_power_max": (
            "∞" if math.isinf(current_max) else current_max
        ),
        "resource_type": resource_type,
        "automatic_costs": [format_cost(cost) for cost in automatic],
        "manual_costs": [format_cost(cost) for cost in manual],
        "cost_summary": format_lesson_costs(entry.lesson),
        "potential_check": potential_check,
    }
