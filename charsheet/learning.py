"""Learning-menu processing helpers kept outside the view module."""

from __future__ import annotations

import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from charsheet.advanced_specializations import (
    apply_submission as apply_advanced_specializations,
    plan_submission as plan_advanced_specializations,
    purchase_data,
)
from charsheet.advanced_bonus_specializations import (
    apply_submission as apply_advanced_bonuses,
    plan_submission as plan_advanced_bonuses,
)
from charsheet.advanced_weapon_mastery import (
    apply_submission as apply_advanced_weapon_mastery,
    plan_submission as plan_advanced_weapon_mastery,
)
from charsheet.learning_progression import build_learning_progression_context
from charsheet.learning_progression import build_learning_magic_groups
from charsheet.learning_progression import trait_choice_field_name
from charsheet.learning_progression import trait_purchases_as_ranks
from charsheet.learning_rules import (
    DEFAULT_SCHOOL_MAX_LEVEL,
    calc_attribute_total_cost,
    calc_language_total_cost,
    calc_skill_total_cost,
    school_max_levels,
)
from charsheet.models import (
    AlchemicalBrewStats,
    Aspect,
    Attribute,
    Character,
    CharacterAlmanacBrew,
    CharacterAttribute,
    CharacterAspect,
    CharacterDivineEntity,
    CharacterDruidCult,
    CharacterShamanPatron,
    CharacterLanguage,
    CharacterLesson,
    CharacterCreature,
    CharacterDaemonicPower,
    CharacterCreatureTrait,
    CharacterCreatureTraitChoice,
    CharacterRaceChoice,
    CharacterSchool,
    CharacterSchoolPath,
    SchoolPath,
    CharacterSpell,
    CharacterSpecialization,
    CharacterSpecializationChoice,
    CharacterSkill,
    CharacterTraitChoice,
    CharacterTrait,
    CharacterTechnique,
    CharacterTechniqueChoice,
    CharacterWeaponMastery,
    CharacterWeaponMasteryArcana,
    CharacterVampirePower,
    CharacterVampireTrait,
    DivineEntity,
    DaemonicPower,
    DruidCultAspect,
    Language,
    Organization,
    School,
    ShamanPatron,
    Spell,
    Skill,
    Technique,
    Trait,
    TraitChoiceDefinition,
    CreatureTrait,
    CreatureTraitChoiceDefinition,
    CreatureSpecialSkill,
    WeaponType,
    VampirePower,
    VampireTrait,
)
from charsheet.lesson_rules import (
    LessonRequirementContext, lesson_queryset, missing_requirement_labels,
)
from charsheet.constants import (
    ALCHEMICAL_BREW_LEARNING_SLOT,
    ALCHEMIST_ALMANAC,
    ATTR_ST,
    LANGUAGE_LITERACY_MIN_LEVEL,
    VAMPIRE_ANCHOR_TRAIT_SLUG,
    is_allowed_trait_attribute_choice,
)
from charsheet.religion_rules import (
    divine_entities_for_school,
    divine_entity_count_for_school,
    is_clerical_school,
    is_cult_school,
    is_divine_entity_school,
    selected_divine_entity,
    unique_divine_entity_for_school,
)


def _read_int(post_data, name: str, default: int = 0) -> int:
    """Read one integer from POST-like data with a safe fallback."""
    try:
        return int(post_data.get(name, str(default)))
    except (TypeError, ValueError):
        return default


class LearningSubmissionError(Exception):
    """Raised when a learning submission cannot be applied safely."""


def _is_checked(post_data, name: str) -> bool:
    """Interpret checkbox-like POST values consistently."""
    return str(post_data.get(name, "")).strip().lower() in {"1", "true", "on", "yes"}


def _has_progression_inputs(post_data) -> bool:
    """Return whether the form contains non-EP progression selections."""
    prefixes = (
        "learn_career_path_",
        "learn_school_path_",
        "learn_take_technique_",
        "learn_specialization_pick_",
        "learn_weapon_mastery_weapon_",
        "learn_weapon_mastery_side_",
        "learn_weapon_mastery_arcana_",
        "learn_choice_",
        "learn_organization_rank_",
        "learn_organization_connector_",
        "learn_divine_arcane_spell_",
    )
    return any(str(key).startswith(prefixes) for key in post_data.keys())


def _build_progression_context_with_creatures(character: Character, *, engine=None) -> dict:
    """Build learning progression including pending creature-card trait choices."""
    progression_context = build_learning_progression_context(character, engine=engine)
    active_creature_cards = list(CharacterCreature.objects.filter(owner=character, active=True))
    if not active_creature_cards:
        return progression_context

    from charsheet.sheet_context import build_creature_choice_progression_context

    creature_choice_context = build_creature_choice_progression_context(active_creature_cards)
    if not creature_choice_context["learn_choice_rows"]:
        return progression_context

    progression_context["learn_choice_rows"].extend(creature_choice_context["learn_choice_rows"])
    progression_context["learn_pending_decisions"].extend(creature_choice_context["learn_pending_decisions"])
    progression_context["learn_choice_groups"].append(
        {"name": "Kreaturen", "rows": creature_choice_context["learn_choice_rows"]}
    )
    progression_context["learn_choice_count"] = len(progression_context["learn_choice_rows"])
    progression_context["learn_pending_choice_count"] = len(progression_context["learn_pending_decisions"])
    progression_context["learn_has_pending_choices"] = bool(progression_context["learn_pending_decisions"])
    return progression_context


