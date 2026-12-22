"""Learning-related CharacterEngine helpers."""

from __future__ import annotations

from charsheet.modifiers import CharacterBuildValidator, TraitBuildRule
from charsheet.models import Trait


def build_trait_validator(engine, trait_type: str, *, max_disadvantage_cp: int | None = None) -> CharacterBuildValidator:
    """Build a persisted-trait validator for the requested trait family."""
    rules: dict[str, TraitBuildRule] = {}
    trait_rows = Trait.objects.filter(trait_type=trait_type).prefetch_related(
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
            available_for_gender=trait.is_available_for_gender(
                engine.character.gender,
            ),
            available_for_race=trait.is_available_for_race(
                engine.character.race_id
            ),
            cp_cost=int(trait.points_per_level) if trait_type == Trait.TraitType.ADV else 0,
            cp_refund=int(trait.points_per_level) if trait_type == Trait.TraitType.DIS else 0,
            cp_cost_by_rank=(
                trait.progression_cost_curve()
                if trait_type == Trait.TraitType.ADV else ()
            ),
            cp_refund_by_rank=(
                trait.progression_cost_curve()
                if trait_type == Trait.TraitType.DIS else ()
            ),
            min_rank=int(trait.min_level),
            max_rank=trait.effective_max_level,
            repeatable=(
                trait.effective_max_level is None
                or trait.effective_max_level > 1
            ),
            mutually_exclusive_with=tuple(sorted(mutually_exclusive)),
        )
    cap = int(max_disadvantage_cp) if max_disadvantage_cp is not None else 10**9
    return CharacterBuildValidator(rules=rules, max_disadvantage_cp=cap)


def trait_rank_cost(engine, trait: Trait, level: int) -> int:
    """Return the base rank cost used for post-creation trait retraining."""
    return trait.cost_for_level(level)


def validate_trait_target_level(engine, trait: Trait, target_level: int) -> str | None:
    """Validate one post-learning trait level or legacy zero-level removal."""
    level = int(target_level)
    if level < 0:
        return f"{trait.name}: Zielwert ist unter 0."
    if level == 0:
        return None
    if level < int(trait.min_level):
        return f"{trait.name}: Zielwert ist unter dem Minimum."
    if (
        trait.effective_max_level is not None
        and level > trait.effective_max_level
    ):
        return f"{trait.name}: Zielwert ist ueber dem Maximum."
    return None


def trait_learning_delta_cost(engine, trait: Trait, base_level: int, target_level: int) -> int:
    """Return the EP cost for changing trait ranks in the learning menu."""
    return abs(trait.cost_for_level(target_level) - trait.cost_for_level(base_level))


def validate_trait_selection(engine, trait_type: str, selected_levels: dict[str, int]) -> list[str]:
    """Validate one final trait selection and return user-facing messages."""
    validator = engine.build_trait_validator(trait_type, max_disadvantage_cp=None)
    combined = {}
    issues = []
    for key, level in selected_levels.items():
        slug = key.split(":instance:", 1)[0]
        issues.extend(validator.validate({slug: level}))
        combined[slug] = max(combined.get(slug, 0), level)
    issues.extend(validator.validate(combined))
    if not issues:
        return []
    trait_names = {
        trait.slug: trait.name
        for trait in Trait.objects.filter(trait_type=trait_type)
    }
    messages: list[str] = []
    for issue in issues:
        message = str(issue.message)
        for slug, name in trait_names.items():
            message = message.replace(f"'{slug}'", f"'{name}'")
        messages.append(message)
    return messages


def validate_cross_type_trait_selection(
    engine,
    selected_advantages: dict[str, int],
    selected_disadvantages: dict[str, int],
) -> list[str]:
    """Validate exclusions between advantages and disadvantages."""
    def combine(values):
        result = {}
        for key, level in values.items():
            slug = key.split(":instance:", 1)[0]
            result[slug] = max(result.get(slug, 0), level)
        return result

    selected_advantages = combine(selected_advantages)
    selected_disadvantages = combine(selected_disadvantages)
    zero_level_slugs = set(Trait.objects.filter(
        slug__in=set(selected_advantages) | set(selected_disadvantages),
        min_level=0,
    ).values_list("slug", flat=True))
    active_advantages = {
        slug for slug, level in selected_advantages.items()
        if int(level) > 0 or (int(level) == 0 and slug in zero_level_slugs)
    }
    active_disadvantages = {
        slug for slug, level in selected_disadvantages.items()
        if int(level) > 0 or (int(level) == 0 and slug in zero_level_slugs)
    }
    if not active_advantages or not active_disadvantages:
        return []
    selected_slugs = active_advantages | active_disadvantages
    trait_rows = {
        trait.slug: trait
        for trait in Trait.objects.filter(slug__in=selected_slugs).prefetch_related(
            "exclusions__excluded_trait",
            "excluded_by__trait",
        )
    }
    for slug, trait in trait_rows.items():
        opposing_selection = active_disadvantages if trait.trait_type == Trait.TraitType.ADV else active_advantages
        excluded_slugs = {
            relation.excluded_trait.slug
            for relation in trait.exclusions.all()
        }
        excluded_slugs.update(
            relation.trait.slug
            for relation in trait.excluded_by.all()
        )
        conflict = sorted(excluded_slugs & opposing_selection)
        if conflict:
            conflict_slug = conflict[0]
            conflict_trait = trait_rows.get(conflict_slug) or Trait.objects.filter(slug=conflict_slug).first()
            conflict_name = conflict_trait.name if conflict_trait else conflict_slug
            return [f"'{trait.name}' und '{conflict_name}' schliessen sich gegenseitig aus."]
    return []