def _apply_progression_choices(character: Character, post_data, *, magic_engine) -> dict[str, int]:
    """Persist zero-cost progression decisions after EP spending has been applied."""
    summary = {
        "paths": 0,
        "techniques": 0,
        "specializations": 0,
        "choices": 0,
        "daemonic_powers": 0,
    }
    if not _has_progression_inputs(post_data):
        return summary

    def _rebuild_if(dirty: bool) -> tuple:
        if not dirty:
            return engine, progression_context
        new_engine = character.get_engine(refresh=True)
        return new_engine, _build_progression_context_with_creatures(character, engine=new_engine)

    engine = character.get_engine(refresh=True)
    progression_context = _build_progression_context_with_creatures(character, engine=engine)

    for row in progression_context["learn_school_path_rows"]:
        raw_path_id = str(post_data.get(row["field_name"], "")).strip()
        if not raw_path_id:
            continue
        allowed_ids = {str(option["id"]) for option in row["options"]}
        if raw_path_id not in allowed_ids:
            raise LearningSubmissionError(f"{row['school_name']}: Ungueltige Pfadauswahl.")
        path_entry = CharacterSchoolPath(
            character=character,
            school_id=row["school_id"],
            path_id=int(raw_path_id),
        )
        path_entry.full_clean()
        path_entry.save()
        summary["paths"] += 1

    engine, progression_context = _rebuild_if(summary["paths"] > 0)

    for row in progression_context["learn_technique_rows"]:
        if not _is_checked(post_data, row["field_name"]):
            continue
        technique_entry = CharacterTechnique(
            character=character,
            technique_id=row["technique_id"],
        )
        technique_entry.full_clean()
        technique_entry.save()
        summary["techniques"] += 1

    engine, progression_context = _rebuild_if(summary["techniques"] > 0)

    picked_specializations_by_school: dict[int, set[int]] = {}
    for row in progression_context["learn_specialization_rows"]:
        raw_specialization_id = str(post_data.get(row["field_name"], "")).strip()
        if not raw_specialization_id:
            continue
        allowed_ids = {str(option["id"]) for option in row["options"]}
        if raw_specialization_id not in allowed_ids:
            raise LearningSubmissionError(f"{row['school_name']}: Ungueltige Spezialisierungswahl.")
        school_picks = picked_specializations_by_school.setdefault(row["school_id"], set())
        specialization_id = int(raw_specialization_id)
        option = next(
            option
            for option in row["options"]
            if option["id"] == specialization_id
        )
        if specialization_id in school_picks and not option["allow_multiple"]:
            raise LearningSubmissionError(
                f"{row['school_name']}: Dieselbe Spezialisierung kann nicht mehrfach im selben Schritt gewaehlt werden."
            )
        specialization_entry = CharacterSpecialization(
            character=character,
            specialization_id=specialization_id,
        )
        specialization_entry.full_clean()
        specialization_entry.save()
        school_picks.add(specialization_id)
        summary["specializations"] += 1

    engine, progression_context = _rebuild_if(summary["specializations"] > 0)

    weapon_decisions_by_slot: dict[tuple[int, int], dict[str, object]] = {}
    for decision in progression_context["learn_pending_decisions"]:
        kind = decision.get("kind")
        parts = str(decision.get("decision_id") or "").split("-")
        if kind == "weapon_mastery_weapon" and len(parts) >= 5:
            school_id = int(parts[3])
            pick_order = int(parts[4])
            weapon_decisions_by_slot[(school_id, pick_order)] = decision
    for slot_key, weapon_decision in weapon_decisions_by_slot.items():
        school_id, pick_order = slot_key
        side_options = weapon_decision.get("side_options") or []
        if not weapon_decision.get("options") or not side_options:
            continue
        raw_item_value = str(post_data.get(weapon_decision["options"][0]["submit_name"], "")).strip()
        raw_side_value = str(post_data.get(side_options[0]["submit_name"], "")).strip()
        if not raw_item_value and not raw_side_value:
            continue
        weapon_allowed_values = {str(option["submit_value"]) for option in weapon_decision["options"]}
        side_allowed_values = {str(option["submit_value"]) for option in side_options}
        if raw_item_value not in weapon_allowed_values:
            raise LearningSubmissionError(f"{weapon_decision['title']}: Ungueltige Waffenwahl.")
        if raw_side_value not in side_allowed_values:
            raise LearningSubmissionError(f"{weapon_decision['title']}: Ungueltige Bonuswahl.")
        weapon_type = WeaponType.objects.filter(slug=raw_item_value).first()
        if weapon_type is None:
            raise LearningSubmissionError(f"{weapon_decision['title']}: Unbekannter Waffentyp.")
        mastery_entry = CharacterWeaponMastery(
            character=character,
            school_id=school_id,
            weapon_type=weapon_type,
            pick_order=pick_order,
            first_bonus_kind=raw_side_value,
        )
        mastery_entry.full_clean()
        mastery_entry.save()
        summary["choices"] += 1

    engine = character.get_engine(refresh=True)
    progression_context = _build_progression_context_with_creatures(character, engine=engine)

    daemonic_decisions = [
        decision
        for decision in progression_context["learn_pending_decisions"]
        if decision.get("kind") == "daemonic_power" and decision.get("options")
    ]
    allowed_daemonic_submit_names = {
        str(decision["options"][0]["submit_name"])
        for decision in daemonic_decisions
    }
    submitted_daemonic_names = {
        str(field_name)
        for field_name in post_data
        if str(field_name).startswith("learn_choice_daemonic_power_")
        and str(post_data.get(field_name, "")).strip()
    }
    if submitted_daemonic_names - allowed_daemonic_submit_names:
        raise LearningSubmissionError(
            "Ungültige oder nicht zum Charakter gehörende dämonische Kraftwahl."
        )

    for decision in daemonic_decisions:
        option_submit_name = str(decision["options"][0]["submit_name"])
        raw_power_id = str(post_data.get(option_submit_name, "")).strip()
        if not raw_power_id:
            continue
        allowed_values = {
            str(option["submit_value"])
            for option in decision["options"]
        }
        if raw_power_id not in allowed_values:
            raise LearningSubmissionError(
                f"{decision['title']}: Ungültige dämonische Kraft."
            )
        try:
            technique_id = int(str(decision["decision_id"]).rsplit("-", 1)[1])
            power_id = int(raw_power_id)
        except (TypeError, ValueError):
            raise LearningSubmissionError(
                f"{decision['title']}: Ungültige Auswahlreferenz."
            )
        technique = Technique.objects.select_related(
            "granted_daemonic_power_tier",
            "school",
        ).filter(pk=technique_id).first()
        power = DaemonicPower.objects.select_related("tier").filter(pk=power_id).first()
        if technique is None or power is None:
            raise LearningSubmissionError(
                f"{decision['title']}: Technik oder Kraft nicht gefunden."
            )
        state = character.get_engine(refresh=True).technique_state(technique)
        if not state["learned"] or not state["available"]:
            raise LearningSubmissionError(
                f"{technique.name}: Die gewährende Technik ist nicht aktiv."
            )
        if technique.granted_daemonic_power_tier_id is None:
            raise LearningSubmissionError(
                f"{technique.name}: Diese Technik gewährt keine dämonische Kraft."
            )
        if power.tier_id != technique.granted_daemonic_power_tier_id:
            raise LearningSubmissionError(
                f"{power.name}: Die Kraft gehört nicht zum geforderten Tier."
            )
        if CharacterDaemonicPower.objects.filter(
            character=character,
            power=power,
        ).exclude(granting_technique=technique).exists():
            raise LearningSubmissionError(
                f"{power.name}: Diese Kraft wurde bereits über eine andere Technik gewählt."
            )
        ownership = CharacterDaemonicPower(
            character=character,
            power=power,
            granting_technique=technique,
        )
        ownership.full_clean(
            exclude=None,
            validate_unique=True,
            validate_constraints=False,
        )
        CharacterDaemonicPower.objects.update_or_create(
            character=character,
            granting_technique=technique,
            defaults={"power": power},
        )
        summary["daemonic_powers"] += 1

    for decision in progression_context["learn_pending_decisions"]:
        if decision.get("kind") != "weapon_mastery_arcana":
            continue
        if not decision.get("options"):
            continue
        raw_value = str(post_data.get(decision["options"][0]["submit_name"], "")).strip()
        if not raw_value:
            continue
        allowed_values = {str(option["submit_value"]) for option in decision["options"]}
        if raw_value not in allowed_values:
            raise LearningSubmissionError(f"{decision['title']}: Ungueltige Arkana-Wahl.")
        school_id = int(str(decision["decision_id"]).split("-")[2])
        payload = {
            "character": character,
            "school_id": school_id,
        }
        if raw_value == CharacterWeaponMasteryArcana.ArcanaKind.BONUS_CAPACITY:
            payload["kind"] = CharacterWeaponMasteryArcana.ArcanaKind.BONUS_CAPACITY
        elif raw_value.startswith("rune:"):
            payload["kind"] = CharacterWeaponMasteryArcana.ArcanaKind.RUNE
            payload["rune_id"] = int(raw_value.split(":", 1)[1])
        else:
            raise LearningSubmissionError(f"{decision['title']}: Ungueltige Arkana-Wahl.")
        arcana_entry = CharacterWeaponMasteryArcana(**payload)
        arcana_entry.full_clean()
        arcana_entry.save()
        summary["choices"] += 1

    # Track (field_name, raw_value) pairs already saved this submission to avoid
    # processing duplicate field names when multiple open slots share the same name.
    saved_field_name_values: set[tuple[str, str, str]] = set()

    for row in progression_context["learn_choice_rows"]:
        if not row["supported"]:
            continue
        submitted_field_name = row["field_name"]
        raw_value = str(post_data.get(submitted_field_name, "")).strip()
        if (
            not raw_value
            and row.get("choice_scope", "technique") == "technique"
            and "_slot_" in submitted_field_name
        ):
            # Keep already open choice forms usable after the slot-name update.
            submitted_field_name = submitted_field_name.rsplit("_slot_", 1)[0]
            raw_value = str(post_data.get(submitted_field_name, "")).strip()
        if not raw_value:
            continue
        specification = str(post_data.get(
            f"{submitted_field_name}_specification", "",
        )).strip()
        dedup_key = (submitted_field_name, raw_value, specification)
        if dedup_key in saved_field_name_values:
            continue
        saved_field_name_values.add(dedup_key)

        choice_scope = row.get("choice_scope", "technique")
        choice_label = (
            row.get("technique_name") or row.get("race_name")
            or row.get("trait_name") or "Auswahl"
        )
        choice_payload: dict[str, object] = {"character": character}
        choice_model = CharacterTechniqueChoice
        if choice_scope == "specialization":
            choice_model = CharacterSpecializationChoice
            choice_payload.pop("character")
            choice_payload["character_specialization"] = (
                CharacterSpecialization.objects.get(
                    pk=row["character_specialization_id"],
                    character=character,
                )
            )
            choice_payload["definition_id"] = row["definition_id"]
        elif choice_scope == "race":
            choice_model = CharacterRaceChoice
            choice_payload["definition_id"] = row["definition_id"]
        elif choice_scope == "trait":
            trait_row = CharacterTrait.objects.filter(
                owner=character,
                pk=row["character_trait_id"],
            ).first()
            if trait_row is None:
                raise LearningSubmissionError(f"{choice_label}: Vorteil oder Schwaeche nicht gefunden.")
            choice_model = CharacterTraitChoice
            choice_payload.pop("character", None)
            choice_payload["character_trait"] = trait_row
            choice_payload["definition_id"] = row["definition_id"]
        elif choice_scope == "creature_trait":
            card = CharacterCreature.objects.filter(owner=character, pk=row["card_id"], active=True).first()
            if card is None:
                raise LearningSubmissionError(f"{choice_label}: Kreatur nicht gefunden.")
            trait_row = CharacterCreatureTrait.objects.filter(
                creature=card,
                trait_id=row["trait_id"],
                active=True,
            ).first()
            if trait_row is None:
                base_trait = CreatureTrait.objects.filter(
                    creature=card.creature,
                    trait_id=row["trait_id"],
                ).first()
                trait_definition = CreatureTraitChoiceDefinition.objects.get(pk=row["definition_id"]).trait
                trait_row, _created = CharacterCreatureTrait.objects.update_or_create(
                    creature=card,
                    trait=trait_definition,
                    defaults={
                        "base_trait": base_trait,
                        "trait_level": base_trait.trait_level if base_trait is not None else trait_definition.min_level,
                        "active": True,
                        "training_trait_type": CharacterCreatureTrait.TrainingTraitType.NONE,
                        "order": 1000,
                    },
                )
            choice_model = CharacterCreatureTraitChoice
            choice_payload.pop("character", None)
            choice_payload["character_creature_trait"] = trait_row
            choice_payload["definition_id"] = row["definition_id"]
        else:
            choice_payload["technique_id"] = row["technique_id"]
            if row["definition_id"] is not None:
                choice_payload["definition_id"] = row["definition_id"]

        target_kind = row["target_kind"]
        allowed_values = {str(option["value"]) for option in row["options"]}
        if choice_scope == "trait" and row.get("uses_target_options"):
            definition = TraitChoiceDefinition.objects.get(
                pk=row["definition_id"],
            )
            choice_payload.update(
                definition.target_selection_payload(raw_value),
            )
        elif target_kind == "entity" and choice_scope == "trait":
            if raw_value not in allowed_values:
                raise LearningSubmissionError(
                    f"{choice_label}: Ungueltige Auswahl."
                )
            definition = TraitChoiceDefinition.objects.get(
                pk=row["definition_id"]
            )
            choice_payload.update(
                definition.entity_selection_payload(raw_value, specification)
            )
            if definition.uses_nobility_ranks:
                for previous in trait_row.choices.filter(
                    definition=definition,
                ):
                    if not previous.has_valid_title_country:
                        previous.delete()
        elif target_kind == TraitChoiceDefinition.TargetKind.ATTRIBUTE:
            if raw_value not in allowed_values:
                raise LearningSubmissionError(f"{choice_label}: Ungueltige Attributswahl.")
            if choice_scope == "trait" and not is_allowed_trait_attribute_choice(row.get("trait_slug"), raw_value):
                raise LearningSubmissionError(f"{choice_label}: Dieses Attribut ist fuer diese Auswahl nicht erlaubt.")
            attribute = Attribute.objects.filter(short_name=raw_value).first()
            if attribute is None:
                raise LearningSubmissionError(f"{choice_label}: Attribut nicht gefunden.")
            choice_payload["selected_attribute"] = attribute
        elif target_kind == TraitChoiceDefinition.TargetKind.RESOURCE:
            if raw_value not in allowed_values:
                raise LearningSubmissionError(f"{choice_label}: Ungueltige Ressourcenwahl.")
            choice_payload["selected_resource"] = raw_value
        elif target_kind == Technique.ChoiceTargetKind.SKILL:
            if raw_value not in allowed_values:
                raise LearningSubmissionError(f"{choice_label}: Ungueltige Fertigkeitswahl.")
            if (
                choice_scope in {"specialization", "technique", "race"}
                and raw_value.startswith("character-skill:")
            ):
                character_skill = CharacterSkill.objects.get(
                    pk=int(raw_value.split(":", 1)[1]),
                    character=character,
                )
                choice_payload["selected_skill_id"] = character_skill.skill_id
                if choice_scope == "specialization":
                    choice_payload["selected_character_skill"] = (
                        character_skill
                    )
                else:
                    choice_payload["selected_specification"] = (
                        character_skill.specification
                    )
            elif (
                choice_scope == "creature_trait"
                and raw_value.startswith("special:")
            ):
                special_skill_id = int(raw_value.split(":", 1)[1])
                if not CreatureSpecialSkill.objects.filter(pk=special_skill_id).exists():
                    raise LearningSubmissionError(f"{choice_label}: Kreatur-Spezialfertigkeit nicht gefunden.")
                choice_payload["selected_creature_special_skill_id"] = special_skill_id
            else:
                skill_value = raw_value.split(":", 1)[1] if raw_value.startswith("skill:") else raw_value
                choice_payload["selected_skill_id"] = int(skill_value)
                if choice_scope in {"technique", "race"}:
                    skill = Skill.objects.get(pk=int(skill_value))
                    if skill.requires_specification and not specification:
                        raise LearningSubmissionError(
                            f"{skill.name}: Bitte eine Spezifikation angeben."
                        )
                    choice_payload["selected_specification"] = specification
        elif target_kind == Technique.ChoiceTargetKind.SKILL_CATEGORY:
            if raw_value not in allowed_values:
                raise LearningSubmissionError(f"{choice_label}: Ungueltige Kategorienwahl.")
            choice_payload["selected_skill_category_id"] = int(raw_value)
        elif target_kind == Technique.ChoiceTargetKind.ITEM:
            if raw_value not in allowed_values:
                raise LearningSubmissionError(f"{choice_label}: Ungueltige Gegenstandswahl.")
            choice_payload["selected_item_id"] = int(raw_value)
        elif target_kind == Technique.ChoiceTargetKind.ITEM_CATEGORY:
            if raw_value not in allowed_values:
                raise LearningSubmissionError(f"{choice_label}: Ungueltige Gegenstandskategorie.")
            choice_payload["selected_item_category"] = raw_value
        elif target_kind == Technique.ChoiceTargetKind.SPECIALIZATION:
            if raw_value not in allowed_values:
                raise LearningSubmissionError(f"{choice_label}: Ungueltige Spezialisierungswahl.")
            choice_payload["selected_specialization_id"] = int(raw_value)
        elif target_kind == Technique.ChoiceTargetKind.TEXT:
            choice_payload["selected_text"] = raw_value
        else:
            continue

        choice_entry = choice_model(**choice_payload)
        choice_entry.full_clean()
        choice_entry.save()
        summary["choices"] += 1

    return summary


def _reset_invalid_school_progression(character: Character) -> None:
    """Drop school-bound progression data that is no longer valid after level reductions."""
    learned_school_ids = set(character.schools.values_list("school_id", flat=True))
    CharacterSchoolPath.objects.filter(character=character).exclude(
        school_id__in=learned_school_ids
    ).delete()
    CharacterTechniqueChoice.objects.filter(character=character).exclude(
        technique__school_id__in=learned_school_ids
    ).delete()
    CharacterTechnique.objects.filter(character=character).exclude(
        technique__school_id__in=learned_school_ids
    ).delete()

    engine = character.get_engine(refresh=True)
    while True:
        invalid_technique_ids = [
            state["technique_id"]
            for state in engine.technique_states()
            if state["explicitly_learned"]
            and (
                not state["school_known"]
                or not state["required_level_met"]
                or not state["path_allowed"]
            )
        ]
        if not invalid_technique_ids:
            break
        CharacterTechniqueChoice.objects.filter(
            character=character,
            technique_id__in=invalid_technique_ids,
        ).delete()
        CharacterTechnique.objects.filter(
            character=character,
            technique_id__in=invalid_technique_ids,
        ).delete()
        engine = character.get_engine(refresh=True)

    refreshed_engine = character.get_engine(refresh=True)
    permanently_lost_grant_technique_ids = []
    for ownership in CharacterDaemonicPower.objects.filter(
        character=character
    ).select_related("granting_technique"):
        state = refreshed_engine.technique_state(ownership.granting_technique)
        technique = ownership.granting_technique
        permanently_lost = (
            not state["school_known"]
            or not state["required_level_met"]
            or not state["path_allowed"]
            or (
                technique.acquisition_type == Technique.AcquisitionType.CHOICE
                and not state["explicitly_learned"]
            )
        )
        if permanently_lost:
            permanently_lost_grant_technique_ids.append(technique.id)
    if permanently_lost_grant_technique_ids:
        CharacterDaemonicPower.objects.filter(
            character=character,
            granting_technique_id__in=permanently_lost_grant_technique_ids,
        ).delete()

    CharacterSpecialization.objects.filter(character=character).exclude(
        specialization__school_id__in=learned_school_ids
    ).delete()
    CharacterWeaponMastery.objects.filter(character=character).exclude(
        school_id__in=learned_school_ids
    ).delete()
    CharacterWeaponMasteryArcana.objects.filter(character=character).exclude(
        school_id__in=learned_school_ids
    ).delete()
    effective_school_ids = character.get_engine(
        refresh=True,
    ).effective_school_entries().keys()
    CharacterSpell.objects.filter(
        character=character,
        spell__school_id__isnull=False,
    ).exclude(
        spell__school_id__in=effective_school_ids
    ).delete()
    invalid_druid_bindings = CharacterDruidCult.objects.filter(character=character).exclude(
        cult__school_id__in=learned_school_ids
    )
    invalid_druid_cult_ids = list(invalid_druid_bindings.values_list("cult_id", flat=True))
    invalid_druid_aspect_ids = list(
        DruidCultAspect.objects.filter(cult_id__in=invalid_druid_cult_ids).values_list("aspect_id", flat=True)
    )
    if invalid_druid_aspect_ids:
        invalid_spells = CharacterSpell.objects.filter(
            character=character,
            source_kind__in=(
                CharacterSpell.SourceKind.DIVINE_EXTRA,
                CharacterSpell.SourceKind.DIVINE_BONUS,
            ),
            spell__aspect_id__in=invalid_druid_aspect_ids,
        )
        released_slots = invalid_spells.filter(
            source_kind=CharacterSpell.SourceKind.DIVINE_BONUS).count()
        invalid_spells.delete()
        if released_slots:
            character.spent_spell_learning_slots = max(
                0,
                int(character.spent_spell_learning_slots or 0) - released_slots,
            )
            character.save(update_fields=["spent_spell_learning_slots"])
    invalid_druid_bindings.delete()
    CharacterShamanPatron.objects.filter(character=character).exclude(
        patron__school_id__in=learned_school_ids
    ).delete()
    invalid_divine_binding = (
        CharacterDivineEntity.objects.filter(character=character)
        .select_related("entity")
        .first()
    )
    if (
        invalid_divine_binding is not None
        and invalid_divine_binding.school is None
    ):
        entity_name = invalid_divine_binding.entity.name
        invalid_divine_binding.delete()
        religion_cleared = Character.objects.filter(
            pk=character.pk,
            religion=entity_name,
        ).update(religion="")
        if religion_cleared:
            character.religion = ""
    magic_engine = character.get_magic_engine(refresh=True)
    magic_engine.sync_character_magic()
    school_level_map = magic_engine._school_level_map()
    for school_id in learned_school_ids:
        current_level = school_level_map.get(school_id, 0)
        CharacterSpell.objects.filter(
            character=character,
            spell__school_id=school_id,
            spell__grade__gt=current_level,
        ).delete()
    has_arcane = bool(magic_engine._arcane_school_entries())
    has_divine = CharacterAspect.objects.filter(character=character).exists()
    if not has_arcane and not has_divine:
        CharacterSpell.objects.filter(
            character=character,
            spell__school__isnull=True,
            spell__aspect__isnull=True,
            spell__is_divine_extra=False,
        ).delete()

    engine = character.get_engine(refresh=True)
    for school_id in learned_school_ids:
        allowed_count = engine.specialization_slot_count(school_id)
        specialization_entries = [
            entry for entry in engine.character_specializations(school_id)
            if entry.source_choice_id is None and purchase_data(entry) is None
        ]
        if len(specialization_entries) <= allowed_count:
            continue
        removable_ids = [entry.id for entry in specialization_entries[allowed_count:]]
        CharacterSpecialization.objects.filter(id__in=removable_ids).delete()

    weapon_master_school = School.objects.filter(name__iexact="Waffenmeister").first()
    if weapon_master_school and weapon_master_school.id in learned_school_ids:
        school_entry = CharacterSchool.objects.filter(character=character, school=weapon_master_school).first()
        allowed_count = min(int(getattr(school_entry, "level", 0) or 0), 10)
        if allowed_count < 10:
            CharacterWeaponMastery.objects.filter(
                character=character,
                school=weapon_master_school,
                pick_order__gt=allowed_count,
            ).delete()
        arcana_entries = list(
            CharacterWeaponMasteryArcana.objects.filter(
                character=character, school=weapon_master_school, paid_ep=0,
            ).order_by("id")
        )
        if len(arcana_entries) > allowed_count:
            CharacterWeaponMasteryArcana.objects.filter(
                id__in=[entry.id for entry in arcana_entries[allowed_count:]]
            ).delete()


def process_learning_submission(character: Character, post_data) -> tuple[str, str]:
    """Apply one learning-menu submission and return message level plus text."""
    with transaction.atomic():
        locked_character = Character.objects.select_for_update().get(pk=character.pk)
        result = _process_locked_learning_submission(
            locked_character, post_data)
        character.refresh_from_db()
        return result


def _process_locked_learning_submission(character: Character, post_data) -> tuple[str, str]:
    """All planning and validation reads run under the character row lock."""
    post_data = post_data.copy()
    magic_engine = character.get_magic_engine(refresh=True)
    magic_engine.sync_character_magic()
    engine = character.get_engine(refresh=True)
    previous_arcane_power_max = max(0, int(engine.calculate_arcane_power()))
    attribute_limits = {
        limit.attribute.short_name: {
            "min": int(limit.min_value),
            "max": int(limit.max_value) + int(engine.resolve_attribute_cap_bonus(limit.attribute.short_name)),
            "original_max": int(limit.max_value),
        }
        for limit in character.race.raceattributelimit_set.select_related("attribute")
    }
    attribute_rows = {
        row.attribute.short_name: row
        for row in CharacterAttribute.objects.filter(character=character).select_related("attribute")
    }
    skill_defs = {skill.slug: skill for skill in Skill.objects.all()}
    skill_rows = {
        row.skill.slug: row
        for row in CharacterSkill.objects.filter(character=character).select_related("skill")
    }
    language_defs = {language.slug: language for language in Language.objects.all()}
    language_rows = {
        row.language.slug: row
        for row in CharacterLanguage.objects.filter(owner=character).select_related("language")
    }
    trait_defs = {trait.slug: trait for trait in Trait.objects.all()}
    trait_rows = {
        (f"{row.trait.slug}:instance:{row.pk}"
         if row.trait.repeatable else row.trait.slug): row
        for row in CharacterTrait.objects.filter(owner=character).select_related("trait")
    }
    trait_defs.update({key: row.trait for key, row in trait_rows.items()})
    for field in list(post_data):
        if not (field.startswith("learn_trait_add_")
                and field.endswith(":count")):
            continue
        slug = field.removeprefix("learn_trait_add_").removesuffix(":count")
        trait = trait_defs.get(slug)
        if not trait or not trait_purchases_as_ranks(trait):
            return "error", "Ungültiger Trait."
        delta = _read_int(post_data, field, 0)
        owned = sorted(
            row.pk for row in trait_rows.values() if row.trait_id == trait.pk
        )
        limit = settings.DATA_UPLOAD_MAX_NUMBER_FIELDS
        if delta < -len(owned) or (limit is not None and delta > limit):
            return "error", "Ungültige Anzahl."
        for index in range(abs(delta)):
            instance = f"new-{index}" if delta > 0 else owned[-1 - index]
            key = f"learn_trait_add_{slug}:instance:{instance}"
            post_data[key] = "1" if delta > 0 else "-1"
        post_data.pop(field)
    for field in post_data:
        if not str(field).startswith("learn_trait_add_"):
            continue
        key = str(field).removeprefix("learn_trait_add_")
        if ":instance:new-" not in key:
            continue
        trait = trait_defs.get(key.split(":instance:", 1)[0])
        if trait and trait.repeatable:
            trait_defs[key] = trait
    school_defs = {str(school.id): school for school in School.objects.all()}
    school_rows = {
        str(row.school_id): row
        for row in CharacterSchool.objects.filter(character=character)
    }
    school_level_caps = school_max_levels()

    total_cost = 0
    attr_plan: dict[str, int] = {}
    trait_plan: dict[str, int] = {}
    trait_spec_plan: dict[str, tuple[int | None, str]] = {}
    skill_plan: dict[str, int] = {}
    language_plan: dict[str, dict[str, object]] = {}
    school_plan: dict[str, int] = {}
    brew_plan: dict[int, int] = {}
    magic_aspect_plan: dict[int, int] = {}
    vampire_age_add = 0
    vampire_capacity_add = 0
    vampire_power_plan: dict[int, tuple[int, bool]] = {}
    vampire_power_remove_plan: dict[int, int] = {}
    vampire_buyoff_plan: set[int] = set()
    vampire_strength_extension = False
    vampire_disallowed_school_ids: set[int] = set()
    religion_entity_to_bind = None
    has_progression_inputs = _has_progression_inputs(post_data)

    if character.is_vampire:
        from charsheet.engine.vampire_engine import VampireRules

        vampire_rules = VampireRules(character)
        vampire_strength_extension = vampire_rules.can_exceed_strength_race_maximum()
        vampire_disallowed_school_ids = vampire_rules.disallowed_school_ids()
        vampire_age_add = _read_int(post_data, "learn_vampire_age_add", 0)
        vampire_capacity_add = _read_int(post_data, "learn_vampire_capacity_add", 0)
        current_vampire_age_cycle = vampire_rules.age_cycle()
        target_vampire_age_cycle = current_vampire_age_cycle + vampire_age_add
        if target_vampire_age_cycle < 1:
            return "error", "Der Alterszyklus kann nicht unter 1 gesenkt werden."
        if vampire_capacity_add < 0:
            return "error", "Zusätzliche Blutkapazität kann nicht verkauft oder zurückerstattet werden."
        total_cost += (
            vampire_rules.age_cycle_cost(target_vampire_age_cycle)
            - vampire_rules.age_cycle_cost(current_vampire_age_cycle)
        )
        total_cost += vampire_rules.capacity_bonus_cost(vampire_capacity_add)

        owned_vampire_powers = {
            row.power_id: row
            for row in CharacterVampirePower.objects.filter(character=character).select_related("power")
        }
        for key in post_data.keys():
            raw_key = str(key)
            power_remove_match = re.fullmatch(r"learn_vampire_power_remove_(\d+)", raw_key)
            power_match = re.fullmatch(r"learn_vampire_power_(\d+)", raw_key)
            trait_match = re.fullmatch(r"learn_vampire_trait(?:_remove)?_(\d+)", raw_key)
            buyoff_match = re.fullmatch(r"learn_vampire_buyoff_(\d+)", raw_key)
            if power_remove_match:
                power_id = int(power_remove_match.group(1))
                remove_levels = _read_int(post_data, raw_key, 0)
                if remove_levels <= 0:
                    continue
                ownership = owned_vampire_powers.get(power_id)
                if ownership is None:
                    return "error", "Ungültige oder nicht erworbene Vampirkraft."
                current_level = max(1, int(ownership.level or 1))
                if remove_levels > current_level:
                    return "error", "Es können nicht mehr Ränge verlernt werden als vorhanden sind."
                total_cost -= remove_levels * vampire_rules.power_cost(without_weakness=False)
                if remove_levels == current_level and (
                    ownership.purchased_without_weakness or ownership.weakness_bought_off
                ):
                    total_cost -= 5
                vampire_power_remove_plan[power_id] = remove_levels
            elif power_match:
                power_id = int(power_match.group(1))
                add_levels = _read_int(post_data, raw_key, 0)
                if add_levels <= 0:
                    continue
                power = VampirePower.objects.filter(
                    pk=power_id,
                    is_active=True,
                ).exclude(weakness="").exclude(weakness__isnull=True).first()
                if power is None:
                    return "error", "Ungültige Vampirkraft."
                ownership = owned_vampire_powers.get(power_id)
                if ownership is not None and not power.can_be_learned_multiple_times:
                    return "error", "Diese Vampirkraft kann nicht mehrfach erworben werden."
                if ownership is None and add_levels > 1 and not power.can_be_learned_multiple_times:
                    return "error", "Diese Vampirkraft kann nur einmal erworben werden."
                without_weakness = (
                    str(post_data.get(f"learn_vampire_power_weakness_{power_id}", "with")) == "without"
                )
                if ownership is not None and without_weakness:
                    return "error", "Die Schwäche einer erworbenen Kraft wird separat und nur einmal freigekauft."
                total_cost += vampire_rules.power_cost(
                    without_weakness=without_weakness if ownership is None else False
                )
                total_cost += (add_levels - 1) * vampire_rules.power_cost(without_weakness=False)
                vampire_power_plan[power_id] = (add_levels, without_weakness)
            elif trait_match and _read_int(post_data, raw_key, 0) > 0:
                return "error", "Vampirische Vorzüge und Schwächen werden beim Vampirwerden automatisch zugeordnet."
            elif buyoff_match:
                power_id = int(buyoff_match.group(1))
                if _read_int(post_data, raw_key, 0) <= 0:
                    continue
                ownership = owned_vampire_powers.get(power_id)
                if (
                    ownership is None
                    or not str(ownership.power.weakness or "").strip()
                    or ownership.purchased_without_weakness
                    or ownership.weakness_bought_off
                ):
                    return "error", "Ungültiger Schwächenfreikauf."
                total_cost += 5
                vampire_buyoff_plan.add(power_id)

        if set(vampire_power_remove_plan) & vampire_buyoff_plan:
            return "error", "Eine Vampirkraft kann nicht gleichzeitig verlernt und von ihrer Schwäche befreit werden."
        if set(vampire_power_remove_plan) & set(vampire_power_plan):
            return "error", "Eine Vampirkraft kann nicht gleichzeitig gesteigert und verlernt werden."

    def _skill_rank_payload(skill, specification: str | None = None) -> tuple[int, int]:
        max_level = int(engine.skill_rank_max(skill.slug, specification=specification))
        metadata = engine.skill_rank_cap_metadata(skill.slug, specification=specification)
        above_base_cost = int(metadata.get("above_base_cap_cost_ep") or metadata.get("above_base_cost_ep") or 2)
        return max(10, max_level), max(0, above_base_cost)

    def _skill_delta_cost(skill, base_value: int, target_value: int, specification: str | None = None) -> int:
        _max_level, above_base_cost = _skill_rank_payload(skill, specification)
        return (
            calc_skill_total_cost(target_value, above_base_cost=above_base_cost)
            - calc_skill_total_cost(base_value, above_base_cost=above_base_cost)
        )

    for short_name, bounds in attribute_limits.items():
        key = f"learn_attr_add_{short_name}"
        if key not in post_data:
            continue
        add = _read_int(post_data, key, 0)
        base_row = attribute_rows.get(short_name)
        base_value = int(base_row.base_value if base_row else 0)
        target_value = base_value + add
        min_value = int(bounds["min"])
        max_value = int(bounds["max"])
        if target_value < min_value:
            return "error", f"{short_name}: Zielwert ist unter dem Minimum."
        if target_value > max_value:
            return "error", f"{short_name}: Zielwert ist ueber dem Maximum."
        if add == 0:
            continue
        original_max = int(bounds.get("original_max", max_value))
        premium_threshold = (
            original_max - 2
            if vampire_strength_extension and short_name == ATTR_ST
            else None
        )
        step_cost = calc_attribute_total_cost(
            target_value,
            max_value,
            premium_threshold=premium_threshold,
        ) - calc_attribute_total_cost(
            base_value,
            max_value,
            premium_threshold=premium_threshold,
        )
        total_cost += step_cost
        attr_plan[short_name] = add

    planned_advantages = {
        slug: int(row.trait_level)
        for slug, row in trait_rows.items()
        if row.trait.trait_type == Trait.TraitType.ADV
    }
    planned_disadvantages = {
        slug: int(row.trait_level)
        for slug, row in trait_rows.items()
        if row.trait.trait_type == Trait.TraitType.DIS
    }

    for slug, trait in trait_defs.items():
        key = f"learn_trait_add_{slug}"
        if key not in post_data:
            continue
        add = _read_int(post_data, key, 0)
        base_level = int(trait_rows.get(slug).trait_level if slug in trait_rows else 0)
        target_level = base_level + add
        if slug == VAMPIRE_ANCHOR_TRAIT_SLUG and target_level < base_level:
            return "error", "Der Erwerbsanker Vampirismus kann nach dem Erwerb nicht verkauft werden."
        if (
            slug == VAMPIRE_ANCHOR_TRAIT_SLUG
            and base_level <= 0
            and target_level > 0
            and not (
                character.is_at_vampire_baptism_threshold
                and character.vampire_baptism_confirmed
            )
        ):
            return (
                "error",
                "Vampirismus kann im Spiel nur im Rahmen einer bestätigten Bluttaufe bei genau 0 LP erworben werden.",
            )
        removing = target_level == (-1 if trait.min_level == 0 else 0)
        error = engine.validate_trait_target_level(
            trait, 0 if removing else target_level,
        )
        existing_instance = trait_rows.get(slug)
        if existing_instance and not removing:
            maximum = existing_instance.effective_max_level
            replacing_choices = any(
                f"_trait_{existing_instance.pk}_" in str(field)
                for field in post_data
                if str(field).startswith("learn_choice_")
            )
            if (not replacing_choices and maximum is not None
                    and target_level > maximum):
                error = (
                    f"{trait.name}: Stufenbegrenzung des Auswahlziels "
                    "überschritten."
                )
        if error:
            return "error", error
        specification_edit = trait.repeatable and slug in trait_rows and any(
            field in post_data for field in (
                f"learn_trait_spec_option_{slug}",
                f"learn_trait_spec_text_{slug}",
            )
        )
        if (add == 0 and (slug in trait_rows or trait.min_level != 0)
                and not specification_edit):
            continue
        option_id = _read_int(
            post_data, f"learn_trait_spec_option_{slug}", 0
        ) or None
        specification = " ".join(
            str(post_data.get(f"learn_trait_spec_text_{slug}", "") or "").split()
        )
        organization_choices = trait.uses_organization_choices
        if (
            slug in trait_rows
            and f"learn_trait_spec_option_{slug}" not in post_data
            and f"learn_trait_spec_text_{slug}" not in post_data
        ):
            option_id = trait_rows[slug].specification_option_id
            specification = trait_rows[slug].specification
        has_options = trait.specification_options.exists()
        if removing:
            option_id, specification = None, ""
        elif has_options and not organization_choices:
            if option_id is None or not trait.specification_options.filter(
                pk=option_id
            ).exists():
                return "error", f"{trait.name}: Ungültige Spezifikation."
            specification = ""
        elif option_id is not None and not trait.specification_options.filter(
            pk=option_id,
        ).exists():
            return "error", f"{trait.name}: Ungültige Spezifikation."
        elif specification and not trait.has_specification:
            return "error", f"{trait.name}: Spezifikation nicht erlaubt."
        total_cost += engine.trait_learning_delta_cost(trait, base_level, target_level)
        trait_plan[slug] = target_level
        trait_spec_plan[slug] = (option_id, specification)
        target_map = planned_advantages if trait.trait_type == Trait.TraitType.ADV else planned_disadvantages
        if not removing:
            target_map[slug] = target_level
        else:
            target_map.pop(slug, None)

    advantage_issues = engine.validate_trait_selection(Trait.TraitType.ADV, planned_advantages)
    if advantage_issues:
        return "error", advantage_issues[0]
    disadvantage_issues = engine.validate_trait_selection(Trait.TraitType.DIS, planned_disadvantages)
    if disadvantage_issues:
        return "error", disadvantage_issues[0]
    cross_type_issues = engine.validate_cross_type_trait_selection(planned_advantages, planned_disadvantages)
    if cross_type_issues:
        return "error", cross_type_issues[0]

    for slug, skill in skill_defs.items():
        key = f"learn_skill_add_{slug}"
        if key not in post_data:
            continue
        add = _read_int(post_data, key, 0)
        exclusion = engine.modifier_engine.skill_exclusion(slug)
        if add and exclusion["learning"]:
            return "error", f"{skill.name}: {exclusion['reason']}"
        base_value = int(skill_rows.get(slug).level if slug in skill_rows else 0)
        target_value = base_value + add
        if target_value < 0:
            return "error", f"{skill.name}: Zielwert ist unter 0."
        max_level, _above_base_cost = _skill_rank_payload(skill)
        if target_value > max_level:
            return "error", f"{skill.name}: Zielwert ist ueber {max_level}."
        if add == 0:
            continue
        step_cost = _skill_delta_cost(skill, base_value, target_value)
        total_cost += step_cost
        skill_plan[slug] = add

    cs_skill_plan: dict[int, int] = {}
    cs_skill_rows: dict[int, object] = {}
    for key in list(post_data.keys()):
        if not str(key).startswith("learn_skill_cs_"):
            continue
        try:
            cs_id = int(str(key)[len("learn_skill_cs_"):])
        except ValueError:
            continue
        add = _read_int(post_data, key, 0)
        if add == 0:
            continue
        cs_row = CharacterSkill.objects.filter(id=cs_id, character=character).select_related("skill").first()
        if cs_row is None:
            return "error", "Fertigkeit nicht gefunden."
        exclusion = engine.modifier_engine.skill_exclusion(
            cs_row.skill.slug, specification=cs_row.specification,
        )
        if exclusion["learning"]:
            return "error", f"{cs_row.skill.name}: {exclusion['reason']}"
        base_value = int(cs_row.level)
        target_value = base_value + add
        spec_label = f"{cs_row.skill.name}: {cs_row.specification}"
        if target_value < 0:
            return "error", f"{spec_label}: Zielwert ist unter 0."
        max_level, _above_base_cost = _skill_rank_payload(cs_row.skill, cs_row.specification)
        if target_value > max_level:
            return "error", f"{spec_label}: Zielwert ist ueber {max_level}."
        step_cost = _skill_delta_cost(cs_row.skill, base_value, target_value, cs_row.specification)
        total_cost += step_cost
        cs_skill_plan[cs_id] = add
        cs_skill_rows[cs_id] = cs_row

    new_spec_plan: list[dict] = []
    new_skill_data: dict[int, dict] = {}
    for key in list(post_data.keys()):
        m = re.match(r"^learn_new_skill_(slug|spec|level)_(\d+)$", str(key))
        if not m:
            continue
        field = m.group(1)
        n = int(m.group(2))
        new_skill_data.setdefault(n, {})[field] = str(post_data.get(key, "")).strip()
    for n, data in sorted(new_skill_data.items()):
        slug = data.get("slug", "")
        spec = data.get("spec", "").strip()
        try:
            level = int(data.get("level", "0") or "0")
        except ValueError:
            level = 0
        if not slug or not spec or level <= 0:
            continue
        skill = skill_defs.get(slug)
        if skill is None:
            return "error", f"Fertigkeit '{slug}' nicht gefunden."
        exclusion = engine.modifier_engine.skill_exclusion(
            slug, specification=spec,
        )
        if exclusion["learning"]:
            return "error", f"{skill.name}: {exclusion['reason']}"
        if not skill.requires_specification:
            return "error", f"{skill.name}: Spezialisierung nicht erlaubt."
        max_level, _above_base_cost = _skill_rank_payload(skill, spec)
        if level > max_level:
            return "error", f"{skill.name}: {spec}: Zielwert ist ueber {max_level}."
        if CharacterSkill.objects.filter(character=character, skill=skill, specification=spec).exists():
            return "error", f"{skill.name}: {spec}: Eintrag existiert bereits."
        step_cost = _skill_delta_cost(skill, 0, level, spec)
        total_cost += step_cost
        new_spec_plan.append({"skill": skill, "spec": spec, "level": level})

    free_language_choices = set(
        character.int_bonus_languages.values_list("slug", flat=True),
    )
    free_language_remaining = max(
        0, engine.free_language_slots() - len(free_language_choices),
    )
    for slug, language in language_defs.items():
        add_key = f"learn_lang_add_{slug}"
        write_key = f"learn_lang_write_{slug}"
        free_key = f"learn_lang_free_{slug}"
        grant_free = str(post_data.get(free_key, "0")) == "1"
        if (
            add_key not in post_data and write_key not in post_data
            and not grant_free
        ):
            continue
        add = _read_int(post_data, add_key, 0)
        raw_write_change = str(post_data.get(write_key, "0")).strip().lower()
        write_change = (
            1 if raw_write_change in {"1", "true", "on", "yes"}
            else -1 if raw_write_change in {"-1", "false", "off", "no"}
            else 0
        )
        base_row = language_rows.get(slug)
        free_level = engine.free_language_level(slug)
        base_level = max(int(base_row.levels if base_row else 0), free_level)
        base_write = bool(base_row.can_write if base_row else False)
        base_mother = bool(base_row.is_mother_tongue if base_row else False)
        target_level = base_level + add
        target_write = True if write_change > 0 else False if write_change < 0 else base_write
        if grant_free:
            if (
                free_language_remaining < 1 or slug in free_language_choices
                or base_mother or base_level >= 3 or target_level != 3
            ):
                return "error", (
                    "Keine kostenlose Sprache durch den natürlichen "
                    "INT-Mod verfügbar."
                )
            free_language_remaining -= 1
        if target_level < free_level:
            return "error", (
                f"{language.name}: Kostenlose Sprachstufen "
                "können nicht verlernt werden."
            )
        if base_mother and target_level != int(language.max_level):
            return "error", f"{language.name}: Muttersprache kann nicht unter Maximallevel reduziert werden."
        if target_level < 0:
            return "error", f"{language.name}: Zielwert ist unter 0."
        if target_level > int(language.max_level):
            return "error", f"{language.name}: Zielwert ist ueber dem Maximum."
        if add < 0 and target_level < LANGUAGE_LITERACY_MIN_LEVEL:
            target_write = False
        if target_write and target_level < LANGUAGE_LITERACY_MIN_LEVEL:
            return "error", f"{language.name}: Lesen und Schreiben benoetigt Sprachlevel 3."
        if add == 0 and target_write == base_write:
            continue
        step_cost = calc_language_total_cost(
            target_level, target_write, base_mother) - calc_language_total_cost(base_level, base_write, base_mother)
        total_cost += step_cost
        if grant_free:
            total_cost -= 3 - base_level
        language_plan[slug] = {
            "add": 0 if grant_free else add,
            "target_write": target_write,
            "grant_free": grant_free,
        }

    for school_id, school in school_defs.items():
        key = f"learn_school_add_{school_id}"
        if key not in post_data:
            continue
        add = _read_int(post_data, key, 0)
        base_level = int(school_rows.get(school_id).level if school_id in school_rows else 0)
        target_level = base_level + add
        max_level = max(base_level, int(school_level_caps.get(int(school_id), DEFAULT_SCHOOL_MAX_LEVEL)))
        if target_level < 0:
            return "error", f"{school.name}: Zielwert ist unter 0."
        if target_level > max_level:
            return "error", f"{school.name}: Zielwert ist ueber dem Maximum."
        if add == 0:
            continue
        if add > 0 and int(school.id) in vampire_disallowed_school_ids:
            return "error", f"{school.name}: Diese Schule ist durch einen Vampir-Effekt gesperrt."
        total_cost += add * 8
        school_plan[school_id] = add

    lesson_plan: dict[int, int] = {}
    lesson_entries = {
        int(entry.lesson_id): entry
        for entry in CharacterLesson.objects.filter(character=character).select_related("lesson")
    }
    lesson_defs = {
        int(lesson.id): lesson
        for lesson in lesson_queryset()
    }
    for key in post_data.keys():
        if not str(key).startswith("learn_lesson_add_"):
            continue
        try:
            lesson_id = int(str(key).rsplit("_", 1)[-1])
        except ValueError:
            continue
        delta = _read_int(post_data, str(key), 0)
        if delta not in {-1, 0, 1}:
            return "error", "Ungültige Lektionsänderung."
        if delta == 0:
            continue
        lesson = lesson_defs.get(lesson_id)
        if lesson is None:
            return "error", "Lektion nicht gefunden."
        existing = lesson_entries.get(lesson_id)
        if delta > 0:
            if existing is not None:
                return "error", f"{lesson.name}: Diese Lektion wurde bereits gelernt."
            total_cost += int(lesson.purchase_cost)
        else:
            if existing is None:
                return "error", f"{lesson.name}: Diese Lektion wurde nicht gelernt."
            if not existing.can_unlearn:
                return "error", f"{lesson.name}: Diese Lektion kann nicht verlernt werden."
            total_cost -= int(existing.paid_ep)
        lesson_plan[lesson_id] = delta

    brew_input_keys = [
        str(key)
        for key in post_data.keys()
        if str(key).startswith("learn_brew_")
    ]
    if brew_input_keys:
        if not bool(engine.resolve_flags().get(ALCHEMIST_ALMANAC, False)):
            return "error", "Der Alchemistenalmanach ist nicht freigeschaltet."
        known_brew_ids = set(
            CharacterAlmanacBrew.objects
            .filter(character=character)
            .values_list("item_id", flat=True)
        )
        legal_brews = {
            int(stats.item_id): stats
            for stats in AlchemicalBrewStats.objects.select_related("item")
            if int(stats.item_id) not in known_brew_ids
        }
        for key in brew_input_keys:
            try:
                item_id = int(key.rsplit("_", 1)[-1])
            except ValueError:
                continue
            selected = _read_int(post_data, key, 0)
            if selected <= 0:
                continue
            if selected > 1:
                return "error", "Gebräue können nur einmal in den Almanach eingetragen werden."
            brew = legal_brews.get(item_id)
            if brew is None:
                return "error", "Ungültige oder bereits bekannte Gebräu-Auswahl."
            brew_plan[item_id] = int(brew.craft_ep_cost or 0)
            total_cost += int(brew.craft_ep_cost or 0)
        slot_total = int(engine.resolve_learning_slots(ALCHEMICAL_BREW_LEARNING_SLOT))
        remaining_slots = max(0, slot_total - len(known_brew_ids))
        if len(brew_plan) > remaining_slots:
            return "error", "Nicht genug freie Almanach-Slots für diese Gebräue."

    planned_school_levels = {
        school_id: int(row.level)
        for school_id, row in school_rows.items()
    }
    for school_id, add in school_plan.items():
        planned_school_levels[school_id] = int(planned_school_levels.get(school_id, 0)) + int(add)
    try:
        advanced_additions, advanced_removals, advanced_cost = (
            plan_advanced_specializations(
                character, post_data, planned_school_levels,
            )
        )
        bonus_updates, bonus_removals, bonus_cost = plan_advanced_bonuses(
            character, post_data, planned_school_levels,
        )
        weapon_updates, weapon_removals, weapon_cost = (
            plan_advanced_weapon_mastery(
                character, post_data, planned_school_levels,
            )
        )
    except ValidationError as exc:
        return "error", " ".join(exc.messages)
    total_cost += advanced_cost
    total_cost += bonus_cost
    total_cost += weapon_cost
    active_clerical_school_ids = {
        int(school_id)
        for school_id, target_level in planned_school_levels.items()
        if int(target_level) > 0
        and str(school_id) in school_defs
        and is_clerical_school(school_defs[str(school_id)])
    }
    if len(active_clerical_school_ids) > 1:
        return "error", (
            "Es kann nur eine klerikale Schule gelernt werden. "
            "Das gilt auch für Kultist, Druide und Schamane."
        )
    active_divine_school_ids = {
        int(school_id)
        for school_id, target_level in planned_school_levels.items()
        if int(target_level) > 0
        and school_id in school_defs
        and is_divine_entity_school(school_defs[school_id])
    }
    selected_religion_entity = selected_divine_entity(character)
    requested_entity_id = _read_int(post_data, "learn_divine_entity_id", 0)
    if requested_entity_id:
        requested_entity = DivineEntity.objects.filter(
            pk=requested_entity_id,
        ).first()
        if (
            requested_entity is None
            or not any(
                divine_entities_for_school(school_id).filter(
                    pk=requested_entity_id,
                ).exists()
                for school_id in active_divine_school_ids
            )
            or (
                selected_religion_entity is not None
                and selected_religion_entity.pk != requested_entity_id
            )
        ):
            return "error", "Diese Gottheit passt nicht zur klerikalen Schule."
        selected_religion_entity = requested_entity
    positive_clerical_school_ids = {
        int(school_id)
        for school_id, add in school_plan.items()
        if int(add) > 0 and is_divine_entity_school(school_defs[school_id])
    }
    for school_id in positive_clerical_school_ids:
        school = school_defs[str(school_id)]
        if selected_religion_entity is not None:
            if not divine_entities_for_school(school_id).filter(
                pk=selected_religion_entity.pk,
            ).exists():
                return "error", (
                    f"{school.name}: Diese klerikale Schule passt nicht zur gewaehlten Religion "
                    f"{selected_religion_entity.name}."
                )
        else:
            if len(active_divine_school_ids) > 1:
                return "error", (
                    f"{school.name}: Bitte zuerst eine passende Religion waehlen, bevor eine weitere "
                    "klerikale Schule gesteigert wird."
                )
            candidate_entity = unique_divine_entity_for_school(school_id)
            if candidate_entity is None:
                entity_count = divine_entity_count_for_school(school_id)
                if entity_count > 1 and is_cult_school(school):
                    continue
                if entity_count > 1:
                    return "error", (
                        f"{school.name}: Mehrere goettliche Wesen nutzen diese klerikale Schule. "
                        "Bitte zuerst eine passende Religion waehlen."
                    )
                return "error", f"{school.name}: Kein goettliches Wesen fuer diese klerikale Schule gefunden."

    if (
        selected_religion_entity is not None
        and any(
            divine_entities_for_school(school_id).filter(
                pk=selected_religion_entity.pk,
            ).exists()
            for school_id in active_divine_school_ids
        )
    ):
        religion_entity_to_bind = selected_religion_entity
    elif len(active_divine_school_ids) == 1:
        religion_entity_to_bind = unique_divine_entity_for_school(next(iter(active_divine_school_ids)))

    magic_spell_selection: set[int] = set()
    paid_arcane_spell_selection: set[int] = set()
    arcane_free_spell_selection: dict[int, tuple[int, int]] = {}
    bonus_spells = set()
    divine_arcane_spell_selection: dict[int, int] = {}
    magic_input_keys = [
        str(key)
        for key in post_data.keys()
        if str(key).startswith(
            (
                "learn_magic_spell_",
                "learn_arcane_extra_spell_",
                "learn_arcane_free_spell_",
                "learn_bonus_spell_",
                "learn_divine_arcane_spell_",
                "learn_magic_aspect_",
            )
        )
    ]
    has_magic_aspect_inputs = any(
        key.startswith("learn_magic_aspect_")
        for key in magic_input_keys
    )
    legal_bonus_aspect_map = {}
    if has_magic_aspect_inputs:
        legal_bonus_aspect_map = {
            row["aspect_id"]: {
                "base": int(row.get("base_level", 0) or 0),
                "max": int(row.get("max_level", 0) or 0),
            }
            for group in _build_learning_magic_groups(character)
            for row in group["rows"]
            if row["kind"] == "magic_aspect"
        }
    for key in magic_input_keys:
        if key.startswith(("learn_magic_spell_", "learn_arcane_extra_spell_")):
            spell_id = int(key.split("_")[-1])
            selected = _read_int(post_data, key, 0)
            if selected <= 0:
                continue
            if spell_id in magic_spell_selection:
                continue
            magic_spell_selection.add(spell_id)
            spell = Spell.objects.filter(pk=spell_id).first()
            if key.startswith("learn_arcane_extra_spell_"):
                if spell is None or not spell.school_id:
                    return "error", "Ungueltige Zauberauswahl."
                paid_arcane_spell_selection.add(spell_id)
            if spell is not None and spell.is_divine_extra:
                total_cost += int(spell.grade)
        elif key.startswith("learn_arcane_free_spell_"):
            selected = _read_int(post_data, key, 0)
            if selected <= 0:
                continue
            match = re.fullmatch(r"learn_arcane_free_spell_(\d+)_(\d+)_(\d+)", key)
            if not match or selected != 1:
                return "error", "Ungueltige Freizauber-Auswahl."
            school_id, granted_level, spell_id = map(int, match.groups())
            if spell_id in arcane_free_spell_selection:
                return "error", "Ein Zauber kann nur einmal gelernt werden."
            arcane_free_spell_selection[spell_id] = (school_id, granted_level)
        elif key.startswith("learn_bonus_spell_"):
            selected = _read_int(post_data, key, 0)
            if not selected:
                continue
            match = re.fullmatch(r"learn_bonus_spell_(\d+)", key)
            if not match or selected != 1:
                return "error", "Ungültige Zusatzzauber-Auswahl."
            bonus_spells.add(int(match.group(1)))
        elif key.startswith("learn_divine_arcane_spell_"):
            match = re.match(r"^learn_divine_arcane_spell_(\d+)_(\d+)$", key)
            if not match or _read_int(post_data, key, 0) <= 0:
                continue
            granted_level = int(match.group(1))
            spell_id = int(match.group(2))
            if granted_level in divine_arcane_spell_selection and divine_arcane_spell_selection[granted_level] != spell_id:
                return "error", f"Arkane Gabe Grad {granted_level}: Es kann nur ein Zauber gewaehlt werden."
            divine_arcane_spell_selection[granted_level] = spell_id
        elif key.startswith("learn_magic_aspect_"):
            aspect_id = int(key.split("_")[-1])
            add = _read_int(post_data, key, 0)
            if add == 0:
                continue
            limits = legal_bonus_aspect_map.get(aspect_id)
            if limits is None:
                return "error", "Ungueltige Aspekt-Auswahl."
            base_level = int(limits["base"])
            max_add = int(limits["max"]) - base_level
            min_add = -base_level
            if add < min_add or add > max_add:
                return "error", "Ungueltige Aspekt-Auswahl."
            total_cost += add * 4
            magic_aspect_plan[aspect_id] = add

    has_ep_changes = any((
        attr_plan, trait_plan, skill_plan, cs_skill_plan, new_spec_plan,
        language_plan, school_plan, brew_plan, magic_aspect_plan, lesson_plan,
        vampire_age_add, vampire_capacity_add, vampire_power_plan,
        vampire_power_remove_plan, vampire_buyoff_plan,
        advanced_additions, advanced_removals,
        bonus_updates, bonus_removals,
    ))

    has_magic_selections = any((
        bonus_spells,
        magic_spell_selection,
        arcane_free_spell_selection,
        divine_arcane_spell_selection,
    ))

    if total_cost == 0 and not has_ep_changes and not has_progression_inputs and not has_magic_selections:
        return "info", "Keine Lernkosten erkannt."

    if not character.is_npc and total_cost > int(character.current_experience):
        return "error", "Nicht genug aktuelle EP fuer diese Lernkosten."

    lesson_summary = {"learned": 0, "unlearned": 0}
    unlearned_brew_count = 0
    rank_changes = 0

    try:
        with transaction.atomic():
            edited_definitions = []
            for entry in trait_rows.values():
                if not entry.trait.repeatable:
                    continue
                for definition in entry.trait.choice_definitions.filter(
                    is_active=True,
                ):
                    kind = ("combined" if definition.uses_target_options
                            else definition.target_kind)
                    field = trait_choice_field_name(
                        kind, entry.pk, definition.pk,
                    )
                    if field and any(
                        name == field or name.startswith(field + "_")
                        for name in post_data
                    ):
                        entry.choices.filter(definition=definition).delete()
                        edited_definitions.append((entry, definition))
            for short_name, add in attr_plan.items():
                attr_row = attribute_rows.get(short_name)
                if attr_row is None:
                    continue
                attr_row.base_value = int(attr_row.base_value) + add
                attr_row.save(update_fields=["base_value"])

            for slug, target_level in trait_plan.items():
                trait = trait_defs[slug]
                trait_row = trait_rows.get(slug)
                option_id, specification = trait_spec_plan.get(
                    slug, (None, "")
                )
                if trait_row is None:
                    if target_level < trait.min_level:
                        continue
                    trait_row = CharacterTrait.objects.create(
                        owner=character,
                        trait=trait,
                        trait_level=target_level,
                        specification_option_id=option_id,
                        specification=specification,
                    )
                    trait_rows[slug] = trait_row
                    if trait.repeatable:
                        for definition in trait.choice_definitions.all():
                            kind = (
                                "combined" if definition.uses_target_options
                                else definition.target_kind
                            )
                            old = trait_choice_field_name(
                                kind, slug.split(":instance:", 1)[1]
                                if ":instance:new-" in slug else trait.pk,
                                definition.pk,
                            )
                            new = trait_choice_field_name(
                                kind, trait_row.pk, definition.pk,
                            )
                            for field in list(post_data):
                                if (field == old
                                        or field.startswith(old + "_")):
                                    post_data[new + field[len(old):]] = (
                                        post_data.pop(field)[0]
                                        if hasattr(post_data, "getlist")
                                        else post_data.pop(field)
                                    )
                    if slug == VAMPIRE_ANCHOR_TRAIT_SLUG:
                        character.__dict__.pop("_is_vampire_cache", None)
                        character.vampire_baptism_confirmed = False
                        character.save(update_fields=["vampire_baptism_confirmed"])
                        CharacterVampireTrait.objects.bulk_create(
                            [
                                CharacterVampireTrait(character=character, trait=trait)
                                for trait in VampireTrait.objects.filter(is_active=True)
                            ],
                            ignore_conflicts=True,
                        )
                elif target_level < trait.min_level:
                    trait_row.delete()
                    trait_rows.pop(slug, None)
                else:
                    trait_row.trait_level = target_level
                    trait_row.specification_option_id = option_id
                    trait_row.specification = specification
                    trait_row.save(
                        update_fields=[
                            "trait_level",
                            "specification_option",
                            "specification",
                        ]
                    )

            for slug, add in skill_plan.items():
                skill = skill_defs[slug]
                skill_row = skill_rows.get(slug)
                if skill_row is None:
                    if add <= 0:
                        continue
                    skill_row = CharacterSkill.objects.create(character=character, skill=skill, level=add)
                    skill_rows[slug] = skill_row
                else:
                    target_level = int(skill_row.level) + add
                    if target_level <= 0:
                        skill_row.delete()
                        skill_rows.pop(slug, None)
                    else:
                        skill_row.level = target_level
                        skill_row.save(update_fields=["level"])

            for cs_id, add in cs_skill_plan.items():
                cs_row = cs_skill_rows[cs_id]
                target_level = int(cs_row.level) + add
                if target_level <= 0:
                    cs_row.delete()
                else:
                    cs_row.level = target_level
                    cs_row.save(update_fields=["level"])

            for entry in new_spec_plan:
                CharacterSkill.objects.create(
                    character=character,
                    skill=entry["skill"],
                    level=entry["level"],
                    specification=entry["spec"],
                )

            for slug, payload in language_plan.items():
                add = int(payload["add"])
                target_write = bool(payload["target_write"])
                if payload["grant_free"]:
                    character.int_bonus_languages.add(language_defs[slug])
                language_row = language_rows.get(slug)
                if language_row is None:
                    if add < 1 and not target_write:
                        continue
                    language_row = CharacterLanguage.objects.create(
                        owner=character,
                        language=language_defs[slug],
                        levels=add,
                        can_write=target_write,
                        is_mother_tongue=False,
                    )
                    language_rows[slug] = language_row
                else:
                    target_level = int(language_row.levels) + add
                    if target_level <= 0 and not target_write and not bool(language_row.is_mother_tongue):
                        language_row.delete()
                        language_rows.pop(slug, None)
                        continue
                    language_row.levels = target_level
                    language_row.can_write = target_write
                    language_row.save(update_fields=["levels", "can_write"])

            for school_id, add in school_plan.items():
                school_row = school_rows.get(school_id)
                if school_row is None:
                    if add <= 0:
                        continue
                    school_row = CharacterSchool.objects.create(
                        character=character,
                        school=school_defs[school_id],
                        level=add,
                    )
                    school_rows[school_id] = school_row
                else:
                    target_level = int(school_row.level) + add
                    if target_level <= 0:
                        school_row.delete()
                        school_rows.pop(school_id, None)
                    else:
                        school_row.level = target_level
                        school_row.save(update_fields=["level"])

            if vampire_age_add or vampire_capacity_add:
                if vampire_age_add:
                    character.vampire_age_cycle = (
                        max(1, int(character.vampire_age_cycle or 1)) + vampire_age_add
                    )
                if vampire_capacity_add:
                    character.vampire_blood_capacity_bonus = int(character.vampire_blood_capacity_bonus or 0) + vampire_capacity_add
                fields = []
                if vampire_age_add:
                    fields.append("vampire_age_cycle")
                if vampire_capacity_add:
                    fields.append("vampire_blood_capacity_bonus")
                character.save(update_fields=fields)

            for power_id, (add_levels, without_weakness) in vampire_power_plan.items():
                entry = CharacterVampirePower.objects.filter(
                    character=character,
                    power_id=power_id,
                ).first()
                if entry is None:
                    entry = CharacterVampirePower(
                        character=character,
                        power_id=power_id,
                        level=add_levels,
                        purchased_without_weakness=without_weakness,
                    )
                else:
                    entry.level = max(1, int(entry.level or 1)) + add_levels
                entry.full_clean()
                entry.save()

            for power_id, remove_levels in vampire_power_remove_plan.items():
                entry = CharacterVampirePower.objects.get(character=character, power_id=power_id)
                target_level = max(1, int(entry.level or 1)) - remove_levels
                if target_level <= 0:
                    entry.delete()
                else:
                    entry.level = target_level
                    entry.full_clean()
                    entry.save(update_fields=["level"])

            for power_id in vampire_buyoff_plan:
                entry = CharacterVampirePower.objects.select_related("power").get(
                    character=character,
                    power_id=power_id,
                )
                entry.weakness_bought_off = True
                entry.full_clean()
                entry.save(update_fields=["weakness_bought_off"])

            if religion_entity_to_bind is not None:
                CharacterDivineEntity.objects.update_or_create(
                    character=character,
                    defaults={"entity": religion_entity_to_bind},
                )
                if (character.religion or "") != religion_entity_to_bind.name:
                    character.religion = religion_entity_to_bind.name
                    character.save(update_fields=["religion"])

            active_school_ids = {
                int(row.school_id)
                for row in CharacterSchool.objects.filter(character=character, level__gt=0)
            }
            shaman_patrons = list(
                ShamanPatron.objects.filter(school_id__in=active_school_ids).order_by("school_id", "id")
            )
            if shaman_patrons:
                patron = next(
                    (entry for entry in shaman_patrons if entry.slug == "ursprung"),
                    shaman_patrons[0] if len(shaman_patrons) == 1 else None,
                )
                if patron is not None:
                    CharacterShamanPatron.objects.update_or_create(
                        character=character,
                        defaults={"patron": patron},
                    )

            for aspect_id, add in magic_aspect_plan.items():
                aspect = Aspect.objects.filter(pk=aspect_id).first()
                if aspect is None:
                    raise LearningSubmissionError("Aspekt nicht gefunden.")
                aspect_entry = CharacterAspect.objects.filter(
                    character=character,
                    aspect=aspect,
                    is_bonus_aspect=True,
                ).first()
                if aspect_entry is None:
                    if add < 1:
                        raise LearningSubmissionError("Ungueltige Aspekt-Auswahl.")
                    aspect_entry = CharacterAspect(
                        character=character,
                        aspect=aspect,
                        level=add,
                        is_bonus_aspect=True,
                    )
                    aspect_entry.full_clean()
                    aspect_entry.save()
                    continue
                target_level = int(aspect_entry.level) + int(add)
                if target_level <= 0:
                    aspect_entry.delete()
                else:
                    aspect_entry.level = target_level
                    aspect_entry.full_clean()
                    aspect_entry.save(update_fields=["level"])

            for item_id in brew_plan:
                brew_entry = CharacterAlmanacBrew(
                    character=character,
                    item_id=item_id,
                )
                brew_entry.full_clean()
                brew_entry.save()

            character.get_engine(refresh=True)
            magic_engine = character.get_magic_engine(refresh=True)
            magic_engine.sync_character_magic()

            if any(int(add) < 0 for add in school_plan.values()):
                almanac_slot_total = max(
                    0,
                    int(
                        character
                        .get_engine(refresh=True)
                        .resolve_learning_slots(ALCHEMICAL_BREW_LEARNING_SLOT)
                    ),
                )
                known_brews = list(
                    CharacterAlmanacBrew.objects
                    .filter(character=character)
                    .order_by("learned_at", "id")
                )
                excess_brews = known_brews[almanac_slot_total:]
                if excess_brews:
                    excess_item_ids = [entry.item_id for entry in excess_brews]
                    brew_refund = sum(
                        int(cost or 0)
                        for cost in AlchemicalBrewStats.objects
                        .filter(item_id__in=excess_item_ids)
                        .values_list("craft_ep_cost", flat=True)
                    )
                    CharacterAlmanacBrew.objects.filter(
                        id__in=[entry.id for entry in excess_brews],
                    ).delete()
                    total_cost -= brew_refund
                    unlearned_brew_count = len(excess_brews)

            if magic_spell_selection or arcane_free_spell_selection:
                if magic_spell_selection.intersection(arcane_free_spell_selection):
                    raise LearningSubmissionError("Ein Zauber kann nur einmal gelernt werden.")
                legal_spell_rows = [
                    row
                    for group in _build_learning_magic_groups(character, magic_engine=magic_engine)
                    for row in group["rows"]
                    if row["kind"] == "magic_spell"
                    and not str(row.get("cart_key", "")).startswith("divine-arcane:")
                ]
                legal_paid_spell_rows = {}
                available_by_source = {
                    key: int(source["remaining"])
                    for key, source in magic_engine.get_spell_learning_slot_source_summaries().items()
                }
                for spell_id, (school_id, granted_level) in arcane_free_spell_selection.items():
                    row = next((
                        row for row in legal_spell_rows
                        if int(row["spell_id"]) == spell_id
                        and row.get("cart_key") == f"free:{school_id}:{granted_level}:{spell_id}"
                    ), None)
                    if row is None:
                        raise LearningSubmissionError(
                            f"Stufe {granted_level}: Ungueltige Freizauber-Auswahl oder zu hoher Zaubergrad."
                        )
                    legal_paid_spell_rows[spell_id] = row
                    key = str(row["slot_source_key"])
                    available_by_source[key] -= 1

                # Validate older forms against individual levels as well.
                legacy_rows = {
                    spell_id: [row for row in legal_spell_rows if int(row["spell_id"]) == spell_id]
                    for spell_id in magic_spell_selection
                }
                for spell_id in sorted(
                    magic_spell_selection,
                    key=lambda spell_id: -int(legacy_rows[spell_id][0]["grade"]) if legacy_rows[spell_id] else 0,
                ):
                    row = next((
                        row for row in legacy_rows[spell_id]
                        if int(row.get("slot_cost", 1)) == 0
                        or available_by_source.get(str(row["slot_source_key"]), 0) > 0
                    ), None)
                    if (row is None or spell_id in paid_arcane_spell_selection) and legacy_rows[spell_id]:
                        candidate = legacy_rows[spell_id][0]
                        if str(candidate.get("filter_source_key", "")).startswith("school:"):
                            row = {
                                **candidate,
                                "granted_level": None,
                                "slot_cost": 0,
                                "slot_source_cost": 0,
                                "slot_source_key": "",
                                "learning_cost": 2,
                            }
                    if row is None:
                        raise LearningSubmissionError("Ungueltige Zauberauswahl.")
                    legal_paid_spell_rows[spell_id] = row
                    if int(row.get("slot_cost", 1)):
                        available_by_source[str(row["slot_source_key"])] -= 1
                    elif str(row.get("filter_source_key", "")).startswith("school:"):
                        total_cost += 2
                if not character.is_npc and total_cost > int(character.current_experience):
                    raise LearningSubmissionError("Nicht genug aktuelle EP fuer diese Lernkosten.")
                selected_spell_ids = magic_spell_selection.union(arcane_free_spell_selection)
                known_spell_ids = set(CharacterSpell.objects.filter(character=character).values_list("spell_id", flat=True))
                if selected_spell_ids.intersection(known_spell_ids):
                    raise LearningSubmissionError("Ungueltige Zauberauswahl.")

                selected_slots_by_source: dict[str, int] = {}
                source_limits: dict[str, tuple[str, int]] = {}
                for spell_id in selected_spell_ids:
                    row = legal_paid_spell_rows[int(spell_id)]
                    if int(row.get("slot_cost", 1)) == 0:
                        continue
                    source_key = str(row.get("slot_source_key") or "")
                    if not source_key:
                        raise LearningSubmissionError("Ungueltige Zauber-Slot-Quelle.")
                    selected_slots_by_source[source_key] = selected_slots_by_source.get(source_key, 0) + int(
                        row.get("slot_cost", 1) or 1
                    )
                    source_limits[source_key] = (
                        str(row.get("slot_source_name") or "Zauberquelle"),
                        int(row.get("slot_source_remaining", 0) or 0),
                    )
                for source_key, selected_count in selected_slots_by_source.items():
                    source_name, remaining_count = source_limits[source_key]
                    if selected_count > remaining_count:
                        raise LearningSubmissionError(
                            f"{source_name}: Nicht genug verfuegbare gebundene Zauber-Slots."
                        )

                spell_map = {
                    s.id: s for s in Spell.objects.filter(pk__in=selected_spell_ids).select_related("school", "aspect")
                }
                for spell_id in selected_spell_ids:
                    spell = spell_map.get(spell_id)
                    if spell is None:
                        raise LearningSubmissionError("Zauber nicht gefunden.")
                    if spell_id in arcane_free_spell_selection:
                        source_kind = CharacterSpell.SourceKind.ARCANE_FREE
                    else:
                        source_kind = (
                            CharacterSpell.SourceKind.ARCANE_EXTRA if spell.school_id else CharacterSpell.SourceKind.DIVINE_EXTRA
                        )
                    spell_entry = CharacterSpell(
                        character=character,
                        spell=spell,
                        source_kind=source_kind,
                        granted_for_level=legal_paid_spell_rows[spell_id].get("granted_level"),
                        learned_at=timezone.now(),
                        notes=(
                            f"Für {spell.grade} EP gelernt." if spell.is_divine_extra
                            else "Für 2 EP gelernt." if not legal_paid_spell_rows[spell_id].get("granted_level")
                            else ""
                        ),
                    )
                    spell_entry.full_clean()
                    spell_entry.save()

                character.spent_spell_learning_slots = int(character.spent_spell_learning_slots or 0) + sum(
                    int(legal_paid_spell_rows[spell_id].get("slot_cost", 1))
                    for spell_id in selected_spell_ids
                )
                character.save(update_fields=["spent_spell_learning_slots"])

            if divine_arcane_spell_selection:
                choice_rows = list(magic_engine.get_divine_arcane_spell_choices())
                for granted_level, spell_id in divine_arcane_spell_selection.items():
                    choice_row = next(
                        (
                            row for row in choice_rows
                            if int(row["granted_level"]) == int(granted_level)
                            and int(spell_id) in {int(spell.id) for spell in row["options"]}
                        ),
                        None,
                    )
                    if choice_row is None:
                        raise LearningSubmissionError(f"Arkane Gabe Grad {granted_level}: Keine gueltige Auswahl verfuegbar.")
                    spell = Spell.objects.select_related("school", "aspect").filter(pk=int(spell_id)).first()
                    if spell is None:
                        raise LearningSubmissionError("Zauber nicht gefunden.")
                    entity = DivineEntity.objects.filter(pk=int(choice_row["entity_id"])).first()
                    if entity is None:
                        raise LearningSubmissionError("Goettliche Quelle fuer arkane Gabe nicht gefunden.")
                    spell_entry = CharacterSpell(
                        character=character,
                        spell=spell,
                        source_kind=CharacterSpell.SourceKind.DIVINE_ARCANE_GRANTED,
                        granted_by_entity=entity,
                        granted_for_level=int(granted_level),
                        uses_divine_school_level=True,
                        ignore_critical_fumble_table=True,
                    )
                    spell_entry.full_clean()
                    spell_entry.save()

            apply_advanced_specializations(
                character, advanced_additions, advanced_removals,
            )
            apply_advanced_bonuses(character, bonus_updates, bonus_removals)
            apply_advanced_weapon_mastery(
                character, weapon_updates, weapon_removals,
            )
            _reset_invalid_school_progression(character)
            from charsheet.career_paths import purchase as purchase_career_path

            career_cost = 0
            for key in post_data.keys():
                if not str(key).startswith("learn_career_path_"):
                    continue
                value = str(post_data.get(key, "")).strip()
                if value != "1":
                    continue
                try:
                    path_id, step_value = (
                        str(key)
                        .removeprefix("learn_career_path_")
                        .split("_", 1)
                    )
                    career_cost += purchase_career_path(
                        character, int(path_id), step_value
                    )
                except (ValueError, SchoolPath.DoesNotExist):
                    raise LearningSubmissionError("Ungültige Laufbahnauswahl.")
            if bonus_spells:
                if (len(bonus_spells) > magic_engine.remaining_bonus_spells()
                        or not bonus_spells.issubset(
                            spell.pk
                            for spell in magic_engine.bonus_spell_options()
                        )):
                    raise LearningSubmissionError(
                        "Keine freie oder gültige Zusatzzauber-Auswahl.",
                    )
                for spell_id in sorted(bonus_spells):
                    CharacterSpell.objects.create(
                        character=character, spell_id=spell_id,
                        source_kind=CharacterSpell.SourceKind.BONUS,
                    )

            progression_summary = _apply_progression_choices(
                character, post_data, magic_engine=magic_engine,
            )
            for entry, definition in edited_definitions:
                if not CharacterTrait.objects.filter(pk=entry.pk).exists():
                    continue
                count = entry.choices.filter(definition=definition).count()
                if definition.is_required and count < definition.min_choices:
                    raise LearningSubmissionError(
                        f"{entry.trait.name}: Erforderliche Auswahl fehlt.",
                    )
            for field_name in post_data:
                prefixes = {
                    "learn_organization_rank_": "selected_organization_rank",
                    "learn_organization_connector_": "organization_connector",
                }
                prefix = next((
                    value for value in prefixes
                    if str(field_name).startswith(value)
                ), None)
                if prefix is None:
                    continue
                choice = CharacterTraitChoice.objects.filter(
                    pk=_read_int(
                        {"id": str(field_name).removeprefix(prefix)}, "id", 0,
                    ),
                    character_trait__owner=character,
                ).first()
                if choice is None:
                    raise LearningSubmissionError("Ungültige Rang-Auswahl.")
                field = prefixes[prefix]
                value = str(post_data[field_name]).strip()
                if field == "organization_connector":
                    value = " ".join(value.split())
                if field == "selected_organization_rank" and (
                    value not in choice.organization_rank_options
                ):
                    raise LearningSubmissionError(
                        "Ungültiger Rang für diese Stufe.",
                    )
                if field == "organization_connector" and (
                    len(value) > 50 or not (
                        choice.custom_organization_name
                        or isinstance(choice.selected_entity, Organization)
                    )
                ):
                    raise LearningSubmissionError(
                        "Ungültiges Verbindungswort zur Organisation.",
                    )
                if getattr(choice, field) != value:
                    setattr(choice, field, value)
                    choice.save(update_fields=[field])
                    rank_changes += 1

            direct_removals = {
                lesson_id for lesson_id, delta in lesson_plan.items() if delta < 0
            }
            addition_ids = {
                lesson_id for lesson_id, delta in lesson_plan.items() if delta > 0
            }
            removal_ids = set(direct_removals)
            lesson_defs.update({
                lesson.pk: lesson
                for lesson in lesson_queryset().filter(pk__in=addition_ids)
            })
            lesson_context = LessonRequirementContext.from_character(character)

            for lesson_id in addition_ids:
                lesson = lesson_defs[lesson_id]
                if not lesson.requirements_satisfied_by(
                        character, context=lesson_context):
                    missing = ", ".join(
                        missing_requirement_labels(
                            lesson,
                            context=lesson_context,
                        )
                    )
                    raise LearningSubmissionError(
                        f"{lesson.name}: Voraussetzungen nicht erfüllt"
                        + (f" ({missing})." if missing else ".")
                    )

            if removal_ids:
                CharacterLesson.objects.filter(
                    character=character,
                    lesson_id__in=removal_ids,
                ).delete()
            lesson_summary["unlearned"] = len(direct_removals)
            for lesson_id in addition_ids:
                CharacterLesson.objects.create(
                    character=character,
                    lesson=lesson_defs[lesson_id],
                    acquisition_type=CharacterLesson.AcquisitionType.EXPERIENCE,
                    paid_ep=int(lesson_defs[lesson_id].purchase_cost),
                )
                lesson_summary["learned"] += 1

            if not character.is_npc and total_cost > int(
                character.current_experience
            ):
                raise LearningSubmissionError(
                    "Nicht genug aktuelle EP für diese Lernkosten."
                )
            if character.is_npc:
                character.used_experience = max(
                    0,
                    int(character.used_experience) + total_cost,
                )
                character.save(update_fields=["used_experience"])
            else:
                character.current_experience = max(
                    0,
                    int(character.current_experience) - total_cost,
                )
                character.save(update_fields=["current_experience"])
            # Recheck sources changed by traits, choices or items in this POST.
            final_engine = character.get_engine(refresh=True)
            final_modifiers = final_engine.modifier_engine
            changed_skills = [
                (slug, None) for slug in skill_plan
            ] + [
                (row.skill.slug, row.specification)
                for row in cs_skill_rows.values()
            ] + [
                (entry["skill"].slug, entry["spec"])
                for entry in new_spec_plan
            ]
            for slug, specification in changed_skills:
                final_modifiers.require_skill_available(
                    slug, action="learning", specification=specification,
                )
            refreshed_magic_engine = character.get_magic_engine(refresh=True)
            refreshed_magic_engine.sync_character_magic()
            refreshed_magic_engine.normalize_current_arcane_power(
                previous_max=previous_arcane_power_max,
                persist=True,
            )
    except LearningSubmissionError as exc:
        return "error", str(exc)
    except ValidationError as exc:
        if hasattr(exc, "messages") and exc.messages:
            return "error", " ".join(str(message) for message in exc.messages)
        return "error", str(exc)

    parts: list[str] = []
    if rank_changes:
        parts.append("Rang-Auswahl gespeichert")
    if total_cost + career_cost > 0:
        parts.append(f"{total_cost + career_cost} EP ausgegeben")
    elif total_cost < 0:
        parts.append(f"{abs(total_cost)} EP erstattet")
    if lesson_summary["learned"]:
        parts.append(f"{lesson_summary['learned']} Lektion(en) gelernt")
    if bonus_updates:
        parts.append("Bonus-Spezialisierungen gesteigert")
    if weapon_updates:
        parts.append("Waffenmeister-Erweiterungen gelernt")
    if advanced_additions:
        parts.append(
            f"{len(advanced_additions)} zusätzliche Spezialisierung(en) gelernt"
        )
    if advanced_removals:
        parts.append(
            f"{len(advanced_removals)} zusätzliche Spezialisierung(en) verlernt"
        )
    if lesson_summary["unlearned"]:
        parts.append(f"{lesson_summary['unlearned']} Lektion(en) verlernt")
    elif total_cost < 0:
        parts.append(f"{abs(total_cost)} EP erhalten")
    if progression_summary["paths"]:
        parts.append(f"{progression_summary['paths']} Pfadwahl(en) gespeichert")
    if progression_summary["techniques"]:
        parts.append(f"{progression_summary['techniques']} Technik(en) gelernt")
    if progression_summary["specializations"]:
        parts.append(f"{progression_summary['specializations']} Spezialisierung(en) vergeben")
    if progression_summary["choices"]:
        parts.append(f"{progression_summary['choices']} Auswahl(en) gespeichert")
    if progression_summary["daemonic_powers"]:
        parts.append(
            f"{progression_summary['daemonic_powers']} dämonische Kraft/Kräfte gewählt"
        )
    if magic_aspect_plan:
        parts.append(f"{sum(magic_aspect_plan.values())} Aspektstufe(n) gelernt")
    if brew_plan:
        parts.append(f"{len(brew_plan)} Gebräu(e) gelernt")
    if unlearned_brew_count:
        parts.append(f"{unlearned_brew_count} Gebräu(e) verlernt")
    learned_spell_count = (
        len(magic_spell_selection)
        + len(arcane_free_spell_selection)
        + len(divine_arcane_spell_selection)
        + len(bonus_spells)
    )
    if learned_spell_count:
        parts.append(f"{learned_spell_count} Zauber gelernt")
    if not parts and has_ep_changes:
        parts.append("Aenderungen gespeichert")
    if not parts:
        return "info", "Keine Lernkosten erkannt."
    return "success", f"Lernen abgeschlossen: {', '.join(parts)}."


def _build_learning_magic_groups(
    character: Character,
    *,
    magic_engine=None,
) -> list[dict[str, object]]:
    """Build legal magic rows for learning validation and rendering."""
    return build_learning_magic_groups(character, magic_engine=magic_engine)
