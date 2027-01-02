"""Django admin configuration for character sheet domain models."""

import json
from collections import defaultdict
from copy import copy, deepcopy

from . import creature_builder_admin  # noqa: F401
from .source_admin import SourceAdminMixin

from django.contrib import admin, messages
from django.contrib.admin.views.main import ChangeList
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME, ActionForm
from django.contrib.admin.widgets import FilteredSelectMultiple
from django import forms
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import NON_FIELD_ERRORS, ObjectDoesNotExist, ValidationError
from django.forms.models import BaseInlineFormSet
from django.http import HttpResponseRedirect, JsonResponse
from django.template.response import TemplateResponse
from django.db import IntegrityError, transaction
from django.db.models import Q, TextField, Value
from django.db.models.functions import Coalesce
from django.urls import path, reverse
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe
from .substances import SubstanceStatsForm
from .choice_admin_widgets import TargetLevelField
from .attribute_flavor_admin import (
    AttributeRatingInline,
    RaceAttributeFlavorInline,
)

from .constants import (
    ADDITIONAL_ARCANE_POWER,
    ALCHEMICAL_BREW_LEARNING_SLOT,
    ATTRIBUTE_CODE_CHOICES,
    ATTR_SPEC,
    COMA_IGNORE,
    GK_CHOICES,
    MELEE_MANEUVERS,
    ONE_HANDED,
    QUALITY_COLOR_MAP,
    RESOURCE_KEY_CHOICES,
    CP_BUDGET,
    RULE_FLAG_CHOICES,
    SCHOOL_ARCANE,
    SCHOOL_COMBAT,
    STAT_SLUG_CHOICES,
    TWO_HANDED,
    VAMPIRE_REGENERATION,
    VAMPIRE_STRENGTH_OVER_RACE_MAXIMUM,
    VAMPIRE_POWER_MANUAL_ACTIVATION,
    VAMPIRE_POWER_BLOOD_THEFT,
    VAMPIRE_POWER_BLOOD_SACRAMENT,
    VAMPIRE_POWER_ATTRIBUTE_BOOST,
    VERSATILE,
    RELOAD_TIME_CHOICES,
    WEAPON_DAMAGE,
    WEAPON_DAMAGE_DICE,
    WEAPON_MANEUVER_DAMAGE,
    WEAPON_MASTERY_BONUS,
    WOUND_PENALTY_MOD,
    WOUND_STAGE,
    WOUND_STAGE_POSITION_CHOICES,
    WOUND_STAGE_POSITION_METADATA_KEY,
    WOUND_STAGE_TARGET_PREFIX,
)
from .admin_help import (
    ATTRIBUTE_CHOICE_HELP,
    CHARACTER_CHOICE_HELP,
    ITEM_CHOICE_HELP,
    PROGRESSION_RULE_CHOICE_HELP,
    RACE_ADMIN_LABELS,
    RACE_CHOICE_DEFINITION_HELP,
    RACE_CHOICE_DEFINITION_LABELS,
    SCHOOL_ADMIN_LABELS,
    SCHOOL_TYPE_CHOICE_HELP,
    SHIELD_CHOICE_HELP,
    SIZE_CLASS_HELP,
    SKILL_CATEGORY_CHOICE_HELP,
    SPECIALIZATION_CHOICE_HELP,
    SPECIALIZATION_LABELS,
    TECHNIQUE_CHOICE_BLOCK_HELP,
    TECHNIQUE_CHOICE_BLOCK_LABELS,
    TECHNIQUE_CHOICE_DEFINITION_HELP,
    TECHNIQUE_CHOICE_HELP,
    TECHNIQUE_LABELS,
    TRAIT_CHOICE_HELP,
    WEAPON_CHOICE_HELP,
)
from .semantic_effect_ui import (
    school_level_target_choices, semantic_effect_area_optgroups,
    semantic_stat_choices,
    semantic_stat_optgroups,
)
from .engine.item_engine import ItemEngine
from .engine.creature_engine import CreatureEngine
from .modifiers.registry import build_trait_semantic_modifiers
from .models import (
    AccountSecurityEvent,
    AlchemicalBrewStats,
    ConsumableEffectStats,
    SubstanceStats,
    OwnInventoryStat,
    AlchemicalBrewRequirement,
    ArmorStats,
    CPStats,
    Aspect,
    Attribute,
    Character,
    CharacterAlmanacBrew,
    CharacterAspect,
    CharacterAttribute,
    CharacterCreature,
    CharacterCreatureAttributeIncrease,
    CharacterCreatureDaemonicPower,
    CharacterCreatureCommand,
    CharacterCreatureCommandPrerequisite,
    CharacterCreatureItem,
    CharacterCreatureSkill,
    CharacterCreatureSpecialSkill,
    CharacterCreatureTrait,
    CharacterCreatureTraitChoice,
    CharacterItemSemanticEffect,
    CharacterCreatureVampirePower,
    CharacterCreatureVampireTrait,
    CharacterDaemonicPower,
    CharacterCreationDraft,
    CharacterDruidCult,
    CharacterDivineEntity,
    CharacterShamanPatron,
    CharacterDiaryEntry,
    CharacterItem,
    GameGroup,
    GameGroupCreature,
    GameGroupCreatureVampirePower,
    GameGroupCreatureVampireTrait,
    GameGroupInvitation,
    GameGroupMembership,
    GameGroupRole,
    ItemRune,
    CharacterLanguage,
    CharacterLesson,
    CharacterRaceChoice,
    CharacterSchool,
    CharacterSchoolPath,
    CareerPathTechnique,
    CharacterSpecialization,
    CharacterSpecializationChoice,
    SpecializationChoiceDefinition,
    CharacterSkill,
    CharacterSpell,
    CharacterSpellSource,
    CharacterTechnique,
    CharacterTechniqueChoice,
    CharacterTrait,
    CharacterTraitChoice,
    CharacterVampirePower,
    CharacterVampireTrait,
    Country,
    CharacterWeaponMastery,
    CharacterWeaponMasteryArcana,
    Creature,
    CreatureAttack,
    CreatureAttackType,
    CreatureSwarmAttackOverride,
    CreatureSwarmCountEffect,
    CreatureSwarmProfile,
    CreatureAttribute,
    CreatureType,
    CreatureSourceBinding,
    CreatureCommand,
    CreatureCommandPrerequisite,
    CreatureCommandReference,
    CreatureDaemonicPower,
    CreatureLanguage,
    CreatureSkill,
    CreatureSpecialSkill,
    CreatureSpecialSkillSemanticEffect,
    CreatureSpecialSkillValue,
    CreatureTrait,
    CreatureTraitChoice,
    CreatureTraitChoiceDefinition,
    CreatureTraitDefinition,
    CreatureTraitSemanticEffect,
    CreatureVampirePower,
    CreatureVampireTrait,
    DamageSource,
    DaemonicPower,
    DaemonicPowerSemanticEffect,
    DaemonicPowerTier,
    DivineEntity,
    DivineEntitySemanticEffect,
    DivineEntityType,
    Pantheon,
    DivineEntityAspect,
    DruidCult,
    DruidCultAspect,
    Item,
    ItemType,
    ItemSubType,
    ItemSemanticEffect,
    ItemOwnershipEvent,
    ItemPermissionGrant,
    ItemTransfer,
    ItemTransferNotification,
    Language,
    Lesson,
    LessonCost,
    LessonRequirement,
    MagicItemStats,
    ProgressionRule,
    Quality,
    Material,
    Race,
    RaceAttributeLimit,
    RaceSemanticEffect,
    RaceChoiceDefinition,
    StartingItemGrant,
    RangedWeaponStats,
    RaceTechnique,
    School,
    SchoolSemanticEffect,
    SchoolPath,
    SchoolType,
    ShieldStats,
    ShamanPatron,
    Specialization,
    SpecializationSemanticEffect,
    Spell,
    Skill,
    SkillCategory,
    Technique,
    TechniqueChoiceBlock,
    TechniqueChoiceDefinition,
    TechniqueExclusion,
    TechniqueRequirement,
    TechniqueSemanticEffect,
    Trait,
    TraitChoiceDefinition,
    TraitChoiceEntityOption,
    Organization,
    OrganizationType,
    OrganizationTypeRank,
    NobilityRankSystem,
    NobilityRank,
    TraitExclusion,
    TraitSpecificationOption,
    TraitSemanticEffect,
    VampirePower,
    VampireTrait,
    VampireTraitSemanticEffect,
    WeaponType,
    WeaponStats,
)
from .models.items import Rune, WeaponFlag
from .models import RuneSemanticEffect
from .models.user import UserSettings

ArmorStats._meta.verbose_name = "Armor Stats"
ArmorStats._meta.verbose_name_plural = "Armor Stats"
ShieldStats._meta.verbose_name = "Shield Stats"
ShieldStats._meta.verbose_name_plural = "Shield Stats"
WeaponStats._meta.verbose_name = "Weapon Stats"
WeaponStats._meta.verbose_name_plural = "Weapon Stats"
RangedWeaponStats._meta.verbose_name = "Ranged Weapon Stats"
RangedWeaponStats._meta.verbose_name_plural = "Ranged Weapon Stats"


def _copied_unique_text_value(model, field, original_value, extra_lookup=None, extra_filter=None):
    """Return an unused copy label for one unique text field."""

    original = str(original_value or "")
    is_slug = field.get_internal_type() == "SlugField"
    suffix = "-kopie" if is_slug else " (Kopie)"
    max_length = field.max_length or 255
    stem = original[: max_length - len(suffix)]
    candidate = f"{stem}{suffix}"
    number = 2
    lookup = dict(extra_lookup or {})
    queryset = model._default_manager.all()
    if extra_filter is not None:
        queryset = queryset.filter(extra_filter)
    while queryset.filter(**lookup, **{field.name: candidate}).exists():
        numbered_suffix = f"-kopie-{number}" if is_slug else f" (Kopie {number})"
        stem = original[: max_length - len(numbered_suffix)]
        candidate = f"{stem}{numbered_suffix}"
        number += 1
    return candidate


def _apply_unique_constraint_copy_values(source, duplicate):
    """Adjust editable text fields that participate in model UniqueConstraints."""

    model = type(source)
    for constraint in source._meta.constraints:
        if constraint.__class__.__name__ != "UniqueConstraint" or not constraint.fields:
            continue
        fields = [source._meta.get_field(field_name) for field_name in constraint.fields]
        if any(getattr(field, "many_to_many", False) for field in fields):
            continue
        try:
            constraint.validate(model, duplicate)
        except ValidationError:
            pass
        else:
            continue
        text_field = next(
            (
                field
                for field in fields
                if field.get_internal_type() in {"CharField", "SlugField", "TextField"}
            ),
            None,
        )
        if text_field is None:
            raise ValidationError(
                f"{source._meta.verbose_name} kann wegen des eindeutigen Constraints "
                f"\u201e{constraint.name}\u201c nicht automatisch kopiert werden."
            )
        extra_lookup = {
            field.name: field.value_from_object(duplicate)
            for field in fields
            if field.name != text_field.name
        }
        setattr(
            duplicate,
            text_field.attname,
            _copied_unique_text_value(
                model,
                text_field,
                text_field.value_from_object(source),
                extra_lookup=extra_lookup,
                extra_filter=constraint.condition,
            ),
        )


def _copy_model_for_admin(source):
    """Create a shallow model copy and preserve ordinary many-to-many values."""

    model = type(source)
    duplicate = copy(source)
    duplicate._state = copy(source._state)
    duplicate.pk = None
    duplicate._state.adding = True

    for field in source._meta.concrete_fields:
        if field.primary_key or not field.unique:
            continue
        value = field.value_from_object(source)
        if value is None:
            continue
        if field.get_internal_type() not in {"CharField", "SlugField", "TextField"}:
            raise ValidationError(
                f"{source._meta.verbose_name} kann wegen des eindeutigen Feldes "
                f"\u201e{field.verbose_name}\u201c nicht automatisch kopiert werden."
            )
        setattr(
            duplicate,
            field.attname,
            _copied_unique_text_value(model, field, value),
        )

    _apply_unique_constraint_copy_values(source, duplicate)
    duplicate.save()
    for field in source._meta.many_to_many:
        if field.remote_field.through._meta.auto_created:
            getattr(duplicate, field.name).set(getattr(source, field.name).all())
    return duplicate


@admin.action(description="Element kopieren", permissions=["add"])
def copy_selected_admin_object(modeladmin, request, queryset):
    """Copy one selected admin object and open the new change form."""

    if queryset.count() != 1:
        modeladmin.message_user(
            request,
            "Bitte genau ein Element zum Kopieren ausw\u00e4hlen.",
            level=messages.ERROR,
        )
        return None

    source = queryset.first()
    try:
        with transaction.atomic():
            duplicate = _copy_model_for_admin(source)
            copy_related = getattr(modeladmin, "copy_related_objects", None)
            if copy_related is not None:
                copy_related(source, duplicate)
    except (IntegrityError, ValidationError) as error:
        modeladmin.message_user(
            request,
            f"Das Element konnte nicht kopiert werden: {error}",
            level=messages.ERROR,
        )
        return None

    modeladmin.message_user(
        request,
        f"{source._meta.verbose_name.capitalize()} wurde kopiert.",
        level=messages.SUCCESS,
    )
    opts = duplicate._meta
    return HttpResponseRedirect(
        reverse(
            f"admin:{opts.app_label}_{opts.model_name}_change",
            args=(duplicate.pk,),
            current_app=modeladmin.admin_site.name,
        )
    )


admin.site.add_action(copy_selected_admin_object, "copy_selected_admin_object")
MagicItemStats._meta.verbose_name = "Magic Item Stats"
MagicItemStats._meta.verbose_name_plural = "Magic Item Stats"

admin.site.site_header = "Codex Arcana Administration"
admin.site.site_title = "Codex Arcana Admin"
admin.site.index_title = "Regelwerk, Charaktere und Inhalte"

# Keep the standard Django submit row available at both ends of every admin
# add/change form, including models registered by Django itself.
admin.ModelAdmin.save_on_top = True

ADMIN_MODEL_ORDER = {
    "Character": 10,
    "CharacterCreationDraft": 11,
    "CharacterAttribute": 12,
    "CharacterSkill": 13,
    "CharacterSchool": 14,
    "CharacterSchoolPath": 15,
    "CharacterTechnique": 16,
    "CharacterTechniqueChoice": 17,
    "CharacterLesson": 18,
    "CharacterTrait": 18,
    "CharacterTraitChoice": 19,
    "CharacterRaceChoice": 20,
    "CharacterSpecialization": 21,
    "CharacterItem": 22,
    "ItemRune": 23,
    "CharacterLanguage": 24,
    "CharacterDiaryEntry": 25,
    "CharacterAspect": 26,
    "CharacterSpellSource": 27,
    "CharacterSpell": 28,
    "CharacterDivineEntity": 29,
    "CharacterDruidCult": 30,
    "CharacterShamanPatron": 31,
    "CharacterWeaponMastery": 32,
    "CharacterWeaponMasteryArcana": 33,
    "CharacterCreature": 34,
    "CharacterCreatureItem": 35,
    "CharacterCreatureSkill": 36,
    "CharacterCreatureSpecialSkill": 37,
    "CharacterCreatureTrait": 38,
    "Race": 40,
    "RaceAttributeLimit": 41,
    "RaceTechnique": 42,
    "StartingItemGrant": 43,
    "RaceChoiceDefinition": 44,
    "CreatureType": 44,
    "Creature": 45,
    "CreatureAttack": 46,
    "CreatureSkill": 47,
    "CreatureSpecialSkill": 48,
    "CreatureSpecialSkillValue": 49,
    "CreatureTrait": 50,
    "Attribute": 50,
    "SkillCategory": 51,
    "Skill": 52,
    "Language": 53,
    "Source": 54,
    "SourceReference": 55,
    "Trait": 60,
    "TraitExclusion": 61,
    "TraitChoiceDefinition": 62,
    "SchoolType": 80,
    "School": 81,
    "SchoolPath": 82,
    "ProgressionRule": 83,
    "TechniqueChoiceBlock": 84,
    "TechniqueChoiceDefinition": 85,
    "Technique": 86,
    "TechniqueRequirement": 87,
    "Lesson": 88,
    "LessonCost": 89,
    "LessonRequirement": 90,
    "TechniqueExclusion": 88,
    "Specialization": 89,
    "Item": 100,
    "ArmorStats": 101,
    "ShieldStats": 102,
    "WeaponStats": 103,
    "RangedWeaponStats": 104,
    "MagicItemStats": 105,
    "DamageSource": 106,
    "WeaponFlag": 107,
    "Rune": 108,
    "Aspect": 120,
    "Spell": 121,
    "DivineEntity": 122,
    "DivineEntityAspect": 123,
    "DruidCult": 124,
    "DruidCultAspect": 125,
    "ShamanPatron": 126,
    "UserSettings": 140,
}

ADMIN_MODEL_SECTIONS = {
    "Character": (10, "Charaktere"),
    "CharacterCreationDraft": (11, "Charaktere"),
    "CharacterDiaryEntry": (12, "Charaktere"),
    "CharacterAttribute": (20, "Charakterwerte"),
    "CharacterSkill": (21, "Charakterwerte"),
    "CharacterLanguage": (22, "Charakterwerte"),
    "CharacterItem": (23, "Charakterwerte"),
    "CharacterTrait": (24, "Charakterwerte"),
    "CharacterSchool": (25, "Charakterwerte"),
    "CharacterSchoolPath": (26, "Charakterwerte"),
    "CharacterTechnique": (27, "Charakterwerte"),
    "CharacterTechniqueChoice": (28, "Charakterwerte"),
    "CharacterTraitChoice": (29, "Charakterwerte"),
    "CharacterRaceChoice": (30, "Charakterwerte"),
    "CharacterSpecialization": (31, "Charakterwerte"),
    "CharacterAspect": (32, "Charakterwerte"),
    "CharacterSpellSource": (33, "Charakterwerte"),
    "CharacterSpell": (34, "Charakterwerte"),
    "CharacterDivineEntity": (35, "Charakterwerte"),
    "CharacterDruidCult": (36, "Charakterwerte"),
    "CharacterShamanPatron": (37, "Charakterwerte"),
    "CharacterWeaponMastery": (38, "Charakterwerte"),
    "CharacterWeaponMasteryArcana": (39, "Charakterwerte"),
    "Race": (40, "Regelwerk: Herkunft"),
    "RaceAttributeLimit": (41, "Regelwerk: Herkunft"),
    "RaceTechnique": (42, "Regelwerk: Herkunft"),
    "StartingItemGrant": (43, "Regelwerk: Herkunft"),
    "RaceChoiceDefinition": (44, "Regelwerk: Herkunft"),
    "Attribute": (50, "Regelwerk: Grundlagen"),
    "SkillCategory": (51, "Regelwerk: Grundlagen"),
    "Skill": (52, "Regelwerk: Grundlagen"),
    "Language": (53, "Regelwerk: Grundlagen"),
    "Source": (54, "Regelwerk: Grundlagen"),
    "SourceReference": (55, "Regelwerk: Grundlagen"),
    "Trait": (60, "Regelwerk: Traits"),
    "TraitExclusion": (61, "Regelwerk: Traits"),
    "TraitChoiceDefinition": (62, "Regelwerk: Traits"),
    "SchoolType": (80, "Regelwerk: Schulen"),
    "School": (81, "Regelwerk: Schulen"),
    "SchoolPath": (82, "Regelwerk: Schulen"),
    "ProgressionRule": (83, "Regelwerk: Schulen"),
    "TechniqueChoiceBlock": (84, "Regelwerk: Schulen"),
    "TechniqueChoiceDefinition": (85, "Regelwerk: Schulen"),
    "Technique": (86, "Regelwerk: Schulen"),
    "TechniqueRequirement": (87, "Regelwerk: Schulen"),
    "TechniqueExclusion": (88, "Regelwerk: Schulen"),
    "Specialization": (89, "Regelwerk: Schulen"),
    "Item": (100, "Items und Kampf"),
    "ArmorStats": (101, "Items und Kampf"),
    "ShieldStats": (102, "Items und Kampf"),
    "WeaponStats": (103, "Items und Kampf"),
    "RangedWeaponStats": (104, "Items und Kampf"),
    "MagicItemStats": (105, "Items und Kampf"),
    "DamageSource": (106, "Items und Kampf"),
    "WeaponFlag": (107, "Items und Kampf"),
    "Rune": (108, "Items und Kampf"),
    "Aspect": (120, "Magie und Goettliches"),
    "Spell": (121, "Magie und Goettliches"),
    "DivineEntity": (122, "Magie und Goettliches"),
    "DivineEntityAspect": (123, "Magie und Goettliches"),
    "DruidCult": (124, "Magie und Goettliches"),
    "DruidCultAspect": (125, "Magie und Goettliches"),
    "ShamanPatron": (126, "Magie und Goettliches"),
    "UserSettings": (140, "System"),
}

ADMIN_SECONDARY_MODELS = {
    "CharacterAttribute",
    "CharacterSkill",
    "CharacterSchool",
    "CharacterSchoolPath",
    "CharacterTechnique",
    "CharacterTechniqueChoice",
    "CharacterTrait",
    "CharacterTraitChoice",
    "CharacterRaceChoice",
    "CharacterSpecialization",
    "CharacterItem",
    "CharacterLanguage",
    "CharacterAspect",
    "CharacterSpellSource",
    "CharacterSpell",
    "CharacterDivineEntity",
    "CharacterDruidCult",
    "CharacterShamanPatron",
    "CharacterWeaponMastery",
    "CharacterWeaponMasteryArcana",
    "RaceAttributeLimit",
    "RaceTechnique",
    "StartingItemGrant",
    "RaceChoiceDefinition",
    "TraitExclusion",
    "TraitChoiceDefinition",
    "ProgressionRule",
    "TechniqueChoiceBlock",
    "TechniqueChoiceDefinition",
    "TechniqueRequirement",
    "TechniqueExclusion",
    "ArmorStats",
    "ShieldStats",
    "WeaponStats",
    "RangedWeaponStats",
    "MagicItemStats",
    "DivineEntityAspect",
    "DruidCultAspect",
}

_default_get_app_list = admin.site.get_app_list


def _get_sorted_app_list(request, app_label=None):
    """Keep the admin index and sidebar in a domain-oriented order."""
    app_list = _default_get_app_list(request, app_label)
    for app in app_list:
        for model in app["models"]:
            object_name = model.get("object_name")
            if object_name:
                model["display_label"] = model["name"]
                model["name"] = object_name
            section_rank, section_name = ADMIN_MODEL_SECTIONS.get(
                object_name,
                (999, "Weitere Bereiche"),
            )
            model["section_rank"] = section_rank
            model["section_name"] = section_name
            model["is_secondary"] = object_name in ADMIN_SECONDARY_MODELS
        app["models"].sort(
            key=lambda model: (
                1 if model.get("is_secondary") else 0,
                model.get("section_rank", 999),
                ADMIN_MODEL_ORDER.get(model.get("object_name"), 999),
                model.get("name", "").lower(),
            )
        )
    app_list.sort(key=lambda app: (0 if app.get("app_label") == "charsheet" else 1, app.get("name", "").lower()))
    return app_list


admin.site.get_app_list = _get_sorted_app_list


def _quality_badge(quality):
    """Render one quality tier with configured RPG color coding."""
    resolved_quality = ItemEngine.normalize_quality(quality)
    color = getattr(quality, "hex_color", None)
    label = getattr(quality, "name", None) or resolved_quality
    if color == "":
        return format_html("<strong>{}</strong>", label)
    color = color or QUALITY_COLOR_MAP.get(
        resolved_quality,
        QUALITY_COLOR_MAP[ItemEngine.normalize_quality(None)],
    )
    return format_html(
        (
            '<strong style="color:{};'
            "text-shadow:-0.75px -0.75px 0 #000,0.75px -0.75px 0 #000,"
            "-0.75px 0.75px 0 #000,0.75px 0.75px 0 #000;"
            '">{}</strong>'
        ),
        color,
        label,
    )


def _render_readonly_lines(lines, *, empty_text="-"):
    """Render a list of admin preview lines with compact HTML line breaks."""
    normalized = tuple((str(line),) for line in lines if str(line or "").strip())
    if not normalized:
        return format_html('<span style="color:#666;">{}</span>', empty_text)
    return format_html_join(mark_safe("<br>"), "{}", normalized)


def _modifier_preview_line(modifier):
    """Render one typed modifier in a compact human-readable form."""
    value = modifier.value
    if value is True:
        value_label = "true"
    elif value is False:
        value_label = "false"
    elif value in (None, ""):
        value_label = "-"
    else:
        value_label = str(value)
    return f"{modifier.target_domain}:{modifier.target_key} [{modifier.operator}] -> {value_label}"


def _trait_semantic_preview(trait, *, level: int | None = None):
    """Render semantic central-engine effects for one trait definition or ownership row."""
    if trait is None:
        return format_html('<span style="color:#666;">{}</span>', "-")
    resolved_level = max(1, int(level or getattr(trait, "min_level", 1) or 1))
    modifiers = build_trait_semantic_modifiers(trait_slug=trait.slug, level=resolved_level, trait=trait)
    if not modifiers:
        return format_html(
            '<span style="color:#666;">{}</span>',
            "No semantic effects configured yet. Add rows in the Semantic Effects section below.",
        )
    return _render_readonly_lines(_modifier_preview_line(modifier) for modifier in modifiers)


def _creature_trait_semantic_preview(trait, *, level: int | None = None):
    """Render creature-only semantic effects for one creature trait definition or ownership row."""
    if trait is None:
        return format_html('<span style="color:#666;">{}</span>', "-")
    if getattr(trait, "pk", None) is None:
        effects = []
    else:
        effects = list(trait.semantic_effects.filter(active_flag=True).order_by("sort_order", "id"))
    if not effects:
        return format_html(
            '<span style="color:#666;">{}</span>',
            "No semantic effects configured yet. Add rows in the Semantic Effects section below.",
        )
    lines = []
    for effect in effects:
        value_label = effect.value if effect.value not in (None, "") else "-"
        condition = getattr(effect, "condition_text", "") or ""
        condition_suffix = f" | when: {condition}" if condition else ""
        lines.append(f"{effect.target_domain}:{effect.target_key or '*'} [{effect.operator}] -> {value_label}{condition_suffix}")
    return _render_readonly_lines(lines)


def _creature_skill_gk_modifier_preview(creature, skill):
    """Render the size-class modifier that applies to one creature skill."""
    if creature is None or skill is None:
        return "-"
    engine = CreatureEngine(creature)
    modifier = engine._skill_size_modifier(skill)
    if not modifier:
        return "-"
    base_modifier = engine.size_modifier()
    size_class = engine.size_class()
    multiplier = int(modifier / base_modifier) if base_modifier else 0
    if multiplier > 1:
        return f"{size_class} {base_modifier:+d} x{multiplier} = {int(modifier):+d}"
    return f"{size_class} {int(modifier):+d}"


def _trait_semantic_editing_path(trait):
    """Render where new-system trait effects are maintained."""
    if trait is None:
        return format_html('<span style="color:#666;">{}</span>', "-")
    if getattr(trait, "pk", None) is None:
        return _render_readonly_lines(
            (
                "Save the trait first.",
                "Then add rows in the Semantic Effects inline to define its new-system behavior.",
            )
        )
    effect_count = getattr(getattr(trait, "semantic_effects", None), "count", lambda: 0)()
    if effect_count:
        return _render_readonly_lines(
            (
                "This trait uses persisted semantic effects from the admin-managed Semantic Effects rows.",
                "Changes here are picked up directly by the new ModifierEngine.",
            )
        )
    return _render_readonly_lines(
        (
            "No persisted semantic effects are configured yet.",
            "Add rows in the Semantic Effects inline below to activate new-system behavior for this trait.",
        )
    )


def _trait_build_rule_preview(trait):
    """Render the current creation/build rule interpretation for one trait."""
    if trait is None:
        return format_html('<span style="color:#666;">{}</span>', "-")
    level_limit = trait.effective_max_level
    maximum = level_limit if level_limit is not None else "unbounded"
    if getattr(trait, "pk", None) is None:
        rank_mode = (
            "repeatable"
            if level_limit is None or level_limit > 1
            else "single pick"
        )
        if trait.trait_type == Trait.TraitType.ADV:
            cp_line = f"Costs {trait.cost_display()} during creation."
        else:
            cp_line = f"Refunds {trait.cost_display()} during creation and counts against the disadvantage cap."
        return _render_readonly_lines(
            (
                f"Allowed ranks: {trait.min_level} to {maximum}.",
                cp_line,
                f"Selection mode: {rank_mode}.",
                "Save the trait first to configure or preview mutual exclusions.",
                "Creation-only trait logic is validated centrally in the CharacterCreationEngine.",
            )
        )
    rank_mode = (
        "repeatable"
        if level_limit is None or level_limit > 1
        else "single pick"
    )
    excluded_traits = {relation.excluded_trait.name for relation in trait.exclusions.all()}
    excluded_traits.update(relation.trait.name for relation in trait.excluded_by.all())
    exclusion_line = (
        f"Mutually exclusive with: {', '.join(sorted(excluded_traits))}."
        if excluded_traits
        else "Mutually exclusive with: none."
    )
    if trait.trait_type == Trait.TraitType.ADV:
        cp_line = f"Costs {trait.cost_display()} during creation."
    else:
        cp_line = f"Refunds {trait.cost_display()} during creation and counts against the disadvantage cap."
    return _render_readonly_lines(
        (
            f"Allowed ranks: {trait.min_level} to {maximum}.",
            cp_line,
            f"Selection mode: {rank_mode}.",
            exclusion_line,
            "Creation-only trait logic is validated centrally in the CharacterCreationEngine.",
        )
    )


def _merge_help_text(existing, extra):
    """Combine existing and additional help text without duplicating content."""
    existing = (existing or "").strip()
    extra = (extra or "").strip()
    if not extra:
        return existing
    if not existing:
        return extra
    if extra in existing:
        return existing
    return f"{existing} {extra}"


def _apply_help_texts(base_fields, help_texts):
    """Attach friendly help texts to matching form fields."""
    for field_name, text in (help_texts or {}).items():
        field = base_fields.get(field_name)
        if field is not None:
            field.help_text = _merge_help_text(field.help_text, text)


def _apply_field_labels(base_fields, labels):
    """Replace technical field labels with admin-friendly aliases."""
    for field_name, label in (labels or {}).items():
        field = base_fields.get(field_name)
        if field is not None:
            field.label = label


class ItemBulkActionForm(ActionForm):
    """Extra controls for item list bulk actions."""

    target_item_type = forms.ChoiceField(
        label="Neue Kategorie",
        required=False,
        choices=(),
    )
    target_size_class = forms.ChoiceField(
        label="Neue GK",
        required=False,
        choices=(
            ("", "GK wählen"),
            *Item._meta.get_field("size_class").choices,
        ),
    )
    target_quality = forms.ModelChoiceField(
        label="Neue Qualität",
        required=False,
        queryset=Quality.objects.all(),
        empty_label="Qualität wählen",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["target_item_type"].choices = (
            ("", "Kategorie wählen"), *Item.type_choices(active_only=True),
        )


def _apply_monospace_description_fields(base_fields):
    """Render description-like text fields in monospace for easier rule text editing."""
    mono_stack = (
        "'Fira Code', 'Cascadia Code', 'Consolas', 'SFMono-Regular', "
        "'Liberation Mono', 'Courier New', monospace"
    )
    for field_name, field in (base_fields or {}).items():
        if "description" not in field_name.lower():
            continue
        widget = getattr(field, "widget", None)
        if widget is None:
            continue
        attrs = widget.attrs
        existing_style = (attrs.get("style") or "").strip()
        mono_style = f"font-family: {mono_stack};"
        if mono_stack not in existing_style:
            attrs["style"] = f"{existing_style} {mono_style}".strip()
        if field_name.lower() == "description":
            attrs.setdefault("rows", 6)


class AutoSlugAdminMixin:
    """Autofill slug fields from names on add forms with underscore-separated keys."""

    slug_source_field = "name"
    slug_target_field = "slug"

    class Media:
        js = ("charsheet/js/admin_slug_autofill.js",)

    def get_form(self, request, obj=None, change=False, **kwargs):
        """Attach lightweight slug-autofill metadata only while creating new records."""
        form = super().get_form(request, obj=obj, change=change, **kwargs)
        if obj is not None:
            return form
        source_field = form.base_fields.get(self.slug_source_field)
        target_field = form.base_fields.get(self.slug_target_field)
        if source_field is None or target_field is None:
            return form
        target_field.widget.attrs["data-autoslug-source"] = self.slug_source_field
        return form


def _install_admin_help(admin_cls, *, help_texts=None, fieldset_descriptions=None, labels=None):
    """Patch a ModelAdmin so friendly help text appears in the Django admin."""
    if help_texts or labels:
        original_get_form = admin_cls.get_form

        def get_form(self, request, obj=None, change=False, **kwargs):
            form = original_get_form(self, request, obj, change=change, **kwargs)
            _apply_help_texts(form.base_fields, help_texts)
            _apply_field_labels(form.base_fields, labels)
            _apply_monospace_description_fields(form.base_fields)
            return form

        admin_cls.get_form = get_form

    if fieldset_descriptions:
        original_get_fieldsets = admin_cls.get_fieldsets

        def get_fieldsets(self, request, obj=None):
            fieldsets = deepcopy(original_get_fieldsets(self, request, obj))
            enriched = []
            for name, options in fieldsets:
                updated_options = dict(options)
                description = fieldset_descriptions.get(name)
                if description:
                    updated_options["description"] = _merge_help_text(
                        updated_options.get("description", ""),
                        description,
                    )
                enriched.append((name, updated_options))
            return enriched

        admin_cls.get_fieldsets = get_fieldsets


def _install_inline_help(inline_cls, *, help_texts=None, fieldset_descriptions=None, labels=None):
    """Patch an inline admin so friendly help text appears inside parent forms."""
    if help_texts or labels:
        original_get_formset = inline_cls.get_formset

        def get_formset(self, request, obj=None, **kwargs):
            formset = original_get_formset(self, request, obj, **kwargs)
            _apply_help_texts(formset.form.base_fields, help_texts)
            _apply_field_labels(formset.form.base_fields, labels)
            _apply_monospace_description_fields(formset.form.base_fields)
            return formset

        inline_cls.get_formset = get_formset

    if fieldset_descriptions:
        original_get_fieldsets = inline_cls.get_fieldsets

        def get_fieldsets(self, request, obj=None):
            fieldsets = deepcopy(original_get_fieldsets(self, request, obj))
            enriched = []
            for name, options in fieldsets:
                updated_options = dict(options)
                description = fieldset_descriptions.get(name)
                if description:
                    updated_options["description"] = _merge_help_text(
                        updated_options.get("description", ""),
                        description,
                    )
                enriched.append((name, updated_options))
            return enriched

        inline_cls.get_fieldsets = get_fieldsets


def _format_technique_choice_context(technique):
    """Return compact editor-facing choice guidance for a technique."""
    if technique is None:
        return "-"
    parts = []
    if technique.choice_group:
        parts.append(f"Group: {technique.choice_group}")
    if technique.selection_notes:
        parts.append(technique.selection_notes)
    if not parts and technique.choice_target_kind != Technique.ChoiceTargetKind.NONE:
        parts.append("Persistent choice without extra editor notes.")
    return " | ".join(parts) if parts else "-"


def _format_trait_choice_context(definition):
    """Return compact editor-facing guidance for a trait choice definition."""
    if definition is None:
        return "-"
    parts = [definition.description or definition.name]
    if getattr(definition, "pk", None):
        if hasattr(definition, "allowed_attributes"):
            allowed_attributes = list(definition.allowed_attributes.order_by("sort_order", "name").values_list("short_name", flat=True))
            if allowed_attributes:
                parts.append(f"Allowed Attributes: {', '.join(allowed_attributes)}")
        if definition.allowed_attribute_id:
            parts.append(f"Allowed Attribute: {definition.allowed_attribute.short_name}")
        allowed_categories = list(definition.allowed_skill_categories.order_by("name").values_list("slug", flat=True))
        if allowed_categories:
            parts.append(f"Allowed Skill Categories: {', '.join(allowed_categories)}")
        allowed_skills = list(definition.allowed_skills.order_by("name").values_list("name", flat=True))
        if allowed_skills:
            parts.append(f"Allowed Skills: {', '.join(allowed_skills)}")
        allowed_special_skills = list(
            definition.allowed_creature_special_skills.order_by("name").values_list("name", flat=True)
        )
        if allowed_special_skills:
            parts.append(f"Allowed Creature Special Skills: {', '.join(allowed_special_skills)}")
    if getattr(definition, "allow_all_creature_special_skills", False):
        parts.append("Allowed Creature Special Skills: all")
    if definition.allowed_skill_category_id:
        parts.append(f"Allowed Skill Category: {definition.allowed_skill_category.slug}")
    if definition.allowed_skill_family:
        parts.append(f"Allowed Skill Family: {definition.allowed_skill_family}")
    if definition.allowed_derived_stat:
        if hasattr(definition, "get_allowed_derived_stats_display"):
            derived_stat_display = definition.get_allowed_derived_stats_display()
        else:
            derived_stat_display = definition.get_allowed_derived_stat_display()
        parts.append(f"Allowed Derived Stat: {derived_stat_display}")
    if definition.allowed_resource:
        parts.append(f"Allowed Resource: {definition.get_allowed_resource_display()}")
    if definition.allowed_proficiency_group:
        parts.append(f"Allowed Group: {definition.get_allowed_proficiency_group_display()}")
    return " | ".join(part for part in parts if part) or "-"


def _format_technique_requirements(technique):
    """Return readable rulebook-style requirement summaries for one technique."""
    rows = []
    for requirement in technique.requirements.all():
        if requirement.minimum_school_level is not None:
            rows.append(f"School Level {requirement.minimum_school_level}+")
        elif requirement.required_technique_id is not None:
            rows.append(f"Technique: {requirement.required_technique.name}")
        elif requirement.required_path_id is not None:
            rows.append(f"Path: {requirement.required_path.name}")
        elif requirement.required_skill_id is not None:
            rows.append(f"Skill: {requirement.required_skill.name} {requirement.required_skill_level}+")
        elif requirement.required_trait_id is not None:
            rows.append(f"Trait: {requirement.required_trait.name} {requirement.required_trait_level}+")
    return rows or ["None"]


def _format_technique_exclusions(technique):
    """Return readable names of excluded techniques."""
    rows = {relation.excluded_technique.name for relation in technique.exclusions.all()}
    rows.update(relation.technique.name for relation in technique.excluded_by.all())
    return sorted(rows) or ["None"]


def _format_technique_choice_definitions(technique):
    """Return readable summaries of stored choice requirements for one technique."""
    rows = []
    for definition in technique.choice_definitions.all():
        if not definition.is_active:
            continue
        if definition.min_choices != definition.max_choices:
            range_label = f"{definition.min_choices}-{definition.max_choices}"
        else:
            range_label = str(definition.max_choices)
        description = f" ({definition.description})" if definition.description else ""
        rows.append(f"{definition.name}: {definition.get_target_kind_display()} [{range_label}]{description}")
    if not rows and technique.choice_target_kind != Technique.ChoiceTargetKind.NONE:
        rows.append(
            f"Legacy Choice: {technique.get_choice_target_kind_display()} [{technique.choice_limit}]"
        )
    return rows or ["None"]


def _technique_source_label(technique, *, character=None):
    """Return a readable owning source for school and race techniques."""
    if technique is None:
        return "-"
    if technique.school_id:
        return technique.school.name
    if character is not None and getattr(character, "race_id", None):
        return f"Race: {character.race.name}"
    if not getattr(technique, "pk", None):
        return "Race Technique"
    race_names = sorted(technique.race_links.values_list("race__name", flat=True).distinct())
    if race_names:
        return "Race: " + ", ".join(race_names)
    return "Race Technique"


def _format_choice_group_notice(technique):
    """Explain that choice_group is informational only."""
    if not technique or not technique.choice_group:
        return "-"
    return f"{technique.choice_group} (display/import metadata only, no rules logic)"


def _format_technique_rule_context_html(technique):
    """Render a compact rulebook-style preview for one technique."""
    if technique is None:
        return "-"
    rows = [
        ("Source", _technique_source_label(technique)),
        ("Level", technique.level),
        ("Path", technique.path.name if technique.path_id else "All Paths"),
        ("Acquisition", technique.get_acquisition_type_display()),
        ("Requirements", ", ".join(_format_technique_requirements(technique))),
        ("Exclusions", ", ".join(_format_technique_exclusions(technique))),
        ("Choice Definitions", ", ".join(_format_technique_choice_definitions(technique))),
        ("Specialization Slots", technique.specialization_slot_grants or 0),
        ("choice_group", _format_choice_group_notice(technique)),
    ]
    return format_html(
        "<div>{}</div>",
        format_html_join(
            "",
            "<div><strong>{}</strong>: {}</div>",
            ((label, value) for label, value in rows),
        ),
    )


def _format_school_rulebook_guide_html():
    """Show the recommended rulebook-oriented editing order for one school."""
    sections = (
        ("1. School", "Maintain the school's base data and short description."),
        ("2. School Paths", "Create optional paths for the school if the rules require them."),
        ("3. Techniques by Level", "Enter techniques in rulebook order: school -> level -> path -> technique."),
        ("4. Technique Requirements", "Store minimum levels, paths, techniques, skills, or traits on each technique."),
        ("5. Technique Exclusions", "Record which other techniques are excluded by each technique."),
        ("6. Technique Choices", "Store any persistent choices that still need to be made for a technique."),
        ("7. Specialization Slots", "Slots only come from actually learned techniques with specialization_slot_grants."),
        ("8. Specializations", "Maintain school-bound specializations separately; they are not techniques."),
    )
    return format_html(
        "<div>{}</div>",
        format_html_join(
            "",
            "<div><strong>{}</strong>: {}</div>",
            sections,
        ),
    )


def _format_school_path_overview_html(school):
    """Summarize the configured paths of one school in rulebook terms."""
    if not school or not getattr(school, "pk", None):
        return "Configured school paths will appear here after the first save."

    path_rows = []
    for school_path in school.paths.all():
        technique_count = school.techniques.filter(path=school_path).count()
        block_count = school.technique_choice_blocks.filter(path=school_path).count()
        description = f" | {school_path.description}" if school_path.description else ""
        path_rows.append((school_path.name, technique_count, block_count, description))

    if not path_rows:
        return "No school paths configured."

    return format_html(
        "<div>{}</div>",
        format_html_join(
            "",
            "<div><strong>{}</strong>: {} techniques, {} choice blocks{}</div>",
            path_rows,
        ),
    )


def _format_school_choice_block_overview_html(school):
    """Summarize school-level choice blocks so the rulebook structure is visible."""
    if not school or not getattr(school, "pk", None):
        return "Configured choice blocks will appear here after the first save."

    blocks = list(
        school.technique_choice_blocks.select_related("path").prefetch_related("techniques").order_by(
            "level",
            "sort_order",
            "name",
            "id",
        )
    )
    if not blocks:
        return "No choice blocks configured."

    block_rows = []
    for block in blocks:
        level = f"Level {block.level}" if block.level is not None else "no fixed level"
        path = block.path.name if block.path_id else "all paths"
        techniques = ", ".join(block.techniques.order_by("name").values_list("name", flat=True)) or "none yet"
        label = block.name or "Unnamed Choice Block"
        description = f" | {block.description}" if block.description else ""
        block_rows.append((label, level, path, block.min_choices, block.max_choices, techniques, description))

    return format_html(
        "<div>{}</div>",
        format_html_join(
            "",
            (
                "<div><strong>{}</strong>: {} | Path: {} | Choice Range: {}-{} | "
                "Techniques: {}{}</div>"
            ),
            block_rows,
        ),
    )


def _format_school_technique_overview_html(school):
    """Render techniques grouped by level to mirror the rulebook reading order."""
    if not school or not getattr(school, "pk", None):
        return "Techniques grouped by school level will appear here after the first save."

    techniques = list(
        school.techniques.select_related("path", "choice_block")
        .prefetch_related(
            "requirements__required_technique",
            "requirements__required_path",
            "requirements__required_skill",
            "requirements__required_trait",
            "exclusions__excluded_technique",
            "excluded_by__technique",
            "choice_definitions",
        )
        .order_by("level", "path__name", "name")
    )
    if not techniques:
        return "No techniques configured."

    grouped_techniques = defaultdict(list)
    for technique in techniques:
        grouped_techniques[technique.level].append(technique)

    level_blocks = []
    for level in sorted(grouped_techniques):
        rows = []
        for technique in grouped_techniques[level]:
            path_name = technique.path.name if technique.path_id else "All Paths"
            choice_block = technique.choice_block.name if technique.choice_block_id and technique.choice_block.name else "-"
            rows.append(
                (
                    technique.name,
                    path_name,
                    technique.get_acquisition_type_display(),
                    choice_block,
                    ", ".join(_format_technique_requirements(technique)),
                    ", ".join(_format_technique_exclusions(technique)),
                    ", ".join(_format_technique_choice_definitions(technique)),
                    technique.specialization_slot_grants or 0,
                )
            )

        level_blocks.append(
            format_html(
                "<div><h4 style='margin:0.75em 0 0.25em;'>Level {}</h4>{}</div>",
                level,
                format_html_join(
                    "",
                    (
                        "<div style='margin-left:1rem;'><strong>{}</strong>: Path {} | Acquisition {} | "
                        "Choice Block {} | Requirements {} | Exclusions {} | Choices {} | "
                        "Slots {}</div>"
                    ),
                    rows,
                ),
            )
        )

    return format_html_join("", "{}", ((block,) for block in level_blocks))


def _format_school_specialization_overview_html(school):
    """Summarize school-bound specializations in a compact rulebook view."""
    if not school or not getattr(school, "pk", None):
        return "School specializations appear here after the first save."

    specializations = list(school.specializations.order_by("sort_order", "name"))
    if not specializations:
        return "No specializations configured."

    spec_rows = []
    for specialization in specializations:
        active_state = "active" if specialization.is_active else "inactive"
        description = f" | {specialization.description}" if specialization.description else ""
        spec_rows.append(
            (
                specialization.name,
                specialization.slug,
                specialization.get_support_level_display(),
                active_state,
                description,
            )
        )

    return format_html(
        "<div>{}</div>",
        format_html_join(
            "",
            "<div><strong>{}</strong> ({}) : Support {} | {}{}</div>",
            spec_rows,
        ),
    )


class SkillInline(admin.TabularInline):
    """Inline editor for skills within a category."""

    model = Skill
    extra = 0
    show_change_link = True
    autocomplete_fields = ("attribute",)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """Return default foreign key form fields for skill inlines."""
        formfield = super().formfield_for_foreignkey(db_field, request, **kwargs)
        return formfield


class InlineValidationSafeModelForm(forms.ModelForm):
    """Remap hidden-field model validation errors into inline form non-field errors."""

    def _update_errors(self, errors):
        """Keep admin inline POSTs user-facing even when model.clean targets omitted fields."""
        if hasattr(errors, "error_dict"):
            normalized_errors = {}
            for field_name, field_errors in errors.error_dict.items():
                target_field = field_name if field_name in self.fields else NON_FIELD_ERRORS
                normalized_errors.setdefault(target_field, []).extend(field_errors)
            errors = ValidationError(normalized_errors)
        return super()._update_errors(errors)


class RaceAttributeLimitInline(admin.TabularInline):
    """Inline editor for race-specific attribute limits."""

    model = RaceAttributeLimit
    extra = 0
    show_change_link = True
    autocomplete_fields = ("attribute",)


class RaceTechniqueInline(admin.TabularInline):
    """Inline editor for techniques granted or linked by a race."""

    model = RaceTechnique
    extra = 0
    show_change_link = True
    autocomplete_fields = ("technique",)


class RaceStartingItemInline(admin.TabularInline):
    """Inline editor for race-based starter equipment."""

    model = StartingItemGrant
    extra = 0
    show_change_link = True
    autocomplete_fields = ("item",)
    fields = (
        "item", "amount", "quality", "equipped", "equip_locked", "stored",
    )


class ItemRaceStartingInline(admin.TabularInline):
    """Inline editor for source-based starting grants of one item."""

    model = StartingItemGrant
    fk_name = "item"
    extra = 0
    show_change_link = True
    autocomplete_fields = (
        "race", "school", "technique", "trait", "divine_entity",
        "shaman_patron", "druid_cult",
    )
    fields = (
        *autocomplete_fields, "amount", "quality", "equipped",
        "equip_locked", "stored",
    )


class TechniqueRaceInline(admin.TabularInline):
    """Inline editor for race links on one technique."""

    model = RaceTechnique
    fk_name = "technique"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("race",)


class CharacterAttributeInline(admin.TabularInline):
    """Inline editor for a character's base attributes."""

    model = CharacterAttribute
    extra = 0
    show_change_link = True
    autocomplete_fields = ("attribute",)


class AttributeCharacterInline(admin.TabularInline):
    """Inline editor for character attributes from the attribute side."""

    model = CharacterAttribute
    fk_name = "attribute"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("character",)


class CharacterSkillInline(admin.TabularInline):
    """Inline editor for a character's skill levels."""

    model = CharacterSkill
    extra = 0
    show_change_link = True
    autocomplete_fields = ("skill",)


class SkillCharacterInline(admin.TabularInline):
    """Inline editor for character skills from the skill side."""

    model = CharacterSkill
    fk_name = "skill"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("character",)


class CharacterSchoolInline(admin.TabularInline):
    """Inline editor for a character's learned schools."""

    model = CharacterSchool
    extra = 0
    show_change_link = True
    autocomplete_fields = ("school",)


class CharacterSchoolPathInline(admin.TabularInline):
    """Inline editor for a character's chosen school paths."""

    model = CharacterSchoolPath
    verbose_name_plural = "School Paths"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("school", "path")


class CharacterTechniqueInline(admin.TabularInline):
    """Inline editor for a character's explicitly learned techniques."""

    model = CharacterTechnique
    verbose_name_plural = "Learned Techniques"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("technique",)
    fields = (
        "technique",
        "technique_school",
        "technique_level",
        "technique_has_specification",
        "technique_choice_context",
        "learned_at",
        "specification_value",
        "notes",
    )
    readonly_fields = (
        "technique_school",
        "technique_level",
        "technique_has_specification",
        "technique_choice_context",
    )

    @admin.display(description="School")
    def technique_school(self, obj):
        """Show the technique's school for faster editing context."""
        if not obj or not obj.technique_id:
            return "-"
        return obj.technique.school

    @admin.display(description="Level")
    def technique_level(self, obj):
        """Show the technique's school level requirement."""
        if not obj or not obj.technique_id:
            return "-"
        return obj.technique.level

    @admin.display(boolean=True, description="Spec?")
    def technique_has_specification(self, obj):
        """Show whether the linked technique expects a specification value."""
        if not obj or not obj.technique_id:
            return False
        return obj.technique.has_specification

    @admin.display(description="Choice Notes")
    def technique_choice_context(self, obj):
        """Show persistent choice guidance for the linked technique."""
        if not obj or not obj.technique_id:
            return "-"
        return _format_technique_choice_context(obj.technique)


class CharacterTechniqueChoiceInline(admin.StackedInline):
    """Inline editor for persistent character technique choices."""

    model = CharacterTechniqueChoice
    verbose_name_plural = "Technique Choices"
    fk_name = "character"
    extra = 0
    show_change_link = True
    autocomplete_fields = (
        "technique",
        "definition",
        "selected_skill",
        "selected_skill_category",
        "selected_item",
        "selected_specialization",
    )
    fieldsets = (
        (
            "Technique",
            {
                "fields": (
                    ("technique", "definition"),
                    ("technique_school", "choice_target_kind"),
                    "technique_choice_context",
                )
            },
        ),
        (
            "Selected Target",
            {
                "fields": (
                    ("selected_skill"),
                    ("selected_skill_category", "selected_specialization"),
                    ("selected_item", "selected_item_category"),
                    "selected_text",
                    ("selected_content_type", "selected_object_id"),
                )
            },
        ),
    )
    readonly_fields = ("technique_school", "choice_target_kind", "technique_choice_context")

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """Limit choice rows to techniques that persist explicit choices."""
        if db_field.name == "technique":
            kwargs["queryset"] = (
                Technique.objects.filter(
                    Q(choice_definitions__isnull=False)
                    | ~Q(choice_target_kind=Technique.ChoiceTargetKind.NONE),
                    school__isnull=False,
                )
                .select_related("school", "path")
                .distinct()
                .order_by("school__name", "level", "name")
            )
        formfield = super().formfield_for_foreignkey(db_field, request, **kwargs)
        return formfield

    @admin.display(description="Source")
    def technique_school(self, obj):
        """Show the owning source of the selected technique."""
        if not obj or not obj.technique_id:
            return "-"
        return _technique_source_label(obj.technique, character=obj.character)

    @admin.display(description="Target")
    def choice_target_kind(self, obj):
        """Show which persistent target type the technique expects."""
        if not obj or not obj.technique_id:
            return "-"
        if obj.definition_id:
            return obj.definition.get_target_kind_display()
        return obj.technique.get_choice_target_kind_display()

    @admin.display(description="Choice Notes")
    def technique_choice_context(self, obj):
        """Show editor-facing notes for the linked choice technique."""
        if not obj or not obj.technique_id:
            return "-"
        return _format_technique_choice_context(obj.technique)


class CharacterRaceChoiceInline(admin.StackedInline):
    """Inline editor for persistent character race choices."""

    model = CharacterRaceChoice
    verbose_name_plural = "Race Choices"
    fk_name = "character"
    extra = 0
    show_change_link = True
    autocomplete_fields = (
        "definition",
        "selected_skill",
        "selected_skill_category",
        "selected_item",
        "selected_specialization",
    )
    fieldsets = (
        (
            "Race",
            {
                "fields": (
                    ("race_name", "definition"),
                    "choice_target_kind",
                    "choice_context",
                )
            },
        ),
        (
            "Selected Target",
            {
                "fields": (
                    ("selected_skill",),
                    ("selected_skill_category", "selected_specialization"),
                    ("selected_item", "selected_item_category"),
                    "selected_text",
                    ("selected_content_type", "selected_object_id"),
                )
            },
        ),
    )
    readonly_fields = ("race_name", "choice_target_kind", "choice_context")

    @admin.display(description="Race")
    def race_name(self, obj):
        """Show the owning race of the selected choice definition."""
        if not obj or not obj.definition_id:
            return "-"
        return obj.definition.race.name

    @admin.display(description="Target")
    def choice_target_kind(self, obj):
        """Show which persistent target type the race choice expects."""
        if not obj or not obj.definition_id:
            return "-"
        return obj.definition.get_target_kind_display()

    @admin.display(description="Choice Notes")
    def choice_context(self, obj):
        """Show editor-facing notes for the linked race choice definition."""
        if not obj or not obj.definition_id:
            return "-"
        return obj.definition.description or obj.definition.name


class CharacterSpecializationInline(admin.TabularInline):
    """Inline editor for school-bound character specializations."""

    model = CharacterSpecialization
    verbose_name_plural = "Specializations"
    fk_name = "character"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("specialization", "source_technique")
    fields = (
        "specialization",
        "specialization_school",
        "source_technique",
        "learned_at",
        "notes",
    )
    readonly_fields = ("specialization_school",)

    @admin.display(description="School")
    def specialization_school(self, obj):
        """Show the owning school of the linked specialization."""
        if not obj or not obj.specialization_id:
            return "-"
        return obj.specialization.school


class CharacterItemInline(admin.TabularInline):
    """Inline editor for a character's inventory entries."""

    model = CharacterItem
    fk_name = "owner"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("item",)
    fields = ("item", "amount", "quality", "equipped")


class ItemRuneInline(admin.TabularInline):
    """Inline editor for runes attached to one concrete owned item."""

    model = ItemRune
    extra = 0
    show_change_link = True
    autocomplete_fields = ("rune",)
    fields = ("rune", "crafter_level", "is_active", "allows_duplicate", "updated_at")
    readonly_fields = ("allows_duplicate", "updated_at")


class SchoolInline(admin.TabularInline):
    """Inline editor for schools inside a school type."""

    model = School
    extra = 0
    show_change_link = True


class TechniqueInline(admin.TabularInline):
    """Inline editor for techniques belonging to one school."""

    model = Technique
    form = InlineValidationSafeModelForm
    verbose_name_plural = "Techniques by Level"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("path", "choice_block", "target_choice_definition")
    fields = (
        "name",
        "level",
        "path",
        "acquisition_type",
        "has_specification",
        "choice_block",
        "target_choice_definition",
        "specialization_slot_grants",
        "inline_rule_hint",
    )
    readonly_fields = ("inline_rule_hint",)
    ordering = ("level", "path__name", "name")

    def get_queryset(self, request):
        """Prefetch linked rule data so compact technique hints stay readable."""
        return (
            super()
            .get_queryset(request)
            .select_related("school", "path", "choice_block", "target_choice_definition")
            .prefetch_related(
                "requirements__required_technique",
                "requirements__required_path",
                "requirements__required_skill",
                "requirements__required_trait",
                "exclusions__excluded_technique",
                "excluded_by__technique",
                "choice_definitions",
            )
        )

    @admin.display(description="Summary")
    def inline_rule_hint(self, obj):
        """Show only the most important rule hints in the school overview."""
        if not obj or not obj.pk:
            return "-"
        parts = []
        requirements = ", ".join(_format_technique_requirements(obj))
        if requirements != "None":
            parts.append(f"Requirements: {requirements}")
        exclusions = ", ".join(_format_technique_exclusions(obj))
        if exclusions != "None":
            parts.append(f"Exclusions: {exclusions}")
        choices = ", ".join(_format_technique_choice_definitions(obj))
        if choices != "None":
            parts.append(f"Choices: {choices}")
        if obj.choice_group:
            parts.append("choice_group is display/import metadata only")
        return " | ".join(parts) if parts else "See details via the change link."


class TechniqueChoiceBlockInline(admin.TabularInline):
    """Inline editor for generic school-level technique choice blocks."""

    model = TechniqueChoiceBlock
    verbose_name_plural = "Technique Choice Blocks"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("path",)
    fields = ("name", "level", "path", "min_choices", "max_choices", "sort_order", "block_hint")
    readonly_fields = ("block_hint",)
    ordering = ("level", "sort_order", "name")

    def get_queryset(self, request):
        """Prefetch related techniques for readable block summaries."""
        return super().get_queryset(request).select_related("school", "path").prefetch_related("techniques")

    @admin.display(description="Summary")
    def block_hint(self, obj):
        """Keep the choice block overview compact and understandable."""
        if not obj or not obj.pk:
            return "-"
        techniques = ", ".join(obj.techniques.order_by("level", "name").values_list("name", flat=True)) or "no techniques yet"
        if obj.description:
            return f"{obj.description} | Techniques: {techniques}"
        return f"Techniques: {techniques}"


class SpecializationInline(admin.TabularInline):
    """Inline editor for school-bound specializations."""

    model = Specialization
    verbose_name_plural = "Specializations"
    extra = 0
    show_change_link = True
    fields = (
        "name", "slug", "support_level", "allow_multiple", "sort_order",
        "is_active",
    )
    ordering = ("sort_order", "name")


class ProgressionRuleInline(admin.TabularInline):
    """Inline editor for school type progression rules."""

    model = ProgressionRule
    extra = 0
    show_change_link = True


class SchoolCharacterInline(admin.TabularInline):
    """Inline editor for character-school relations from the school side."""

    model = CharacterSchool
    fk_name = "school"
    verbose_name_plural = "Assigned Characters"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("character",)
    classes = ("collapse",)


class ArmorStatsAdminForm(forms.ModelForm):
    """Admin form that previews generated armor component deletions."""

    class Meta:
        model = ArmorStats
        fields = "__all__"

    def _restore_original_value(self, field_name, value):
        if value is None and field_name in self.instance._state.fields_cache:
            del self.instance._state.fields_cache[field_name]
            setattr(self.instance, f"{field_name}_id", None)
            return
        setattr(self.instance, field_name, value)

    def clean(self):
        cleaned_data = super().clean()
        if self.errors:
            return cleaned_data

        model_field_names = {
            field.name
            for field in self.instance._meta.fields
            if field.editable and not field.primary_key
        }
        original_values = {}
        for field_name, value in cleaned_data.items():
            if field_name not in model_field_names:
                continue
            try:
                original_values[field_name] = getattr(self.instance, field_name)
            except ObjectDoesNotExist:
                original_values[field_name] = None
            setattr(self.instance, field_name, value)

        try:
            from charsheet.armor_generation import validate_armor_set_component_sync

            validate_armor_set_component_sync(self.instance)
        except ValidationError as error:
            self.add_error(None, error)
        finally:
            for field_name, value in original_values.items():
                self._restore_original_value(field_name, value)

        return cleaned_data


class CPStatsInline(admin.StackedInline):
    model = CPStats
    extra = 0
    fields = (("cp_min", "cp_max", "cp_scale", "cp_steps"),)
    formfield_overrides = {
        TextField: {"widget": forms.TextInput(attrs={"size": 20})},
    }


class ArmorStatsInline(admin.StackedInline):
    """Inline editor for one-to-one armor stats on an item."""

    model = ArmorStats
    form = ArmorStatsAdminForm
    verbose_name_plural = "Armor Stats"
    extra = 0
    max_num = 1
    can_delete = True
    fieldsets = (
        (
            "Grundwerte",
            {
                "fields": (
                    ("rs_total", "encumbrance", "min_st"),
                    "zone_rs_overrides",
                )
            },
        ),
        (
            "Generierung",
            {
                "fields": (
                    "suppress_component_generation",
                    ("parent_set", "component_type"),
                )
            },
        ),
        (
            "Einzelteilpreise laut Regelwerk (optional)",
            {
                "description": (
                    "Leere Felder werden mathematisch berechnet. "
                    "Arme, Hände, Beine und Schuhe sind jeweils Gesamtpreise für beide Seiten."
                ),
                "fields": (
                    ("component_price_helmet_override", "component_price_torso_override"),
                    ("component_price_arms_override", "component_price_hands_override"),
                    ("component_price_legs_override", "component_price_feet_override"),
                ),
            },
        ),
        (
            "Kopf",
            {
                "fields": (
                    ("covers_head", "covers_face", "covers_eyes", "covers_neck"),
                )
            },
        ),
        (
            "Rumpf",
            {
                "fields": (
                    ("covers_torso", "covers_organs", "covers_soft_tissue"),
                )
            },
        ),
        (
            "Linke Seite",
            {
                "fields": (
                    ("covers_arm_left", "covers_hand_left"),
                    ("covers_leg_left", "covers_foot_left"),
                )
            },
        ),
        (
            "Rechte Seite",
            {
                "fields": (
                    ("covers_arm_right", "covers_hand_right"),
                    ("covers_leg_right", "covers_foot_right"),
                )
            },
        ),
    )


class ShieldStatsAdminForm(forms.ModelForm):
    """Admin form that keeps shield damage genuinely optional."""

    damage_dice_amount = forms.IntegerField(required=False, min_value=0)
    damage_dice_faces = forms.IntegerField(required=False, min_value=0)

    class Meta:
        model = ShieldStats
        fields = "__all__"

    def clean(self):
        cleaned_data = super().clean()
        dice_amount = int(cleaned_data.get("damage_dice_amount") or 0)
        dice_faces = int(cleaned_data.get("damage_dice_faces") or 0)
        flat_bonus = int(cleaned_data.get("damage_flat_bonus") or 0)
        has_damage_data = bool(dice_amount or dice_faces or flat_bonus)
        if not has_damage_data:
            cleaned_data["damage_dice_amount"] = None
            cleaned_data["damage_dice_faces"] = None
            cleaned_data["damage_flat_bonus"] = 0
            cleaned_data["damage_flat_operator"] = ""
            return cleaned_data

        if not cleaned_data.get("damage_source"):
            self.add_error("damage_source", "Required when ShieldStats defines damage.")
        if cleaned_data.get("damage_dice_amount") is None:
            cleaned_data["damage_dice_amount"] = 0
        if cleaned_data.get("damage_dice_faces") is None:
            cleaned_data["damage_dice_faces"] = 0
        return cleaned_data


class ShieldStatsInline(admin.StackedInline):
    """Inline editor for one-to-one shield stats on an item."""

    model = ShieldStats
    form = ShieldStatsAdminForm
    verbose_name_plural = "Shield Stats"
    extra = 0
    max_num = 1
    can_delete = True
    autocomplete_fields = ("damage_source", "weapon_type")
    filter_horizontal = ("skills",)
    fields = (
        ("rs", "encumbrance", "min_st", "parade_bonus"),
        "weapon_type",
        "maneuver_attribute_mode",
        "damage_source",
        "skills",
        ("damage_dice_amount", "damage_dice_faces", "damage_flat_operator", "damage_flat_bonus", "damage_type"),
    )


class WeaponStatsAdminForm(forms.ModelForm):
    """Admin form with conditional two-handed weapon fields."""

    class Meta:
        model = WeaponStats
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name in (
            "h2_dice_amount",
            "h2_dice_faces",
            "h2_flat_bonus",
            "h2_flat_operator",
            "h2_damage_type",
        ):
            if field_name in self.fields:
                self.fields[field_name].required = False

    def clean(self):
        cleaned_data = super().clean()
        wield_mode = cleaned_data.get("wield_mode") or ONE_HANDED
        if wield_mode not in {TWO_HANDED, VERSATILE}:
            cleaned_data["h2_dice_amount"] = None
            cleaned_data["h2_dice_faces"] = None
            cleaned_data["h2_flat_bonus"] = None
            cleaned_data["h2_flat_operator"] = ""
            cleaned_data["h2_damage_type"] = cleaned_data.get("damage_type")
            return cleaned_data

        missing_fields = [
            field_name
            for field_name in ("h2_dice_amount", "h2_dice_faces")
            if cleaned_data.get(field_name) is None
        ]
        if not cleaned_data.get("h2_damage_type"):
            cleaned_data["h2_damage_type"] = cleaned_data.get("damage_type")
        for field_name in missing_fields:
            self.add_error(field_name, "Required for two-handed and versatile weapons.")
        return cleaned_data


class WeaponStatsInline(admin.StackedInline):
    """Inline editor for weapon stat profiles on an item."""

    model = WeaponStats
    form = WeaponStatsAdminForm
    verbose_name = "Weapon Stats"
    verbose_name_plural = "Weapon Stats"
    extra = 0
    can_delete = True
    autocomplete_fields = ("damage_source",)
    filter_horizontal = ("flags", "skills")
    fields = (
        ("min_st_1h", "min_st_2h"),
        ("min_ge_1h", "min_ge_2h"),
        "wield_mode",
        "weapon_type",
        "exclude_strength_modifier",
        "maneuver_attribute_mode",
        "damage_source",
        "skills",
        ("damage_dice_amount", "damage_dice_faces", "damage_flat_operator", "damage_flat_bonus", "damage_type"),
        ("h2_dice_amount", "h2_dice_faces", "h2_flat_operator", "h2_flat_bonus", "h2_damage_type"),
        ("range_short", "range_medium", "range_long", "range_strength_multiplier", "reload_time", "shot_count"),
        "flags",
    )

    class Media:
        css = {"all": ("charsheet/css/weapon_stats_admin_v2.css",)}
        js = ("charsheet/js/weapon_stats_inline_admin.js",)


class RangedWeaponStatsInline(admin.StackedInline):
    """Inline editor for optional one-to-one ranged weapon stats on an item."""

    model = RangedWeaponStats
    verbose_name_plural = "Ranged Weapon Stats"
    extra = 0
    max_num = 1
    can_delete = True
    autocomplete_fields = ("weapon_type",)
    filter_horizontal = ("flags", "skills")
    fields = (
        "minimum_strength",
        "weapon_type",
        "maneuver_attribute_mode",
        "skills",
        "damage_label",
        ("damage_dice_amount", "damage_dice_faces", "damage_flat_operator", "damage_flat_bonus", "damage_type"),
        ("range_short", "range_medium", "range_long", "range_strength_multiplier"),
        ("reload_time", "shots"),
        "flags",
    )

    class Media:
        css = {"all": ("charsheet/css/weapon_stats_admin_v2.css",)}


class MagicItemStatsInline(admin.StackedInline):
    """Inline editor for one-to-one magic-item stats on an item."""

    model = MagicItemStats
    verbose_name_plural = "Magic Item Stats"
    extra = 0
    max_num = 1
    can_delete = True
    fields = ("effect_summary",)


class AlchemicalBrewStatsAdminForm(
    InlineValidationSafeModelForm
):
    """Admin editor including structured brew requirements."""

    requirements_data = forms.CharField(
        label="Voraussetzungen",
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "alchemical-brew-requirements-data",
                "style": "display: none;",
            }
        ),
    )

    class Media:
        js = (
            "js/alchemical_brew_requirements_admin.js",
        )

    class Meta:
        model = AlchemicalBrewStats
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        skill_options = [
            {
                "value": f"skill:{skill.pk}",
                "label": skill.name,
            }
            for skill in Skill.objects.order_by("name")
        ]

        school_options = [
            {
                "value": f"school:{school.pk}",
                "label": school.name,
            }
            for school in School.objects.filter(
                type__slug=SCHOOL_ARCANE,
            ).order_by("name")
        ]

        aspect_options = [
            {
                "value": f"aspect:{aspect.pk}",
                "label": aspect.name,
            }
            for aspect in Aspect.objects.order_by("name")
        ]

        widget = self.fields["requirements_data"].widget

        widget.attrs["data-skills"] = json.dumps(
            skill_options,
            ensure_ascii=False,
        )

        widget.attrs["data-schools"] = json.dumps(
            school_options,
            ensure_ascii=False,
        )

        widget.attrs["data-aspects"] = json.dumps(
            aspect_options,
            ensure_ascii=False,
        )

        if self.instance and self.instance.pk and not self.is_bound:
            requirements = []

            for requirement in (
                self.instance.requirements
                .select_related(
                    "skill",
                    "school",
                    "aspect",
                )
                .order_by(
                    "sort_order",
                    "id",
                )
            ):
                if requirement.skill_id:
                    target = (
                        f"skill:{requirement.skill_id}"
                    )
                elif requirement.school_id:
                    target = (
                        f"school:{requirement.school_id}"
                    )
                else:
                    target = (
                        f"aspect:{requirement.aspect_id}"
                    )

                requirements.append(
                    {
                        "target": target,
                        "level": requirement.required_level,
                        "is_alternative": (
                            requirement.alternative_group is not None
                        ),
                        "alternative_group": (
                            requirement.alternative_group
                        ),
                    }
                )

            self.initial["requirements_data"] = json.dumps(
                requirements,
                ensure_ascii=False,
            )

    def clean_requirements_data(self):
        raw_value = (
            self.cleaned_data.get("requirements_data")
            or "[]"
        )

        try:
            requirements = json.loads(raw_value)
        except (TypeError, ValueError) as error:
            raise ValidationError(
                "Ungültige Voraussetzungen."
            ) from error

        if not isinstance(requirements, list):
            raise ValidationError(
                "Voraussetzungen müssen eine Liste sein."
            )

        normalized = []
        seen_targets = set()
        alternative_group_counts = defaultdict(int)

        for index, requirement in enumerate(requirements):
            target = str(
                requirement.get("target") or ""
            ).strip()

            if not target:
                continue

            target_type, separator, target_id = (
                target.partition(":")
            )

            if (
                not separator
                or target_type not in {
                    "skill",
                    "school",
                    "aspect",
                }
            ):
                raise ValidationError(
                    "Als Voraussetzung muss eine "
                    "Fertigkeit, arkane Schule oder "
                    "ein Aspekt gewählt werden."
                )

            try:
                target_id = int(target_id)
                level = int(
                    requirement.get("level")
                )
            except (TypeError, ValueError) as error:
                raise ValidationError(
                    "Die benötigte Stufe muss eine "
                    "ganze Zahl sein."
                ) from error

            if level < 1:
                raise ValidationError(
                    "Die benötigte Stufe muss "
                    "mindestens 1 betragen."
                )

            target_key = (
                target_type,
                target_id,
            )

            if target_key in seen_targets:
                raise ValidationError(
                    "Dieselbe Voraussetzung darf "
                    "nicht mehrfach eingetragen werden."
                )

            seen_targets.add(target_key)

            if target_type == "skill":
                exists = Skill.objects.filter(
                    pk=target_id,
                ).exists()

                if not exists:
                    raise ValidationError(
                        "Die gewählte Fertigkeit "
                        "existiert nicht."
                    )

            elif target_type == "school":
                exists = School.objects.filter(
                    pk=target_id,
                    type__slug=SCHOOL_ARCANE,
                ).exists()

                if not exists:
                    raise ValidationError(
                        "Als Voraussetzung sind nur "
                        "arkane Schulen erlaubt."
                    )

            else:
                exists = Aspect.objects.filter(
                    pk=target_id,
                ).exists()

                if not exists:
                    raise ValidationError(
                        "Der gewählte Aspekt "
                        "existiert nicht."
                    )

            is_alternative = (
                requirement.get("is_alternative") is True
            )

            alternative_group = None

            if is_alternative:
                try:
                    alternative_group = int(
                        requirement.get(
                            "alternative_group"
                        )
                    )
                except (TypeError, ValueError) as error:
                    raise ValidationError(
                        "Für eine ODER-Voraussetzung "
                        "muss eine Gruppennummer "
                        "angegeben werden."
                    ) from error

                if alternative_group < 1:
                    raise ValidationError(
                        "Die ODER-Gruppennummer muss "
                        "mindestens 1 betragen."
                    )

                alternative_group_counts[
                    alternative_group
                ] += 1

            normalized.append(
                {
                    "target_type": target_type,
                    "target_id": target_id,
                    "level": level,
                    "alternative_group": (
                        alternative_group
                    ),
                    "sort_order": index,
                }
            )

        invalid_groups = sorted(
            group_number
            for group_number, count
            in alternative_group_counts.items()
            if count < 2
        )

        if invalid_groups:
            raise ValidationError(
                "ODER-Gruppen benötigen mindestens "
                "zwei Voraussetzungen. Betroffen: "
                + ", ".join(
                    str(group_number)
                    for group_number in invalid_groups
                )
            )

        return normalized

    def save_requirements(self, brew_stats):
        requirements = self.cleaned_data.get(
            "requirements_data",
            [],
        )

        brew_stats.requirements.all().delete()

        rows = []

        for requirement in requirements:
            kwargs = {
                "brew_stats": brew_stats,
                "required_level": (
                    requirement["level"]
                ),
                "alternative_group": (
                    requirement["alternative_group"]
                ),
                "sort_order": (
                    requirement["sort_order"]
                ),
            }

            if requirement["target_type"] == "skill":
                kwargs["skill_id"] = (
                    requirement["target_id"]
                )

            elif requirement["target_type"] == "school":
                kwargs["school_id"] = (
                    requirement["target_id"]
                )

            else:
                kwargs["aspect_id"] = (
                    requirement["target_id"]
                )

            rows.append(
                AlchemicalBrewRequirement(
                    **kwargs
                )
            )

        AlchemicalBrewRequirement.objects.bulk_create(
            rows
        )


class AlchemicalBrewStatsInlineFormSet(BaseInlineFormSet):
    """Persist structured requirements after BrewStats was saved."""

    def save_new(self, form, commit=True):
        instance = super().save_new(
            form,
            commit=commit,
        )

        if commit:
            form.save_requirements(instance)

        return instance

    def save_existing(
        self,
        form,
        instance,
        commit=True,
    ):
        instance = super().save_existing(
            form,
            instance,
            commit=commit,
        )

        if commit:
            form.save_requirements(instance)

        return instance


class OwnInventoryStatForm(forms.ModelForm):
    allowed_size_classes = forms.MultipleChoiceField(
        label="Erlaubte GK", choices=GK_CHOICES, required=False,
        help_text="Leer bedeutet keine Einschränkung.",
    )
    class Meta:
        model = OwnInventoryStat
        fields = "__all__"

    def has_changed(self):
        # With extra=0, an explicitly added blank row means unlimited storage.
        return super().has_changed() or (
            self.is_bound and not self.instance.pk
            and self.add_prefix("capacity_kg") in self.data
        )


class OwnInventoryStatInline(admin.StackedInline):
    model = OwnInventoryStat
    form = OwnInventoryStatForm
    extra = 0
    max_num = 1


class SubstanceStatsInline(admin.StackedInline):
    model = SubstanceStats
    form = SubstanceStatsForm
    verbose_name_plural = "Substanzdaten"
    extra = 0
    max_num = 1


class ConsumableEffectStatsInline(admin.StackedInline):
    model = ConsumableEffectStats
    verbose_name_plural = "Consumable Effect Stats"
    extra = 0
    max_num = 1
    fieldsets = (
        ("LP heilen", {"fields": (
            "heal_lp", ("heal_lp_dice_count", "heal_lp_dice_faces"),
            ("heal_lp_modifier", "heal_lp_divisor"),
        ), "description": (
            "Diese Sofortwirkungen ersetzen vorhandene "
            "Gebräu-Sofortwirkungen. "
            "0 bedeutet: kein Effekt. Fester Wert + gerundete "
            "Würfelsumme / Teiler + Zuschlag."
        )}),
        ("KP regenerieren", {"fields": (
            "restore_kp", ("restore_kp_dice_count", "restore_kp_dice_faces"),
            ("restore_kp_modifier", "restore_kp_divisor"),
        )}),
        ("Wundgrade heilen", {"fields": ("heal_wound_grades",)}),
    )


class AlchemicalBrewStatsInline(admin.StackedInline):
    """Inline editor for alchemical brew rule data."""

    model = AlchemicalBrewStats
    form = AlchemicalBrewStatsAdminForm
    formset = AlchemicalBrewStatsInlineFormSet

    verbose_name_plural = "Alchemical Brew Stats"
    extra = 0
    max_num = 1
    can_delete = True

    fieldsets = (
        (
            "Gebräu",
            {
                "fields": (
                    "brew_type",
                ),
            },
        ),
        (
            "Herstellung",
            {
                "fields": (
                    (
                        "ingredient_cost_gm",
                        "craft_ep_cost",
                    ),
                    (
                        "craft_time_amount",
                        "craft_time_unit",
                    ),
                    "craft_mw",
                    "requirements_data",
                    "additional_requirements",
                ),
            },
        ),
        (
            "Automatische Sofortwirkungen",
            {
                "description": (
                    "Nur unmittelbar beim Verbrauch "
                    "anwendbare Effekte. "
                    "0 bedeutet: kein entsprechender Effekt."
                ),
                "fields": (
                    (
                        "heal_lp",
                        "restore_kp",
                        "heal_wound_grades",
                    ),
                ),
            },
        ),
    )


class SemanticRoundingAdminMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("round_up", "round_down"):
            if name in self.fields:
                self.fields[name].widget.attrs["data-semantic-rounding"] = name

    def _post_clean(self):
        if (
            self.cleaned_data.get("target_domain") == "derived_stat"
            and self.cleaned_data.get("target_key") == WOUND_STAGE
        ):
            self.add_error(
                "simple_target",
                "Bitte Wundstufe einfügen und eine konkrete "
                "Position auswählen.",
            )
        super()._post_clean()


class CalculationContributionAdminForm(forms.ModelForm):
    """Store component selectors in existing semantic-effect metadata."""

    class Media:
        js = ("charsheet/js/semantic_effect_contributions.js",)

    calculation_contributions = forms.MultipleChoiceField(
        label="Betroffene Beiträge", choices=ATTRIBUTE_CODE_CHOICES,
        required=False, widget=forms.CheckboxSelectMultiple,
        help_text=(
            "Leer: gesamten Zielwert ändern. Sonst jeden Beitrag einzeln."
        ),
    )
    contribution_operation = forms.ChoiceField(
        label="Beitragsoperation", required=False,
        choices=(
            ("", "Rechenart verwenden"),
            ("ignore_positive", "Positive Beiträge ignorieren"),
            ("ignore_negative", "Negative Beiträge ignorieren"),
            ("ignore", "Beitrag vollständig ignorieren"),
            ("max_value", "Beitrag höchstens auf Zahl begrenzen"),
            ("min_value", "Beitrag mindestens auf Zahl begrenzen"),
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        metadata = self.initial.get("metadata", self.instance.metadata) or {}
        self.initial.setdefault(
            "calculation_contributions",
            metadata.get("calculation_contributions", []),
        )

    def clean(self):
        cleaned_data = super().clean()
        operation = cleaned_data.get("contribution_operation")
        contributions = cleaned_data.get("calculation_contributions")
        if operation and not contributions:
            self.add_error(
                "calculation_contributions", "Bitte Beiträge auswählen.",
            )
        if contributions and operation:
            operator, value = {
                "ignore_positive": ("max_value", "0"),
                "ignore_negative": ("min_value", "0"),
                "ignore": ("override", "0"),
            }.get(operation, (operation, cleaned_data.get("simple_value")))
            cleaned_data["simple_operator"] = operator
            cleaned_data["simple_value"] = value
        return cleaned_data

    def _post_clean(self):
        contributions = self.cleaned_data.get("calculation_contributions")
        metadata = dict(self.cleaned_data.get("metadata") or {})
        if contributions:
            metadata["calculation_contributions"] = contributions
            if self.cleaned_data.get("target_domain") != "derived_stat":
                self.add_error(
                    "calculation_contributions",
                    "Beiträge erfordern einen abgeleiteten Zielwert.",
                )
        else:
            metadata.pop("calculation_contributions", None)
        self.cleaned_data["metadata"] = metadata
        super()._post_clean()


class ItemSemanticEffectAdminForm(
    SemanticRoundingAdminMixin, CalculationContributionAdminForm,
):
    """User-friendly item effect editor that maps dropdowns to semantic fields."""

    class Media:
        js = (
            "charsheet/js/item_semantic_effect_admin_v4.js",
            "charsheet/js/semantic_effect_rounding_v1.js",
        )

    class CommaFloatField(forms.FloatField):
        widget = forms.TextInput

        def to_python(self, value):
            if isinstance(value, str):
                value = value.strip().replace(",", ".")
            return super().to_python(value)

    EFFECT_AREA_CHOICES = (
        ("bonus_spell", "Zusatzzauber"),
        ("spell_focus", "Fokus"),
        ("text", "Text"),
        ("attribute", "Eigenschaft"),
        ("derived_stat", "Abgeleiteter Wert"),
        ("trait", "Trait vergeben / erhöhen"),
        ("wound_stage", "Wundstufe einfügen"),
        (WOUND_PENALTY_MOD, "Wundabzüge"),
        ("resource", "Ressource"),
        ("movement", "Bewegung"),
        ("creature_movement", "Kreaturenbewegung"),
        ("combat", "Kampf / Waffe"),
        ("weapon_range", "Waffenreichweite"),
        ("skill", "Fertigkeit"),
        ("multi_skill", "Mehrere Fertigkeiten"),
        ("skill_exclusion", "Fertigkeiten ausschließen"),
        ("skill_category", "Fertigkeitskategorie"),
        ("specialization", "Spezialisierung"),
        ("rule_flag", "Regelflag"),
    )
    COMBAT_TARGET_CHOICES = (
        *RELOAD_TIME_CHOICES,
        (MELEE_MANEUVERS, "Manöver mit dieser Waffe"),
        (WEAPON_DAMAGE, "Waffenschaden"),
        (WEAPON_MANEUVER_DAMAGE, "Manöver und Schaden"),
        (WEAPON_DAMAGE_DICE, "Würfelanzahl"),
    )
    MOVEMENT_TARGET_CHOICES = (
        ("ground", "Laufen: Kampf, Marsch und Sprint"),
        ("ground_combat", "Laufen Kampf"),
        ("ground_march", "Laufen Marsch"),
        ("ground_sprint", "Laufen Sprint"),
        ("swim", "Schwimmen: alle Werte"),
        ("swim_combat", "Schwimmen Kampf"),
        ("swim_march", "Schwimmen Marsch"),
        ("swim_sprint", "Schwimmen Sprint"),
        ("fly", "Fliegen: Kampf, Marsch und Sprint"),
        ("fly_combat", "Fliegen Kampf"),
        ("fly_march", "Fliegen Marsch"),
        ("fly_sprint", "Fliegen Sprint"),
    )
    WEAPON_RANGE_TARGET_CHOICES = (
        ("short", "Kurze Reichweite"),
        ("medium", "Mittlere Reichweite"),
        ("long", "Weite Reichweite"),
    )
    WEAPON_CATEGORY_FILTER_CHOICES = (
        ("", "Alle Waffen mit Reichweite"),
        ("ranged", "Alle Fernkampfwaffen"),
        ("melee", "Alle Nahkampfwaffen mit Reichweite"),
        ("shield", "Schilde"),
    )
    OPERATION_CHOICES = (
        ("flat_add", "+ addieren"),
        ("flat_sub", "- abziehen"),
        ("multiply", "* multiplizieren"),
        ("divide", "/ teilen kaufmaennisch runden"),
        ("floor_divide", "/ teilen abrunden"),
        ("ceil_divide", "/ teilen aufrunden"),
        ("override", "auf Wert setzen"),
        ("min_value", "mindestens"),
        ("max_value", "hoechstens"),
        ("set_flag", "Flag setzen"),
        ("unset_flag", "Flag entfernen"),
        ("exclude_both", "Beides"),
        ("exclude_learning", "Erlernen verhindern"),
        ("exclude_use", "Nutzung verhindern"),
    )

    effect_area = forms.ChoiceField(
        label="Was soll geändert werden?",
        choices=EFFECT_AREA_CHOICES,
        required=False,
    )
    simple_target = forms.ChoiceField(label="Was genau?", choices=(), required=False)
    simple_target_skills = forms.ModelMultipleChoiceField(
        label="Fertigkeiten",
        queryset=Skill.objects.none(),
        required=False,
        widget=FilteredSelectMultiple("Fertigkeiten", is_stacked=False),
    )
    simple_operator = forms.ChoiceField(label="Rechenart", choices=OPERATION_CHOICES, required=False)
    simple_value = forms.CharField(label="Zahl", required=False)
    simple_weapon_category_filter = forms.ChoiceField(
        label="Waffenfilter",
        choices=WEAPON_CATEGORY_FILTER_CHOICES,
        required=False,
    )
    simple_weapon_type_filter = forms.ModelMultipleChoiceField(
        label="Nur Waffentyp",
        queryset=WeaponType.objects.none(),
        required=False,
        widget=FilteredSelectMultiple("Waffentypen", is_stacked=False),
    )
    simple_weapon_type_contains_filter = forms.CharField(
        label="Waffentyp enthaelt",
        required=False,
        help_text='Optional. Beispiel: "bogen" trifft alle Waffentypen, deren Name oder Slug bogen enthaelt.',
    )
    simple_weapon_item_filter = forms.ModelChoiceField(
        label="Nur Basiswaffe",
        queryset=Item.objects.none(),
        required=False,
    )

    class Meta:
        model = ItemSemanticEffect
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "target_schools" in self.fields:
            self.fields["target_schools"].queryset = School.objects.exclude(
                type__slug__in=(SCHOOL_COMBAT, "school_combat"),
            ).order_by("name")
        self.fields["effect_area"].choices = (
            semantic_effect_area_optgroups(self.EFFECT_AREA_CHOICES)
        )
        self.fields["simple_target"].choices = self._simple_target_choices()
        self.fields["simple_target_skills"].queryset = (
            Skill.objects.order_by("name")
        )
        self.fields["simple_weapon_type_filter"].queryset = WeaponType.objects.order_by(
            "sort_order",
            "name",
        )
        self.fields["simple_weapon_item_filter"].queryset = Item.objects.filter(
            Q(weapon_stats__isnull=False) | Q(rangedweaponstats__isnull=False) | Q(shieldstats__isnull=False)
        ).distinct().order_by("name", "id")
        self.fields["sort_order"].label = "Reihenfolge"
        self.fields["active_flag"].label = "Aktiv"
        self.fields["toggleable"].label = "Auf Itemkarte umschaltbar"
        self.fields["toggle_state_inverted"].label = "Schaltzustand invertieren"
        self.fields["display_group"].label = "Anzeigegruppe"
        self.fields["display_group"].help_text = "Optional. Gleiche Nummern werden auf der Itemkarte als ein Effekt angezeigt."
        self.fields["display_group_append"].label = "An Anzeigegruppe anhaengen"
        self.fields["display_group_append"] \
            .help_text = "Aktivieren fuer automatische Nebeneffekte; ein Effekt pro Gruppe bleibt Hauptlabel."
        self.fields["simple_value"].help_text = "Bei Bewegungsgruppen: eine Zahl fuer alle oder drei Werte als [Kampf,Marsch,Sprint]."
        self.fields["scale_source"].label = "Skaliert nach"
        self.fields["scale_divisor"].label = "pro"
        self.fields["scale_divisor"].help_text = "Optional. Beispiel: 2 bedeutet +Zahl pro 2 investierte CP."
        if "condition_races" in self.fields:
            self.fields["condition_races"].label = "Nur fuer Rassen"
            self.fields["condition_races"].queryset = Race.objects.order_by("name")
        if "condition_schools" in self.fields:
            self.fields["condition_schools"].label = "Nur fuer Schulen"
            self.fields["condition_schools"].queryset = School.objects.order_by("name")
        self._apply_initial_simple_values()
        metadata = self.instance.metadata or {}
        if (
            self.instance.target_domain == "skill"
            and metadata.get("target_skill_slugs")
        ):
            self.initial["effect_area"] = (
                "skill_exclusion" if metadata.get("content_exclusion")
                else "multi_skill"
            )
            if metadata.get("content_exclusion"):
                self.initial["simple_operator"] = (
                    "exclude_" + metadata["content_exclusion"]
                )
            self.initial["simple_target_skills"] = list(
                Skill.objects.filter(slug__in=metadata["target_skill_slugs"])
                .values_list("pk", flat=True)
            )
        self._polish_technical_fields()

    def _simple_target_choices(self):
        choices = [("", "-")]
        choices.append(("resource:artefact_rank", "Artefaktrang"))
        choices.append((f"resource:{CP_BUDGET}", "CP"))
        choices.append((
            f"derived_stat:{ADDITIONAL_ARCANE_POWER}",
            "Zusätzlicher KP-Vorrat",
        ))
        choices.extend((f"attribute:{value}", label) for value, label in ATTRIBUTE_CODE_CHOICES)
        choices.extend(
            (f"derived_stat:{value}", label)
            for value, label in _semantic_derived_stat_choices()
        )
        choices.extend(
            (f"wound_stage:{value}", label)
            for value, label in WOUND_STAGE_POSITION_CHOICES
        )
        choices.extend((f"movement:{value}", label) for value, label in self.MOVEMENT_TARGET_CHOICES)
        choices.extend((f"creature_movement:{value}", label) for value, label in self.MOVEMENT_TARGET_CHOICES)
        choices.extend((f"combat:{value}", label) for value, label in self.COMBAT_TARGET_CHOICES)
        choices.extend((f"weapon_range:{value}", label) for value, label in self.WEAPON_RANGE_TARGET_CHOICES)
        choices.extend(
            (f"trait:{trait.slug}", trait.name)
            for trait in Trait.objects.order_by("name")
        )
        choices.extend((f"skill:{skill.slug}", skill.name) for skill in Skill.objects.order_by("name"))
        choices.extend((f"skill_category:{category.slug}", category.name) for category in SkillCategory.objects.order_by("name"))
        choices.extend((f"item:{item.pk}", item.name) for item in Item.objects.order_by("name", "id"))
        choices.extend((f"item_category:{value}", label)
                       for value, label in Item.type_choices(active_only=True))
        choices.extend((f"specialization:{specialization.pk}", specialization.name) for specialization
                       in Specialization.objects.order_by("name", "id"))
        choices.extend((f"rule_flag:{value}", label) for value, label in RULE_FLAG_CHOICES)
        return _ordered_unique_semantic_choices(choices, self.EFFECT_AREA_CHOICES)

    def _apply_initial_simple_values(self):
        target_domain = str(self.initial.get("target_domain") or getattr(self.instance, "target_domain", "") or "")
        target_key = str(self.initial.get("target_key") or getattr(self.instance, "target_key", "") or "")
        if (target_domain == "resource"
                and target_key == ADDITIONAL_ARCANE_POWER):
            target_domain = "derived_stat"
        metadata = dict(self.initial.get("metadata", getattr(self.instance, "metadata", {}) or {}) or {})
        encoded_wound_stage_position = (
            target_key[len(WOUND_STAGE_TARGET_PREFIX):]
            if target_key.startswith(WOUND_STAGE_TARGET_PREFIX)
            else ""
        )
        wound_stage_position = str(
            encoded_wound_stage_position
            or metadata.get(WOUND_STAGE_POSITION_METADATA_KEY)
            or ("unverletzt" if target_domain == "derived_stat" and target_key == WOUND_STAGE else "")
        ).strip()
        if (
            target_domain == "derived_stat"
            and wound_stage_position in {key for key, _label in WOUND_STAGE_POSITION_CHOICES}
            and (target_key == WOUND_STAGE or target_key.startswith(WOUND_STAGE_TARGET_PREFIX))
        ):
            self.initial.setdefault("effect_area", "wound_stage")
            self.initial.setdefault("simple_target", f"wound_stage:{wound_stage_position}")
        elif (
            target_domain == "derived_stat" and target_key == WOUND_PENALTY_MOD
        ):
            self.initial.setdefault("effect_area", WOUND_PENALTY_MOD)
        elif target_domain == "metadata" and target_key == "rules_text":
            self.initial.setdefault("effect_area", "text")
            self.initial.setdefault("simple_operator", self.initial.get("operator") or getattr(self.instance, "operator", "override"))
            return
        domain_to_area = {
            "spell_grant": "bonus_spell",
            "spell_focus": "spell_focus",
            "resource": "resource",
            "attribute": "attribute",
            "derived_stat": "derived_stat",
            "trait": "trait",
            "movement": "movement",
            "creature_movement": "creature_movement",
            "combat": "combat",
            "weapon_range": "weapon_range",
            "skill": "skill",
            "skill_category": "skill_category",
            "item": "item",
            "item_category": "item_category",
            "specialization": "specialization",
            "rule_flag": "rule_flag",
        }
        area = domain_to_area.get(target_domain)
        if area and not self.initial.get("effect_area"):
            self.initial.setdefault("effect_area", area)
            self.initial.setdefault(
                "simple_target",
                "" if area in {"spell_focus", "bonus_spell"}
                else f"{area}:{target_key}",
            )
        self.initial.setdefault("simple_operator", self.initial.get("operator") or getattr(self.instance, "operator", "flat_add"))
        value = self.initial.get("value", getattr(self.instance, "value", ""))
        if target_domain == "derived_stat" and str(value) == "inf":
            self.initial["simple_value"] = "inf"
        elif self._is_numberish(value):
            self.initial.setdefault("simple_value", self._format_simple_number(value))
        elif (
            target_domain in {"movement", "creature_movement"}
            and target_key in {"ground", "swim", "swim_all", "fly"}
            and str(value or "").strip()
        ):
            self.initial.setdefault("simple_value", str(value).strip())
        category_filter = metadata.get("target_weapon_category") or ""
        if isinstance(category_filter, list):
            category_filter = category_filter[0] if category_filter else ""
        self.initial.setdefault("simple_weapon_category_filter", category_filter)
        weapon_type_filter = metadata.get("target_weapon_type") or []
        if isinstance(weapon_type_filter, str):
            weapon_type_filter = [weapon_type_filter]
        if weapon_type_filter:
            self.initial.setdefault(
                "simple_weapon_type_filter",
                list(WeaponType.objects.filter(slug__in=weapon_type_filter).values_list("pk", flat=True)),
            )
        weapon_type_contains_filter = metadata.get("target_weapon_type_contains") or []
        if isinstance(weapon_type_contains_filter, str):
            weapon_type_contains_filter = [weapon_type_contains_filter]
        if weapon_type_contains_filter:
            self.initial.setdefault(
                "simple_weapon_type_contains_filter",
                ", ".join(str(value) for value in weapon_type_contains_filter if value not in (None, "")),
            )
        weapon_item_filter = metadata.get("target_weapon_id") or ""
        if isinstance(weapon_item_filter, list):
            weapon_item_filter = weapon_item_filter[0] if weapon_item_filter else ""
        if weapon_item_filter:
            self.initial.setdefault("simple_weapon_item_filter", weapon_item_filter)

    def _polish_technical_fields(self):
        for field_name in (
            "target_domain",
            "target_key",
            "operator",
            "mode",
            "value",
            "scaling",
            "condition_set",
            "stack_behavior",
            "priority",
            "visibility",
            "hidden",
            "sheet_relevant",
            "metadata",
            "value_min",
            "value_max",
            "formula",
        ):
            if field_name in self.fields:
                self.fields[field_name].required = False
                self.fields[field_name].help_text = "Technisches Feld. Wird normalerweise aus den einfachen Feldern oben gesetzt."

    def clean(self):
        cleaned_data = super().clean()
        area = cleaned_data.get("effect_area")
        if area == "spell_focus":
            if not (cleaned_data.get("target_schools")
                    or cleaned_data.get("target_aspects")):
                self.add_error(
                    "target_schools",
                    "Bitte Fokus-Schulen oder Aspekte ausw\u00e4hlen.",
                )
        elif "target_schools" in self.fields:
            cleaned_data["target_schools"] = School.objects.none()
            cleaned_data["target_aspects"] = Aspect.objects.none()
        if area == "text":
            if not str(cleaned_data.get("rules_text") or "").strip():
                self.add_error("rules_text", "Bitte den Texteffekt eintragen.")
            cleaned_data["target_domain"] = "metadata"
            cleaned_data["target_key"] = "rules_text"
            cleaned_data["operator"] = "override"
            cleaned_data["value"] = ""
            cleaned_data["mode"] = cleaned_data.get("mode") or "flat"
            cleaned_data["scale_source"] = ""
            cleaned_data["scale_divisor"] = None
            return cleaned_data

        target_domain, target_key = self._simple_target(area, cleaned_data.get("simple_target"))
        if area in {"multi_skill", "skill_exclusion"}:
            skills = cleaned_data.get("simple_target_skills")
            if not skills:
                self.add_error(
                    "simple_target_skills", "Bitte Fertigkeiten auswählen.",
                )
            else:
                target_domain, target_key = "skill", skills.first().slug
        if target_domain and target_key:
            cleaned_data["target_domain"] = target_domain
            cleaned_data["target_key"] = target_key
        elif cleaned_data.get("target_domain") and cleaned_data.get("target_key"):
            target_domain = cleaned_data["target_domain"]
            target_key = cleaned_data["target_key"]
        else:
            self.add_error("effect_area", "Bitte auswählen, welcher Wert geändert werden soll.")

        operator = cleaned_data.get("simple_operator") or cleaned_data.get("operator") or "flat_add"
        exclusion = ""
        if area == "skill_exclusion":
            exclusion = operator.removeprefix("exclude_")
            if exclusion not in {"learning", "use", "both"}:
                exclusion = "both"
            operator = "unset_flag"
        elif operator.startswith("exclude_"):
            self.add_error("simple_operator", "Bitte Sperreffekt auswählen.")
        if area == "wound_stage":
            operator = "flat_add"
        if target_domain == "rule_flag" and operator in {"flat_add", "flat_sub"}:
            operator = "set_flag"
        infinite = (
            str(cleaned_data.get("simple_value") or "")
            .strip().lower() == "inf"
        )
        if infinite:
            if target_domain != "derived_stat" or operator != "override":
                self.add_error(
                    "simple_value",
                    "inf erfordert einen abgeleiteten Wert "
                    "und auf Wert setzen.",
                )
            cleaned_data["operator"] = "override"
            cleaned_data["value"] = "inf"
        elif operator in {"set_flag", "unset_flag"}:
            cleaned_data["operator"] = operator
            cleaned_data["value"] = "true" if operator == "set_flag" else "false"
        else:
            value = cleaned_data.get("simple_value")
            if value in (None, "") and cleaned_data.get("value") not in (None, ""):
                cleaned_data["operator"] = operator
            elif value in (None, ""):
                self.add_error("simple_value", "Bitte eine Zahl eintragen.")
            else:
                cleaned_data["operator"] = operator
                try:
                    cleaned_data["value"] = self._format_simple_value(target_domain, target_key, value)
                    if area == "wound_stage":
                        numeric_value = float(str(cleaned_data["value"]).replace(",", "."))
                        if numeric_value < 1 or not numeric_value.is_integer():
                            self.add_error("simple_value", "Zusätzliche Wundstufen müssen eine positive ganze Zahl sein.")
                except ValueError:
                    self.add_error("simple_value", "Bitte eine Zahl oder fuer Bewegungsgruppen drei Werte eintragen.")

        scale_source = cleaned_data.get("scale_source") or ""
        if scale_source:
            if cleaned_data.get("scale_divisor") is None:
                self.add_error("scale_divisor", "Bitte eintragen, pro wie viel skaliert wird.")
            cleaned_data["mode"] = "scaled"
        else:
            cleaned_data["mode"] = cleaned_data.get("mode") or "flat"
            cleaned_data["scale_divisor"] = None
        metadata = dict(cleaned_data.get("metadata") or {})
        if exclusion:
            metadata["content_exclusion"] = exclusion
        else:
            metadata.pop("content_exclusion", None)
        metadata.pop("target_skill_ids", None)
        metadata.pop("target_skill_slugs", None)
        metadata.pop("target_skill_id", None)
        if (
            area in {"multi_skill", "skill_exclusion"}
            and cleaned_data.get("simple_target_skills")
        ):
            skills = cleaned_data["simple_target_skills"]
            metadata["target_skill_ids"] = list(
                skills.values_list("pk", flat=True)
            )
            metadata["target_skill_slugs"] = list(
                skills.values_list("slug", flat=True)
            )
        for key in (
            "target_weapon_category",
            "target_weapon_type",
            "target_weapon_type_contains",
            "target_weapon_id",
        ):
            metadata.pop(key, None)
        if area == "wound_stage":
            prefix, separator, position = str(cleaned_data.get("simple_target") or "").partition(":")
            valid_positions = {key for key, _label in WOUND_STAGE_POSITION_CHOICES}
            if not separator or prefix != "wound_stage" or position not in valid_positions:
                self.add_error("simple_target", "Bitte die Wundstufe auswählen, an der eingefügt werden soll.")
            else:
                metadata[WOUND_STAGE_POSITION_METADATA_KEY] = position
        else:
            metadata.pop(WOUND_STAGE_POSITION_METADATA_KEY, None)
        if target_domain == "weapon_range":
            category_filter = str(cleaned_data.get("simple_weapon_category_filter") or "").strip()
            type_filter = cleaned_data.get("simple_weapon_type_filter")
            type_contains_filter = str(cleaned_data.get("simple_weapon_type_contains_filter") or "").strip()
            item_filter = cleaned_data.get("simple_weapon_item_filter")
            if category_filter:
                metadata["target_weapon_category"] = [category_filter]
            if type_filter:
                metadata["target_weapon_type"] = list(type_filter.values_list("slug", flat=True))
            if type_contains_filter:
                metadata["target_weapon_type_contains"] = [
                    part.strip()
                    for part in type_contains_filter.split(",")
                    if part.strip()
                ]
            if item_filter is not None:
                metadata["target_weapon_id"] = [str(item_filter.pk)]
        cleaned_data["metadata"] = metadata
        return cleaned_data

    def _simple_target(self, area, simple_target) -> tuple[str, str]:
        if area == WOUND_PENALTY_MOD:
            return "derived_stat", WOUND_PENALTY_MOD
        if area == "bonus_spell":
            return "spell_grant", "bonus"
        if area == "spell_focus":
            return "spell_focus", "*"
        prefix, separator, target_key = str(simple_target or "").partition(":")
        if not separator or prefix != area:
            return "", ""
        if area == "wound_stage":
            return "derived_stat", f"{WOUND_STAGE_TARGET_PREFIX}{target_key}"
        return {
            "spell_focus": "spell_focus",
            "resource": "resource",
            "attribute": "attribute",
            "derived_stat": "derived_stat",
            "trait": "trait",
            "movement": "movement",
            "creature_movement": "creature_movement",
            "combat": "combat",
            "weapon_range": "weapon_range",
            "skill": "skill",
            "skill_category": "skill_category",
            "item": "item",
            "item_category": "item_category",
            "specialization": "specialization",
            "rule_flag": "rule_flag",
        }.get(area, ""), target_key

    @staticmethod
    def _is_numberish(value) -> bool:
        try:
            float(str(value).replace(",", "."))
        except (TypeError, ValueError):
            return False
        return str(value).strip() != ""

    @staticmethod
    def _format_simple_number(value) -> str:
        text = str(value).strip().replace(",", ".")
        for prefix in ("//", "*", "/"):
            if text.startswith(prefix):
                text = text[len(prefix):].strip()
                break
        number = float(text)
        if not float("-inf") < number < float("inf"):
            raise ValueError("Eine endliche Zahl eingeben.")
        return str(int(number)) if number.is_integer() else str(number)

    @classmethod
    def _format_simple_value(cls, target_domain: str, target_key: str, value) -> str:
        text = str(value or "").strip()
        if target_domain in {"movement", "creature_movement"} and target_key in {"ground", "swim", "swim_all", "fly"}:
            if text.startswith(("[", "{")):

                normalized_text = f"{text[:-1]}]" if text.startswith("[") and text.endswith("}") else text
                parsed = json.loads(normalized_text)
                return json.dumps(parsed, separators=(",", ":"))
        return cls._format_simple_number(text)

    def save(self, commit=True):
        instance = super().save(commit=False)
        for field_name in (
            "target_domain",
            "target_key",
            "operator",
            "value",
            "mode",
            "scale_source",
            "scale_divisor",
            "metadata",
        ):
            setattr(instance, field_name, self.cleaned_data[field_name])
        if commit:
            instance.save()
            self.save_m2m()
        return instance


class CharacterItemSemanticEffectAdminForm(ItemSemanticEffectAdminForm):
    class Meta:
        model = CharacterItemSemanticEffect
        fields = "__all__"


class ItemSemanticEffectInline(admin.StackedInline):
    """Inline editor for item semantic effects."""

    model = ItemSemanticEffect
    form = ItemSemanticEffectAdminForm
    verbose_name_plural = "Item Semantic Effects"
    extra = 0
    ordering = ("sort_order", "id")
    filter_horizontal = (
        "condition_races", "condition_schools", "target_schools",
        "target_aspects",
    )

    class Media:
        js = (
            "charsheet/js/item_semantic_effect_admin_v4.js",
        )

    fieldsets = (
        (
            "Einfacher Effekt",
            {
                "fields": (
                    "sort_order",
                    "effect_area",
                    "simple_target",
                    "simple_target_skills",
                    ("simple_weapon_category_filter", "simple_weapon_type_filter", "simple_weapon_item_filter"),
                    "simple_weapon_type_contains_filter",
                    ("simple_operator", "simple_value"),
                    "calculation_contributions",
                    "contribution_operation",
                    "scale_source",
                    "scale_divisor",
                    ("round_up", "round_down"),
                    "condition_races",
                    "condition_schools",
                    "target_schools",
                    "target_aspects",
                    "active_flag",
                    "toggleable",
                    "toggle_state_inverted",
                    "counter_enabled",
                    ("counter_min", "counter_max"),
                    ("display_group", "display_group_append"),
                )
            },
        ),
        ("Text", {"fields": ("notes", "rules_text")}),
        (
            "Technik",
            {
                "classes": ("collapse",),
                "fields": (
                    ("target_domain", "target_key"),
                    ("operator", "mode", "value"),
                    ("value_min", "value_max"),
                    "formula",
                    "stack_behavior",
                    "condition_set",
                    ("sheet_relevant", "hidden", "visibility"),
                    "priority",
                    "metadata",
                ),
            },
        ),
    )


class CharacterItemSemanticEffectInline(admin.StackedInline):
    """Inline editor for concrete item instance semantic effects."""

    model = CharacterItemSemanticEffect
    form = CharacterItemSemanticEffectAdminForm
    verbose_name_plural = "Character Item Semantic Effects"
    extra = 0
    ordering = ("sort_order", "id")
    filter_horizontal = (
        "condition_races", "condition_schools", "target_schools",
        "target_aspects",
    )
    fieldsets = ItemSemanticEffectInline.fieldsets


class WeaponStatsByDamageSourceInline(admin.TabularInline):
    """Inline editor for weapon stats from the damage source side."""

    model = WeaponStats
    fk_name = "damage_source"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("item",)


class SchoolPathInline(admin.TabularInline):
    """Inline editor for specialization paths belonging to one school."""

    model = SchoolPath
    verbose_name_plural = "School Paths"
    extra = 0
    show_change_link = True


class TechniqueRequirementInline(admin.TabularInline):
    """Inline editor for structured technique requirements."""

    model = TechniqueRequirement
    verbose_name_plural = "Technique Requirements"
    fk_name = "technique"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("required_technique", "required_path", "required_skill", "required_trait")
    fields = (
        "minimum_school_level",
        "required_technique",
        "required_path",
        "required_skill",
        "required_skill_level",
        "required_trait",
        "required_trait_level",
    )


class TechniqueExclusionInline(admin.TabularInline):
    """Inline editor for techniques excluded by the current technique."""

    model = TechniqueExclusion
    verbose_name_plural = "Technique Exclusions"
    fk_name = "technique"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("excluded_technique",)


class TraitExclusionInline(admin.TabularInline):
    """Inline editor for traits excluded by the current trait."""

    model = TraitExclusion
    verbose_name_plural = "Trait Exclusions"
    fk_name = "trait"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("excluded_trait",)


class TraitExcludedByInline(admin.TabularInline):
    """Readonly inline showing exclusions defined on the opposite trait page."""

    model = TraitExclusion
    verbose_name_plural = "Excluded By Traits"
    fk_name = "excluded_trait"
    extra = 0
    show_change_link = True
    can_delete = False
    fields = ("trait",)
    readonly_fields = ("trait",)

    def has_add_permission(self, request, obj=None):
        """Block creating reverse rows from the readonly mirror inline."""
        return False


class SemanticTargetChoiceAdminMixin:
    """Apply the shared target order to related rule-object selectors."""

    class Media:
        js = ("charsheet/js/choice_definition_admin.js",)

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if db_field.name == "allowed_skills":
            kwargs["widget"] = FilteredSelectMultiple(
                db_field.verbose_name, is_stacked=False,
            )
        return super().formfield_for_manytomany(db_field, request, **kwargs)

    def formfield_for_choice_field(self, db_field, request, **kwargs):
        field = super().formfield_for_choice_field(db_field, request, **kwargs)
        if db_field.name == "target_kind":
            field.choices = semantic_effect_area_optgroups(field.choices)
        elif db_field.name in {
            "allowed_derived_stat", "selected_derived_stat",
        }:
            field.choices = semantic_stat_optgroups(field.choices)
        return field


class TechniqueChoiceDefinitionInline(
    SemanticTargetChoiceAdminMixin, admin.StackedInline,
):
    """Inline editor for persistent technique choice definitions."""

    model = TechniqueChoiceDefinition
    verbose_name_plural = "Technique Choice Definitions"
    fk_name = "technique"
    extra = 0
    show_change_link = True
    fields = (
        "name",
        "target_kind",
        "min_choices",
        "max_choices",
        "is_required",
        "allowed_skills",
        "sort_order",
        "is_active",
        "description",
    )


class RaceChoiceDefinitionInline(
    SemanticTargetChoiceAdminMixin, admin.StackedInline,
):
    """Inline editor for persistent race choice definitions."""

    model = RaceChoiceDefinition
    verbose_name_plural = "Race Choice Definitions"
    fk_name = "race"
    extra = 0
    show_change_link = True
    fields = (
        "name",
        "target_kind",
        "min_choices",
        "max_choices",
        "is_required",
        "allowed_skill_category",
        "allowed_skills",
        "allowed_skill_family",
        "sort_order",
        "is_active",
        "description",
    )


class TraitChoiceDefinitionAdminForm(forms.ModelForm):
    max_levels_by_target = TargetLevelField(
        label="Stufenbegrenzungen nach Auswahlziel", required=False,
        help_text="Optional: Auswahlziel und maximale Stufe festlegen.",
    )
    additional_target_kinds = forms.MultipleChoiceField(
        label="Weitere Zieltypen", required=False,
        choices=[
            (value, label)
            for value, label in TraitChoiceDefinition.TargetKind.choices
            if value not in {"text", "entity"}
        ],
        help_text=(
            "Alle Zieltypen teilen sich dieselbe Mindest- und Höchstanzahl."
        ),
    )

    class Meta:
        model = TraitChoiceDefinition
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields.get("max_levels_by_target")
        if field:
            field.widget.choices = self.level_target_choices

    def level_target_choices(self):
        for kind, label in TraitChoiceDefinition.TargetKind.choices:
            if kind in {"text", "entity"}:
                continue
            field = CharacterTraitChoice._meta.get_field(f"selected_{kind}")
            if field.is_relation:
                attribute_name = {
                    "attribute": "short_name", "skill": "slug",
                    "skill_category": "slug", "language": "slug",
                }.get(kind, "pk")
                values = field.related_model.objects.order_by("name")
                values = [
                    (str(getattr(obj, attribute_name)), str(obj))
                    for obj in values
                ]
            else:
                values = (
                    Item.type_choices() if kind == "item_category"
                    else field.choices
                )
            for key, name in values:
                if key:
                    yield f"{kind}:{key}", f"{label}: {name}"

    def clean_max_levels_by_target(self):
        limits = self.cleaned_data["max_levels_by_target"]
        if not limits:
            return limits
        known = dict(self.level_target_choices())
        existing = self.instance.max_levels_by_target or {}
        if any(key not in known and key not in existing for key in limits):
            raise ValidationError("Ein gültiges Auswahlziel auswählen.")
        return limits

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("allowed_organization_types"):
            if cleaned.get("uses_nobility_ranks"):
                self.add_error(
                    "allowed_organization_types",
                    "Titelländer erlauben keine Organisationstypen.",
                )
            if cleaned.get("target_kind") != "entity":
                self.add_error(
                    "allowed_organization_types",
                    "Organisationstypen erfordern eine Entitätsauswahl.",
                )
            if self.instance.pk and self.instance.entity_options.exists():
                self.add_error(
                    "allowed_organization_types",
                    "Einzelne Entitätsoptionen zuerst entfernen.",
                )
        return cleaned


class TraitChoiceDefinitionInline(
    SemanticTargetChoiceAdminMixin, admin.StackedInline,
):
    """Inline editor for persistent trait choice definitions."""

    model = TraitChoiceDefinition
    form = TraitChoiceDefinitionAdminForm
    autocomplete_fields = ("allowed_organization_types",)
    verbose_name_plural = "Trait Choice Definitions"
    fk_name = "trait"
    extra = 0
    show_change_link = True
    fields = (
        "name",
        "target_kind",
        "additional_target_kinds",
        "max_levels_by_target",
        "min_choices",
        "max_choices",
        "is_required",
        "allowed_attribute",
        "allowed_skill_category",
        "allowed_skills",
        "allowed_skill_family",
        "allowed_derived_stat",
        "allowed_resource",
        "allowed_proficiency_group",
        "allowed_organization_types",
        "uses_nobility_ranks",
        "sort_order",
        "is_active",
        "description",
    )


class ItemCharacterInline(admin.TabularInline):
    """Inline editor for character ownership entries from the item side."""

    model = CharacterItem
    fk_name = "item"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("owner",)
    fields = ("owner", "amount", "quality", "equipped")


class CreatureCardItemBindingInlineFormSet(BaseInlineFormSet):
    """Persist item-page creature source bindings as item-triggered bindings."""

    def save_new(self, form, commit=True):
        obj = super().save_new(form, commit=False)
        obj.trigger_type = CreatureSourceBinding.TriggerType.ITEM
        obj.technique_trigger = None
        if commit:
            obj.save()
            form.save_m2m()
        return obj

    def save_existing(self, form, instance, commit=True):
        instance.trigger_type = CreatureSourceBinding.TriggerType.ITEM
        instance.technique_trigger = None
        return super().save_existing(form, instance, commit=commit)


class CreatureCardItemBindingInlineForm(forms.ModelForm):
    """Validate item inline rows as item-triggered creature source bindings."""

    class Meta:
        model = CreatureSourceBinding
        fields = (
            "active",
            "selection_mode",
            "creature_type_filter",
            "choice_label",
            "creature_name_filter",
            "use_creature_overlay",
            "creature",
            "quality",
            "note",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["creature"].required = False

    def _post_clean(self):
        self.instance.trigger_type = CreatureSourceBinding.TriggerType.ITEM
        self.instance.technique_trigger = None
        super()._post_clean()


class CreatureCardTechniqueBindingInlineFormSet(BaseInlineFormSet):
    """Persist technique-page creature source bindings as technique-triggered bindings."""

    def save_new(self, form, commit=True):
        obj = super().save_new(form, commit=False)
        obj.trigger_type = CreatureSourceBinding.TriggerType.TECHNIQUE
        obj.item_trigger = None
        if commit:
            obj.save()
            form.save_m2m()
        return obj

    def save_existing(self, form, instance, commit=True):
        instance.trigger_type = CreatureSourceBinding.TriggerType.TECHNIQUE
        instance.item_trigger = None
        return super().save_existing(form, instance, commit=commit)


class CreatureCardTechniqueBindingInlineForm(forms.ModelForm):
    """Validate technique inline rows as technique-triggered creature source bindings."""

    binding_type = CreatureSourceBinding.TriggerType.TECHNIQUE

    class Meta:
        model = CreatureSourceBinding
        fields = (
            "active",
            "selection_mode",
            "creature_type_filter",
            "choice_label",
            "creature_name_filter",
            "use_creature_overlay",
            "creature",
            "quality",
            "note",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["creature"].required = False

    def _post_clean(self):
        self.instance.trigger_type = self.binding_type
        self.instance.item_trigger = None
        super()._post_clean()


class CreatureCardItemBindingInline(admin.TabularInline):
    """Inline editor for concrete character creatures activated by this item."""

    model = CreatureSourceBinding
    fk_name = "item_trigger"
    form = CreatureCardItemBindingInlineForm
    formset = CreatureCardItemBindingInlineFormSet
    extra = 0
    fields = (
        "active",
        "selection_mode",
        "creature_type_filter",
        "choice_label",
        "creature_name_filter",
        "use_creature_overlay",
        "creature",
        "quality",
        "note",
    )
    autocomplete_fields = ("creature", "creature_type_filter")
    verbose_name = "Creature Source Binding"
    verbose_name_plural = "Creature Source Bindings"


class CreatureCardTechniqueBindingInline(admin.TabularInline):
    """Inline editor for concrete character creatures activated by this technique."""

    model = CreatureSourceBinding
    fk_name = "technique_trigger"
    form = CreatureCardTechniqueBindingInlineForm
    formset = CreatureCardTechniqueBindingInlineFormSet
    extra = 0
    fields = (
        "active",
        "selection_mode",
        "creature_type_filter",
        "choice_label",
        "creature_name_filter",
        "use_creature_overlay",
        "creature",
        "quality",
        "note",
    )
    autocomplete_fields = ("creature", "creature_type_filter")
    verbose_name = "Creature Source Binding"
    verbose_name_plural = "Creature Source Bindings"


class CreatureCardTraitBindingInlineForm(
    CreatureCardTechniqueBindingInlineForm
):
    binding_type = CreatureSourceBinding.TriggerType.TRAIT


class CreatureCardTraitBindingInline(CreatureCardTechniqueBindingInline):
    fk_name = "trait_trigger"
    form = CreatureCardTraitBindingInlineForm
    formset = BaseInlineFormSet
    verbose_name = "Kreaturenkarte"
    verbose_name_plural = "Kreaturenkarten"


class CharacterTraitInline(admin.TabularInline):
    """Inline editor for character trait ownership."""

    model = CharacterTrait
    fk_name = "owner"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("trait",)
    fields = (
        "trait",
        "trait_level",
        "trait_min_level",
        "trait_max_level",
        "trait_points_per_level",
        "trait_semantic_effects",
    )
    readonly_fields = ("trait_min_level", "trait_max_level", "trait_points_per_level", "trait_semantic_effects")

    @admin.display(description="Min Level")
    def trait_min_level(self, obj):
        """Show the trait minimum level for quick reference."""
        if not obj or not obj.trait_id:
            return "-"
        return obj.trait.min_level

    @admin.display(description="Max Level")
    def trait_max_level(self, obj):
        """Show the trait maximum level for quick reference."""
        if not obj or not obj.trait_id:
            return "-"
        return obj.trait.effective_max_level

    @admin.display(description="Points/Level")
    def trait_points_per_level(self, obj):
        """Show trait point cost per level for quick reference."""
        if not obj or not obj.trait_id:
            return "-"
        return obj.trait.cost_display()

    @admin.display(description="Central Effects")
    def trait_semantic_effects(self, obj):
        """Preview semantic central-engine effects for the selected trait level."""
        if not obj or not obj.trait_id:
            return format_html('<span style="color:#666;">{}</span>', "Pick a trait and save to preview semantic effects.")
        return _trait_semantic_preview(obj.trait, level=obj.trait_level)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """Attach metadata endpoint URL to the trait field widget for JS updates."""
        formfield = super().formfield_for_foreignkey(db_field, request, **kwargs)
        if db_field.name == "trait":
            formfield.widget.attrs["data-trait-meta-url-template"] = reverse(
                "admin:charsheet_character_trait_meta", args=[0]
            )
        return formfield

    class Media:
        """Load JavaScript that keeps trait metadata fields in sync."""
        js = ("charsheet/js/character_trait_inline.js",)


class CharacterVampireTraitInline(admin.TabularInline):
    model = CharacterVampireTrait
    extra = 0
    fields = ("trait",)
    autocomplete_fields = ("trait",)


class CharacterVampirePowerInline(admin.TabularInline):
    model = CharacterVampirePower
    extra = 0
    fields = ("power", "level", "purchased_without_weakness", "weakness_bought_off")
    autocomplete_fields = ("power",)


class CharacterLanguageInline(admin.TabularInline):
    """Inline editor for character language proficiency entries."""

    model = CharacterLanguage
    fk_name = "owner"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("language",)


class CharacterDiaryEntryInline(admin.TabularInline):
    """Inline editor for one character's diary roll entries."""

    model = CharacterDiaryEntry
    fk_name = "character"
    extra = 0
    show_change_link = True
    fields = ("order_index", "entry_date", "is_fixed", "updated_at", "text")
    readonly_fields = ("updated_at",)
    ordering = ("order_index", "id")


class TraitSpecificationOptionInline(admin.TabularInline):
    model = TraitSpecificationOption
    extra = 0
    fields = ("name", "sort_order")
    ordering = ("sort_order", "name", "id")


class TraitCharacterInline(admin.TabularInline):
    """Inline editor for trait ownership from the trait side."""

    model = CharacterTrait
    fk_name = "trait"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("owner",)


class SemanticCreatureCardGrantFormMixin(forms.Form):
    """Add friendly fixed/dummy creature-card controls to technical effect forms."""

    granted_creature_card = forms.ModelChoiceField(
        queryset=Creature.objects.none(),
        required=False,
        label="Granted creature card",
    )
    grant_dummy_creature_card = forms.BooleanField(
        required=False,
        label="Grant dummy card for a free creature choice",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["granted_creature_card"].queryset = Creature.objects.order_by("name", "id")
        target_domain = str(self.initial.get("target_domain") or getattr(self.instance, "target_domain", "") or "")
        target_key = str(self.initial.get("target_key") or getattr(self.instance, "target_key", "") or "")
        if target_domain == "creature_card":
            if target_key == "choice":
                self.initial["grant_dummy_creature_card"] = True
            elif target_key.isdecimal():
                self.initial["granted_creature_card"] = int(target_key)

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("target_domain") != "creature_card":
            return cleaned_data
        creature = cleaned_data.get("granted_creature_card")
        is_dummy = bool(cleaned_data.get("grant_dummy_creature_card"))
        if bool(creature) == is_dummy:
            self.add_error(
                "granted_creature_card",
                "Choose exactly one fixed creature or enable the dummy creature card.",
            )
            return cleaned_data
        cleaned_data["target_key"] = "choice" if is_dummy else str(creature.pk)
        cleaned_data["operator"] = "grant_capability"
        cleaned_data["value"] = "true"
        return cleaned_data


def _ordered_unique_semantic_choices(choices, area_choices):
    """Return semantic target choices grouped by effect area without duplicates."""
    area_order = {
        value: index
        for index, (value, _label) in enumerate(area_choices)
    }
    blank_choices = []
    unique_choices = {}
    for position, (value, label) in enumerate(choices):
        value = str(value)
        if value == "":
            if not blank_choices:
                blank_choices.append((value, label))
            continue
        unique_choices.setdefault(value, (value, label, position))

    def sort_key(choice):
        value, _label, position = choice
        prefix = value.partition(":")[0]
        return (
            area_order.get(prefix, len(area_order)),
            position,
        )

    ordered_choices = [
        (value, label)
        for value, label, _position in sorted(unique_choices.values(), key=sort_key)
    ]
    return blank_choices + ordered_choices


def _semantic_derived_stat_choices():
    return semantic_stat_choices()


class RuleSemanticEffectAdminForm(
    SemanticRoundingAdminMixin, SemanticCreatureCardGrantFormMixin,
    CalculationContributionAdminForm,
):
    """Click-first editor for rule SemanticEffects.

    The persisted fields remain technical because the engine needs stable keys.
    Admin users edit them through dropdowns, checkboxes, and number fields.
    """

    class Media:
        js = (
            "charsheet/js/rule_semantic_effect_admin_v2.js",
            "charsheet/js/semantic_effect_rounding_v1.js",
        )

    class CommaFloatField(forms.FloatField):
        widget = forms.TextInput

        def to_python(self, value):
            if isinstance(value, str):
                value = value.strip().replace(",", ".")
            return super().to_python(value)

    EFFECT_AREA_CHOICES = (
        ("bonus_spell", "Zusatzzauber"),
        ("experience_gain", "EP"),
        ("spell_focus", "Fokus"),
        ("school_level", "Erlernte Schulstufen"),
        ("school_level_grant", "Schulstufen"),
        ("attribute", "Eigenschaft"),
        ("derived_stat", "Abgeleiteter Wert"),
        ("trait", "Trait vergeben / erhöhen"),
        ("wound_stage", "Wundstufe einfügen"),
        (WOUND_PENALTY_MOD, "Wundabzüge"),
        ("resource", "Ressource"),
        ("economy", "Geld"),
        ("combat", "Kampf / Waffe"),
        ("movement", "Bewegung"),
        ("creature_movement", "Kreaturenbewegung"),
        ("damage_source", "Schadensart"),
        ("weapon_range", "Waffenreichweite"),
        ("weapon", "Konkrete Waffe"),
        ("maneuver_attribute", "Waffenmanöver – zusätzliches Attribut"),
        ("skill", "Fertigkeit"),
        ("choice_binding", "Auswahlbindung"),
        ("multi_skill", "Mehrere Fertigkeiten"),
        ("skill_exclusion", "Fertigkeiten ausschließen"),
        ("skill_category", "Fertigkeitskategorie"),
        ("language", "Sprache"),
        ("specialization", "Spezialisierung"),
        ("rule_flag", "Regelflag"),
        ("learning_slot", "Lernslot"),
    )
    LEARNING_SLOT_TARGET_CHOICES = (
        (ALCHEMICAL_BREW_LEARNING_SLOT, "Alchemistische Gebraeue"),
    )
    COMBAT_TARGET_CHOICES = (
        RELOAD_TIME_CHOICES[0],
        (MELEE_MANEUVERS, "Manoever mit dieser Waffe"),
        (WEAPON_DAMAGE, "Waffenschaden"),
        (WEAPON_MANEUVER_DAMAGE, "Manoever und Schaden"),
        (WEAPON_DAMAGE_DICE, "Würfelanzahl"),
        (WEAPON_MASTERY_BONUS, "Waffenmeister-Bonus"),
    )
    WEAPON_RANGE_TARGET_CHOICES = (
        ("short", "Kurze Reichweite"),
        ("medium", "Mittlere Reichweite"),
        ("long", "Weite Reichweite"),
    )
    WEAPON_CATEGORY_FILTER_CHOICES = (
        ("", "Alle Waffen mit Reichweite"),
        ("ranged", "Alle Fernkampfwaffen"),
        ("melee", "Alle Nahkampfwaffen mit Reichweite"),
        ("shield", "Schilde"),
    )
    OPERATION_CHOICES = (
        ("flat_add", "+ addieren"),
        ("flat_sub", "- abziehen"),
        ("multiply", "* multiplizieren"),
        ("divide", "/ teilen kaufmaennisch runden"),
        ("floor_divide", "/ teilen abrunden"),
        ("ceil_divide", "/ teilen aufrunden"),
        ("override", "auf Wert setzen"),
        ("min_value", "mindestens"),
        ("skill_rank_minimum", "Fertigkeitsrang mindestens"),
        ("language_rank_minimum", "Sprachrang mindestens"),
        ("max_value", "hoechstens"),
        ("set_flag", "Flag setzen"),
        ("unset_flag", "Flag entfernen"),
        ("exclude_both", "Beides"),
        ("exclude_learning", "Erlernen verhindern"),
        ("exclude_use", "Nutzung verhindern"),
    )
    MOVEMENT_TARGET_CHOICES = (
        ("ground", "Laufen: Kampf, Marsch und Sprint"),
        ("ground_combat", "Laufen Kampf"),
        ("ground_march", "Laufen Marsch"),
        ("ground_sprint", "Laufen Sprint"),
        ("swim", "Schwimmen: alle Werte"),
        ("swim_combat", "Schwimmen Kampf"),
        ("swim_march", "Schwimmen Marsch"),
        ("swim_sprint", "Schwimmen Sprint"),
        ("fly", "Fliegen: Kampf, Marsch und Sprint"),
        ("fly_combat", "Fliegen Kampf"),
        ("fly_march", "Fliegen Marsch"),
        ("fly_sprint", "Fliegen Sprint"),
    )
    SCALING_CHOICES = (
        ("", "Keine Skalierung"),
        ("school_level", "pro Schulstufe"),
        ("skill_level", "pro Fertigkeitsrang"),
        ("skill_total", "pro Fertigkeitsgesamtwert"),
        ("trait_level", "pro Trait-Level"),
        ("fame_total", "pro Ruhm"),
        ("rune_crafter_level", "pro Runenmeister-Stufe"),
    )

    effect_area = forms.ChoiceField(
        label="Was soll geändert werden?",
        choices=EFFECT_AREA_CHOICES,
        required=False,
    )
    simple_target = forms.ChoiceField(label="Was genau?", choices=(), required=False)
    simple_operator = forms.ChoiceField(label="Rechenart", choices=OPERATION_CHOICES, required=False)
    experience_gain_limit = forms.IntegerField(
        label="Anzahl der EP-Vergaben", min_value=1, required=False,
        help_text="Beispiel: +2 EP bei den nächsten 50 Vergaben.",
    )
    simple_value = forms.CharField(label="Zahl", required=False)
    simple_weapon_category_filter = forms.ChoiceField(
        label="Waffenfilter",
        choices=WEAPON_CATEGORY_FILTER_CHOICES,
        required=False,
    )
    simple_weapon_type_filter = forms.ModelMultipleChoiceField(
        label="Nur Waffentyp",
        queryset=WeaponType.objects.none(),
        required=False,
        widget=FilteredSelectMultiple("Waffentypen", is_stacked=False),
    )
    simple_weapon_type_contains_filter = forms.CharField(
        label="Waffentyp enthaelt",
        required=False,
        help_text='Optional. Beispiel: "bogen" trifft alle Waffentypen, deren Name oder Slug bogen enthaelt.',
    )
    simple_weapon_item_filter = forms.ModelChoiceField(
        label="Nur Basiswaffe",
        queryset=Item.objects.none(),
        required=False,
    )
    simple_scaling = forms.ChoiceField(label="Skalierung", choices=SCALING_CHOICES, required=False)
    simple_scale_school = forms.ModelChoiceField(
        label="Schule fuer Skalierung",
        queryset=School.objects.none(),
        required=False,
    )
    simple_scale_skill = forms.ModelChoiceField(
        label="Fertigkeit fuer Skalierung",
        queryset=Skill.objects.none(),
        required=False,
    )
    simple_scale_divisor = CommaFloatField(label="pro", min_value=0.000001, required=False)
    condition_text = forms.CharField(
        label="Bedingung",
        required=False,
        widget=forms.TextInput(
            attrs={
                "placeholder": "z. B. gegen Gift oder gegen @",
                "size": "48",
                "style": "min-width: 32em;",
            }
        ),
        help_text="Optional. Wird als bedingter Effekt behandelt und z. B. in Varianten/Markern angezeigt.",
    )
    simple_weapon_skills = forms.ModelMultipleChoiceField(
        label="Nur fuer Waffen-Fertigkeiten",
        queryset=Skill.objects.none(),
        required=False,
        widget=FilteredSelectMultiple("Waffen-Fertigkeiten", is_stacked=False),
    )
    applies_during_character_creation = forms.BooleanField(label="Gilt bei Charaktererschaffung", required=False)
    applies_in_combat = forms.BooleanField(label="Gilt im Kampf", required=False)
    applies_outside_combat = forms.BooleanField(label="Gilt ausserhalb des Kampfes", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "target_schools" in self.fields:
            self.fields["target_schools"].queryset = School.objects.exclude(
                type__slug__in=(SCHOOL_COMBAT, "school_combat"),
            ).order_by("name")
        self.fields["effect_area"].choices = (
            semantic_effect_area_optgroups(self.EFFECT_AREA_CHOICES)
        )
        self.fields["simple_target"].choices = self._simple_target_choices()
        self.fields["simple_scale_school"].queryset = School.objects.order_by("name")
        self.fields["simple_scale_skill"].queryset = Skill.objects.order_by("name")
        self.fields["simple_weapon_type_filter"].queryset = WeaponType.objects.order_by(
            "sort_order",
            "name",
        )
        self.fields["simple_weapon_item_filter"].queryset = Item.objects.filter(
            Q(weapon_stats__isnull=False) | Q(rangedweaponstats__isnull=False) | Q(shieldstats__isnull=False)
        ).distinct().order_by("name", "id")
        self.fields["simple_weapon_skills"].queryset = Skill.objects.filter(
            Q(weapon_stats__isnull=False) | Q(ranged_weapon_stats__isnull=False) | Q(shield_stats__isnull=False)
        ).distinct().order_by("name")
        if "sort_order" in self.fields:
            self.fields["sort_order"].label = "Reihenfolge"
        if "active_flag" in self.fields:
            self.fields["active_flag"].label = "Aktiv"
        if "target_choice_definition" in self.fields:
            self.fields["target_choice_definition"].label = "Auswahlbindung"
        if "target_race_choice_definition" in self.fields:
            self.fields["target_race_choice_definition"].label = "Auswahlbindung"
        if "target_skills" in self.fields:
            self.fields["target_skills"].label = "Mehrere Fertigkeiten"
        if "condition_races" in self.fields:
            self.fields["condition_races"].label = "Nur fuer Rassen"
            self.fields["condition_races"].queryset = Race.objects.order_by("name")
        if "condition_schools" in self.fields:
            self.fields["condition_schools"].label = "Nur fuer Schulen"
            self.fields["condition_schools"].queryset = School.objects.order_by("name")
        self._apply_initial_simple_values()
        self._hide_technical_fields()

    def _simple_target_choices(self):
        choices = [("", "-")]
        for area in ("school_level", "school_level_grant"):
            choices.extend(
                (f"{area}:{key}", label)
                for key, label in school_level_target_choices(
                    include_unlearned=area == "school_level_grant",
                )
            )
        choices.extend(
            (f"resource:{key}", label) for key, label in RESOURCE_KEY_CHOICES
        )
        choices.append((
            f"derived_stat:{ADDITIONAL_ARCANE_POWER}",
            "Zusätzlicher KP-Vorrat",
        ))
        choices.append(("economy:starting_funds", "Startgeld (KM)"))
        choices.extend((f"attribute:{value}", label) for value, label in ATTRIBUTE_CODE_CHOICES)
        choices.extend(
            (f"maneuver_attribute:{code}", label)
            for code, label in ATTRIBUTE_CODE_CHOICES if code != ATTR_SPEC
        )
        choices.extend(
            (f"derived_stat:{value}", label)
            for value, label in _semantic_derived_stat_choices()
        )
        choices.extend(
            (f"wound_stage:{value}", label)
            for value, label in WOUND_STAGE_POSITION_CHOICES
        )
        choices.extend((f"combat:{value}", label) for value, label in self.COMBAT_TARGET_CHOICES)
        choices.extend((f"movement:{value}", label) for value, label in self.MOVEMENT_TARGET_CHOICES)
        choices.extend((f"creature_movement:{value}", label) for value, label in self.MOVEMENT_TARGET_CHOICES)
        choices.extend((f"weapon_range:{value}", label) for value, label in self.WEAPON_RANGE_TARGET_CHOICES)
        choices.extend(
            (f"damage_source:dmg_{source.slug}", f"Schaden: {source.name}")
            for source in DamageSource.objects.order_by("name", "slug")
        )
        weapon_items = Item.objects.filter(
            Q(weapon_stats__isnull=False) | Q(rangedweaponstats__isnull=False) | Q(shieldstats__isnull=False)
        ).distinct().order_by("name", "id")
        choices.extend((f"weapon:{item.pk}", item.name) for item in weapon_items)
        choices.extend(
            (f"trait:{trait.slug}", trait.name)
            for trait in Trait.objects.order_by("name")
        )
        choices.extend((f"skill:{skill.slug}", skill.name) for skill in Skill.objects.order_by("name"))
        choices.extend((f"skill_category:{category.slug}", category.name) for category in SkillCategory.objects.order_by("name"))
        choices.append(("language:foreign_languages", "Alle Fremdsprachen"))
        choices.extend(
            (f"language:{language.slug}", language.name)
            for language in Language.objects.order_by("name")
        )
        choices.extend((f"item:{item.pk}", item.name) for item in Item.objects.order_by("name", "id"))
        choices.extend((f"item_category:{value}", label)
                       for value, label in Item.type_choices(active_only=True))
        choices.extend((f"specialization:{specialization.pk}", specialization.name) for specialization
                       in Specialization.objects.order_by("name", "id"))
        choices.extend((f"rule_flag:{value}", label) for value, label in RULE_FLAG_CHOICES)
        choices.extend((f"learning_slot:{value}", label) for value, label in self.LEARNING_SLOT_TARGET_CHOICES)
        return _ordered_unique_semantic_choices(choices, self.EFFECT_AREA_CHOICES)

    def _apply_initial_simple_values(self):
        target_domain = str(self.initial.get("target_domain") or getattr(self.instance, "target_domain", "") or "")
        target_key = str(self.initial.get("target_key") or getattr(self.instance, "target_key", "") or "")
        if (target_domain == "resource"
                and target_key == ADDITIONAL_ARCANE_POWER):
            target_domain = "derived_stat"
        metadata = dict(self.initial.get("metadata", getattr(self.instance, "metadata", {}) or {}) or {})
        encoded_wound_stage_position = (
            target_key[len(WOUND_STAGE_TARGET_PREFIX):]
            if target_key.startswith(WOUND_STAGE_TARGET_PREFIX)
            else ""
        )
        wound_stage_position = str(
            encoded_wound_stage_position
            or metadata.get(WOUND_STAGE_POSITION_METADATA_KEY)
            or ("unverletzt" if target_domain == "derived_stat" and target_key == WOUND_STAGE else "")
        ).strip()
        positional_wound_stage = (
            target_domain == "derived_stat"
            and wound_stage_position in {key for key, _label in WOUND_STAGE_POSITION_CHOICES}
            and (target_key == WOUND_STAGE or target_key.startswith(WOUND_STAGE_TARGET_PREFIX))
        )
        area = {
            "school_level": "school_level",
            "spell_grant": "bonus_spell",
            "spell_focus": "spell_focus",
            "resource": "resource",
            "economy": "economy",
            "attribute": "attribute",
            "derived_stat": "derived_stat",
            "trait": "trait",
            "combat": "combat",
            "damage": "combat",
            "movement": "movement",
            "creature_movement": "creature_movement",
            "weapon_range": "weapon_range",
            "weapon_category": "item_category",
            "weapon": "weapon",
            "skill": "skill",
            "skill_category": "skill_category",
            "language": "language",
            "item": "item",
            "item_category": "item_category",
            "specialization": "specialization",
            "rule_flag": "rule_flag",
            "learning_slot": "learning_slot",
        }.get(target_domain)
        if (
            target_domain == "skill_rank"
            and self.instance.operator == "min_value"
        ):
            area = (
                "skill_category"
                if SkillCategory.objects.filter(slug=target_key).exists()
                else "skill"
            )
            self.initial.setdefault("simple_operator", "skill_rank_minimum")
        if (
            target_domain == "language"
            and self.instance.operator == "min_value"
        ):
            self.initial.setdefault("simple_operator", "language_rank_minimum")
        if target_domain == "school_level" and metadata.get(
            "include_unlearned_schools"
        ):
            area = "school_level_grant"
        if target_domain == "resource" and target_key == "experience_gain":
            self.initial["effect_area"] = "experience_gain"
            self.initial["experience_gain_limit"] = metadata.get(
                "experience_gain_limit",
            )
        elif target_domain == "derived_stat" and target_key == WOUND_PENALTY_MOD:
            self.initial.setdefault("effect_area", WOUND_PENALTY_MOD)
        elif (target_domain == "rule_flag"
              and target_key.startswith("maneuver_attribute:")):
            self.initial["effect_area"] = "maneuver_attribute"
            self.initial["simple_target"] = target_key
        elif positional_wound_stage:
            self.initial.setdefault("effect_area", "wound_stage")
            self.initial.setdefault("simple_target", f"wound_stage:{wound_stage_position}")
        elif bool(
            getattr(self.instance, "target_choice_definition_id", None)
            or getattr(self.instance, "target_race_choice_definition_id", None)
        ):
            self.initial.setdefault("effect_area", "choice_binding")
            self.initial.setdefault("simple_target", "")
        elif (
            self.instance.pk
            and "target_skills" in self.fields
            and self.instance.target_skills.exists()
        ):
            self.initial.setdefault(
                "effect_area",
                "skill_exclusion" if metadata.get("content_exclusion")
                else "multi_skill",
            )
            if metadata.get("content_exclusion"):
                self.initial["simple_operator"] = (
                    "exclude_" + metadata["content_exclusion"]
                )
            self.initial.setdefault("simple_target", "")
        elif area:
            if target_key.startswith("dmg_"):
                self.initial.setdefault("effect_area", "damage_source")
                self.initial.setdefault("simple_target", f"damage_source:{target_key}")
            else:
                self.initial.setdefault("effect_area", area)
                self.initial.setdefault(
                    "simple_target",
                    "" if area in {"spell_focus", "bonus_spell"}
                    else f"{area}:{target_key}",
                )
        self.initial.setdefault("simple_operator", self.initial.get("operator") or getattr(self.instance, "operator", "flat_add"))
        scaling = dict(self.initial.get(
            "scaling", getattr(self.instance, "scaling", {}) or {},
        ) or {})
        legacy_scaling = (
            scaling.get("source") and not scaling.get("scale_source")
        )
        value = self.initial.get("value", getattr(self.instance, "value", ""))
        if legacy_scaling:
            if value in (None, ""):
                value = scaling.get("multiplier", 1)
            for field_name, key in (
                ("value_min", "min"), ("value_max", "max"),
            ):
                if self.initial.get(field_name) is None and key in scaling:
                    self.initial[field_name] = scaling[key]
            if not (
                self.initial.get("round_up") or self.initial.get("round_down")
            ):
                self.initial["round_up"] = scaling.get("round") == "ceil"
                self.initial["round_down"] = scaling.get("round") == "floor"
        elif scaling.get("scale_source") and self._is_numberish(value):
            value = (
                float(str(value).replace(",", "."))
                * float(scaling.get("mul", 1))
            )
        if target_domain == "derived_stat" and str(value) == "inf":
            self.initial["simple_value"] = "inf"
        elif self._is_numberish(value):
            self.initial.setdefault("simple_value", self._format_simple_number(value))
        elif (
            target_domain in {"movement", "creature_movement"}
            and target_key in {"ground", "swim", "swim_all", "fly"}
            and str(value or "").strip()
        ):
            self.initial.setdefault("simple_value", str(value).strip())
        self.initial.setdefault(
            "simple_scaling",
            scaling.get("scale_source", scaling.get("source", "")),
        )
        self.initial.setdefault("simple_scale_school", scaling.get("scale_school_id"))
        self.initial.setdefault("simple_scale_skill", scaling.get("scale_skill_id"))
        self.initial.setdefault("simple_scale_divisor", scaling.get("div", 1))
        condition_set = dict(self.initial.get("condition_set", getattr(self.instance, "condition_set", {}) or {}) or {})
        self.initial.setdefault("applies_during_character_creation", bool(condition_set.get("applies_during_character_creation")))
        self.initial.setdefault("applies_in_combat", bool(condition_set.get("applies_in_combat")))
        self.initial.setdefault("applies_outside_combat", bool(condition_set.get("applies_outside_combat")))
        self.initial.setdefault("condition_text", " ".join(str(metadata.get("condition_text") or "").split()))
        selected_weapon_skills = (
            metadata.get("maneuver_skills")
            or metadata.get("target_weapon_skill") or []
        )
        if isinstance(selected_weapon_skills, str):
            selected_weapon_skills = [selected_weapon_skills]
        if selected_weapon_skills:
            self.initial.setdefault(
                "simple_weapon_skills",
                list(Skill.objects.filter(slug__in=selected_weapon_skills).values_list("pk", flat=True)),
            )
        category_filter = metadata.get("target_weapon_category") or ""
        if isinstance(category_filter, list):
            category_filter = category_filter[0] if category_filter else ""
        self.initial.setdefault("simple_weapon_category_filter", category_filter)
        weapon_type_filter = metadata.get("target_weapon_type") or []
        if isinstance(weapon_type_filter, str):
            weapon_type_filter = [weapon_type_filter]
        if weapon_type_filter:
            self.initial.setdefault(
                "simple_weapon_type_filter",
                list(WeaponType.objects.filter(slug__in=weapon_type_filter).values_list("pk", flat=True)),
            )
        weapon_type_contains_filter = metadata.get("target_weapon_type_contains") or []
        if isinstance(weapon_type_contains_filter, str):
            weapon_type_contains_filter = [weapon_type_contains_filter]
        if weapon_type_contains_filter:
            self.initial.setdefault(
                "simple_weapon_type_contains_filter",
                ", ".join(str(value) for value in weapon_type_contains_filter if value not in (None, "")),
            )
        weapon_item_filter = metadata.get("target_weapon_id") or ""
        if isinstance(weapon_item_filter, list):
            weapon_item_filter = weapon_item_filter[0] if weapon_item_filter else ""
        if weapon_item_filter:
            self.initial.setdefault("simple_weapon_item_filter", weapon_item_filter)

    def _hide_technical_fields(self):
        for field_name in (
            "target_domain",
            "target_key",
            "operator",
            "mode",
            "value",
            "value_min",
            "value_max",
            "formula",
            "scaling",
            "condition_set",
            "metadata",
            "priority",
            "stack_behavior",
            "visibility",
            "hidden",
            "sheet_relevant",
        ):
            if field_name in self.fields:
                self.fields[field_name].required = False
                self.fields[field_name].widget = forms.HiddenInput()

    def clean(self):
        cleaned_data = super().clean()
        target_domain, target_key = self._simple_target(
            cleaned_data.get("effect_area"),
            cleaned_data.get("simple_target"),
        )
        area = cleaned_data.get("effect_area")
        if area == "spell_focus":
            if not (cleaned_data.get("target_schools")
                    or cleaned_data.get("target_aspects")):
                self.add_error(
                    "target_schools",
                    "Bitte Fokus-Schulen oder Aspekte ausw\u00e4hlen.",
                )
        elif "target_schools" in self.fields:
            cleaned_data["target_schools"] = School.objects.none()
            cleaned_data["target_aspects"] = Aspect.objects.none()
        if area in {"bonus_spell", "experience_gain", WOUND_PENALTY_MOD}:
            for name in ("target_choice_definition",
                         "target_race_choice_definition"):
                if name in self.fields:
                    cleaned_data[name] = None
        has_choice_binding = bool(
            cleaned_data.get("target_choice_definition")
            or cleaned_data.get("target_race_choice_definition")
        )
        target_skills = cleaned_data.get("target_skills")
        has_target_skills = bool(target_skills)
        if target_domain and target_key:
            cleaned_data["target_domain"] = target_domain
            cleaned_data["target_key"] = target_key
        elif area == "choice_binding" and has_choice_binding:
            cleaned_data["target_domain"] = (
                cleaned_data.get("target_domain") or "skill"
            )
            cleaned_data["target_key"] = ""
            target_domain = cleaned_data["target_domain"]
            target_key = ""
        elif area in {"multi_skill", "skill_exclusion"} and has_target_skills:
            cleaned_data["target_domain"] = (
                "skill" if area == "skill_exclusion"
                else cleaned_data.get("target_domain") or "skill"
            )
            cleaned_data["target_key"] = ""
            target_domain = cleaned_data["target_domain"]
            target_key = ""
        elif area == "choice_binding":
            binding_field = next(
                (
                    name for name in (
                        "target_choice_definition",
                        "target_race_choice_definition",
                    ) if name in self.fields
                ),
                "effect_area",
            )
            if binding_field not in self.errors:
                self.add_error(
                    binding_field, "Bitte eine Auswahlbindung auswählen."
                )
        elif has_choice_binding:
            self.add_error("effect_area", "Auswahlbindungen bitte als Auswahlbindung einordnen.")
        elif has_target_skills:
            self.add_error("effect_area", "Mehrfach-Fertigkeiten bitte als mehrere Fertigkeiten einordnen.")
        else:
            self.add_error("effect_area", "Bitte auswaehlen, welcher Wert geaendert werden soll.")

        operator = cleaned_data.get("simple_operator") or "flat_add"
        exclusion = ""
        if area == "maneuver_attribute":
            operator = "set_flag"
            if not cleaned_data.get("simple_weapon_skills"):
                self.add_error(
                    "simple_weapon_skills",
                    "Bitte eine Waffen-Fertigkeit auswählen.",
                )
        elif area == "skill_exclusion":
            exclusion = operator.removeprefix("exclude_")
            if exclusion not in {"learning", "use", "both"}:
                exclusion = "both"
            operator = "unset_flag"
        elif operator.startswith("exclude_"):
            self.add_error(
                "simple_operator", "Bitte Fertigkeiten ausschließen wählen.",
            )
        if operator == "language_rank_minimum":
            if area != "language":
                self.add_error(
                    "simple_operator", "Ein Sprachrang gilt nur für Sprachen.",
                )
            operator = "min_value"
        if operator == "skill_rank_minimum":
            if area not in {"skill", "multi_skill", "skill_category"}:
                self.add_error(
                    "simple_operator",
                    "Ein Mindestrang gilt nur für Fertigkeiten "
                    "oder Fertigkeitskategorien.",
                )
            else:
                target_domain = "skill_rank"
                cleaned_data["target_domain"] = target_domain
            operator = "min_value"
        if area == "wound_stage":
            operator = "flat_add"
        if target_domain == "rule_flag" and operator in {"flat_add", "flat_sub"}:
            operator = "set_flag"
        infinite = (
            str(cleaned_data.get("simple_value") or "")
            .strip().lower() == "inf"
        )
        if infinite:
            if target_domain != "derived_stat" or operator != "override":
                self.add_error(
                    "simple_value",
                    "inf erfordert einen abgeleiteten Wert "
                    "und auf Wert setzen.",
                )
            cleaned_data["operator"] = "override"
            cleaned_data["value"] = "inf"
        elif operator in {"set_flag", "unset_flag"}:
            cleaned_data["operator"] = operator
            cleaned_data["value"] = "true" if operator == "set_flag" else "false"
        else:
            value = cleaned_data.get("simple_value")
            if value is None:
                self.add_error("simple_value", "Bitte eine Zahl eintragen.")
            else:
                cleaned_data["operator"] = operator
                try:
                    cleaned_data["value"] = (
                        self._format_simple_number(value)
                    )
                except (TypeError, ValueError, OverflowError):
                    self.add_error(
                        "simple_value", "Bitte eine Zahl eintragen.",
                    )
                if area == "wound_stage":
                    numeric_value = float(cleaned_data.get("value") or 0)
                    if numeric_value < 1 or not numeric_value.is_integer():
                        self.add_error("simple_value", "Zusätzliche Wundstufen müssen eine positive ganze Zahl sein.")

        scale_source = cleaned_data.get("simple_scaling") or ""
        if area == "experience_gain":
            scale_source = ""
            if operator not in {"flat_add", "multiply"}:
                self.add_error("simple_operator", "Bitte + oder * wählen.")
            elif "simple_value" not in self.errors:
                amount = float(cleaned_data.get("value") or 0)
                if amount <= 0 or (
                    operator == "flat_add" and not amount.is_integer()
                ):
                    self.add_error(
                        "simple_value",
                        "Bitte positive ganze EP oder einen positiven "
                        "Faktor eintragen.",
                    )
        if scale_source:
            divisor = cleaned_data.get("simple_scale_divisor") or 1
            cleaned_data["mode"] = "scaled"
            scaling = dict(self.initial.get(
                "scaling", getattr(self.instance, "scaling", {}) or {},
            ) or {})
            if scaling.get("source") and not scaling.get("scale_source"):
                for field_name, key in (
                    ("value_min", "min"), ("value_max", "max"),
                ):
                    if cleaned_data.get(field_name) is None and key in scaling:
                        cleaned_data[field_name] = scaling[key]
            for key in ("source", "multiplier", "round", "min", "max"):
                scaling.pop(key, None)
            scaling.update({
                "scale_source": scale_source,
                "mul": 1,
                "div": self._number_for_scaling_json(divisor),
            })
            if cleaned_data.get("simple_scale_school"):
                scaling["scale_school_id"] = cleaned_data["simple_scale_school"].pk
            if cleaned_data.get("simple_scale_skill"):
                scaling["scale_skill_id"] = cleaned_data["simple_scale_skill"].pk
            cleaned_data["scaling"] = scaling
        else:
            cleaned_data["mode"] = "flat"
            cleaned_data["scaling"] = {}

        condition_set = {}
        for field_name in (
            "applies_during_character_creation",
            "applies_in_combat",
            "applies_outside_combat",
        ):
            if cleaned_data.get(field_name):
                condition_set[field_name] = True
        cleaned_data["condition_set"] = condition_set
        metadata = dict(cleaned_data.get("metadata") or {})
        if area == "experience_gain":
            limit = cleaned_data.get("experience_gain_limit")
            if limit is None and "experience_gain_limit" not in self.errors:
                self.add_error(
                    "experience_gain_limit", "Bitte die Anzahl eintragen.",
                )
            metadata["experience_gain_limit"] = limit
        else:
            metadata.pop("experience_gain_limit", None)
        if exclusion:
            metadata["content_exclusion"] = exclusion
        else:
            metadata.pop("content_exclusion", None)
        if area == "wound_stage":
            prefix, separator, position = str(cleaned_data.get("simple_target") or "").partition(":")
            valid_positions = {key for key, _label in WOUND_STAGE_POSITION_CHOICES}
            if not separator or prefix != "wound_stage" or position not in valid_positions:
                self.add_error("simple_target", "Bitte die Wundstufe auswählen, an der eingefügt werden soll.")
            else:
                metadata[WOUND_STAGE_POSITION_METADATA_KEY] = position
        else:
            metadata.pop(WOUND_STAGE_POSITION_METADATA_KEY, None)
        condition_text = " ".join(str(cleaned_data.get("condition_text") or "").split())
        if condition_text:
            metadata["condition_text"] = condition_text
        else:
            metadata.pop("condition_text", None)
        weapon_skill_slugs = [
            skill.slug
            for skill in cleaned_data.get("simple_weapon_skills") or ()
        ]
        metadata.pop("maneuver_skills", None)
        if area == "maneuver_attribute":
            metadata["maneuver_skills"] = weapon_skill_slugs
            metadata.pop("target_weapon_skill", None)
        elif weapon_skill_slugs:
            metadata["target_weapon_skill"] = weapon_skill_slugs
            metadata.pop("target_weapon_type", None)
            metadata.pop("target_weapon_type_contains", None)
        elif target_domain != "weapon_range":
            metadata.pop("target_weapon_skill", None)
            metadata.pop("target_weapon_type", None)
            metadata.pop("target_weapon_type_contains", None)
        else:
            metadata.pop("target_weapon_skill", None)
        if target_domain == "weapon_range":
            for key in (
                "target_weapon_category",
                "target_weapon_type",
                "target_weapon_type_contains",
                "target_weapon_id",
            ):
                metadata.pop(key, None)
            category_filter = str(cleaned_data.get("simple_weapon_category_filter") or "").strip()
            type_filter = cleaned_data.get("simple_weapon_type_filter")
            type_contains_filter = str(cleaned_data.get("simple_weapon_type_contains_filter") or "").strip()
            item_filter = cleaned_data.get("simple_weapon_item_filter")
            if category_filter:
                metadata["target_weapon_category"] = [category_filter]
            if type_filter:
                metadata["target_weapon_type"] = list(type_filter.values_list("slug", flat=True))
            if type_contains_filter:
                metadata["target_weapon_type_contains"] = [
                    part.strip()
                    for part in type_contains_filter.split(",")
                    if part.strip()
                ]
            if item_filter is not None:
                metadata["target_weapon_id"] = [str(item_filter.pk)]
        else:
            metadata.pop("target_weapon_category", None)
            metadata.pop("target_weapon_id", None)
        if area == "school_level_grant":
            metadata["include_unlearned_schools"] = True
        else:
            metadata.pop("include_unlearned_schools", None)
        cleaned_data["metadata"] = metadata
        return cleaned_data

    def _simple_target(self, area, simple_target) -> tuple[str, str]:
        if area == "experience_gain":
            return "resource", "experience_gain"
        if area == WOUND_PENALTY_MOD:
            return "derived_stat", WOUND_PENALTY_MOD
        if area == "maneuver_attribute" and str(simple_target).startswith(
            "maneuver_attribute:"
        ):
            return "rule_flag", simple_target
        if area == "bonus_spell":
            return "spell_grant", "bonus"
        if area == "spell_focus":
            return "spell_focus", "*"
        prefix, separator, target_key = str(simple_target or "").partition(":")
        if not separator:
            return "", ""
        if area == "wound_stage" and prefix == "wound_stage":
            return "derived_stat", f"{WOUND_STAGE_TARGET_PREFIX}{target_key}"
        if area == "weapon_skill":
            if prefix == "combat":
                return "combat", target_key
            if prefix == "damage_source":
                return "damage", target_key
            return "", ""
        if prefix != area:
            return "", ""
        mapping = {
            "school_level": "school_level",
            "school_level_grant": "school_level",
            "spell_focus": "spell_focus",
            "resource": "resource",
            "economy": "economy",
            "attribute": "attribute",
            "derived_stat": "derived_stat",
            "trait": "trait",
            "combat": "combat",
            "damage_source": "damage",
            "movement": "movement",
            "creature_movement": "creature_movement",
            "weapon_range": "weapon_range",
            "weapon": "weapon",
            "multi_skill": "skill",
            "skill": "skill",
            "skill_category": "skill_category",
            "language": "language",
            "item": "item",
            "item_category": "item_category",
            "specialization": "specialization",
            "rule_flag": "rule_flag",
            "learning_slot": "learning_slot",
        }
        return mapping.get(area, ""), target_key

    @staticmethod
    def _is_numberish(value) -> bool:
        try:
            float(str(value).replace(",", "."))
        except (TypeError, ValueError):
            return False
        return str(value).strip() != ""

    @staticmethod
    def _format_simple_number(value) -> str:
        number = float(str(value).replace(",", "."))
        if not float("-inf") < number < float("inf"):
            raise ValueError("Eine endliche Zahl eingeben.")
        return str(int(number)) if number.is_integer() else str(number)

    @staticmethod
    def _number_for_scaling_json(value) -> int | float:
        number = float(str(value).replace(",", "."))
        return int(number) if number.is_integer() else number

    def save(self, commit=True):
        instance = super().save(commit=False)
        for field_name in ("target_domain", "target_key", "operator", "value", "mode", "scaling", "condition_set", "metadata"):
            setattr(instance, field_name, self.cleaned_data[field_name])
        for field_name in ("value_min", "value_max"):
            if field_name in self.cleaned_data:
                setattr(instance, field_name, self.cleaned_data[field_name])
        if commit:
            instance.save()
            self.save_m2m()
        return instance


class TraitSemanticEffectInlineForm(RuleSemanticEffectAdminForm):
    class Meta:
        model = TraitSemanticEffect
        fields = "__all__"


class TechniqueSemanticEffectInlineForm(RuleSemanticEffectAdminForm):
    class Meta:
        model = TechniqueSemanticEffect
        fields = "__all__"


class RaceSemanticEffectInlineForm(RuleSemanticEffectAdminForm):
    class Meta:
        model = RaceSemanticEffect
        fields = "__all__"


class SchoolSemanticEffectInlineForm(RuleSemanticEffectAdminForm):
    class Meta:
        model = SchoolSemanticEffect
        fields = "__all__"


class RuneSemanticEffectInlineForm(RuleSemanticEffectAdminForm):
    COMBAT_TARGET_CHOICES = (
        *RuleSemanticEffectAdminForm.COMBAT_TARGET_CHOICES,
        RELOAD_TIME_CHOICES[1],
    )

    class Meta:
        model = RuneSemanticEffect
        fields = "__all__"


class CreatureTraitSemanticEffectAdminForm(
    SemanticRoundingAdminMixin, forms.ModelForm,
):
    """User-friendly creature effect editor that maps simple controls to semantic fields."""

    class CommaFloatField(forms.FloatField):
        widget = forms.TextInput

        def to_python(self, value):
            if isinstance(value, str):
                value = value.strip().replace(",", ".")
            return super().to_python(value)

    EFFECT_AREA_CHOICES = (
        ("attribute", "Eigenschaft"),
        ("defense", "Verteidigung / Widerstand"),
        ("movement", "Bewegung"),
        ("movement_exclusion", "Bewegungsform ausschließen"),
        ("skill", "Fertigkeit"),
        ("skill_category", "Fertigkeitskategorie"),
        ("special_skill", "Kreaturen-Fertigkeit"),
        ("combat", "Angriff / Schaden"),
        ("rule_flag", "Regelflag"),
        ("choice", "Auswahl des Traits"),
        ("choice_attack_damage", "Schaden der gewählten Angriffsart"),
        ("attack_type_damage", "Schaden nach Angriffsart"),
        ("creature_card", "Kreaturenkarte gewähren"),
    )
    DEFENSE_TARGET_CHOICES = (
        ("initiative", "Initiative"),
        ("vw", "VW"),
        ("sr", "SR"),
        ("gw", "GW"),
        ("rs", "RS"),
        ("natural_rs", "Natuerlicher RS"),
        ("wound_step", "Wundschwelle"),
        ("wound_penalty_reduction", "Wundmali reduzieren"),
        ("encumbrance", "BEL"),
    )
    MOVEMENT_TARGET_CHOICES = (
        ("combat", "Kampf"),
        ("march", "Marsch"),
        ("sprint", "Sprint"),
        ("swim", "Schwimmen"),
        ("swim_combat", "Schwimmen Kampf"),
        ("swim_march", "Schwimmen Marsch"),
        ("swim_sprint", "Schwimmen Sprint"),
        ("fly_combat", "Flug Kampf"),
        ("fly_march", "Flug Marsch"),
        ("fly_sprint", "Flug Sprint"),
    )
    MOVEMENT_EXCLUSION_TARGET_CHOICES = (
        ("ground", "Laufen vollständig entfernen"),
        ("swim", "Schwimmen vollständig entfernen"),
        ("fly", "Fliegen vollständig entfernen"),
    )
    COMBAT_TARGET_CHOICES = (
        ("attack_value", "Angriffswert"),
        ("damage", "Schaden"),
    )
    OPERATION_CHOICES = (
        ("flat_add", "+ addieren"),
        ("flat_sub", "- abziehen"),
        ("multiply", "* multiplizieren"),
        ("divide", "/ teilen kaufmaennisch runden"),
        ("floor_divide", "/ teilen abrunden"),
        ("ceil_divide", "/ teilen aufrunden"),
        ("override", "auf Wert setzen"),
        ("min_value", "mindestens"),
        ("max_value", "hoechstens"),
    )

    effect_area = forms.ChoiceField(
        label="Was soll geändert werden?",
        choices=EFFECT_AREA_CHOICES,
        required=False,
    )
    simple_target = forms.ChoiceField(label="Was genau?", choices=(), required=False)
    simple_operator = forms.ChoiceField(label="Rechenart", choices=OPERATION_CHOICES, required=False)
    simple_value = CommaFloatField(label="Zahl", required=False)
    scale_by_trait_level = forms.BooleanField(label="pro Trait-Level anwenden", required=False)

    class Meta:
        model = CreatureTraitSemanticEffect
        fields = "__all__"

    class Media:
        js = (
            "charsheet/js/creature_trait_semantic_effect_admin_v9.js",
            "charsheet/js/semantic_effect_rounding_v1.js",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "target_key" in self.fields:
            self.fields["target_key"].required = False
        self.fields["simple_target"].choices = self._simple_target_choices()
        area_choices = self.EFFECT_AREA_CHOICES
        if "target_choice_definition" not in self.fields:
            area_choices = tuple(
                choice for choice in area_choices if choice[0] != "choice"
            )
        self.fields["effect_area"].choices = (
            semantic_effect_area_optgroups(area_choices)
        )
        self.fields["sort_order"].label = "Reihenfolge"
        self.fields["active_flag"].label = "Aktiv"
        self.fields["condition_text"].label = "Wann gilt der Effekt?"
        if "target_choice_definition" in self.fields:
            self.fields["target_choice_definition"].label = "Welche Trait-Auswahl?"
        self._apply_initial_simple_values()
        self._polish_technical_fields()

    def _apply_initial_simple_values(self):
        target_domain = str(self.initial.get("target_domain") or getattr(self.instance, "target_domain", "") or "")
        target_key = str(self.initial.get("target_key") or getattr(self.instance, "target_key", "") or "")
        if target_domain == "attribute":
            self.initial.setdefault("effect_area", "attribute")
            self.initial.setdefault("simple_target", f"attribute:{target_key}")
        elif target_domain == "derived_stat":
            self.initial.setdefault("effect_area", "defense")
            self.initial.setdefault("simple_target", f"defense:{target_key}")
        elif target_domain == "movement" and getattr(self.instance, "operator", "") == "unset_flag":
            self.initial.setdefault("effect_area", "movement_exclusion")
            self.initial.setdefault("simple_target", f"movement_exclusion:{target_key}")
        elif target_domain == "movement":
            self.initial.setdefault("effect_area", "movement")
            self.initial.setdefault("simple_target", f"movement:{target_key}")
        elif target_domain == "skill":
            self.initial.setdefault("effect_area", "skill")
            self.initial.setdefault("simple_target", f"skill:{target_key}")
        elif target_domain == "skill_category":
            self.initial.setdefault("effect_area", "skill_category")
            self.initial.setdefault("simple_target", f"skill_category:{target_key}")
        elif target_domain == "creature_special_skill":
            self.initial.setdefault("effect_area", "special_skill")
            self.initial.setdefault("simple_target", f"special_skill:{target_key}")
        elif target_domain == "combat":
            self.initial.setdefault("effect_area", "combat")
            self.initial.setdefault("simple_target", f"combat:{target_key}")
        elif target_domain == "rule_flag":
            self.initial.setdefault("effect_area", "rule_flag")
            self.initial.setdefault("simple_target", f"rule_flag:{target_key}")
        elif target_domain == "creature_attack_type_damage":
            self.initial.setdefault("effect_area", "attack_type_damage")
            self.initial.setdefault("simple_target", f"attack_type_damage:{target_key}")
        elif target_domain == "creature_card":
            self.initial.setdefault("effect_area", "creature_card")
            self.initial.setdefault("simple_target", f"creature_card:{target_key}")
        elif target_domain == "creature_attack_damage" and getattr(self.instance, "target_choice_definition_id", None):
            self.initial.setdefault("effect_area", "choice_attack_damage")
        elif getattr(self.instance, "target_choice_definition_id", None):
            self.initial.setdefault("effect_area", "choice")
        self.initial.setdefault("simple_operator", self.initial.get("operator") or getattr(self.instance, "operator", "flat_add"))
        value = self.initial.get("value", getattr(self.instance, "value", ""))
        if self._is_numberish(value):
            self.initial.setdefault("simple_value", self._format_simple_number(value))
        scaling = self.initial.get("scaling", getattr(self.instance, "scaling", {}) or {}) or {}
        self.initial.setdefault("scale_by_trait_level", scaling.get("scale_source") == "trait_level")

    def _simple_target_choices(self):
        choices = [("", "-")]
        choices.extend((f"attribute:{value}", label) for value, label in ATTRIBUTE_CODE_CHOICES)
        choices.extend((f"defense:{value}", label) for value, label in self.DEFENSE_TARGET_CHOICES)
        choices.extend((f"movement:{value}", label) for value, label in self.MOVEMENT_TARGET_CHOICES)
        choices.extend(
            (f"movement_exclusion:{value}", label)
            for value, label in self.MOVEMENT_EXCLUSION_TARGET_CHOICES
        )
        choices.extend((f"skill:{skill.slug}", skill.name) for skill in Skill.objects.order_by("name"))
        choices.extend((f"skill_category:{category.slug}", category.name) for category in SkillCategory.objects.order_by("name"))
        choices.extend((f"special_skill:{skill.slug}", skill.name) for skill in CreatureSpecialSkill.objects.order_by("name"))
        choices.extend((f"combat:{value}", label) for value, label in self.COMBAT_TARGET_CHOICES)
        choices.extend((f"rule_flag:{value}", label) for value, label in RULE_FLAG_CHOICES)
        choices.extend(
            (f"attack_type_damage:{attack_type.slug}", attack_type.name)
            for attack_type in CreatureAttackType.objects.order_by("name")
        )
        choices.append(("creature_card:choice", "Dummy-Karte zur freien Kreaturenwahl"))
        choices.extend(
            (f"creature_card:{creature.pk}", creature.display_name)
            for creature in Creature.objects.order_by("name", "id")
        )
        return _ordered_unique_semantic_choices(choices, self.EFFECT_AREA_CHOICES)

    @staticmethod
    def _is_numberish(value) -> bool:
        try:
            float(str(value).replace(",", "."))
        except (TypeError, ValueError):
            return False
        return str(value).strip() != ""

    @staticmethod
    def _format_simple_number(value) -> str:
        number = float(str(value).replace(",", "."))
        return str(int(number)) if number.is_integer() else str(number)

    def _polish_technical_fields(self):
        for field_name in (
            "target_domain",
            "target_key",
            "operator",
            "mode",
            "value",
            "scaling",
            "condition_set",
            "stack_behavior",
            "priority",
            "visibility",
            "hidden",
            "sheet_relevant",
            "metadata",
            "value_min",
            "value_max",
            "formula",
        ):
            if field_name in self.fields:
                self.fields[field_name].required = False
                self.fields[field_name].help_text = "Technisches Feld. Wird normalerweise aus den einfachen Feldern oben gesetzt."

    def clean(self):
        cleaned_data = super().clean()
        area = cleaned_data.get("effect_area")
        target_domain, target_key = self._simple_target(area, cleaned_data.get("simple_target"))
        if target_domain and target_key:
            cleaned_data["target_domain"] = target_domain
            cleaned_data["target_key"] = target_key
        elif area in {"choice", "choice_attack_damage"} and cleaned_data.get("target_choice_definition"):
            cleaned_data["target_domain"] = self._choice_target_domain(cleaned_data["target_choice_definition"])
            if area == "choice_attack_damage":
                cleaned_data["target_domain"] = "creature_attack_damage"
            cleaned_data["target_key"] = ""
        else:
            self.add_error("effect_area", "Bitte auswaehlen, welcher Wert geaendert werden soll.")

        if area == "creature_card":
            cleaned_data["operator"] = "grant_capability"
            cleaned_data["value"] = "true"
        elif area == "movement_exclusion":
            cleaned_data["operator"] = "unset_flag"
            cleaned_data["value"] = "true"
        elif target_domain == "rule_flag":
            cleaned_data["operator"] = "set_flag"
            cleaned_data["value"] = "true"
        else:
            operator = cleaned_data.get("simple_operator") or cleaned_data.get("operator") or "flat_add"
            value = cleaned_data.get("simple_value")
            if value is None:
                self.add_error("simple_value", "Bitte eine Zahl eintragen.")
            else:
                cleaned_data["operator"] = operator
                cleaned_data["value"] = self._format_simple_number(value)

        if cleaned_data.get("scale_by_trait_level"):
            cleaned_data["mode"] = "scaled"
            scaling = dict(cleaned_data.get("scaling") or {})
            scaling.setdefault("scale_source", "trait_level")
            scaling.setdefault("mul", 1)
            scaling["div"] = 1
            cleaned_data["scaling"] = scaling
        else:
            cleaned_data["mode"] = "flat"
            cleaned_data["scaling"] = {}
        return cleaned_data

    def _simple_target(self, area, simple_target) -> tuple[str, str]:
        prefix, separator, target_key = str(simple_target or "").partition(":")
        if not separator or prefix != area:
            return "", ""
        if area == "attribute":
            return "attribute", target_key
        if area == "defense":
            return "derived_stat", target_key
        if area == "movement":
            return "movement", target_key
        if area == "movement_exclusion":
            return "movement", target_key
        if area == "skill":
            return "skill", target_key
        if area == "skill_category":
            return "skill_category", target_key
        if area == "special_skill":
            return "creature_special_skill", target_key
        if area == "combat":
            return "combat", target_key
        if area == "rule_flag":
            return "rule_flag", target_key
        if area == "attack_type_damage":
            return "creature_attack_type_damage", target_key
        if area == "creature_card":
            return "creature_card", target_key
        return "", ""

    @staticmethod
    def _choice_target_domain(definition) -> str:
        mapping = {
            CreatureTraitChoiceDefinition.TargetKind.ATTRIBUTE: "attribute",
            CreatureTraitChoiceDefinition.TargetKind.SKILL: "skill",
            CreatureTraitChoiceDefinition.TargetKind.DERIVED_STAT: "derived_stat",
            CreatureTraitChoiceDefinition.TargetKind.RESOURCE: "resource",
            CreatureTraitChoiceDefinition.TargetKind.PROFICIENCY_GROUP: "proficiency_group",
            CreatureTraitChoiceDefinition.TargetKind.ITEM: "item",
            CreatureTraitChoiceDefinition.TargetKind.ITEM_CATEGORY: "item_category",
            CreatureTraitChoiceDefinition.TargetKind.CREATURE_ATTACK: "creature_attack",
            CreatureTraitChoiceDefinition.TargetKind.SPECIALIZATION: "specialization",
            CreatureTraitChoiceDefinition.TargetKind.ENTITY: "entity",
        }
        return mapping.get(definition.target_kind, "metadata")

    def save(self, commit=True):
        instance = super().save(commit=False)
        for field_name in ("target_domain", "target_key", "operator", "value", "mode", "scaling"):
            setattr(instance, field_name, self.cleaned_data[field_name])
        if commit:
            instance.save()
            self.save_m2m()
        return instance


class LessonCostInlineForm(forms.ModelForm):
    class Meta:
        model = LessonCost
        fields = "__all__"
        labels = {"cost_group": "Kostengruppe"}
        help_texts = {
            "cost_group": (
                "Gleiche Nummer = UND. Verschiedene Nummern = ODER."
            ),
        }


class LessonCostInline(admin.TabularInline):
    model = LessonCost
    form = LessonCostInlineForm
    extra = 0
    fields = (
        "cost_type",
        "value",
        "cost_group",
        "custom_label",
        "description",
        "sort_order",
    )


def _admin_roman(value: int | None) -> str:
    number = int(value or 0)
    if number <= 0:
        return ""
    numerals = (
        (1000, "M"),
        (900, "CM"),
        (500, "D"),
        (400, "CD"),
        (100, "C"),
        (90, "XC"),
        (50, "L"),
        (40, "XL"),
        (10, "X"),
        (9, "IX"),
        (5, "V"),
        (4, "IV"),
        (1, "I"),
    )
    parts: list[str] = []
    for arabic, roman in numerals:
        while number >= arabic:
            parts.append(roman)
            number -= arabic
    return "".join(parts)


def _lesson_technique_label(technique: Technique) -> str:
    level_label = _admin_roman(technique.level)
    if technique.school_id and technique.school:
        school_label = f"{technique.school.name} {level_label}".strip()
        return f"{school_label} - {technique.name}"
    return f"{technique.name} {level_label}".strip()


class LessonRequirementInlineForm(forms.ModelForm):
    organization_type = forms.ModelChoiceField(
        queryset=OrganizationType.objects.all(), required=False,
        label="Organisationstyp",
    )

    class Meta:
        model = LessonRequirement
        fields = "__all__"
        labels = {
            "required_school": "School", "required_technique": "Technique",
            "specialisation": "Specialisation", "magic_school": "Magic School",
            "druid_circle": "Druid Circle", "creature": "Creature",
            "required_skill": "Skill", "required_lesson": "Lesson",
            "aspect": "Aspect", "required_trait": "Trait",
            "required_trait_specification": "Trait-Spezifikation",
            "requirement_group": "Gruppe",
            "sort_order": "Reihenfolge",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["requirement_group"].required = False
        from charsheet.models.lessons import is_arcane_lesson_school

        type_id = (
            self.data.get(self.add_prefix("organization_type"))
            if self.is_bound else self.initial.get("organization_type")
        )
        if not self.is_bound and type_id is None:
            organization_id = self.initial.get(
                "required_organization",
                self.instance.required_organization_id,
            )
            type_id = Organization.objects.filter(
                pk=organization_id,
            ).values_list("organization_type_id", flat=True).first()
        try:
            type_id = int(type_id or 0)
        except (TypeError, ValueError):
            type_id = 0
        if not self.is_bound:
            self.initial["organization_type"] = type_id or None
        self.fields["required_organization"].queryset = (
            Organization.objects.filter(organization_type_id=type_id)
        )
        widget = self.fields["required_organization"].widget
        widget = getattr(widget, "widget", widget)
        widget.attrs["data-options-url"] = reverse(
            "admin:charsheet_lesson_organizations",
        )

        combat = School.objects.filter(
            Q(type__slug__in=(SCHOOL_COMBAT, "school_combat"))
            | Q(type__name__iexact="Kampfschule")
        ).select_related("type").order_by("name")
        self.fields["required_school"].queryset = School.objects.order_by(
            "name"
        )
        schools = School.objects.select_related("type").prefetch_related(
            "druid_cults", "shaman_patrons",
        )
        self.fields["magic_school"].queryset = School.objects.filter(
            pk__in=[
                school.pk for school in schools
                if is_arcane_lesson_school(school)
            ],
        ).order_by("name")
        self.fields["druid_circle"].queryset = DruidCult.objects.filter(
            school__isnull=False,
        ).order_by("name")
        trait_id = (
            self.data.get(self.add_prefix("required_trait")) if self.is_bound
            else self.initial.get(
                "required_trait", self.instance.required_trait_id,
            )
        )
        try:
            trait_id = int(trait_id or 0)
        except (TypeError, ValueError):
            trait_id = 0
        self.fields["required_trait_specification"].queryset = (
            TraitSpecificationOption.objects.filter(trait_id=trait_id)
            .order_by("sort_order", "name", "id")
        )
        widget = self.fields["required_trait_specification"].widget
        widget = getattr(widget, "widget", widget)
        widget.attrs["data-options-url"] = reverse(
            "admin:charsheet_lesson_trait_specifications",
        )
        school_id = (
            self.data.get(self.add_prefix("required_school")) if self.is_bound
            else self.initial.get(
                "required_school", self.instance.required_school_id,
            )
        )
        try:
            school_id = int(school_id or 0)
        except (TypeError, ValueError):
            school_id = 0
        for field_name, model, route in (
            ("required_technique", Technique, "techniques"),
            ("specialisation", Specialization, "specialisations"),
        ):
            self.fields[field_name].queryset = model.objects.filter(
                school_id=school_id, school__in=combat,
            ).select_related("school").order_by("name")
            widget = self.fields[field_name].widget
            # RelatedFieldWidgetWrapper copies its inner widget separately.
            # Set attributes on the select that actually renders this row.
            widget = getattr(widget, "widget", widget)
            widget.attrs["data-options-url"] = reverse(
                f"admin:charsheet_lesson_{route}",
            )
        self.fields["required_technique"].label_from_instance = (
            _lesson_technique_label
        )

    @property
    def visible_requirement_fields(self):
        """Limit the initial inline display to the selected requirement type."""
        kind = self["requirement_type"].value()
        return (
            self._meta.model.TYPE_FIELDS.get(kind, ())
            + self._meta.model.OPTIONAL_FIELDS.get(kind, ())
            + (
                ("organization_type",)
                if kind == "organization_level" else ()
            )
        )

    def clean(self):
        data = super().clean()
        if (
            data.get("requirement_type") == "organization_level"
            and not data.get("organization_type")
        ):
            self.add_error(
                "organization_type", "Bitte einen Organisationstyp auswählen.",
            )
        return data

    def clean_requirement_group(self):
        return self.cleaned_data.get("requirement_group") or 1


class LessonRequirementInline(admin.TabularInline):
    model = LessonRequirement
    fk_name = "lesson"
    form = LessonRequirementInlineForm
    extra = 0
    template = "admin/charsheet/lesson/requirements.html"
    fields = (
        "requirement_type", "required_school", "required_technique",
        "specialisation", "magic_school", "druid_circle", "creature",
        "required_skill", "required_lesson", "aspect", "required_trait",
        "required_trait_specification", "minimum_value",
        "organization_type", "required_organization",
        "requirement_group", "sort_order",
    )

    @property
    def media(self):
        from django.templatetags.static import static

        return super().media + forms.Media(
            js=[
                static("charsheet/js/lesson_requirements.js")
                + "?v=20261017-org-filter",
            ],
            css={"all": [
                static("charsheet/css/lesson_requirements.css")
                + "?v=20261017-org-filter",
            ]},
        )


class LessonAdminForm(forms.ModelForm):
    class Meta:
        model = Lesson
        fields = "__all__"


class CharacterLessonInline(admin.TabularInline):
    model = CharacterLesson
    extra = 0
    show_change_link = True
    autocomplete_fields = ("lesson",)
    fields = ("lesson", "acquisition_type", "paid_ep", "learned_at", "notes")


class CreatureSpecialSkillSemanticEffectAdminForm(CreatureTraitSemanticEffectAdminForm):
    """User-friendly creature special skill effect editor."""

    class Meta:
        model = CreatureSpecialSkillSemanticEffect
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["scale_by_trait_level"].label = "pro Skill-Wert anwenden"


class DaemonicPowerSemanticEffectAdminForm(CreatureTraitSemanticEffectAdminForm):
    """Simple semantic-effect editor shared by character and creature powers."""

    EFFECT_AREA_CHOICES = (
        ("daemonic_power", "Dämonische Macht"),
        ("attribute", "Eigenschaft"),
        ("defense", "Verteidigung / Widerstand"),
        ("movement", "Bewegung"),
        ("movement_exclusion", "Bewegungsform ausschließen"),
        ("skill", "Fertigkeit"),
        ("skill_category", "Fertigkeitskategorie"),
        ("special_skill", "Kreaturen-Fertigkeit"),
        ("combat", "Angriff / Schaden"),
        ("rule_flag", "Regelflag"),
        ("attack_type_damage", "Schaden nach Angriffsart"),
        ("creature_card", "Kreaturenkarte gewähren"),
    )
    DEFENSE_TARGET_CHOICES = (
        ("initiative", "Initiative"),
        ("vw", "VW"),
        ("sr", "SR"),
        ("gw", "GW"),
        ("rs", "RS"),
        ("natural_rs", "Natural RS"),
        ("wound_step", "Wound threshold"),
        ("wound_penalty_reduction", "Reduce wound penalties"),
        ("encumbrance", "Encumbrance"),
    )
    MOVEMENT_TARGET_CHOICES = (
        ("combat", "Combat"),
        ("march", "March"),
        ("sprint", "Sprint"),
        ("swim", "Swimming"),
        ("swim_combat", "Swimming combat"),
        ("swim_march", "Swimming march"),
        ("swim_sprint", "Swimming sprint"),
        ("fly_combat", "Flight combat"),
        ("fly_march", "Flight march"),
        ("fly_sprint", "Flight sprint"),
    )
    COMBAT_TARGET_CHOICES = (
        ("attack_value", "Attack value"),
        ("damage", "Damage"),
    )
    OPERATION_CHOICES = (
        ("flat_add", "+ add"),
        ("flat_sub", "- subtract"),
        ("multiply", "* multiply"),
        ("divide", "/ divide, round half up"),
        ("floor_divide", "/ divide, round down"),
        ("ceil_divide", "/ divide, round up"),
        ("override", "set value"),
        ("min_value", "minimum"),
        ("max_value", "maximum"),
    )

    class Meta:
        model = DaemonicPowerSemanticEffect
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["effect_area"].label = "Was soll geändert werden?"
        self.fields["effect_area"].choices = semantic_effect_area_optgroups(
            self.EFFECT_AREA_CHOICES,
        )
        self.fields["simple_target"].label = "Target"
        self.fields["simple_operator"].label = "Operator"
        self.fields["simple_operator"].choices = self.OPERATION_CHOICES
        self.fields["simple_value"].label = "Value"
        self.fields["sort_order"].label = "Sort order"
        self.fields["active_flag"].label = "Active"
        self.fields["condition_text"].label = "Optional condition"
        self.fields["scale_by_trait_level"].widget = forms.HiddenInput()
        self.fields["scale_by_trait_level"].initial = False

    def _simple_target_choices(self):
        choices = list(super()._simple_target_choices())
        choices.extend(
            (
                f"daemonic_power:{power.slug}",
                f"{power.name} ({power.tier.name})",
            )
            for power in DaemonicPower.objects.select_related("tier").order_by(
                "tier__sort_number",
                "tier__name",
                "name",
                "id",
            )
        )
        return _ordered_unique_semantic_choices(choices, self.EFFECT_AREA_CHOICES)

    def _apply_initial_simple_values(self):
        super()._apply_initial_simple_values()
        target_domain = str(
            self.initial.get("target_domain")
            or getattr(self.instance, "target_domain", "")
            or ""
        )
        target_key = str(
            self.initial.get("target_key")
            or getattr(self.instance, "target_key", "")
            or ""
        )
        if target_domain == "daemonic_power":
            self.initial["effect_area"] = "daemonic_power"
            self.initial["simple_target"] = f"daemonic_power:{target_key}"

    def _simple_target(self, area, simple_target) -> tuple[str, str]:
        target_domain, target_key = super()._simple_target(area, simple_target)
        if target_domain and target_key:
            return target_domain, target_key
        prefix, separator, target_key = str(simple_target or "").partition(":")
        if separator and area == "daemonic_power" and prefix == area:
            return "daemonic_power", target_key
        return "", ""

    def clean(self):
        cleaned_data = super().clean()
        cleaned_data["scale_by_trait_level"] = False
        cleaned_data["mode"] = "flat"
        cleaned_data["scaling"] = {}
        return cleaned_data


class VampireTraitSemanticEffectAdminForm(CreatureTraitSemanticEffectAdminForm):
    """Simple semantic-effect editor with vampire-specific scaling choices."""

    EFFECT_AREA_CHOICES = (
        ("attribute", "Eigenschaft"),
        ("attribute_cap", "Attributmaximum"),
        ("defense", "Verteidigung / Widerstand"),
        ("movement", "Bewegung"),
        ("movement_exclusion", "Bewegungsform ausschließen"),
        ("skill", "Fertigkeit"),
        ("skill_category", "Fertigkeitskategorie"),
        ("special_skill", "Kreaturen-Fertigkeit"),
        ("combat", "Angriff / Schaden"),
        ("resource", "Ressource"),
        ("rule_flag", "Regelflag"),
        ("disallow_schools", "Schulen sperren"),
        ("attack_type_damage", "Schaden nach Angriffsart"),
        ("creature_card", "Kreaturenkarte gewähren"),
    )
    DEFENSE_TARGET_CHOICES = DaemonicPowerSemanticEffectAdminForm.DEFENSE_TARGET_CHOICES
    MOVEMENT_TARGET_CHOICES = DaemonicPowerSemanticEffectAdminForm.MOVEMENT_TARGET_CHOICES
    COMBAT_TARGET_CHOICES = DaemonicPowerSemanticEffectAdminForm.COMBAT_TARGET_CHOICES
    OPERATION_CHOICES = DaemonicPowerSemanticEffectAdminForm.OPERATION_CHOICES + (
        ("set_flag", "set flag"),
        ("unset_flag", "unset flag"),
    )
    ATTRIBUTE_TARGET_CHOICES = (
        ("GE", "Dexterity"),
        ("WA", "Perception"),
        ("INT", "Intelligence"),
        ("WILL", "Willpower"),
        ("ST", "Strength"),
        ("KON", "Constitution"),
        ("CHA", "Charisma"))
    VAMPIRE_RULE_FLAG_CHOICES = (
        ("wound_penalty_ignore", "Ignore wound penalties"),
        ("can_act_while_out_of_action", "Can act while out of action"),
        (COMA_IGNORE, "Ignore coma"),
        (VAMPIRE_STRENGTH_OVER_RACE_MAXIMUM, "Increase strength beyond racial maximum"),
        (VAMPIRE_POWER_MANUAL_ACTIVATION, "Power workflow: manual activation"),
        (VAMPIRE_POWER_BLOOD_THEFT, "Power workflow: blood theft"),
        (VAMPIRE_POWER_BLOOD_SACRAMENT, "Power workflow: blood sacrament"),
        (VAMPIRE_POWER_ATTRIBUTE_BOOST, "Power workflow: attribute boost"),
        (VAMPIRE_REGENERATION, "Vampirische Regeneration"),
    )
    SCALING_CHOICES = (
        ("", "No scaling"),
        ("vampire_trait_rank", "Vampire trait rank"),
        ("vampire_age_cycle", "Vampire age cycle"),
    )

    vampire_scaling = forms.ChoiceField(
        label="Scaling",
        choices=SCALING_CHOICES,
        required=False,
    )

    class Meta:
        model = VampireTraitSemanticEffect
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["effect_area"].label = "Was soll geändert werden?"
        self.fields["effect_area"].choices = semantic_effect_area_optgroups(
            self.EFFECT_AREA_CHOICES,
        )
        self.fields["simple_target"].label = "Target"
        self.fields["simple_operator"].label = "Operator"
        self.fields["simple_operator"].choices = self.OPERATION_CHOICES
        self.fields["simple_value"].label = "Value"
        self.fields["sort_order"].label = "Sort order"
        self.fields["active_flag"].label = "Active"
        self.fields["condition_text"].label = "Optional condition"
        if "power_component" in self.fields:
            self.fields["power_component"].required = False
            self.fields["power_component"].initial = (
                self.initial.get("power_component")
                or VampireTraitSemanticEffect.PowerComponent.POWER
            )
        if "target_schools" in self.fields:
            self.fields["target_schools"].queryset = School.objects.select_related("type").order_by(
                "type__name",
                "name",
            )
            self.fields["target_schools"].widget = FilteredSelectMultiple(
                "Target schools",
                is_stacked=False,
            )
            self.fields["target_schools"].widget.choices = self.fields["target_schools"].choices
        self.fields["scale_by_trait_level"].widget = forms.HiddenInput()
        self.fields["scale_by_trait_level"].initial = False
        scaling = self.initial.get("scaling", getattr(self.instance, "scaling", {}) or {}) or {}
        self.initial["vampire_scaling"] = scaling.get("scale_source", "")

    def _simple_target_choices(self):
        choices = list(super()._simple_target_choices())
        choices.extend((f"attribute_cap:{key}", label) for key, label in self.ATTRIBUTE_TARGET_CHOICES)
        choices.extend((f"resource:{key}", label) for key, label in RESOURCE_KEY_CHOICES)
        choices.extend((f"rule_flag:{key}", label) for key, label in self.VAMPIRE_RULE_FLAG_CHOICES)
        choices.append(("metadata:disallow_schools", "Ausgewählte Schulen verbieten"))
        current_domain = str(getattr(self.instance, "target_domain", "") or "")
        current_key = str(getattr(self.instance, "target_key", "") or "")
        current_value = f"{current_domain}:{current_key}"
        if (
            current_domain and current_key
            and current_value != f"derived_stat:{WOUND_STAGE}"
            and not any(value == current_value for value, _label in choices)
        ):
            choices.append((current_value, current_key.replace("_", " ").title()))
        return _ordered_unique_semantic_choices(choices, self.EFFECT_AREA_CHOICES)

    def _apply_initial_simple_values(self):
        super()._apply_initial_simple_values()
        target_domain = str(self.initial.get("target_domain") or getattr(self.instance, "target_domain", "") or "")
        target_key = str(self.initial.get("target_key") or getattr(self.instance, "target_key", "") or "")
        if target_domain in {"attribute_cap", "resource"}:
            self.initial["effect_area"] = target_domain
            self.initial["simple_target"] = f"{target_domain}:{target_key}"
        elif target_domain == "metadata" and target_key == "disallow_schools":
            self.initial["effect_area"] = "disallow_schools"
            self.initial["simple_target"] = "metadata:disallow_schools"

    def _simple_target(self, area, simple_target) -> tuple[str, str]:
        target_domain, target_key = super()._simple_target(area, simple_target)
        if target_domain and target_key:
            return target_domain, target_key
        prefix, separator, target_key = str(simple_target or "").partition(":")
        if separator and prefix == area and area in {"attribute_cap", "resource"}:
            return area, target_key
        if area == "disallow_schools":
            return "metadata", "disallow_schools"
        return "", ""

    def clean(self):
        cleaned_data = forms.ModelForm.clean(self)
        if "trait" in self.fields and "power" in self.fields:
            if bool(cleaned_data.get("trait")) == bool(cleaned_data.get("power")):
                raise ValidationError("Choose exactly one vampire trait or vampire power.")
        cleaned_data["power_component"] = (
            cleaned_data.get("power_component")
            or VampireTraitSemanticEffect.PowerComponent.POWER
        )
        area = cleaned_data.get("effect_area")
        target_domain, target_key = self._simple_target(area, cleaned_data.get("simple_target"))
        if not target_domain or not target_key:
            self.add_error("effect_area", "Choose the value that should be changed.")
        else:
            cleaned_data["target_domain"] = target_domain
            cleaned_data["target_key"] = target_key
        semantic_operators = {
            "rule_flag": {"set_flag", "unset_flag"},
            "disallow_schools": {"unset_flag"},
            "movement_exclusion": {"unset_flag"},
            "creature_card": {"grant_capability"},
        }
        operator = cleaned_data.get("simple_operator") or cleaned_data.get("operator") or "flat_add"
        if area == "disallow_schools":
            operator = "unset_flag"
        elif area == "movement_exclusion":
            operator = "unset_flag"
        elif area == "rule_flag" and operator not in semantic_operators["rule_flag"]:
            operator = "set_flag"
        elif area == "creature_card":
            operator = "grant_capability"
        if area in semantic_operators:
            if operator not in semantic_operators[area]:
                self.add_error("simple_operator", "Choose an operation appropriate for this effect area.")
            cleaned_data["operator"] = operator
            cleaned_data["value"] = "true"
        else:
            value = cleaned_data.get("simple_value")
            if value is None:
                self.add_error("simple_value", "Enter a number.")
            else:
                cleaned_data["operator"] = operator
                cleaned_data["value"] = self._format_simple_number(value)
        if area == "disallow_schools" and not cleaned_data.get("target_schools"):
            self.add_error("target_schools", "Wähle mindestens eine zu sperrende Schule.")
        scale_source = cleaned_data.get("vampire_scaling") or ""
        cleaned_data["scale_by_trait_level"] = False
        if scale_source:
            cleaned_data["mode"] = "scaled"
            cleaned_data["scaling"] = {
                "scale_source": scale_source,
                "mul": 1,
                "div": 1,
            }
        else:
            cleaned_data["mode"] = "flat"
            cleaned_data["scaling"] = {}
        return cleaned_data


class SpellAdminForm(forms.ModelForm):
    class Meta:
        model = Spell
        fields = "__all__"

    class Media:
        js = ("charsheet/js/admin_slug_autofill.js",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kp_cost"].required = False
        self.fields["ep_cost"].required = False
        self.fields["personal_fame_rank_cost"].required = False
        self.fields["range_text"].label = "Textlabel"
        self.fields["duration_text"].label = "Textlabel"
        self.fields["duration2_text"].label = "Textlabel"

    @staticmethod
    def _duration_unit_requires_number(unit: str) -> bool:
        return unit not in {
            "",
            Spell.DurationUnit.INSTANT,
            Spell.DurationUnit.SCENE,
            Spell.DurationUnit.CONCENTRATION,
            Spell.DurationUnit.PERMANENT,
        }

    def _clean_duration_group(
        self,
        cleaned_data,
        *,
        number_field: str,
        unit_field: str,
        per_grade_field: str,
    ) -> bool:
        number = cleaned_data.get(number_field)
        unit = cleaned_data.get(unit_field) or ""
        per_grade = cleaned_data.get(per_grade_field)
        has_number = number not in (None, "")
        has_unit = bool(unit)

        if has_number and not has_unit:
            self.add_error(unit_field, "Waehle eine Einheit fuer die Wirkungsdauer.")
        if has_unit and self._duration_unit_requires_number(unit) and not has_number:
            self.add_error(number_field, "Setze einen Wert fuer diese Einheit.")
        if per_grade and not (has_number and has_unit):
            self.add_error(
                per_grade_field,
                "Pro Stufe benoetigt eine numerische Wirkungsdauer mit Einheit.",
            )

        return has_unit and (has_number or not self._duration_unit_requires_number(unit))

    def clean(self):
        cleaned_data = super().clean()
        if (cleaned_data.get("is_divine_extra")
                and not cleaned_data.get("aspect")
                and not cleaned_data.get("divine_entities")):
            self.add_error("divine_entities", "Aspekt oder Glaubensbindung erforderlich.")
        kp_cost = cleaned_data.get("kp_cost")
        ep_cost = cleaned_data.get("ep_cost")
        personal_fame_rank_cost = cleaned_data.get("personal_fame_rank_cost")
        kp_cost_label = str(cleaned_data.get("kp_cost_label") or "").strip()
        ep_cost_label = str(cleaned_data.get("ep_cost_label") or "").strip()
        range_text = str(cleaned_data.get("range_text") or "").strip()
        range_number = cleaned_data.get("range_number")
        range_unit = cleaned_data.get("range_unit") or ""
        duration_text = str(cleaned_data.get("duration_text") or "").strip()
        duration2_text = str(cleaned_data.get("duration2_text") or "").strip()
        cleaned_data["kp_cost_label"] = kp_cost_label
        cleaned_data["ep_cost_label"] = ep_cost_label
        cleaned_data["range_text"] = range_text
        cleaned_data["duration_text"] = duration_text
        cleaned_data["duration2_text"] = duration2_text

        if kp_cost in (None, ""):
            cleaned_data["kp_cost"] = 0
            kp_cost = 0

        if not kp_cost and not ep_cost and not personal_fame_rank_cost:
            message = "Setze KP-, EP- oder Ruhmrang-Kosten."
            self.add_error("kp_cost", message)
            self.add_error("ep_cost", message)

        if range_unit == Spell.RangeUnit.PERSON and range_number in (None, ""):
            self.add_error("range_number", "Setze die Anzahl der Personen.")

        duration_complete = self._clean_duration_group(
            cleaned_data,
            number_field="duration_number",
            unit_field="duration_unit",
            per_grade_field="duration_per_grade",
        )
        duration2_complete = self._clean_duration_group(
            cleaned_data,
            number_field="duration2_number",
            unit_field="duration2_unit",
            per_grade_field="duration2_per_grade",
        )
        if not duration_complete and not duration2_complete and not duration_text and not duration2_text:
            message = "Setze eine Wirkungsdauer oder ein Wirkungsdauer-Textlabel."
            self.add_error("duration_number", message)
            self.add_error("duration_text", message)

        return cleaned_data


class TraitSemanticEffectInline(admin.StackedInline):
    """Inline editor for persisted new-system semantic trait effects."""

    model = TraitSemanticEffect
    form = TraitSemanticEffectInlineForm
    extra = 0
    ordering = ("sort_order", "id")
    show_change_link = True
    autocomplete_fields = ("target_choice_definition",)
    filter_horizontal = (
        "target_skills", "condition_races", "target_schools",
        "target_aspects",
    )
    fieldsets = (
        (
            "Effekt",
            {
                "fields": (
                    "sort_order",
                    "active_flag",
                    ("effect_area", "simple_target"),
                    "simple_weapon_skills",
                    (
                        "simple_weapon_category_filter",
                        "simple_weapon_type_filter",
                        "simple_weapon_item_filter",
                    ),
                    "simple_weapon_type_contains_filter",
                    ("simple_operator", "simple_value"),
                    "experience_gain_limit",
                    "calculation_contributions",
                    "contribution_operation",
                    "target_choice_definition",
                    "target_skills",
                    "target_schools",
                    "target_aspects",
                    "simple_scaling",
                    ("round_up", "round_down"),
                    (
                        "simple_scale_school",
                        "simple_scale_skill",
                        "simple_scale_divisor",
                    ),
                    (
                        "applies_during_character_creation",
                        "applies_in_combat",
                        "applies_outside_combat",
                    ),
                    "condition_races",
                    "condition_text",
                    "notes",
                    "rules_text",
                )
            },
        ),
    )

    class Media:
        js = (
            "charsheet/js/rule_semantic_effect_admin_v2.js",
        )


class TechniqueSemanticEffectInline(admin.StackedInline):
    """Inline editor for persisted new-system semantic technique effects."""

    model = TechniqueSemanticEffect
    form = TechniqueSemanticEffectInlineForm
    extra = 0
    ordering = ("sort_order", "id")
    show_change_link = True
    autocomplete_fields = ("target_choice_definition",)
    filter_horizontal = (
        "target_skills", "condition_races", "target_schools",
        "target_aspects",
    )
    fieldsets = TraitSemanticEffectInline.fieldsets

    class Media:
        js = (
            "charsheet/js/rule_semantic_effect_admin_v2.js",
        )


class RaceSemanticEffectInline(admin.StackedInline):
    """Inline editor for persisted race semantic effects."""

    model = RaceSemanticEffect
    form = RaceSemanticEffectInlineForm
    extra = 0
    ordering = ("sort_order", "id")
    show_change_link = True
    autocomplete_fields = ("target_race_choice_definition",)
    filter_horizontal = (
        "condition_races", "condition_schools", "target_schools",
        "target_aspects", "target_skills",
    )
    fieldsets = (
        (
            "Effekt",
            {
                "fields": (
                    "sort_order",
                    "active_flag",
                    ("effect_area", "simple_target"),
                    "simple_weapon_skills",
                    (
                        "simple_weapon_category_filter",
                        "simple_weapon_type_filter",
                        "simple_weapon_item_filter",
                    ),
                    "simple_weapon_type_contains_filter",
                    ("simple_operator", "simple_value"),
                    "experience_gain_limit",
                    "calculation_contributions",
                    "contribution_operation",
                    "target_race_choice_definition",
                    "target_skills",
                    "simple_scaling",
                    ("round_up", "round_down"),
                    (
                        "simple_scale_school",
                        "simple_scale_skill",
                        "simple_scale_divisor",
                    ),
                    (
                        "applies_during_character_creation",
                        "applies_in_combat",
                        "applies_outside_combat",
                    ),
                    "condition_races",
                    "condition_schools",
                    "target_schools",
                    "target_aspects",
                    "condition_text",
                    "notes",
                    "rules_text",
                )
            },
        ),
    )

    class Media:
        js = (
            "charsheet/js/rule_semantic_effect_admin_v2.js",
        )


RULE_SEMANTIC_EFFECT_FIELDSETS = (
    (
        "Effekt",
        {
            "fields": (
                "sort_order",
                "active_flag",
                ("effect_area", "simple_target"),
                "simple_weapon_skills",
                (
                    "simple_weapon_category_filter",
                    "simple_weapon_type_filter",
                    "simple_weapon_item_filter",
                ),
                "simple_weapon_type_contains_filter",
                ("simple_operator", "simple_value"),
                "experience_gain_limit",
                "calculation_contributions",
                "contribution_operation",
                "target_skills",
                "simple_scaling",
                ("round_up", "round_down"),
                (
                    "simple_scale_school",
                    "simple_scale_skill",
                    "simple_scale_divisor",
                ),
                (
                    "applies_during_character_creation",
                    "applies_in_combat",
                    "applies_outside_combat",
                ),
                "condition_races",
                "condition_schools",
                "target_schools",
                "target_aspects",
                "condition_text",
                "notes",
                "rules_text",
            )
        },
    ),
)


class SchoolSemanticEffectInline(admin.StackedInline):
    """Inline editor for persisted school semantic effects."""

    model = SchoolSemanticEffect
    form = SchoolSemanticEffectInlineForm
    extra = 0
    ordering = ("sort_order", "id")
    show_change_link = True
    filter_horizontal = (
        "condition_races", "condition_schools", "target_schools",
        "target_aspects", "target_skills",
    )
    fieldsets = RULE_SEMANTIC_EFFECT_FIELDSETS

    class Media:
        js = (
            "charsheet/js/rule_semantic_effect_admin_v2.js",
        )


class RuneSemanticEffectInline(admin.StackedInline):
    """Inline editor for persisted rune semantic effects."""

    model = RuneSemanticEffect
    form = RuneSemanticEffectInlineForm
    extra = 0
    ordering = ("sort_order", "id")
    show_change_link = True
    filter_horizontal = (
        "condition_races", "condition_schools", "target_schools",
        "target_aspects", "target_skills",
    )
    fieldsets = RULE_SEMANTIC_EFFECT_FIELDSETS

    class Media:
        js = (
            "charsheet/js/rule_semantic_effect_admin_v2.js",
        )


class RaceAttributeLimitByAttributeInline(admin.TabularInline):
    """Inline editor for race limits from the attribute side."""

    model = RaceAttributeLimit
    fk_name = "attribute"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("race",)


class LanguageCharacterInline(admin.TabularInline):
    """Inline editor for character-language relations from the language side."""

    model = CharacterLanguage
    fk_name = "language"
    extra = 0
    show_change_link = True
    autocomplete_fields = ("owner",)


@admin.register(AccountSecurityEvent)
class AccountSecurityEventAdmin(admin.ModelAdmin):
    list_display = (
        "created_at",
        "user",
        "event_type",
        "device",
        "source_ip",
    )
    list_filter = ("event_type", "created_at")
    search_fields = ("user__username", "user__email", "device", "source_ip")
    readonly_fields = (
        "user",
        "event_type",
        "created_at",
        "source_ip",
        "device",
        "metadata",
    )
    ordering = ("-created_at", "-id")

    def has_view_permission(self, request, obj=None):
        return request.user.has_perm(
            "charsheet.inspect_accountsecurityevent"
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Attribute)
class AttributeAdmin(admin.ModelAdmin):
    """Admin configuration for attributes."""

    list_display = ("name", "short_name")
    search_fields = ("name", "short_name")
    ordering = ("name",)
    inlines = (
        AttributeRatingInline,
        RaceAttributeFlavorInline,
        RaceAttributeLimitByAttributeInline,
        AttributeCharacterInline,
    )


@admin.register(SkillCategory)
class SkillCategoryAdmin(admin.ModelAdmin):
    """Admin configuration for skill categories."""

    list_display = ("name", "slug")
    search_fields = ("name", "slug")
    ordering = ("name",)
    inlines = (SkillInline,)


class SkillAdminForm(forms.ModelForm):
    """Select existing related skills while rejecting self-selection."""

    related_skills = forms.ModelMultipleChoiceField(
        queryset=Skill.objects.all(), required=False,
        label="Verwandte Fertigkeiten",
        widget=admin.widgets.AutocompleteSelectMultiple(
            Skill._meta.get_field("related_skills"), admin.site,
        ),
    )

    class Meta:
        model = Skill
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["related_skills"].queryset = Skill.objects.exclude(
                pk=self.instance.pk,
            )


@admin.register(Skill)
class SkillAdmin(SourceAdminMixin, AutoSlugAdminMixin, admin.ModelAdmin):
    """Admin configuration for skills."""

    form = SkillAdminForm
    list_display = (
        "name",
        "slug",
        "category",
        "category_slug",
        "attribute",
        "attribute_short_name",
    )
    search_fields = ("name", "slug")
    list_filter = ("category", "attribute")
    ordering = ("category", "name")
    autocomplete_fields = (
        "category", "attribute", "related_skill_categories",
    )
    list_select_related = ("category", "attribute")
    inlines = (SkillCharacterInline,)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """Return default foreign key form fields for skills."""
        formfield = super().formfield_for_foreignkey(db_field, request, **kwargs)
        return formfield

    @admin.display(ordering="category__slug", description="Category Slug")
    def category_slug(self, obj):
        """Return the related category slug for list display."""
        return obj.category.slug

    @admin.display(ordering="attribute__short_name", description="Attribute Short")
    def attribute_short_name(self, obj):
        """Return the related attribute short name for list display."""
        return obj.attribute.short_name


@admin.register(Race)
class RaceAdmin(SourceAdminMixin, admin.ModelAdmin):
    """Admin configuration for races."""

    list_display = (
        "name",
        "size_class",
        "movement_summary",
        "phase_1_points",
        "phase_2_points",
        "phase_3_points",
        "phase_4_points",
        "can_fly",
    )
    search_fields = ("name", "description")
    list_filter = ("size_class", "can_fly")
    ordering = ("name",)
    inlines = (
        RaceAttributeLimitInline,
        RaceChoiceDefinitionInline,
        RaceTechniqueInline,
        RaceStartingItemInline,
        RaceSemanticEffectInline,
    )
    fieldsets = (
        (
            "Race",
            {
                "fields": (
                    "name",
                    ("name_accusative", "name_plural"),
                    "description",
                    "size_class",
                    "combat_speed",
                    "march_speed",
                    "sprint_speed",
                    "swimming_speed",
                    "can_fly",
                    "combat_fly_speed",
                    "march_fly_speed",
                    "sprint_fly_speed",
                )
            },
        ),
        (
            "Phase Points",
            {
                "fields": (
                    "phase_1_points",
                    "phase_2_points",
                    "phase_3_points",
                    "phase_4_points",
                )
            },
        ),
    )

    class Media:
        """Load JavaScript to toggle flying speed fields by race settings."""
        js = ("charsheet/js/race_admin.js",)

    @admin.display(description="Movement")
    def movement_summary(self, obj):
        """Render ground and swim movement values in one compact column."""
        return f"G:{obj.combat_speed}/{obj.march_speed}/{obj.sprint_speed} S:{obj.swimming_speed}"


@admin.register(RaceAttributeLimit)
class RaceAttributeLimitAdmin(admin.ModelAdmin):
    """Admin configuration for race attribute limits."""

    list_display = ("race", "attribute", "min_value", "max_value")
    search_fields = ("race__name", "attribute__name")
    list_filter = ("race", "attribute")
    ordering = ("race", "attribute")
    autocomplete_fields = ("race", "attribute")
    list_select_related = ("race", "attribute")


@admin.register(Character)
class CharacterAdmin(admin.ModelAdmin):
    """Admin configuration for characters."""

    list_display = (
        "id",
        "name",
        "owner",
        "race",
        "gender",
        "overall_experience",
        "current_experience",
        "current_stun_damage",
        "current_lethal_damage",
        "money",
        "is_archived",
    )
    list_display_links = ("name",)
    search_fields = (
        "name",
        "owner__username",
        "owner__email",
        "race__name",
        "country_of_origin",
        "religion",
    )
    list_filter = ("race", "gender", "is_archived")
    ordering = ("name",)
    readonly_fields = ("id", "last_opened_at")
    fieldsets = (
        ("Basics", {"fields": ("id", "owner", "name", "race", "gender", "age")}),
        (
            "Body & Origin",
            {"fields": ("height", "weight", "skin_color", "hair_color", "eye_color", "country_of_origin")},
        ),
        ("Additional Details", {"fields": ("religion", "appearance")}),
        ("Status", {"fields": (
            ("current_stun_damage",
             "current_lethal_damage",
             "current_aggravated_damage"),
            "money", "overall_experience",
            "current_experience")}),
        (
            "Vampirism",
            {
                "fields": (
                    ("vampire_age_cycle", "vampire_state"),
                    ("vampire_sacrament_age_bonus", "vampire_sacrament_rounds_remaining"),
                    ("vampire_intelligent_blood", "vampire_animal_blood"),
                    ("vampire_blood_capacity_bonus", "vampire_blood_capacity_loss"),
                    ("vampire_day_count", "vampire_last_qualifying_kill_day"),
                    ("vampire_regeneration_blood", "vampire_regeneration_target_cost", "vampire_pending_starvation"),
                    "vampire_baptism_confirmed",
                )
            },
        ),
        (
            "Fame & Ranks",
            {"fields": ("personal_fame_point", "personal_fame_rank", "sacrifice_rank", "artefact_rank")},
        ),
        ("Archive", {"fields": ("is_archived", "last_opened_at")}),
    )
    inlines = (
        CharacterAttributeInline,
        CharacterSkillInline,
        CharacterSchoolInline,
        CharacterSchoolPathInline,
        CharacterTechniqueInline,
        CharacterTechniqueChoiceInline,
        CharacterLessonInline,
        CharacterRaceChoiceInline,
        CharacterSpecializationInline,
        CharacterItemInline,
        CharacterTraitInline,
        CharacterVampireTraitInline,
        CharacterVampirePowerInline,
        CharacterLanguageInline,
        CharacterDiaryEntryInline,
    )
    autocomplete_fields = ("owner", "race")
    list_select_related = ("owner", "race")

    def get_urls(self):
        """Expose lightweight admin API endpoints for inline trait metadata."""
        custom_urls = [
            path(
                "trait-meta/<int:trait_id>/",
                self.admin_site.admin_view(self.trait_meta_view),
                name="charsheet_character_trait_meta",
            )
        ]
        return custom_urls + super().get_urls()

    def trait_meta_view(self, request, trait_id):
        """Return selected trait metadata for inline display updates."""
        try:
            trait = Trait.objects.only("min_level", "max_level", "points_per_level", "points_by_level").get(pk=trait_id)
        except Trait.DoesNotExist:
            return JsonResponse({"error": "Trait not found"}, status=404)

        return JsonResponse(
            {
                "min_level": trait.min_level,
                "max_level": trait.max_level,
                "points_per_level": trait.cost_display(),
            }
        )


@admin.register(CharacterAttribute)
class CharacterAttributeAdmin(admin.ModelAdmin):
    """Admin configuration for character attributes."""

    list_display = ("character", "attribute", "base_value")
    search_fields = ("character__name", "attribute__name")
    list_filter = ("attribute",)
    ordering = ("character", "attribute")
    autocomplete_fields = ("character", "attribute")
    list_select_related = ("character", "attribute")


@admin.register(CharacterCreationDraft)
class CharacterCreationDraftAdmin(admin.ModelAdmin):
    """Admin configuration for persisted character creation drafts."""

    list_display = ("id", "draft_name", "owner", "race", "current_phase", "state_sections")
    list_display_links = ("id", "draft_name")
    search_fields = ("owner__username", "owner__email", "race__name", "state")
    list_filter = ("current_phase", "race")
    ordering = ("owner", "-id")
    readonly_fields = ("draft_name",)
    fieldsets = (
        ("Basis", {"fields": ("owner", "race", "current_phase", "draft_name")}),
        ("Status", {"fields": ("state",)}),
    )
    autocomplete_fields = ("owner", "race")
    list_select_related = ("owner", "race")

    @admin.display(description="Name")
    def draft_name(self, obj):
        """Render the draft character name stored in JSON metadata."""
        if not isinstance(obj.state, dict):
            return "-"
        meta = obj.state.get("meta", {})
        if not isinstance(meta, dict):
            return "-"
        return str(meta.get("name", "")).strip() or "(ohne Namen)"

    @admin.display(description="Gefuellte Bereiche")
    def state_sections(self, obj):
        """Show which draft state sections already contain data."""
        if not isinstance(obj.state, dict):
            return "-"
        section_names = sorted(key for key, value in obj.state.items() if value not in (None, "", {}, []))
        return ", ".join(section_names) if section_names else "-"


@admin.register(CharacterSkill)
class CharacterSkillAdmin(admin.ModelAdmin):
    """Admin configuration for character skills."""

    list_display = ("character", "skill", "skill_category", "skill_attribute", "level")
    search_fields = ("character__name", "skill__name", "skill__slug")
    list_filter = ("skill__category", "skill__attribute")
    ordering = ("character", "skill")
    autocomplete_fields = ("character", "skill")
    list_select_related = ("character", "skill", "skill__category", "skill__attribute")

    @admin.display(ordering="skill__category__name", description="Skill Category")
    def skill_category(self, obj):
        """Return the related skill category for list display."""
        return obj.skill.category

    @admin.display(ordering="skill__attribute__name", description="Skill Attribute")
    def skill_attribute(self, obj):
        """Return the related skill attribute for list display."""
        return obj.skill.attribute


@admin.register(SchoolType)
class SchoolTypeAdmin(admin.ModelAdmin):
    """Admin configuration for school types."""

    list_display = ("name", "slug")
    search_fields = ("name", "slug")
    ordering = ("name",)
    inlines = (SchoolInline, ProgressionRuleInline)


@admin.register(School)
class SchoolAdmin(SourceAdminMixin, admin.ModelAdmin):
    """Admin configuration for schools."""

    list_display = (
        "name", "panel_symbol", "has_symbol_image", "type", "type_slug", "opposite",
        "path_count", "choice_block_count", "technique_count", "specialization_count",
    )
    search_fields = ("name", "type__name", "type__slug", "opposite__name")
    list_filter = ("type", "opposite")
    ordering = ("type", "name")
    readonly_fields = ("symbol_image_preview", "rulebook_editor_guide")
    fieldsets = (
        (
            "School",
            {
                "fields": (
                    ("name", "type", "opposite"),
                    "feminine_name",
                    ("panel_symbol", "max_level"),
                    "allowed_divine_entity_types",
                    ("symbol_image", "symbol_image_preview"),
                    "description",
                ),
                "description": (
                    "Rulebook-oriented entry point. Paths, choice blocks, techniques, "
                    "and specializations are maintained from here."
                ),
            },
        ),
        (
            "Editing Guide",
            {
                "fields": ("rulebook_editor_guide",),
                "description": "Save the base data first, then maintain the inlines from top to bottom.",
            },
        ),
    )
    inlines = (
        SchoolPathInline,
        TechniqueChoiceBlockInline,
        TechniqueInline,
        SpecializationInline,
        SchoolCharacterInline,
        SchoolSemanticEffectInline,
    )
    autocomplete_fields = ("type", "opposite")
    filter_horizontal = ("allowed_divine_entity_types",)
    list_select_related = ("type", "opposite")

    @admin.display(ordering="type__slug", description="School Type Key")
    def type_slug(self, obj):
        """Return the related school type slug for list display."""
        return obj.type.slug

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """Limit opposite-school choices to magic schools."""
        if db_field.name == "opposite":
            kwargs["queryset"] = School.objects.filter(type__slug=SCHOOL_ARCANE).order_by("name")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    @admin.display(description="Editing Order")
    def rulebook_editor_guide(self, obj):
        """Explain the recommended rulebook-oriented editing order."""
        return _format_school_rulebook_guide_html()

    @admin.display(boolean=True, description="Bild")
    def has_symbol_image(self, obj):
        """Return whether the school has a custom panel image."""
        return bool(obj.symbol_image)

    @admin.display(description="Bildvorschau")
    def symbol_image_preview(self, obj):
        """Render a compact preview of the school symbol image."""
        if obj is None or not obj.symbol_image:
            return "-"
        return format_html(
            '<img src="{}" alt="{}" style="max-width:64px; max-height:64px; border-radius:6px;'
            + 'border:1px solid #ccc; background:#fff; padding:3px;" />',
            obj.symbol_image.url,
            obj.name,
        )

    @admin.display(ordering="name", description="Paths")
    def path_count(self, obj):
        """Return how many paths are configured for the school."""
        return obj.paths.count()

    @admin.display(ordering="name", description="Choice Blocks")
    def choice_block_count(self, obj):
        """Return how many choice blocks are configured for the school."""
        return obj.technique_choice_blocks.count()

    @admin.display(ordering="name", description="Techniques")
    def technique_count(self, obj):
        """Return how many techniques are configured for the school."""
        return obj.techniques.count()

    @admin.display(ordering="name", description="Specializations")
    def specialization_count(self, obj):
        """Return how many specializations are configured for the school."""
        return obj.specializations.count()


@admin.register(CharacterSchool)
class CharacterSchoolAdmin(admin.ModelAdmin):
    """Admin configuration for character schools."""

    list_display = ("character", "school", "school_type", "level")
    search_fields = ("character__name", "school__name", "school__type__name")
    list_filter = ("school__type", "school")
    ordering = ("character", "school")
    autocomplete_fields = ("character", "school")
    list_select_related = ("character", "school", "school__type")

    @admin.display(ordering="school__type__name", description="School Type")
    def school_type(self, obj):
        """Return the related school type for list display."""
        return obj.school.type


@admin.register(CharacterWeaponMastery)
class CharacterWeaponMasteryAdmin(admin.ModelAdmin):
    """Admin configuration for weapon-type based Waffenmeister picks."""

    list_display = (
        "character",
        "school",
        "weapon_type",
        "weapon_item",
        "pick_order",
        "first_bonus_kind",
    )
    search_fields = ("character__name", "school__name", "weapon_type__name", "weapon_type__slug", "weapon_item__name")
    list_filter = ("school", "first_bonus_kind", "weapon_type")
    ordering = ("character", "school", "pick_order", "weapon_type__name")
    autocomplete_fields = ("character", "school", "weapon_type", "weapon_item")
    list_select_related = ("character", "school", "weapon_type", "weapon_item")


@admin.register(CharacterWeaponMasteryArcana)
class CharacterWeaponMasteryArcanaAdmin(admin.ModelAdmin):
    """Admin configuration for Waffenmeister rune and bonus-capacity progress."""

    list_display = (
        "character",
        "school",
        "kind",
        "rune",
    )
    search_fields = ("character__name", "school__name", "rune__name")
    list_filter = ("school", "kind")
    ordering = ("character", "school", "kind", "rune")
    autocomplete_fields = ("character", "school", "rune")
    list_select_related = ("character", "school", "rune")


@admin.register(ProgressionRule)
class ProgressionRuleAdmin(admin.ModelAdmin):
    """Admin configuration for progression rules."""

    list_display = ("school_type", "min_level", "grant_kind", "amount")
    search_fields = ("school_type__name", "grant_kind")
    list_filter = ("school_type", "grant_kind")
    ordering = ("school_type", "min_level")
    autocomplete_fields = ("school_type",)
    list_select_related = ("school_type",)


@admin.register(Technique)
class TechniqueAdmin(SourceAdminMixin, admin.ModelAdmin):
    """Admin configuration for techniques and choice metadata."""

    list_display = (
        "name",
        "school",
        "path",
        "level",
        "acquisition_type",
        "has_specification",
        "choice_block",
        "target_choice_definition",
        "specialization_slot_grants",
        "granted_daemonic_power_tier",
        "choice_marker",
    )
    search_fields = (
        "name",
        "school__name",
        "school__type__name",
        "choice_block__name",
        "target_choice_definition__name",
        "choice_group",
        "selection_notes",
        "description",
    )
    list_filter = (
        "school",
        "school__type",
        "path",
        "choice_block",
        "level",
        "technique_type",
        "acquisition_type",
        "is_choice_placeholder",
        "has_specification",
        "choice_target_kind",
        "specialization_slot_grants",
        "granted_daemonic_power_tier",
        "action_type",
        "usage_type",
    )
    ordering = ("school", "level", "name")
    autocomplete_fields = (
        "school",
        "path",
        "choice_block",
        "target_choice_definition",
        "granted_daemonic_power_tier",
    )
    list_select_related = (
        "school",
        "school__type",
        "path",
        "choice_block",
        "target_choice_definition",
        "granted_daemonic_power_tier",
    )
    inlines = (
        TechniqueRequirementInline,
        TechniqueExclusionInline,
        TechniqueChoiceDefinitionInline,
        TechniqueRaceInline,
        TechniqueSemanticEffectInline,
        CreatureCardTechniqueBindingInline,
    )
    fieldsets = (
        (
            "Basics",
            {
                "fields": (
                    "rulebook_position",
                    ("school", "path"),
                    ("name", "level"),
                    "choice_block",
                    "description",
                ),
                "description": "Defines where this technique belongs in the school's rulebook structure.",
            },
        ),
        (
            "Classification and Acquisition",
            {
                "fields": (
                    ("technique_type", "acquisition_type"),
                    "has_specification",
                ),
                "description": "These fields classify the technique for rulebook, admin, and learning use.",
            },
        ),
        (
            "Choices and Specializations",
            {
                "fields": (
                    "is_choice_placeholder",
                    "choice_group",
                    "choice_group_notice",
                    "selection_notes",
                    ("choice_target_kind", "choice_limit"),
                    "target_choice_definition",
                    "choice_bonus_value",
                    "specialization_slot_grants",
                ),
                "description": (
                    "choice_group is only used for display and organization. Binding "
                    "choice rules come from the choice block and choice definitions."
                ),
            },
        ),
        (
            "Daemonic Power Grant",
            {
                "fields": ("granted_daemonic_power_tier",),
                "description": (
                    "If a tier is selected, learning this technique requires the "
                    "character to choose exactly one daemonic power from that tier."
                ),
            },
        ),
        (
            "Usage",
            {
                "fields": (
                    ("action_type", "usage_type"),
                    ("activation_cost", "activation_cost_resource"),
                ),
                "classes": ("collapse",),
                "description": "Relevant only for techniques with active use.",
            },
        ),
        (
            "Summary",
            {
                "fields": (
                    "requirement_summary",
                    "exclusion_summary",
                    "choice_definition_summary",
                    "rule_context_preview",
                ),
                "description": "This summary helps when checking the entry against the rulebook.",
            },
        ),
    )
    readonly_fields = (
        "rulebook_position",
        "requirement_summary",
        "exclusion_summary",
        "choice_definition_summary",
        "choice_group_notice",
        "rule_context_preview",
    )

    @admin.display(ordering="school__type__name", description="School Type")
    def school_type(self, obj):
        """Return the related school type for list display."""
        if not obj or not obj.school_id:
            return "-"
        return obj.school.type

    @admin.display(ordering="level", description="Rulebook")
    def rulebook_position(self, obj):
        """Render the rulebook position in school -> level -> path order."""
        if not obj:
            return "-"
        source_name = _technique_source_label(obj)
        level = obj.level if obj.level is not None else "-"
        path_name = obj.path.name if obj.path_id else "All Paths"
        return f"{source_name} -> {level} -> {path_name}"

    @admin.display(boolean=True, description="Choice?")
    def choice_marker(self, obj):
        """Flag choice rows and editorial choice-group metadata without adding rule logic."""
        return bool(obj.is_choice_placeholder or obj.choice_group)

    @admin.display(description="choice_group Note")
    def choice_group_notice(self, obj):
        """Explain that choice_group is metadata only."""
        return _format_choice_group_notice(obj)

    @admin.display(description="Rule Context")
    def rule_context_preview(self, obj):
        """Render a readable rule-context preview for the technique page."""
        if not obj or not obj.pk:
            return "-"
        return _format_technique_rule_context_html(obj)

    @admin.display(description="Requirements")
    def requirement_summary(self, obj):
        """Summarize technique requirements for the detail page."""
        if not obj or not obj.pk:
            return "-"
        return ", ".join(_format_technique_requirements(obj))

    @admin.display(description="Exclusions")
    def exclusion_summary(self, obj):
        """Summarize technique exclusions for the detail page."""
        if not obj or not obj.pk:
            return "-"
        return ", ".join(_format_technique_exclusions(obj))

    @admin.display(description="Choice Definitions")
    def choice_definition_summary(self, obj):
        """Summarize technique choice definitions for the detail page."""
        if not obj or not obj.pk:
            return "-"
        return ", ".join(_format_technique_choice_definitions(obj))


@admin.register(Quality)
class QualityAdmin(SourceAdminMixin, admin.ModelAdmin):
    list_display = ("name", "code", "hex_color", "sort_order", "preview")
    search_fields = ("name", "code", "hex_color")
    ordering = ("sort_order", "name")

    @admin.display(description="Preview")
    def preview(self, obj):
        return _quality_badge(obj)


@admin.register(ItemType)
class ItemTypeAdmin(admin.ModelAdmin):
    list_display = (
        "name", "slug", "icon_preview", "sort_order", "is_active",
    )
    list_filter = ("is_active", "is_weapon", "is_armor", "is_magic_equipment")
    search_fields = ("name", "slug", "description")
    prepopulated_fields = {"slug": ("name",)}

    def get_readonly_fields(self, request, obj=None):
        return ("slug", "icon_preview") if obj else ("icon_preview",)

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name == "icon_key":
            return forms.ChoiceField(
                choices=(
                    (("", "Standard: Gegenstand"),) + ItemType.ICON_CHOICES
                ),
                required=False, label="Kategorie-Icon",
            )
        return super().formfield_for_dbfield(db_field, request, **kwargs)

    @admin.display(description="Icon-Vorschau")
    def icon_preview(self, obj):
        from django.templatetags.static import static

        url = obj.icon_url if obj else static("img/equipment_icons/item.svg")
        return format_html(
            '<img src="{}" width="32" height="32" alt="Kategorie-Icon">',
            url,
        )

    def get_prepopulated_fields(self, request, obj=None):
        return {} if obj else self.prepopulated_fields


@admin.register(ItemSubType)
class ItemSubTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "plural_name", "slug")
    search_fields = ("name", "plural_name", "slug")
    prepopulated_fields = {"slug": ("name",)}

    def get_readonly_fields(self, request, obj=None):
        return ("slug",) if obj else ()

    def get_prepopulated_fields(self, request, obj=None):
        return {} if obj else self.prepopulated_fields


@admin.register(Item)
class ItemAdmin(SourceAdminMixin, admin.ModelAdmin):
    """Admin configuration for items."""

    action_form = ItemBulkActionForm
    actions = (
        "change_item_type_action",
        "change_size_class_action",
        "change_quality_action",
    )
    change_form_template = "admin/charsheet/item/change_form.html"
    list_display = (
        "name",
        "item_type",
        "subtype",
        "quality_preview",
        "invested_cp",
        "price",
        "size_class",
        "weight",
        "stackable",
        "is_consumable",
        "not_buyable",
        "not_sellable",
    )
    search_fields = (
        "name", "description", "item_type__name", "item_type__slug",
    )
    list_filter = (
        "item_type", "subtype", "default_quality", "stackable",
        "is_consumable", "not_buyable", "not_sellable", "size_class",
    )
    ordering = ("item_type__slug", "name")
    inlines = (
        ArmorStatsInline,
        CPStatsInline,
        ShieldStatsInline,
        WeaponStatsInline,
        RangedWeaponStatsInline,
        AlchemicalBrewStatsInline,
        ConsumableEffectStatsInline,
        SubstanceStatsInline,
        OwnInventoryStatInline,
        ItemSemanticEffectInline,
        ItemRaceStartingInline,
        CreatureCardItemBindingInline,
    )

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "item_type":
            match = getattr(request, "resolver_match", None)
            current = match.kwargs.get("object_id") if match else None
            current_type = Item.objects.filter(
                pk=current).values("item_type")[:1]
            kwargs["queryset"] = ItemType.objects.filter(
                Q(is_active=True) | Q(pk__in=current_type),
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    class Media:
        css = {"all": ("charsheet/css/weapon_stats_admin_v2.css",)}
        js = ("charsheet/js/weapon_stats_inline_admin.js",)

    @admin.display(ordering="default_quality", description="Quality")
    def quality_preview(self, obj):
        """Render default quality with RPG item coloring."""
        return _quality_badge(obj.default_quality)

    def get_inline_instances(self, request, obj=None):
        """Keep optional ranged stats from requiring management form data on legacy posts."""
        inline_instances = super().get_inline_instances(request, obj)
        if (
            request.method == "POST"
            and "substancestats-TOTAL_FORMS" not in request.POST
        ):
            inline_instances = [
                inline for inline in inline_instances
                if not isinstance(inline, SubstanceStatsInline)
            ]
        if (
            request.method == "POST"
            and "consumableeffectstats-TOTAL_FORMS" not in request.POST
        ):
            inline_instances = [
                inline for inline in inline_instances
                if not isinstance(inline, ConsumableEffectStatsInline)
            ]
        if request.method != "POST":
            return inline_instances
        if "rangedweaponstats-TOTAL_FORMS" in request.POST:
            return inline_instances
        return [
            inline
            for inline in inline_instances
            if not isinstance(inline, RangedWeaponStatsInline)
        ]

    def render_change_form(self, request, context, add=False, change=False, form_url="", obj=None):
        """Add a concrete error summary because Django's AdminErrorList drops field context."""
        context["item_admin_error_details"] = self._item_admin_error_details(
            context.get("adminform"),
            context.get("inline_admin_formsets") or [],
        )
        return super().render_change_form(request, context, add=add, change=change, form_url=form_url, obj=obj)

    @staticmethod
    def _item_admin_error_details(adminform, inline_admin_formsets) -> list[str]:
        details: list[str] = []
        if adminform is not None:
            form = adminform.form
            for field_name, field_errors in form.errors.items():
                if field_name == "__all__":
                    label = "Item"
                else:
                    label = str(form.fields.get(field_name).label if field_name in form.fields else field_name)
                for error in field_errors:
                    details.append(f"{label}: {error}")

        for inline_admin_formset in inline_admin_formsets:
            formset = inline_admin_formset.formset
            inline_label = str(inline_admin_formset.opts.verbose_name).strip() or "Inline"
            inline_plural = str(inline_admin_formset.opts.verbose_name_plural).strip() or inline_label
            for error in formset.non_form_errors():
                details.append(f"{inline_plural}: {error}")
            for index, form in enumerate(formset.forms, start=1):
                if not form.errors:
                    continue
                instance_label = str(getattr(form, "instance", "") or "").strip()
                row_label = f"{inline_label} #{index}"
                if instance_label:
                    row_label = f"{row_label} ({instance_label})"
                for field_name, field_errors in form.errors.items():
                    if field_name == "__all__":
                        label = row_label
                    else:
                        field = form.fields.get(field_name)
                        field_label = str(getattr(field, "label", "") or field_name)
                        label = f"{row_label} / {field_label}"
                    for error in field_errors:
                        details.append(f"{label}: {error}")
        return details

    def save_related(self, request, form, formsets, change):
        """Resynchronize generated armor pieces after item fields and runes changed."""
        super().save_related(request, form, formsets, change)
        armor_stats = getattr(form.instance, "armorstats", None)
        if armor_stats is None or not form.instance.item_type.is_armor:
            return
        from charsheet.armor_generation import sync_armor_set_components

        sync_armor_set_components(armor_stats)

    @admin.action(description="Kategorie der ausgewählten Items ändern")
    def change_item_type_action(self, request, queryset):
        """Bulk-update the item category of the selected items."""
        target_item_type = (request.POST.get("target_item_type") or "").strip()
        valid_item_types = {
            value for value, _label in Item.type_choices(active_only=True)
        }
        if target_item_type not in valid_item_types:
            self.message_user(
                request,
                "Bitte oben in der Action-Leiste eine gültige Ziel-Kategorie auswählen.",
                level="warning",
            )
            return

        updated_count = queryset.exclude(item_type=target_item_type).update(item_type=target_item_type)
        target_label = dict(Item.type_choices(active_only=True)).get(
            target_item_type, target_item_type)
        self.message_user(
            request,
            f"{updated_count} Item(s) wurden auf die Kategorie '{target_label}' gesetzt.",
        )

    @admin.action(
        description="GK der ausgewählten Items ändern", permissions=["change"],
    )
    def change_size_class_action(self, request, queryset):
        """Set the selected catalog items to a valid size class."""
        target = request.POST.get("target_size_class", "").strip()
        choices = dict(Item._meta.get_field("size_class").choices)
        if target not in choices:
            self.message_user(
                request, "Bitte oben eine gültige Ziel-GK auswählen.",
                level="warning",
            )
            return
        updated_count = queryset.exclude(size_class=target).update(
            size_class=target,
        )
        self.message_user(
            request,
            f"{updated_count} Item(s) wurden auf GK "
            f"'{choices[target]}' gesetzt.",
        )

    @admin.action(
        description="Qualität der ausgewählten Items ändern",
        permissions=["change"],
    )
    def change_quality_action(self, request, queryset):
        """Set the selected catalog items to an existing default quality."""
        field = self.action_form.base_fields["target_quality"]
        try:
            target = field.clean(request.POST.get("target_quality"))
        except forms.ValidationError:
            target = None
        if target is None:
            self.message_user(
                request, "Bitte oben eine gültige Ziel-Qualität auswählen.",
                level="warning",
            )
            return
        updated_count = queryset.exclude(default_quality=target).update(
            default_quality=target,
        )
        self.message_user(
            request,
            f"{updated_count} Item(s) wurden auf Qualität '{target}' gesetzt.",
        )


@admin.register(ItemSemanticEffect)
class ItemSemanticEffectAdmin(admin.ModelAdmin):
    """Admin configuration for item semantic effects."""

    form = ItemSemanticEffectAdminForm
    list_display = ("item", "target_domain", "target_key", "operator", "value", "active_flag", "toggleable", "toggle_state_inverted")
    list_filter = ("target_domain", "operator", "active_flag", "toggleable", "toggle_state_inverted", "sheet_relevant")
    search_fields = ("item__name", "target_key", "notes", "rules_text")
    autocomplete_fields = ("item",)
    filter_horizontal = (
        "condition_races", "condition_schools", "target_schools",
        "target_aspects",
    )
    ordering = ("item", "sort_order", "id")
    fieldsets = (("Source", {"fields": ("item",)}),) + ItemSemanticEffectInline.fieldsets


@admin.register(CharacterItemSemanticEffect)
class CharacterItemSemanticEffectAdmin(admin.ModelAdmin):
    """Admin configuration for concrete item instance semantic effects."""

    form = CharacterItemSemanticEffectAdminForm
    list_display = (
        "character_item",
        "target_domain",
        "target_key",
        "operator",
        "value",
        "active_flag",
        "toggleable",
        "toggle_state_inverted"
        )
    list_filter = ("target_domain", "operator", "active_flag", "toggleable", "toggle_state_inverted", "sheet_relevant")
    search_fields = ("character_item__item__name", "target_key", "notes", "rules_text")
    autocomplete_fields = ("character_item",)
    filter_horizontal = (
        "condition_races", "condition_schools", "target_schools",
        "target_aspects",
    )
    ordering = ("character_item", "sort_order", "id")
    fieldsets = (("Source", {"fields": ("character_item",)}),) + CharacterItemSemanticEffectInline.fieldsets


@admin.register(CharacterItem)
class CharacterItemAdmin(admin.ModelAdmin):
    """Admin configuration for character inventory entries."""

    list_display = (
        "owner",
        "owner_race",
        "item",
        "item_type",
        "quality_preview",
        "amount",
        "invested_cp",
        "equipped",
        "base_price",
        "effective_price",
    )
    search_fields = ("owner__name", "item__name", "item__description")
    list_filter = ("equipped", "quality", "item__item_type", "owner__race", "item__size_class")
    ordering = ("owner", "item")
    autocomplete_fields = ("owner", "item")
    list_select_related = ("owner", "owner__race", "item")
    inlines = (ItemRuneInline, CharacterItemSemanticEffectInline)

    @admin.display(ordering="owner__race__name", description="Owner Race")
    def owner_race(self, obj):
        """Return the owning character race for list display."""
        if obj.owner_id and obj.owner:
            return obj.owner.race
        if obj.group_owner_id and obj.group_owner:
            return "Gruppeninventar"
        return "-"

    @admin.display(ordering="item__item_type", description="Item Type")
    def item_type(self, obj):
        """Return the related item type for list display."""
        return obj.item.item_type

    @admin.display(ordering="quality", description="Quality")
    def quality_preview(self, obj):
        """Render effective inventory quality with RPG item coloring."""
        return _quality_badge(obj.quality)

    @admin.display(ordering="item__price", description="Base Price")
    def base_price(self, obj):
        """Return unmodified item base price."""
        return obj.item.price

    @admin.display(description="Price (Quality)")
    def effective_price(self, obj):
        """Return quality-adjusted price resolved via ItemEngine."""
        return ItemEngine(obj).get_price()


@admin.register(ItemRune)
class ItemRuneAdmin(admin.ModelAdmin):
    """Admin configuration for concrete rune assignments on owned items."""

    list_display = (
        "item",
        "rune",
        "crafter_level",
        "is_active",
        "allows_duplicate",
        "updated_at",
    )
    search_fields = ("item__owner__name", "item__item__name", "rune__name", "rune__slug")
    list_filter = ("is_active", "allows_duplicate", "rune__is_level_scaled", "rune__allow_multiple")
    ordering = ("item__owner__name", "item__item__name", "rune__name", "id")
    autocomplete_fields = ("item", "rune")
    list_select_related = ("item", "item__owner", "item__item", "rune")
    readonly_fields = ("allows_duplicate", "created_at", "updated_at")


@admin.register(ArmorStats)
class ArmorStatsAdmin(admin.ModelAdmin):
    """Admin configuration for armor stat blocks."""

    list_display = (
        "item",
        "item_quality",
        "rs_total",
        "coverage_summary",
        "component_type",
        "parent_set",
        "suppress_component_generation",
        "encumbrance",
        "min_st",
    )
    search_fields = ("item__name",)
    list_filter = (
        "suppress_component_generation",
        "component_type",
        "item__default_quality",
        "item__size_class",
    )
    ordering = ("item__name",)
    autocomplete_fields = ("item", "parent_set")
    list_select_related = ("item", "parent_set", "parent_set__item")
    fieldsets = ArmorStatsInline.fieldsets

    @admin.display(ordering="item__default_quality", description="Item Quality")
    def item_quality(self, obj):
        """Render linked item default quality with RPG color coding."""
        return _quality_badge(obj.item.default_quality)

    @admin.display(description="Geschützte Zonen")
    def coverage_summary(self, obj):
        """Return the selected hit zones in one compact admin column."""
        return ", ".join(obj.covered_zones()) or "-"


@admin.register(ShieldStats)
class ShieldStatsAdmin(admin.ModelAdmin):
    """Admin configuration for shield stat blocks."""

    form = ShieldStatsAdminForm
    list_display = (
        "item",
        "item_quality",
        "rs",
        "base_damage",
        "weapon_type",
        "damage_source",
        "skill_summary",
        "encumbrance",
        "min_st",
        "parade_bonus",
    )
    search_fields = ("item__name", "weapon_type__name", "weapon_type__slug", "damage_source__name", "skills__name", "skills__slug")
    list_filter = ("weapon_type", "damage_source", "damage_type", "item__default_quality", "item__size_class")
    ordering = ("item__name",)
    autocomplete_fields = ("item", "weapon_type", "damage_source")
    list_select_related = ("item", "weapon_type", "damage_source")
    filter_horizontal = ("skills",)
    fields = (
        "item",
        ("rs", "encumbrance", "min_st", "parade_bonus"),
        "weapon_type",
        "maneuver_attribute_mode",
        "damage_source",
        "skills",
        ("damage_dice_amount", "damage_dice_faces", "damage_flat_operator", "damage_flat_bonus", "damage_type"),
    )

    @admin.display(ordering="item__default_quality", description="Item Quality")
    def item_quality(self, obj):
        """Render linked item default quality with RPG color coding."""
        return _quality_badge(obj.item.default_quality)

    @admin.display(description="Damage")
    def base_damage(self, obj):
        """Render raw shield damage if configured."""
        return obj.damage or "-"

    @admin.display(description="Skills")
    def skill_summary(self, obj):
        """Render assigned offensive shield skills compactly for list display."""
        return ", ".join(obj.skills.order_by("name").values_list("name", flat=True)) or "-"


class CareerPathTechniqueInline(admin.TabularInline):
    model = CareerPathTechnique
    extra = 0
    autocomplete_fields = ("technique",)


@admin.register(SchoolPath)
class SchoolPathAdmin(SourceAdminMixin, admin.ModelAdmin):
    """Admin configuration for school specialization paths."""

    list_display = ("name", "school", "school_type")
    search_fields = ("name", "school__name", "school__type__name")
    list_filter = ("school__type", "school")
    ordering = ("school", "name")
    autocomplete_fields = ("school",)
    inlines = (CareerPathTechniqueInline,)
    list_select_related = ("school", "school__type")

    @admin.display(ordering="school__type__name", description="School Type")
    def school_type(self, obj):
        """Return the linked school type for list display."""
        return obj.school.type


@admin.register(CharacterSchoolPath)
class CharacterSchoolPathAdmin(admin.ModelAdmin):
    """Admin configuration for chosen character school paths."""

    list_display = ("character", "school", "school_type", "path")
    search_fields = ("character__name", "school__name", "school__type__name", "path__name")
    list_filter = ("school__type", "school", "path")
    ordering = ("character", "school", "path")
    autocomplete_fields = ("character", "school", "path")
    list_select_related = ("character", "school", "school__type", "path")

    @admin.display(ordering="school__type__name", description="School Type")
    def school_type(self, obj):
        """Return the linked school type for list display."""
        return obj.school.type


@admin.register(TechniqueChoiceBlock)
class TechniqueChoiceBlockAdmin(admin.ModelAdmin):
    """Admin configuration for generic technique choice blocks."""

    list_display = (
        "name",
        "school",
        "rulebook_scope",
        "min_choices",
        "max_choices",
        "technique_count",
    )
    search_fields = ("name", "description", "school__name", "path__name")
    list_filter = ("school__type", "school", "path", "level")
    ordering = ("school", "level", "sort_order", "name")
    autocomplete_fields = ("school", "path")
    list_select_related = ("school", "school__type", "path")
    readonly_fields = ("rulebook_scope_preview", "assigned_techniques")
    fieldsets = (
        (
            "Choice Block",
            {
                "fields": (
                    ("school", "path"),
                    ("name", "sort_order"),
                    "level",
                    ("min_choices", "max_choices"),
                    "description",
                ),
                "description": (
                    "A choice block describes a real choice point in the rulebook. "
                    "Techniques sharing the same choice_group are not automatically "
                    "exclusive because of that."
                ),
            },
        ),
        (
            "Overview",
            {
                "fields": ("rulebook_scope_preview", "assigned_techniques"),
                "description": "Shows where the block sits in the rulebook and which techniques belong to it.",
            },
        ),
    )

    @admin.display(ordering="school__type__name", description="School Type")
    def school_type(self, obj):
        """Return the linked school type for list display."""
        return obj.school.type

    @admin.display(ordering="level", description="Level / Path")
    def rulebook_scope(self, obj):
        """Render the choice-block position in rulebook terms for list views."""
        level = f"Level {obj.level}" if obj.level is not None else "no fixed level"
        path = obj.path.name if obj.path_id else "all paths"
        return f"{level} | {path}"

    @admin.display(description="Rulebook Position")
    def rulebook_scope_preview(self, obj):
        """Render the full rulebook scope on the detail page."""
        if not obj or not getattr(obj, "school_id", None):
            return "-"
        return f"{obj.school.name} -> {self.rulebook_scope(obj)}"

    @admin.display(description="Assigned Techniques")
    def assigned_techniques(self, obj):
        """Show all techniques assigned to this choice block."""
        if not obj or not obj.pk:
            return "-"
        return ", ".join(obj.techniques.order_by("level", "name").values_list("name", flat=True)) or "None yet"

    @admin.display(ordering="name", description="Techniques")
    def technique_count(self, obj):
        """Return how many techniques currently belong to the block."""
        return obj.techniques.count()


@admin.register(TechniqueChoiceDefinition)
class TechniqueChoiceDefinitionAdmin(
    SemanticTargetChoiceAdminMixin, admin.ModelAdmin,
):
    """Admin configuration for persistent technique choice definitions."""

    list_display = (
        "name",
        "technique",
        "technique_school",
        "target_kind",
        "targeting_technique_count",
        "semantic_effect_count",
        "min_choices",
        "max_choices",
        "is_required",
        "is_active",
    )
    search_fields = (
        "name",
        "description",
        "technique__name",
        "technique__school__name",
        "targeting_techniques__name",
        "semantic_effects__target_key",
        "semantic_effects__notes",
        "semantic_effects__rules_text",
    )
    list_filter = ("technique__school__type", "technique__school", "target_kind", "is_required", "is_active")
    ordering = ("technique__school", "technique__level", "technique__name", "sort_order", "name")
    autocomplete_fields = ("technique",)
    list_select_related = ("technique", "technique__school", "technique__school__type")
    readonly_fields = ("targeting_techniques", "linked_semantic_effects")
    fieldsets = (
        (
            "Choice Definition",
            {
                "fields": (
                    "technique",
                    "name",
                    "target_kind",
                    "description",
                    ("min_choices", "max_choices", "is_required"),
                    ("allowed_skill_category", "allowed_skill_family"),
                    "allowed_skills",
                    ("sort_order", "is_active"),
                ),
            },
        ),
        (
            "Links",
            {
                "fields": ("targeting_techniques", "linked_semantic_effects"),
                "description": "Shows techniques and semantic effects that explicitly point to this choice definition.",
            },
        ),
    )

    @admin.display(ordering="technique__school__name", description="School")
    def technique_school(self, obj):
        """Return the owning technique school for list display."""
        return obj.technique.school

    @admin.display(description="Linked Techniques")
    def targeting_techniques(self, obj):
        """Show techniques that explicitly reference this choice definition."""
        if not obj or not obj.pk:
            return "-"
        return ", ".join(
            obj.targeting_techniques.select_related("school").order_by("school__name", "level", "name").values_list("name", flat=True)
        ) or "None"

    @admin.display(description="Techniques")
    def targeting_technique_count(self, obj):
        """Return how many techniques point to this choice definition."""
        return obj.targeting_techniques.count()

    @admin.display(description="Linked Semantic Effects")
    def linked_semantic_effects(self, obj):
        """Show semantic effects that explicitly reference this choice definition."""
        if not obj or not obj.pk:
            return "-"
        effects = obj.semantic_effects.select_related("technique").order_by(
            "technique__school__name",
            "technique__level",
            "technique__name",
            "sort_order",
            "id",
        )
        return ", ".join(f"{effect.technique.name}: {effect.target_domain}/{effect.target_key}" for effect in effects) or "None"

    @admin.display(description="Semantic Effects")
    def semantic_effect_count(self, obj):
        """Return how many semantic effects point to this choice definition."""
        return obj.semantic_effects.count()


@admin.register(RaceChoiceDefinition)
class RaceChoiceDefinitionAdmin(
    SemanticTargetChoiceAdminMixin, admin.ModelAdmin,
):
    """Admin configuration for persistent race choice definitions."""

    list_display = (
        "name",
        "race",
        "target_kind",
        "semantic_effect_count",
        "min_choices",
        "max_choices",
        "is_required",
        "is_active",
    )
    search_fields = (
        "name",
        "description",
        "race__name",
        "semantic_effects__target_key",
        "semantic_effects__notes",
        "semantic_effects__rules_text",
    )
    list_filter = ("race", "target_kind", "is_required", "is_active")
    ordering = ("race__name", "sort_order", "name")
    autocomplete_fields = ("race",)
    list_select_related = ("race",)
    readonly_fields = ("linked_semantic_effects",)
    fieldsets = (
        (
            "Choice Definition",
            {
                "fields": (
                    "race",
                    "name",
                    "target_kind",
                    "description",
                    ("min_choices", "max_choices", "is_required"),
                    ("allowed_skill_category", "allowed_skill_family"),
                    "allowed_skills",
                    ("sort_order", "is_active"),
                ),
            },
        ),
        (
            "Links",
            {
                "fields": ("linked_semantic_effects",),
                "description": "Shows semantic effects that explicitly point to this race choice definition.",
            },
        ),
    )

    @admin.display(description="Linked Semantic Effects")
    def linked_semantic_effects(self, obj):
        """Show semantic effects that explicitly reference this race choice definition."""
        if not obj or not obj.pk:
            return "-"
        effects = obj.semantic_effects.select_related("race").order_by("race__name", "sort_order", "id")
        return ", ".join(f"{effect.race.name}: {effect.target_domain}/{effect.target_key}" for effect in effects) or "None"

    @admin.display(description="Semantic Effects")
    def semantic_effect_count(self, obj):
        """Return how many semantic effects point to this race choice definition."""
        return obj.semantic_effects.count()


class TraitChoiceEntityOptionForm(forms.ModelForm):
    organization = forms.ModelChoiceField(
        queryset=Organization.objects.all(), required=False,
        help_text=(
            "Choose an organization, or use the generic entity fields below."
        ),
    )

    class Meta:
        model = TraitChoiceEntityOption
        fields = ("organization", "content_type", "object_id")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["content_type"].required = False
        self.fields["object_id"].required = False
        if self.instance.pk and isinstance(self.instance.entity, Organization):
            self.initial["organization"] = self.instance.object_id

    def clean(self):
        data = super().clean()
        organization = data.get("organization")
        if organization:
            data["content_type"] = ContentType.objects.get_for_model(
                Organization
            )
            data["object_id"] = organization.pk
        elif not data.get("content_type") or not data.get("object_id"):
            raise ValidationError(
                "Choose an organization or an existing entity."
            )
        return data


class TraitChoiceEntityOptionInline(admin.TabularInline):
    model = TraitChoiceEntityOption
    form = TraitChoiceEntityOptionForm
    extra = 0


class NobilityRankInline(admin.TabularInline):
    model = NobilityRank
    fields = ("cp_threshold", "title")
    extra = 0


@admin.register(NobilityRankSystem)
class NobilityRankSystemAdmin(SourceAdminMixin, admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name", "description")
    inlines = (NobilityRankInline,)


class OrganizationTypeRankInline(admin.TabularInline):
    model = OrganizationTypeRank
    fields = ("points", "size_category", "name")
    extra = 0


@admin.register(OrganizationType)
class OrganizationTypeAdmin(AutoSlugAdminMixin, admin.ModelAdmin):
    list_display = ("name", "slug")
    search_fields = ("name", "slug")
    inlines = (OrganizationTypeRankInline,)


@admin.register(Organization)
class OrganizationAdmin(
    SourceAdminMixin, AutoSlugAdminMixin, admin.ModelAdmin,
):
    list_display = ("name", "organization_type", "size_category")
    search_fields = (
        "name", "slug", "description", "source_references__source__name",
    )
    list_filter = ("organization_type", "size_category")
    autocomplete_fields = ("organization_type",)


@admin.register(TraitChoiceDefinition)
class TraitChoiceDefinitionAdmin(
    SemanticTargetChoiceAdminMixin, admin.ModelAdmin,
):
    """Admin configuration for persistent trait choice definitions."""

    form = TraitChoiceDefinitionAdminForm
    list_display = (
        "name",
        "trait",
        "target_kind",
        "semantic_effect_count",
        "min_choices",
        "max_choices",
        "is_required",
        "is_active",
    )
    search_fields = ("name", "description", "trait__name", "trait__slug")
    list_filter = ("trait__trait_type", "trait", "target_kind", "is_required", "is_active")
    ordering = ("trait__trait_type", "trait__name", "sort_order", "name")
    autocomplete_fields = (
        "trait", "allowed_attribute", "allowed_skill_category",
        "allowed_organization_types",
    )
    list_select_related = (
        "trait", "allowed_attribute", "allowed_skill_category",
    )
    readonly_fields = ("linked_semantic_effects",)
    inlines = (TraitChoiceEntityOptionInline,)
    fieldsets = (
        (
            "Choice Definition",
            {
                "fields": (
                    "trait",
                    "name",
                    "target_kind",
                    "additional_target_kinds",
                    "max_levels_by_target",
                    "description",
                    ("min_choices", "max_choices", "is_required"),
                    ("allowed_attribute", "allowed_skill_category", "allowed_skill_family"),
                    "allowed_skills",
                    "allowed_derived_stat",
                    "allowed_resource",
                    "allowed_proficiency_group",
                    "allowed_organization_types",
                    "uses_nobility_ranks",
                    ("sort_order", "is_active"),
                ),
            },
        ),
        (
            "Links",
            {
                "fields": ("linked_semantic_effects",),
                "description": "Shows trait semantic effects that explicitly point to this choice definition.",
            },
        ),
    )

    @admin.display(description="Linked Effects")
    def linked_semantic_effects(self, obj):
        """Show semantic effects that explicitly reference this trait choice definition."""
        if not obj or not obj.pk:
            return "-"
        effects = obj.semantic_effects.order_by("sort_order", "id")
        return ", ".join(
            f"{effect.target_domain}:{effect.target_key or '[choice-bound]'} [{effect.operator}]"
            for effect in effects
        ) or "None"

    @admin.display(description="Effects")
    def semantic_effect_count(self, obj):
        """Return how many semantic effects point to this trait choice definition."""
        return obj.semantic_effects.count()


class SpecializationSemanticEffectInlineForm(RuleSemanticEffectAdminForm):
    class Meta:
        model = SpecializationSemanticEffect
        fields = "__all__"

    def clean(self):
        cleaned_data = super().clean()
        definition = cleaned_data.get("target_choice_definition")
        if definition and cleaned_data.get("effect_area") == "choice_binding":
            if definition.target_kind != Technique.ChoiceTargetKind.TEXT:
                cleaned_data["target_domain"] = definition.target_kind
        return cleaned_data


class SpecializationSemanticEffectInline(admin.StackedInline):
    model = SpecializationSemanticEffect
    form = SpecializationSemanticEffectInlineForm
    extra = 0
    ordering = ("sort_order", "id")
    show_change_link = True
    filter_horizontal = (
        "condition_races", "condition_schools", "target_schools",
        "target_aspects", "target_skills",
    )
    autocomplete_fields = ("target_choice_definition",)
    fieldsets = RULE_SEMANTIC_EFFECT_FIELDSETS + (
        ("Auswahlbindung", {"fields": ("target_choice_definition",)}),
    )

    class Media:
        js = (
            "charsheet/js/rule_semantic_effect_admin_v2.js",
        )


class SpecializationChoiceDefinitionInline(
    SemanticTargetChoiceAdminMixin, admin.StackedInline,
):
    model = SpecializationChoiceDefinition
    extra = 0
    autocomplete_fields = ("allowed_skill_category",)


@admin.register(SpecializationChoiceDefinition)
class SpecializationChoiceDefinitionAdmin(
    SemanticTargetChoiceAdminMixin, admin.ModelAdmin,
):
    search_fields = ("name", "specialization__name")
    list_display = (
        "name",
        "specialization",
        "target_kind",
        "is_required",
        "unique_per_character",
    )
    autocomplete_fields = ("specialization", "allowed_skill_category")


class CharacterSpecializationChoiceInlineForm(forms.ModelForm):
    class Meta:
        model = CharacterSpecializationChoice
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance._defer_choice_limits = True


class CharacterSpecializationChoiceFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors) or not self.instance.specialization_id:
            return
        choices = [
            form.instance
            for form in self.forms
            if form.cleaned_data and not form.cleaned_data.get("DELETE")
        ]
        for (
            definition
        ) in self.instance.specialization.choice_definitions.filter(
            is_active=True
        ):
            selected = [
                choice
                for choice in choices
                if choice.definition_id == definition.pk
            ]
            minimum = definition.min_choices if definition.is_required else 0
            if not minimum <= len(selected) <= definition.max_choices:
                raise ValidationError(
                    f"{definition.name}: Bitte {minimum} bis "
                    f"{definition.max_choices} Ziele wählen."
                )
            seen = set()
            for choice in selected:
                target = tuple(
                    getattr(choice, name)
                    for name in (
                        "selected_skill_id",
                        "selected_character_skill_id",
                        "selected_skill_category_id",
                        "selected_item_id",
                        "selected_item_category",
                        "selected_specialization_id",
                        "selected_text",
                        "selected_content_type_id",
                        "selected_object_id",
                    )
                )
                if target in seen:
                    raise ValidationError(
                        f"{definition.name}: Ziel bereits gewählt."
                    )
                seen.add(target)
                if definition.unique_per_character:
                    fields = (
                        "selected_skill_id",
                        "selected_character_skill_id",
                        "selected_skill_category_id",
                        "selected_item_id",
                        "selected_item_category",
                        "selected_specialization_id",
                        "selected_text",
                        "selected_content_type_id",
                        "selected_object_id",
                    )
                    duplicates = CharacterSpecializationChoice.objects.filter(
                        definition=definition,
                        character_specialization__character_id=(
                            self.instance.character_id
                        ),
                        **dict(zip(fields, target)),
                    ).exclude(character_specialization_id=self.instance.pk)
                    if duplicates.exists():
                        raise ValidationError(
                            f"{definition.name}: Ziel bereits gewählt."
                        )


class CharacterSpecializationChoiceInline(admin.StackedInline):
    model = CharacterSpecializationChoice
    form = CharacterSpecializationChoiceInlineForm
    formset = CharacterSpecializationChoiceFormSet
    extra = 0
    autocomplete_fields = (
        "definition",
        "selected_skill",
        "selected_skill_category",
        "selected_item",
        "selected_specialization",
    )


@admin.register(Specialization)
class SpecializationAdmin(
    SourceAdminMixin, AutoSlugAdminMixin, admin.ModelAdmin,
):
    """Admin configuration for school-bound specializations."""

    list_display = ("name", "school", "school_type", "slug", "support_level", "is_active", "sort_order")
    search_fields = ("name", "slug", "school__name")
    list_filter = ("school", "support_level", "is_active")
    ordering = ("school", "sort_order", "name")
    inlines = (
        SpecializationChoiceDefinitionInline,
        SpecializationSemanticEffectInline,
    )
    autocomplete_fields = ("school",)
    list_select_related = ("school", "school__type")
    fieldsets = (
        (
            "Specialization",
            {
                "fields": (
                    ("school", "sort_order"),
                    ("name", "slug"),
                    "support_level",
                    "allow_multiple",
                    "is_active",
                    "description",
                ),
                "description": "Specializations are separate school-bound choices and are maintained independently from techniques.",
            },
        ),
    )

    @admin.display(ordering="school__type__name", description="School Type")
    def school_type(self, obj):
        """Return the linked school type for list display."""
        return obj.school.type


@admin.register(CharacterSpecialization)
class CharacterSpecializationAdmin(admin.ModelAdmin):
    """Admin configuration for character-owned school specializations."""

    list_display = ("character", "specialization", "specialization_school", "source_technique", "learned_at")
    inlines = (CharacterSpecializationChoiceInline,)
    search_fields = (
        "character__name",
        "specialization__name",
        "specialization__slug",
        "specialization__school__name",
        "source_technique__name",
    )
    list_filter = ("specialization__school__type", "specialization__school", "specialization__support_level")
    ordering = (
        "character",
        "specialization__school",
        "specialization__sort_order",
        "specialization__name",
    )
    autocomplete_fields = ("character", "specialization", "source_technique")
    list_select_related = (
        "character",
        "specialization",
        "specialization__school",
        "specialization__school__type",
        "source_technique",
    )

    @admin.display(ordering="specialization__school__name", description="School")
    def specialization_school(self, obj):
        """Return the linked specialization school for list display."""
        return obj.specialization.school


@admin.register(CharacterTechnique)
class CharacterTechniqueAdmin(admin.ModelAdmin):
    """Admin configuration for explicitly learned character techniques."""

    list_display = (
        "character",
        "technique",
        "technique_school",
        "technique_path",
        "technique_level",
        "specification_value",
        "learned_at",
    )
    search_fields = (
        "character__name",
        "technique__name",
        "technique__school__name",
        "technique__path__name",
        "technique__choice_group",
        "technique__selection_notes",
        "specification_value",
    )
    list_filter = (
        "technique__school__type",
        "technique__school",
        "technique__path",
        "technique__level",
        "technique__is_choice_placeholder",
        "technique__has_specification",
    )
    ordering = ("character", "technique__school", "technique__level", "technique__name")
    autocomplete_fields = ("character", "technique")
    list_select_related = ("character", "technique", "technique__school", "technique__school__type", "technique__path")

    @admin.display(ordering="technique__school__name", description="School")
    def technique_school(self, obj):
        """Return the technique's school for list display."""
        return obj.technique.school

    @admin.display(ordering="technique__path__name", description="Path")
    def technique_path(self, obj):
        """Return the linked school path if present."""
        return obj.technique.path or "-"

    @admin.display(ordering="technique__level", description="Level")
    def technique_level(self, obj):
        """Return the technique's minimum school level."""
        return obj.technique.level


@admin.register(RaceTechnique)
class RaceTechniqueAdmin(admin.ModelAdmin):
    """Admin configuration for race-technique assignments."""

    list_display = ("race", "technique", "technique_school", "technique_path", "technique_level")
    search_fields = ("race__name", "technique__name", "technique__school__name", "technique__path__name")
    list_filter = ("race", "technique__school__type", "technique__school", "technique__path", "technique__level")
    ordering = ("race__name", "technique__school__name", "technique__level", "technique__name")
    autocomplete_fields = ("race", "technique")
    list_select_related = ("race", "technique", "technique__school", "technique__school__type", "technique__path")

    @admin.display(ordering="technique__school__name", description="School")
    def technique_school(self, obj):
        """Return the linked technique school for list display."""
        return obj.technique.school

    @admin.display(ordering="technique__path__name", description="Path")
    def technique_path(self, obj):
        """Return the linked technique path if present."""
        return obj.technique.path or "-"

    @admin.display(ordering="technique__level", description="Level")
    def technique_level(self, obj):
        """Return the linked technique level."""
        return obj.technique.level


@admin.register(StartingItemGrant)
class StartingItemGrantAdmin(admin.ModelAdmin):
    """Admin configuration for source-based starter equipment."""

    list_display = (
        "source", "item", "item_type", "amount", "quality_preview",
        "equipped", "stored",
    )
    search_fields = (
        "race__name", "school__name", "technique__name", "trait__name",
        "divine_entity__name", "shaman_patron__name", "druid_cult__name",
        "item__name", "item__description",
    )
    list_filter = (
        "race", "school", "item__item_type", "quality", "item__size_class",
    )
    ordering = ("race__name", "item__item_type__slug", "item__name")
    autocomplete_fields = (
        "race", "school", "technique", "trait", "divine_entity",
        "shaman_patron", "druid_cult", "item",
    )
    list_select_related = autocomplete_fields

    @admin.display(ordering="item__item_type", description="Item Type")
    def item_type(self, obj):
        """Return the starter item's type for list display."""
        return obj.item.item_type

    @admin.display(ordering="quality", description="Quality")
    def quality_preview(self, obj):
        """Render starter quality, falling back to the item's default quality."""
        return _quality_badge(obj.quality or obj.item.default_quality)


@admin.register(CharacterTechniqueChoice)
class CharacterTechniqueChoiceAdmin(admin.ModelAdmin):
    """Admin configuration for persistent character technique choices."""

    list_display = (
        "character",
        "technique",
        "definition",
        "technique_school",
        "technique_level",
        "choice_target_kind",
        "technique_choice_context",
        "selected_target_value",
    )
    search_fields = (
        "character__name",
        "technique__name",
        "technique__school__name",
        "selected_skill__name",
        "selected_skill_category__name",
        "selected_item__name",
        "selected_specialization__name",
        "selected_text",
    )
    list_filter = (
        "technique__school__type",
        "technique__school",
        "technique__choice_target_kind",
        "definition__target_kind",
    )
    ordering = ("character", "technique__school", "technique__level", "technique__name")
    autocomplete_fields = (
        "character",
        "technique",
        "definition",
        "selected_skill",
        "selected_skill_category",
        "selected_item",
        "selected_specialization",
    )
    list_select_related = (
        "character",
        "technique",
        "technique__school",
        "technique__school__type",
        "definition",
        "selected_skill",
        "selected_skill_category",
        "selected_item",
        "selected_specialization",
    )
    fieldsets = (
        (
            "Technique",
            {
                "fields": (
                    ("character", "technique"),
                    "definition",
                    ("technique_level", "choice_target_kind"),
                    "technique_choice_context",
                )
            },
        ),
        (
            "Selected Target",
            {
                "fields": (
                    ("selected_skill"),
                    ("selected_skill_category", "selected_specialization"),
                    ("selected_item", "selected_item_category"),
                    "selected_text",
                    ("selected_content_type", "selected_object_id"),
                )
            },
        ),
    )

    readonly_fields = ("technique_level", "choice_target_kind", "technique_choice_context")

    def changelist_view(self, request, extra_context=None):
        """Drop stale legacy filter keys that reference removed family fields."""
        stale_keys = [key for key in request.GET.keys() if key.startswith("selected_skill_family")]
        if stale_keys:
            params = request.GET.copy()
            for key in stale_keys:
                params.pop(key, None)
            redirect_url = request.path
            query_string = params.urlencode()
            if query_string:
                redirect_url = f"{redirect_url}?{query_string}"
            return HttpResponseRedirect(redirect_url)
        return super().changelist_view(request, extra_context=extra_context)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """Limit technique selection to real choice techniques in the dedicated admin."""
        if db_field.name == "technique":
            kwargs["queryset"] = (
                Technique.objects.filter(
                    Q(choice_definitions__isnull=False)
                    | ~Q(choice_target_kind=Technique.ChoiceTargetKind.NONE),
                    school__isnull=False,
                )
                .select_related("school", "path")
                .distinct()
                .order_by("school__name", "level", "name")
            )
        formfield = super().formfield_for_foreignkey(db_field, request, **kwargs)
        return formfield

    @admin.display(ordering="technique__school__name", description="Source")
    def technique_school(self, obj):
        """Return the owning source of the selected technique."""
        return _technique_source_label(obj.technique, character=obj.character)

    @admin.display(ordering="technique__level", description="Level")
    def technique_level(self, obj):
        """Return the required school level of the selected technique."""
        return obj.technique.level

    @admin.display(ordering="technique__choice_target_kind", description="Target")
    def choice_target_kind(self, obj):
        """Return which persistent target kind the technique expects."""
        if obj.definition_id:
            return obj.definition.get_target_kind_display()
        return obj.technique.get_choice_target_kind_display()

    @admin.display(description="Choice Notes")
    def technique_choice_context(self, obj):
        """Return editor-facing guidance for persistent technique choices."""
        return _format_technique_choice_context(obj.technique)

    @admin.display(description="Selection")
    def selected_target_value(self, obj):
        """Render the stored target in readable form."""
        return obj.selected_target_display()


@admin.register(CharacterRaceChoice)
class CharacterRaceChoiceAdmin(admin.ModelAdmin):
    """Admin configuration for persistent character race choices."""

    list_display = (
        "character",
        "race_name",
        "definition",
        "choice_target_kind",
        "choice_context",
        "selected_target_value",
    )
    search_fields = (
        "character__name",
        "definition__name",
        "definition__race__name",
        "selected_skill__name",
        "selected_skill_category__name",
        "selected_item__name",
        "selected_specialization__name",
        "selected_text",
    )
    list_filter = (
        "definition__race",
        "definition__target_kind",
    )
    ordering = ("character", "definition__race__name", "definition__sort_order", "definition__name")
    autocomplete_fields = (
        "character",
        "definition",
        "selected_skill",
        "selected_skill_category",
        "selected_item",
        "selected_specialization",
    )
    list_select_related = (
        "character",
        "definition",
        "definition__race",
        "selected_skill",
        "selected_skill_category",
        "selected_item",
        "selected_specialization",
    )
    fieldsets = (
        (
            "Race",
            {
                "fields": (
                    ("character", "definition"),
                    "choice_target_kind",
                    "choice_context",
                )
            },
        ),
        (
            "Selected Target",
            {
                "fields": (
                    ("selected_skill",),
                    ("selected_skill_category", "selected_specialization"),
                    ("selected_item", "selected_item_category"),
                    "selected_text",
                    ("selected_content_type", "selected_object_id"),
                )
            },
        ),
    )
    readonly_fields = ("choice_target_kind", "choice_context")

    @admin.display(ordering="definition__race__name", description="Race")
    def race_name(self, obj):
        """Return the owning race of the selected definition."""
        return obj.definition.race.name

    @admin.display(ordering="definition__target_kind", description="Target")
    def choice_target_kind(self, obj):
        """Return which persistent target kind the race choice expects."""
        return obj.definition.get_target_kind_display()

    @admin.display(description="Choice Notes")
    def choice_context(self, obj):
        """Return editor-facing guidance for persistent race choices."""
        return obj.definition.description or obj.definition.name

    @admin.display(description="Selection")
    def selected_target_value(self, obj):
        """Render the stored race target in readable form."""
        return obj.selected_target_display()


@admin.register(CharacterTraitChoice)
class CharacterTraitChoiceAdmin(
    SemanticTargetChoiceAdminMixin, admin.ModelAdmin,
):
    """Admin configuration for persistent character trait choices."""

    list_display = (
        "owner_name",
        "trait_name",
        "definition",
        "choice_target_kind",
        "choice_context",
        "selected_target_value",
    )
    search_fields = (
        "character_trait__owner__name",
        "character_trait__trait__name",
        "definition__name",
        "selected_attribute__name",
        "selected_skill__name",
        "selected_skill_category__name",
        "selected_derived_stat",
        "selected_resource",
        "selected_proficiency_group",
        "selected_language__name",
        "selected_item__name",
        "selected_specialization__name",
        "selected_text",
    )
    list_filter = ("character_trait__trait", "definition__target_kind")
    ordering = ("character_trait__owner__name", "character_trait__trait__name", "definition__sort_order", "definition__name")
    autocomplete_fields = (
        "character_trait",
        "definition",
        "selected_attribute",
        "selected_skill",
        "selected_skill_category",
        "selected_language",
        "selected_item",
        "selected_specialization",
    )
    list_select_related = (
        "character_trait",
        "character_trait__owner",
        "character_trait__trait",
        "definition",
        "selected_attribute",
        "selected_skill",
        "selected_skill_category",
        "selected_item",
        "selected_specialization",
    )
    fieldsets = (
        (
            "Trait",
            {
                "fields": (
                    ("character_trait", "definition"),
                    "choice_target_kind",
                    "choice_context",
                )
            },
        ),
        (
            "Selected Target",
            {
                "fields": (
                    "selected_attribute",
                    ("selected_skill",),
                    ("selected_skill_category", "selected_specialization"),
                    "selected_derived_stat",
                    "selected_resource",
                    "selected_proficiency_group",
                    "selected_language",
                    ("selected_item", "selected_item_category"),
                    "selected_text",
                    ("selected_content_type", "selected_object_id"),
                    ("custom_organization_name", "custom_organization_size"),
                    "custom_organization_type",
                )
            },
        ),
    )
    readonly_fields = ("choice_target_kind", "choice_context")

    @admin.display(ordering="character_trait__owner__name", description="Character")
    def owner_name(self, obj):
        """Return the owning character name."""
        return obj.character_trait.owner.name

    @admin.display(ordering="character_trait__trait__name", description="Trait")
    def trait_name(self, obj):
        """Return the owning trait name."""
        return obj.character_trait.trait.name

    @admin.display(ordering="definition__target_kind", description="Target")
    def choice_target_kind(self, obj):
        """Return which persistent target kind the trait choice expects."""
        return obj.definition.get_target_kind_display()

    @admin.display(description="Choice Notes")
    def choice_context(self, obj):
        """Return editor-facing guidance for persistent trait choices."""
        return _format_trait_choice_context(obj.definition)

    @admin.display(description="Selection")
    def selected_target_value(self, obj):
        """Render the stored trait target in readable form."""
        return obj.selected_target_display()


@admin.register(TechniqueRequirement)
class TechniqueRequirementAdmin(admin.ModelAdmin):
    """Admin configuration for structured technique requirements."""

    list_display = ("technique", "requirement_kind", "requirement_value")
    search_fields = (
        "technique__name",
        "required_technique__name",
        "required_path__name",
        "required_skill__name",
        "required_trait__name",
    )
    list_filter = ("technique__school__type", "technique__school")
    ordering = ("technique__school", "technique__level", "technique__name")
    autocomplete_fields = ("technique", "required_technique", "required_path", "required_skill", "required_trait")
    list_select_related = (
        "technique",
        "technique__school",
        "technique__school__type",
        "required_technique",
        "required_path",
        "required_skill",
        "required_trait",
    )

    @admin.display(description="Requirement Type")
    def requirement_kind(self, obj):
        """Render the active requirement type for quick scanning."""
        if obj.minimum_school_level is not None:
            return "School Level"
        if obj.required_technique_id:
            return "Technique"
        if obj.required_path_id:
            return "School Path"
        if obj.required_skill_id:
            return "Skill"
        if obj.required_trait_id:
            return "Trait"
        return "-"

    @admin.display(description="Requirement Value")
    def requirement_value(self, obj):
        """Render the linked requirement payload compactly."""
        if obj.minimum_school_level is not None:
            return obj.minimum_school_level
        if obj.required_technique_id:
            return obj.required_technique
        if obj.required_path_id:
            return obj.required_path
        if obj.required_skill_id:
            return f"{obj.required_skill} {obj.required_skill_level}+"
        if obj.required_trait_id:
            return f"{obj.required_trait} {obj.required_trait_level}+"
        return "-"


@admin.register(Lesson)
class LessonAdmin(SourceAdminMixin, AutoSlugAdminMixin, admin.ModelAdmin):
    form = LessonAdminForm
    list_display = (
        "name",
        "slug",
        "activation_type",
        "purchase_cost",
        "cost_preview",
        "requirement_preview",
    )
    search_fields = (
        "name", "slug", "description", "source_references__source__name",
        "requirements__required_school__name",
        "requirements__required_technique__name",
    )
    list_filter = (
        "requirements__requirement_type",
        "activation_type",
        "purchase_cost")
    ordering = ("name", "id")
    readonly_fields = ("cost_preview", "requirement_preview")
    inlines = (LessonRequirementInline, LessonCostInline)
    fieldsets = (
        (
            "Lektion",
            {
                "fields": (
                    ("name", "slug"),
                    ("activation_type", "purchase_cost"),
                    "description",
                    "fluff_quote",
                    "fluff_quote_speaker",
                )
            },
        ),
        (
            "Regelvorschau",
            {"fields": ("cost_preview", "requirement_preview")},
        ),
    )

    def get_urls(self):
        custom_urls = [
            path(
                "organizations/",
                self.admin_site.admin_view(self.organizations_view),
                name="charsheet_lesson_organizations",
            ),
            path(
                "specialisations/",
                self.admin_site.admin_view(self.specialisations_view),
                name="charsheet_lesson_specialisations",
            ),
            path(
                "techniques/",
                self.admin_site.admin_view(self.techniques_view),
                name="charsheet_lesson_techniques",
            ),
            path(
                "trait-specifications/",
                self.admin_site.admin_view(self.trait_specifications_view),
                name="charsheet_lesson_trait_specifications",
            ),
        ]
        return custom_urls + super().get_urls()

    def organizations_view(self, request):
        try:
            type_id = int(request.GET.get("organization_type") or 0)
        except (TypeError, ValueError):
            type_id = 0
        rows = Organization.objects.filter(organization_type_id=type_id)
        return JsonResponse({
            "results": [
                {"id": row.pk, "label": row.name} for row in rows
            ],
        })

    def techniques_view(self, request):
        try:
            school_id = int(request.GET.get("school") or 0)
        except (TypeError, ValueError):
            school_id = 0
        techniques = Technique.objects.none()
        if school_id > 0:
            techniques = Technique.objects.filter(school_id=school_id).filter(
                Q(school__type__slug__in=(SCHOOL_COMBAT, "school_combat"))
                | Q(school__type__name__iexact="Kampfschule")
            ).select_related("school").order_by(
                "level",
                "name",
            )
        return JsonResponse(
            {
                "results": [
                    {"id": technique.id, "label": _lesson_technique_label(technique)}
                    for technique in techniques
                ]
            }
        )

    def specialisations_view(self, request):
        try:
            school_id = int(request.GET.get("school") or 0)
        except (TypeError, ValueError):
            school_id = 0
        rows = Specialization.objects.filter(school_id=school_id).filter(
            Q(school__type__slug__in=(SCHOOL_COMBAT, "school_combat"))
            | Q(school__type__name__iexact="Kampfschule")
        ).order_by("name")
        return JsonResponse(
            {"results": [{"id": row.pk, "label": row.name} for row in rows]})

    def trait_specifications_view(self, request):
        try:
            trait_id = int(request.GET.get("trait") or 0)
        except (TypeError, ValueError):
            trait_id = 0
        rows = TraitSpecificationOption.objects.filter(
            trait_id=trait_id
        ).order_by("sort_order", "name", "id")
        return JsonResponse(
            {"results": [{"id": row.pk, "label": row.name} for row in rows]}
        )

    def get_queryset(self, request):
        from charsheet.lesson_rules import lesson_queryset

        return lesson_queryset()

    @admin.display(description="Kosten")
    def cost_preview(self, obj):
        if not obj or not obj.pk:
            return "-"
        from charsheet.lesson_rules import LessonRuleError, format_lesson_costs

        try:
            return format_lesson_costs(obj)
        except LessonRuleError as exc:
            return f"Ungültig: {exc}"

    @admin.display(description="Voraussetzungen")
    def requirement_preview(self, obj):
        if not obj or not obj.pk:
            return "-"
        from charsheet.lesson_rules import format_lesson_requirements

        return format_lesson_requirements(obj)


@admin.register(CharacterLesson)
class CharacterLessonAdmin(admin.ModelAdmin):
    list_display = ("character", "lesson", "acquisition_type", "paid_ep", "learned_at")
    search_fields = ("character__name", "lesson__name", "lesson__slug")
    list_filter = ("acquisition_type",)
    ordering = ("character__name", "lesson__name")
    autocomplete_fields = ("character", "lesson")
    list_select_related = ("character", "lesson")


@admin.register(TechniqueExclusion)
class TechniqueExclusionAdmin(admin.ModelAdmin):
    """Admin configuration for mutually exclusive techniques."""

    list_display = ("technique", "technique_school", "excluded_technique", "excluded_school")
    search_fields = (
        "technique__name",
        "technique__school__name",
        "excluded_technique__name",
        "excluded_technique__school__name",
    )
    list_filter = ("technique__school__type", "technique__school", "excluded_technique__school")
    ordering = ("technique__school", "technique__name", "excluded_technique__name")
    autocomplete_fields = ("technique", "excluded_technique")
    list_select_related = (
        "technique",
        "technique__school",
        "technique__school__type",
        "excluded_technique",
        "excluded_technique__school",
    )

    @admin.display(ordering="technique__school__name", description="Technique School")
    def technique_school(self, obj):
        """Return the source technique school for list display."""
        return obj.technique.school

    @admin.display(ordering="excluded_technique__school__name", description="Excluded School")
    def excluded_school(self, obj):
        """Return the excluded technique school for list display."""
        return obj.excluded_technique.school


@admin.register(TraitExclusion)
class TraitExclusionAdmin(admin.ModelAdmin):
    """Admin configuration for mutually exclusive traits."""

    list_display = ("trait", "trait_type", "excluded_trait")
    search_fields = ("trait__name", "trait__slug", "excluded_trait__name", "excluded_trait__slug")
    list_filter = ("trait__trait_type",)
    ordering = ("trait__trait_type", "trait__name", "excluded_trait__name")
    autocomplete_fields = ("trait", "excluded_trait")
    list_select_related = ("trait", "excluded_trait")

    @admin.display(ordering="trait__trait_type", description="Trait Type")
    def trait_type(self, obj):
        """Return the source trait type for list display."""
        return obj.trait.trait_type


@admin.register(DamageSource)
class DamageSourceAdmin(AutoSlugAdminMixin, admin.ModelAdmin):
    """Admin configuration for weapon damage source definitions."""
    list_display = ("name", "short_name", "slug")
    search_fields = ("name", "short_name", "slug")
    ordering = ("name",)
    inlines = (WeaponStatsByDamageSourceInline,)


@admin.register(WeaponFlag)
class WeaponFlagAdmin(admin.ModelAdmin):
    """Admin configuration for reusable weapon flag definitions."""

    list_display = ("key", "label")
    search_fields = ("key",)
    ordering = ("key",)

    @admin.display(ordering="key", description="Label")
    def label(self, obj):
        """Return the translated flag label for quick scanning."""
        return obj.get_key_display()


@admin.register(Rune)
class RuneAdmin(SourceAdminMixin, AutoSlugAdminMixin, admin.ModelAdmin):
    """Admin configuration for reusable rune definitions."""

    list_display = ("name", "slug", "short_description", "is_level_scaled", "allow_multiple")
    search_fields = ("name", "slug", "short_description", "description", "image")
    list_filter = ("is_level_scaled", "allow_multiple")
    ordering = ("name",)
    inlines = (RuneSemanticEffectInline,)

    def get_form(self, request, obj=None, change=False, **kwargs):
        """Render the short description as a larger textarea in the admin form."""
        form = super().get_form(request, obj=obj, change=change, **kwargs)
        short_description_field = form.base_fields.get("short_description")
        if short_description_field is not None:
            short_description_field.widget = forms.Textarea(
                attrs={
                    "rows": 4,
                    "cols": 80,
                }
            )
        return form


@admin.register(WeaponStats)
class WeaponStatsAdmin(admin.ModelAdmin):
    """Admin configuration for weapon stat records."""

    form = WeaponStatsAdminForm
    list_display = (
        "item",
        "item_quality",
        "base_damage",
        "quality_damage",
        "two_handed_damage",
        "wield_mode",
        "maneuver_attribute_mode",
        "damage_source",
        "skill_summary",
        "damage_type",
        "flag_summary",
        "min_st_summary",
        "range_summary",
        "size_class",
    )
    search_fields = (
        "item__name",
        "weapon_type__name",
        "weapon_type__slug",
        "damage_source__name",
        "flags__key",
        "skills__name",
        "skills__slug"
        )
    list_filter = (
        "weapon_type",
        "wield_mode",
        "damage_source",
        "damage_type",
        "flags",
        "range_strength_multiplier",
        "item__default_quality",
        "item__size_class"
        )
    ordering = ("item__name",)
    autocomplete_fields = ("item", "weapon_type", "damage_source")
    list_select_related = ("item", "weapon_type", "damage_source")
    filter_horizontal = ("flags", "skills")
    fields = (
        "item",
        ("min_st_1h", "min_st_2h"),
        ("min_ge_1h", "min_ge_2h"),
        "wield_mode",
        "weapon_type",
        "exclude_strength_modifier",
        "maneuver_attribute_mode",
        "damage_source",
        "skills",
        ("damage_dice_amount", "damage_dice_faces", "damage_flat_operator", "damage_flat_bonus", "damage_type"),
        ("h2_dice_amount", "h2_dice_faces", "h2_flat_operator", "h2_flat_bonus", "h2_damage_type"),
        ("range_short", "range_medium", "range_long", "reload_time", "shot_count"),
        "flags",
    )

    class Media:
        css = {"all": ("charsheet/css/weapon_stats_admin_v2.css",)}
        js = ("charsheet/js/weapon_stats_inline_admin.js",)

    @admin.display(ordering="item__default_quality", description="Item Quality")
    def item_quality(self, obj):
        """Render linked item default quality with RPG color coding."""
        return _quality_badge(obj.item.default_quality)

    @admin.display(description="Base Damage")
    def base_damage(self, obj):
        """Render raw one-handed damage without quality modifiers."""
        return obj.damage

    @admin.display(description="Damage (Quality)")
    def quality_damage(self, obj):
        """Render quality-adjusted one-handed damage through ItemEngine."""
        return ItemEngine(obj.item).get_one_handed_damage_label()

    @admin.display(description="Flags")
    def flag_summary(self, obj):
        """Render assigned weapon flags compactly for list display."""
        return ", ".join(obj.flags.order_by("key").values_list("key", flat=True)) or "-"

    @admin.display(description="Skills")
    def skill_summary(self, obj):
        """Render assigned weapon skills compactly for list display."""
        return ", ".join(obj.skills.order_by("name").values_list("name", flat=True)) or "-"

    @admin.display(description="Min-St")
    def min_st_summary(self, obj):
        """Render effective one-handed and two-handed minimum strength."""
        one_handed = obj.effective_min_st(ONE_HANDED)
        two_handed = obj.effective_min_st(TWO_HANDED)
        ge_one_handed = obj.effective_min_ge(ONE_HANDED)
        ge_two_handed = obj.effective_min_ge(TWO_HANDED)
        st_label = str(one_handed) if one_handed == two_handed else f"1H {one_handed} / 2H {two_handed}"
        if ge_one_handed is None and ge_two_handed is None:
            return st_label
        ge_label = (
            str(ge_one_handed)
            if ge_one_handed == ge_two_handed
            else f"1H {ge_one_handed or '-'} / 2H {ge_two_handed or '-'}"
        )
        return f"ST {st_label} | GE {ge_label}"

    @admin.display(description="Range")
    def range_summary(self, obj):
        """Render short/medium/long range values."""
        return obj.range_label or "-"


@admin.register(RangedWeaponStats)
class RangedWeaponStatsAdmin(admin.ModelAdmin):
    """Admin configuration for ranged weapon stat records."""

    list_display = (
        "item",
        "damage",
        "range_summary",
        "reload_time",
        "shots",
        "minimum_strength",
        "weapon_type",
        "maneuver_attribute_mode",
        "skill_summary",
        "flag_summary",
        "damage_type",
    )
    search_fields = ("item__name", "weapon_type__name", "weapon_type__slug", "flags__key", "skills__name", "skills__slug")
    list_filter = ("weapon_type", "maneuver_attribute_mode", "damage_type", "flags", "range_strength_multiplier", "item__default_quality")
    ordering = ("item__name",)
    autocomplete_fields = ("item", "weapon_type")
    list_select_related = ("item", "weapon_type")
    filter_horizontal = ("flags", "skills")
    fields = (
        "item",
        "minimum_strength",
        "weapon_type",
        "maneuver_attribute_mode",
        "skills",
        "damage_label",
        ("damage_dice_amount", "damage_dice_faces", "damage_flat_operator", "damage_flat_bonus", "damage_type"),
        ("range_short", "range_medium", "range_long", "range_strength_multiplier"),
        ("reload_time", "shots"),
        "flags",
    )

    @admin.display(description="Range")
    def range_summary(self, obj):
        """Render short/medium/long range values."""
        return obj.range_label or "-"

    @admin.display(description="Skills")
    def skill_summary(self, obj):
        """Render assigned ranged weapon skills compactly for list display."""
        return ", ".join(obj.skills.order_by("name").values_list("name", flat=True)) or "-"

    @admin.display(description="Flags")
    def flag_summary(self, obj):
        """Render assigned ranged weapon flags compactly for list display."""
        return ", ".join(obj.flags.order_by("key").values_list("key", flat=True)) or "-"


@admin.register(WeaponType)
class WeaponTypeAdmin(SourceAdminMixin, AutoSlugAdminMixin, admin.ModelAdmin):
    """Admin configuration for rule-level weapon types."""

    list_display = ("name", "slug", "sort_order")
    search_fields = ("name", "slug")
    ordering = ("sort_order", "name")


@admin.register(Trait)
class TraitAdmin(SourceAdminMixin, AutoSlugAdminMixin, admin.ModelAdmin):
    """Admin configuration for traits and their level boundaries."""
    filter_horizontal = ("allowed_races",)
    list_display = (
        "name",
        "slug",
        "trait_type",
        "min_level",
        "max_level",
        "has_specification",
        "trait_cost_display",
        "rule_support_level",
    )
    search_fields = ("name", "slug")
    list_filter = ("trait_type", "has_specification", "allowed_gender")
    ordering = ("trait_type", "name")
    inlines = (
        TraitSpecificationOptionInline,
        TraitExclusionInline,
        TraitExcludedByInline,
        TraitChoiceDefinitionInline,
        TraitSemanticEffectInline,
        CreatureCardTraitBindingInline,
        TraitCharacterInline,
    )
    readonly_fields = ("rule_support_level", "semantic_modifier_preview", "semantic_editing_path", "build_rule_preview")
    fieldsets = (
        (
            "Trait",
            {
                "fields": (
                    ("name", "slug"),
                    ("trait_type", "points_per_level"),
                    "has_specification",
                    "repeatable",
                    "allow_repeated_choice_targets",
                    "allowed_races",
                    "allowed_gender",
                    "name_display_mode",
                    "points_by_level",
                    ("min_level", "max_level"),
                    "description",
                )
            },
        ),
        (
            "Central Rule Layer",
            {
                "fields": ("rule_support_level", "semantic_modifier_preview", "semantic_editing_path", "build_rule_preview"),
                "description": (
                    "Traits are no longer treated as pure +X/-Y containers. "
                    "Semantic effects, flags, capabilities, social markers, trait-bound choices, and build rules are surfaced here. "
                    "Legacy modifier rows are not edited on traits anymore; "
                    "maintain new-system effects in the Choice Definitions and Semantic Effects inlines."
                ),
            },
        ),
    )

    @admin.display(description="Rule Support")
    def rule_support_level(self, obj):
        """Show whether the trait already has semantic central-engine support."""
        if not obj:
            return "-"
        return "Semantic + Data" if build_trait_semantic_modifiers(trait_slug=obj.slug, level=max(1, obj.min_level)) else "Data / Legacy"

    @admin.display(description="Costs")
    def trait_cost_display(self, obj):
        """Show linear or explicit per-level trait costs."""
        return obj.cost_display()

    @admin.display(description="Semantic Effects")
    def semantic_modifier_preview(self, obj):
        """Preview semantic central-engine effects for the trait definition."""
        return _trait_semantic_preview(obj, level=getattr(obj, "min_level", 1))

    @admin.display(description="Editing Path")
    def semantic_editing_path(self, obj):
        """Show where semantic trait effects are maintained in the new system."""
        return _trait_semantic_editing_path(obj)

    @admin.display(description="Build Rules")
    def build_rule_preview(self, obj):
        """Show the current build/creation interpretation of the trait."""
        return _trait_build_rule_preview(obj)


class CharacterTraitAdminForm(forms.ModelForm):
    class Meta:
        model = CharacterTrait
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        trait_id = (
            self.data.get("trait")
            if self.is_bound
            else self.initial.get("trait", self.instance.trait_id)
        )
        try:
            trait_id = int(trait_id or 0)
        except (TypeError, ValueError):
            trait_id = 0
        options = TraitSpecificationOption.objects.filter(
            trait_id=trait_id
        ).order_by("sort_order", "name", "id")
        self.fields["specification_option"].queryset = options
        option_widget = self.fields["specification_option"].widget
        option_widget = getattr(option_widget, "widget", option_widget)
        option_widget.attrs["data-options-url"] = reverse(
            "admin:charsheet_charactertrait_specifications"
        )
        if options.exists():
            self.fields["specification"].disabled = True
            self.fields["specification"].help_text = (
                "Wird automatisch aus der gewählten Option gespiegelt."
            )


@admin.register(CharacterTrait)
class CharacterTraitAdmin(admin.ModelAdmin):
    """Admin configuration for character-owned trait levels."""
    form = CharacterTraitAdminForm
    list_display = ("owner", "trait", "trait_type", "trait_level", "specification", "rule_support_level")
    list_filter = ("trait__trait_type", "trait__has_specification")
    search_fields = ("owner__name", "trait__name", "trait__slug", "specification")
    autocomplete_fields = ("owner", "trait")
    list_select_related = ("owner", "trait")
    readonly_fields = (
        "trait_type",
        "rule_support_level",
        "trait_semantic_effects",
        "trait_semantic_editing_path",
        "trait_build_rule_preview",
    )
    fields = (
        "owner",
        "trait",
        "trait_level",
        "specification_option",
        "specification",
        "trait_type",
        "rule_support_level",
        "trait_semantic_effects",
        "trait_semantic_editing_path",
        "trait_build_rule_preview",
    )

    class Media:
        js = ("charsheet/js/character_trait_specifications.js",)

    def get_urls(self):
        custom_urls = [
            path(
                "specifications/",
                self.admin_site.admin_view(self.specifications_view),
                name="charsheet_charactertrait_specifications",
            ),
        ]
        return custom_urls + super().get_urls()

    def specifications_view(self, request):
        try:
            trait_id = int(request.GET.get("trait") or 0)
        except (TypeError, ValueError):
            trait_id = 0
        rows = TraitSpecificationOption.objects.filter(
            trait_id=trait_id
        ).order_by("sort_order", "name", "id")
        return JsonResponse(
            {"results": [{"id": row.pk, "label": row.name} for row in rows]}
        )

    @admin.display(ordering="trait__trait_type", description="Trait Type")
    def trait_type(self, obj):
        """Return trait category for list display and sorting."""
        return obj.trait.trait_type

    @admin.display(description="Rule Support")
    def rule_support_level(self, obj):
        """Show whether the owned trait already has semantic central-engine support."""
        return (
            "Semantic + Data"
            if build_trait_semantic_modifiers(
                trait_slug=obj.trait.slug,
                level=max(1, obj.trait_level),
            )
            else "Data / Legacy"
        )

    @admin.display(description="Central Effects")
    def trait_semantic_effects(self, obj):
        """Preview semantic central-engine effects for the owned trait level."""
        return _trait_semantic_preview(obj.trait, level=obj.trait_level)

    @admin.display(description="Editing Path")
    def trait_semantic_editing_path(self, obj):
        """Show where semantic trait effects are maintained in the new system."""
        return _trait_semantic_editing_path(obj.trait)

    @admin.display(description="Build Rules")
    def trait_build_rule_preview(self, obj):
        """Show the current build/creation interpretation of the owned trait."""
        return _trait_build_rule_preview(obj.trait)


@admin.register(Language)
class LanguageAdmin(SourceAdminMixin, AutoSlugAdminMixin, admin.ModelAdmin):
    """Admin configuration for language definitions."""
    list_display = ("name", "slug", "language_type", "max_level")
    list_filter = ("language_type",)
    search_fields = ("name", "slug")
    ordering = ("name",)
    inlines = (LanguageCharacterInline,)


class CountryAdminForm(forms.ModelForm):
    """Validate the default language against the submitted spoken languages."""

    class Meta:
        model = Country
        fields = "__all__"

    def clean(self):
        cleaned_data = super().clean()
        spoken_languages = cleaned_data.get("spoken_languages")
        self.instance._pending_spoken_language_ids = {
            language.pk for language in spoken_languages or ()
        }
        return cleaned_data


@admin.register(Country)
class CountryAdmin(SourceAdminMixin, admin.ModelAdmin):
    """Admin configuration for countries and their language assignments."""

    form = CountryAdminForm
    list_display = ("name", "default_native_language", "nobility_rank_system")
    search_fields = ("name", "description")
    ordering = ("name",)
    autocomplete_fields = ("default_native_language", "nobility_rank_system")
    filter_horizontal = ("spoken_languages",)


@admin.register(CharacterLanguage)
class CharacterLanguageAdmin(admin.ModelAdmin):
    """Admin configuration for character language proficiency entries."""
    list_display = ("owner", "language", "levels", "can_write", "is_mother_tongue")
    search_fields = ("owner__name", "language__name", "language__slug")
    list_filter = ("can_write", "is_mother_tongue", "language")
    ordering = ("owner", "language")
    autocomplete_fields = ("owner", "language")
    list_select_related = ("owner", "language")


class DivineEntitySemanticEffectInlineForm(RuleSemanticEffectAdminForm):
    class Meta:
        model = DivineEntitySemanticEffect
        fields = "__all__"


class DivineEntitySemanticEffectInline(SchoolSemanticEffectInline):
    model = DivineEntitySemanticEffect
    form = DivineEntitySemanticEffectInlineForm


class DivineEntityAspectInline(admin.TabularInline):
    model = DivineEntityAspect
    extra = 0
    autocomplete_fields = ("aspect",)
    fields = ("aspect", "is_starting_aspect")


class DruidCultAspectInline(admin.TabularInline):
    model = DruidCultAspect
    extra = 0
    autocomplete_fields = ("aspect",)
    fields = ("aspect", "is_starting_aspect")


class CharacterBindingAspectInline(admin.TabularInline):
    model = CharacterAspect
    fk_name = "source_binding"
    extra = 0
    fields = ("aspect", "level", "source_entity", "source_school", "tracks_school_level", "is_bonus_aspect")
    autocomplete_fields = ("aspect", "source_entity", "source_school")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("aspect", "source_entity", "source_school")


class CharacterDivineEntityAdminForm(forms.ModelForm):
    class Meta:
        model = CharacterDivineEntity
        fields = "__all__"

    def clean_core_aspects(self):
        core_aspects = self.cleaned_data.get("core_aspects")
        entity = self.cleaned_data.get("entity")
        if entity is None or core_aspects is None:
            return core_aspects

        selected_count = core_aspects.count()
        if entity.aspect_selection_mode == DivineEntity.AspectSelectionMode.FIXED and selected_count:
            raise forms.ValidationError("Diese Entitaet nutzt feste Aspekte; bitte keine Kernaspekte am Charakter waehlen.")

        allowed_count = int(entity.starting_aspect_count or 0)
        if allowed_count > 0 and selected_count > allowed_count:
            raise forms.ValidationError(f"Diese Bindung erlaubt maximal {allowed_count} Kernaspekte.")

        if entity.aspect_selection_mode == DivineEntity.AspectSelectionMode.CHOOSE_FROM_ENTITY:
            allowed_ids = set(entity.aspects.values_list("aspect_id", flat=True))
            invalid = [aspect.name for aspect in core_aspects if aspect.id not in allowed_ids]
            if invalid:
                raise forms.ValidationError("Nicht erlaubte Aspekte: " + ", ".join(sorted(invalid)))

        return core_aspects


class CharacterDruidCultAdminForm(forms.ModelForm):
    class Meta:
        model = CharacterDruidCult
        fields = "__all__"

    def clean_core_aspects(self):
        core_aspects = self.cleaned_data.get("core_aspects")
        cult = self.cleaned_data.get("cult")
        if cult is None or core_aspects is None:
            return core_aspects

        selected_count = core_aspects.count()
        if cult.aspect_selection_mode == DivineEntity.AspectSelectionMode.FIXED and selected_count:
            raise forms.ValidationError("Dieser Druidenzirkel nutzt feste Aspekte; bitte keine Kernaspekte am Charakter waehlen.")

        allowed_count = int(cult.starting_aspect_count or 0)
        if allowed_count > 0 and selected_count > allowed_count:
            raise forms.ValidationError(f"Diese Bindung erlaubt maximal {allowed_count} Kernaspekte.")

        if cult.aspect_selection_mode == DivineEntity.AspectSelectionMode.CHOOSE_FROM_ENTITY:
            allowed_ids = set(cult.aspects.values_list("aspect_id", flat=True))
            invalid = [aspect.name for aspect in core_aspects if aspect.id not in allowed_ids]
            if invalid:
                raise forms.ValidationError("Nicht erlaubte Aspekte: " + ", ".join(sorted(invalid)))

        return core_aspects


class CharacterShamanPatronAdminForm(forms.ModelForm):
    class Meta:
        model = CharacterShamanPatron
        fields = "__all__"

    def clean_core_aspects(self):
        core_aspects = self.cleaned_data.get("core_aspects")
        patron = self.cleaned_data.get("patron")
        if patron is None or core_aspects is None:
            return core_aspects

        selected_count = core_aspects.count()
        if patron.aspect_selection_mode == DivineEntity.AspectSelectionMode.FIXED and selected_count:
            raise forms.ValidationError(
                "Dieses Totem oder dieser Ahnengeist nutzt feste Aspekte; bitte keine Kernaspekte am Charakter wählen."
                )

        allowed_count = int(patron.starting_aspect_count or 0)
        if allowed_count > 0 and selected_count > allowed_count:
            raise forms.ValidationError(f"Diese Bindung erlaubt maximal {allowed_count} Kernaspekte.")

        if patron.aspect_selection_mode == DivineEntity.AspectSelectionMode.CHOOSE_FROM_ENTITY:
            allowed_ids = set(patron.aspects.values_list("id", flat=True))
            invalid = [aspect.name for aspect in core_aspects if aspect.id not in allowed_ids]
            if invalid:
                raise forms.ValidationError("Nicht erlaubte Aspekte: " + ", ".join(sorted(invalid)))

        return core_aspects


@admin.register(Aspect)
class AspectAdmin(SourceAdminMixin, AutoSlugAdminMixin, admin.ModelAdmin):
    list_display = (
        "name",
        "slug",
        "opposite",
        "has_aspect_image",
    )
    search_fields = ("name", "slug")
    list_filter = ("opposite",)
    ordering = ("name",)
    autocomplete_fields = ("opposite",)
    list_select_related = ("opposite",)
    readonly_fields = ("aspect_image_preview",)

    fieldsets = (
        (None, {
            "fields": (
                "name",
                "slug",
                "opposite",
            )
        }),
        ("Beschreibung", {
            "fields": (
                "description",
            )
        }),
        ("Symbol", {
            "fields": (
                "aspect_image",
                "aspect_image_preview",
            )
        }),
    )

    @admin.display(description="Symbol")
    def has_aspect_image(self, obj):
        return bool(obj.aspect_image)

    @admin.display(description="Symbolvorschau")
    def aspect_image_preview(self, obj):
        if obj is None or not obj.aspect_image:
            return format_html('<span style="color:#666;">{}</span>', "-")

        return format_html(
            '<img src="{}" alt="{}" style="max-width:96px; max-height:96px;'
            + 'border-radius:8px; border:1px solid #ccc; background:#fff; padding:4px;" />',
            obj.aspect_image.url,
            obj.name,
        )


@admin.register(Spell)
class SpellAdmin(SourceAdminMixin, AutoSlugAdminMixin, admin.ModelAdmin):
    form = SpellAdminForm
    list_display = ("name", "spell_owner", "spell_family", "grade", "panel_badge_label", "spell_attribute", "is_base_spell", "kp_cost")
    search_fields = ("name", "slug")
    list_filter = ("school", "aspect", "grade", "is_base_spell", "is_divine_extra", "spell_attribute")
    ordering = ("school__name", "aspect__name", "grade", "name")
    autocomplete_fields = ("aspect", "spell_attribute", "divine_entities")
    list_select_related = ("school", "school__type", "aspect", "spell_attribute")
    exclude = ("attribute",)
    fieldsets = (
        (
            "Quelle",
            {
                "fields": (
                    ("school", "aspect", "is_base_spell"),
                    ("is_divine_extra", "divine_entities"),
                ),
            },
        ),
        (
            "Zauberdaten",
            {
                "fields": (
                    ("name", "slug", "panel_badge_label"),
                    ("spell_attribute", "grade", "grade_adds_level"),
                    ("mw", "grade_adds_school_level", "resistance_value"),
                    ("kp_cost", "kp_cost_label", "ep_cost", "ep_cost_label"),
                    ("personal_fame_rank_cost",),
                    ("extra_cost_type", "extra_cost_value"),
                    ("cast_time_number", "cast_time_unit"),
                    ("cast_time2_number", "cast_time2_unit"),
                    ("range_number", "range_unit", "range_per_grade", "range_text"),
                    (
                        "duration_number",
                        "duration_unit",
                        "duration_per_grade",
                        "duration_text",
                    ),
                    ("duration2_number", "duration2_unit", "duration2_per_grade", "duration2_text"),
                    "description",
                ),
            },
        ),
    )

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "school":
            kwargs["queryset"] = db_field.related_model.objects.filter(
                type__slug="arcane"
            ).select_related("type")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    @admin.display(description="Quelle")
    def spell_owner(self, obj):
        return obj.school or obj.aspect

    @admin.display(description="Zauberart")
    def spell_family(self, obj):
        if obj.school_id:
            return "Arkane Schule"
        if obj.aspect_id:
            return "Aspekt"
        return "-"


@admin.register(DivineEntityType)
class DivineEntityMetadataAdmin(AutoSlugAdminMixin, admin.ModelAdmin):
    list_display = ("name", "slug")
    search_fields = ("name", "slug")


@admin.register(Pantheon)
class PantheonAdmin(SourceAdminMixin, DivineEntityMetadataAdmin):
    pass


@admin.register(DivineEntity)
class DivineEntityAdmin(
    SourceAdminMixin, AutoSlugAdminMixin, admin.ModelAdmin,
):
    list_display = (
        "name",
        "entity_type",
        "pantheon",
        "aspect_selection_mode",
        "starting_aspect_count",
        "fixed_aspect_count",
        "is_customizable",
        "has_symbol_image",
        "has_god_image",
        "grants_arcane_spell_choice_per_level",
    )
    search_fields = ("name", "slug", "card_name", "pantheon__name")
    list_filter = (
        "aspect_selection_mode",
        "is_customizable",
        "entity_type",
        "pantheon",
        "grants_arcane_spell_choice_per_level",
    )
    ordering = ("name",)
    autocomplete_fields = ("entity_type", "pantheon", "school")
    list_select_related = ("entity_type", "pantheon")
    inlines = (DivineEntityAspectInline, DivineEntitySemanticEffectInline)
    radio_fields = {"grammatical_gender": admin.VERTICAL}
    readonly_fields = ("symbol_image_preview", "god_image_preview")

    fieldsets = (
        (None, {
            "fields": (
                "name",
                "slug",
                "entity_type",
                "grammatical_gender",
                "aspect_selection_mode",
                "starting_aspect_count",
                "is_customizable",
            )
        }),
        ("Beschreibung", {
            "fields": (
                "divine_function",
                "vow",
                "description",
                "goals",
                "allies_and_enemies",
                "worshippers",
                "doctrines",
                "granted_abilities",
            )
        }),
        ("Regeloptionen", {
            "fields": (
                "school",
                "grants_arcane_spell_choice_per_level",
            )
        }),
        ("Symbol", {
            "fields": (
                "symbol_image",
                "symbol_image_preview",
            )
        }),
        ("Goetterkarte", {
            "fields": (
                "card_name",
                "pantheon",
                "god_image",
                "god_image_preview",
                "g_ability",
                "fluff",
            )
        }),
    )

    @admin.display(description="Fixe Aspekte")
    def fixed_aspect_count(self, obj):
        return obj.aspects.filter(is_starting_aspect=True).count()

    @admin.display(description="Symbol")
    def has_symbol_image(self, obj):
        return bool(obj.symbol_image)

    @admin.display(description="Goetterbild")
    def has_god_image(self, obj):
        return bool(obj.god_image)

    @admin.display(description="Symbolvorschau")
    def symbol_image_preview(self, obj):
        if obj is None or not obj.symbol_image:
            return format_html('<span style="color:#666;">{}</span>', "-")

        return format_html(
            '<img src="{}" alt="{}" style="max-width:96px; max-height:96px;'
            + 'border-radius:8px; border:1px solid #ccc; background:#fff; padding:4px;" />',
            obj.symbol_image.url,
            obj.name,
        )

    @admin.display(description="Goetterbildvorschau")
    def god_image_preview(self, obj):
        if obj is None or not obj.god_image:
            return format_html('<span style="color:#666;">{}</span>', "-")

        return format_html(
            '<img src="{}" alt="{}" style="max-width:160px; max-height:220px;'
            + 'border-radius:8px; border:1px solid #ccc; background:#fff; padding:4px;" />',
            obj.god_image.url,
            obj.name,
        )


@admin.register(DruidCult)
class DruidCultAdmin(SourceAdminMixin, AutoSlugAdminMixin, admin.ModelAdmin):
    list_display = (
        "name", "entity", "school", "aspect_selection_mode",
        "starting_aspect_count", "fixed_aspect_count", "is_customizable",
    )
    search_fields = ("name", "slug", "entity__name", "school__name")
    list_filter = ("aspect_selection_mode", "is_customizable", "school")
    autocomplete_fields = ("school", "entity")
    list_select_related = ("school", "entity")
    fields = (
        "name", "slug", "entity", "school", "aspect_selection_mode",
        "starting_aspect_count", "is_customizable",
    )
    inlines = (DruidCultAspectInline,)

    @admin.display(description="Fixe Aspekte")
    def fixed_aspect_count(self, obj):
        return obj.aspects.filter(is_starting_aspect=True).count()


@admin.register(ShamanPatron)
class ShamanPatronAdmin(
    SourceAdminMixin, AutoSlugAdminMixin, admin.ModelAdmin,
):
    list_display = (
        "name", "entity", "school", "aspect_selection_mode",
        "starting_aspect_count", "fixed_aspect_count", "is_customizable",
    )
    search_fields = ("name", "slug", "entity__name", "school__name")
    list_filter = ("aspect_selection_mode", "is_customizable", "school")
    autocomplete_fields = ("school", "entity", "aspects")
    list_select_related = ("school", "entity")
    fields = (
        "name", "slug", "entity", "school", "aspect_selection_mode",
        "starting_aspect_count", "is_customizable", "aspects",
    )

    @admin.display(description="Fixe Aspekte")
    def fixed_aspect_count(self, obj):
        return obj.aspects.count()


@admin.register(DivineEntityAspect)
class DivineEntityAspectAdmin(admin.ModelAdmin):
    list_display = ("entity", "aspect", "is_starting_aspect")
    search_fields = ("entity__name", "aspect__name", "aspect__slug")
    list_filter = ("is_starting_aspect", "entity", "aspect")
    ordering = ("entity__name", "aspect__name")
    autocomplete_fields = ("entity", "aspect")
    list_select_related = ("entity", "aspect")


@admin.register(DruidCultAspect)
class DruidCultAspectAdmin(admin.ModelAdmin):
    list_display = ("cult", "aspect", "is_starting_aspect")
    search_fields = ("cult__name", "aspect__name", "aspect__slug")
    list_filter = ("is_starting_aspect", "cult", "aspect")
    ordering = ("cult__name", "aspect__name")
    autocomplete_fields = ("cult", "aspect")
    list_select_related = ("cult", "aspect")


@admin.register(CharacterSpellSource)
class CharacterSpellSourceAdmin(admin.ModelAdmin):
    list_display = ("character", "label", "source_kind", "trait", "capacity", "used_slots", "remaining_slots", "is_active")
    search_fields = ("character__name", "label", "trait__name", "trait__slug")
    list_filter = ("source_kind", "is_active")
    ordering = ("character__name", "source_kind", "label")
    autocomplete_fields = ("character", "trait")
    list_select_related = ("character", "trait")

    @admin.display(description="Verbraucht")
    def used_slots(self, obj):
        return obj.granted_spells.count()

    @admin.display(description="Frei")
    def remaining_slots(self, obj):
        return max(0, int(obj.capacity) - int(obj.granted_spells.count()))


@admin.register(CharacterAspect)
class CharacterAspectAdmin(admin.ModelAdmin):
    list_display = ("character", "aspect", "level", "source_display", "tracks_school_level", "entry_mode")
    search_fields = ("character__name", "aspect__name", "aspect__slug", "source_entity__name", "source_binding__custom_name")
    list_filter = ("is_bonus_aspect", "tracks_school_level", "source_entity", "source_school", "aspect")
    ordering = ("character__name", "aspect__name")
    autocomplete_fields = ("character", "aspect", "source_entity", "source_binding", "source_school")
    list_select_related = ("character", "aspect", "source_entity", "source_binding", "source_school")
    readonly_fields = ("entry_mode",)

    @admin.display(description="Quelle")
    def source_display(self, obj):
        if obj.source_binding_id:
            return obj.source_binding.custom_name or obj.source_binding.entity.name
        if obj.source_school_id and obj.tracks_school_level:
            return obj.source_school
        return obj.source_entity or ("Bonusaspekt" if obj.is_bonus_aspect else "Automatisch")

    @admin.display(description="Modus")
    def entry_mode(self, obj):
        return "Manuell/Bonus" if obj.is_bonus_aspect else "Automatisch"

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if obj is not None and not obj.is_bonus_aspect:
            readonly.extend(["character", "aspect", "source_entity", "source_binding", "source_school"])
        return tuple(dict.fromkeys(readonly))


@admin.register(CharacterDivineEntity)
class CharacterDivineEntityAdmin(admin.ModelAdmin):
    form = CharacterDivineEntityAdminForm
    list_display = ("character", "display_name", "entity", "entity_school", "chosen_aspect_count", "has_custom_god_image")
    search_fields = ("character__name", "entity__name", "entity__slug", "custom_name", "tradition_name")
    list_filter = (
        "entity__aspect_selection_mode", "entity__is_customizable",
    )
    ordering = ("character__name",)
    autocomplete_fields = ("character", "entity")
    list_select_related = ("character", "entity", "entity__school")
    filter_horizontal = ("core_aspects",)
    readonly_fields = ("custom_god_image_preview",)

    fieldsets = (
        (None, {
            "fields": (
                "character",
                "entity",
                "core_aspects",
            )
        }),
        ("Persoenliche Auspraegung", {
            "fields": (
                "custom_name",
                "tradition_name",
                "custom_description",
                "custom_god_image",
                "custom_god_image_preview",
            )
        }),
    )

    @admin.display(description="Name")
    def display_name(self, obj):
        return obj.custom_name or obj.entity.name

    @admin.display(description="Kernaspekte")
    def chosen_aspect_count(self, obj):
        return obj.core_aspects.count()

    @admin.display(description="Eigenes Kartenbild")
    def has_custom_god_image(self, obj):
        return bool(obj.custom_god_image)

    @admin.display(description="Kartenbildvorschau")
    def custom_god_image_preview(self, obj):
        if obj is None or not obj.custom_god_image:
            return format_html('<span style="color:#666;">{}</span>', "-")

        return format_html(
            '<img src="{}" alt="{}" style="max-width:160px; max-height:220px;'
            + ' border-radius:8px; border:1px solid #ccc; background:#fff; padding:4px;" />',
            obj.custom_god_image.url,
            obj.custom_name or obj.entity.name,
        )

    @admin.display(description="Schule")
    def entity_school(self, obj):
        return obj.school


@admin.register(CharacterDruidCult)
class CharacterDruidCultAdmin(admin.ModelAdmin):
    form = CharacterDruidCultAdminForm
    list_display = ("character", "cult", "cult_school", "chosen_aspect_count")
    search_fields = ("character__name", "cult__name", "cult__slug")
    list_filter = ("cult__school",)
    ordering = ("character__name",)
    autocomplete_fields = ("character", "cult")
    list_select_related = ("character", "cult", "cult__school")
    filter_horizontal = ("core_aspects",)

    @admin.display(description="Schule")
    def cult_school(self, obj):
        return obj.cult.school or "-"

    @admin.display(description="Kernaspekte")
    def chosen_aspect_count(self, obj):
        return obj.core_aspects.count()


@admin.register(CharacterShamanPatron)
class CharacterShamanPatronAdmin(admin.ModelAdmin):
    form = CharacterShamanPatronAdminForm
    list_display = ("character", "patron", "patron_kind", "patron_school", "chosen_aspect_count")
    search_fields = ("character__name", "patron__name", "patron__slug")
    list_filter = ("patron__entity__entity_type", "patron__school")
    ordering = ("character__name",)
    autocomplete_fields = ("character", "patron")
    list_select_related = ("character", "patron", "patron__school")
    filter_horizontal = ("core_aspects",)

    @admin.display(description="Art")
    def patron_kind(self, obj):
        return obj.patron.entity.entity_type.name

    @admin.display(description="Schule")
    def patron_school(self, obj):
        return obj.patron.school or "-"

    @admin.display(description="Kernaspekte")
    def chosen_aspect_count(self, obj):
        return obj.core_aspects.count()


@admin.register(CharacterSpell)
class CharacterSpellAdmin(admin.ModelAdmin):
    list_display = ("character", "spell", "spell_owner", "source_kind", "granted_by_entity", "bonus_source", "entry_mode")
    search_fields = ("character__name", "spell__name", "spell__slug", "bonus_source__label", "granted_by_entity__name")
    list_filter = ("source_kind", "spell__school", "spell__aspect", "bonus_source", "granted_by_entity")
    ordering = ("character__name", "spell__name")
    autocomplete_fields = ("character", "spell", "bonus_source", "granted_by_entity")
    list_select_related = ("character", "spell", "spell__school", "spell__aspect", "bonus_source", "granted_by_entity")
    readonly_fields = ("entry_mode", "special_rule_flags")

    @admin.display(description="Quelle")
    def spell_owner(self, obj):
        return obj.spell.school or obj.spell.aspect

    @admin.display(description="Modus")
    def entry_mode(self, obj):
        automatic_kinds = {
            CharacterSpell.SourceKind.BASE,
            CharacterSpell.SourceKind.DIVINE_GRANTED,
            CharacterSpell.SourceKind.DIVINE_ARCANE_GRANTED,
        }
        return "Automatisch" if obj.source_kind in automatic_kinds else "Manuell/Auswahl"

    @admin.display(description="Sonderregeln")
    def special_rule_flags(self, obj):
        lines = []
        if obj.uses_divine_school_level:
            lines.append("Nutzt goettliche Schulstufe")
        if obj.ignore_critical_fumble_table:
            lines.append("Ignoriert Fehlschlagstabelle")
        if obj.granted_for_level:
            lines.append(f"Freigeschaltet auf Stufe {int(obj.granted_for_level)}")
        return _render_readonly_lines(lines)

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        automatic_kinds = {
            CharacterSpell.SourceKind.BASE,
            CharacterSpell.SourceKind.DIVINE_GRANTED,
            CharacterSpell.SourceKind.DIVINE_ARCANE_GRANTED,
        }
        if obj is not None and obj.source_kind in automatic_kinds:
            readonly.extend(
                [
                    "character",
                    "spell",
                    "source_kind",
                    "bonus_source",
                    "granted_by_entity",
                    "granted_for_level",
                    "uses_divine_school_level",
                    "ignore_critical_fumble_table",
                ]
            )
        return tuple(dict.fromkeys(readonly))


@admin.register(CharacterDiaryEntry)
class CharacterDiaryEntryAdmin(admin.ModelAdmin):
    """Admin configuration for persisted diary roll entries."""

    list_display = ("character", "order_index", "entry_date", "is_fixed", "updated_at")
    search_fields = ("character__name", "text")
    list_filter = ("is_fixed", "entry_date")
    ordering = ("character", "order_index", "id")
    autocomplete_fields = ("character",)
    list_select_related = ("character",)


@admin.register(CharacterAlmanacBrew)
class CharacterAlmanacBrewAdmin(admin.ModelAdmin):
    """Admin configuration for display-only almanac knowledge."""

    list_display = ("character", "item", "learned_at")
    search_fields = ("character__name", "item__name", "notes")
    list_filter = ("item__item_type",)
    ordering = ("character__name", "item__name")
    autocomplete_fields = ("character",)
    list_select_related = ("character", "item")

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "item":
            kwargs["queryset"] = Item.objects.filter(
                item_type__supports_alchemical_stats=True,
            ).order_by("name")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class CreatureAttackInline(admin.TabularInline):
    model = CreatureAttack
    extra = 0
    fields = (
        "order",
        "name",
        "attack_type",
        "attack_value",
        "damage_dice_amount",
        "damage_dice_faces",
        "damage_flat_operator",
        "damage_flat_bonus",
        "damage_type",
        "notes",
        "show_notes_as_damage",
        "append_notes_to_damage",
    )
    autocomplete_fields = ("attack_type",)


_SWARM_JSON_HELP = mark_safe(
    '<details><summary style="cursor:pointer">(?) Verwendung und erlaubte Felder</summary>'
    '<div style="margin-top:6px;max-width:58rem">Nur Werte eintragen, die in diesem Modus abweichen. '
    'Leeres Objekt <code>{}</code> bedeutet: Basiswert der Kreatur verwenden.<br>'
    '<strong>Beispiel:</strong> <code>{"initiative_override": 0, "vw_override": 15, "combat_speed": 4}</code><br>'
    '<strong>Werte:</strong> <code>initiative_override</code>, <code>vw_override</code>, '
    '<code>sr_override</code>, <code>gw_override</code>, <code>natural_rs</code>.<br>'
    '<strong>Bewegung:</strong> <code>combat_speed</code>, <code>march_speed</code>, '
    '<code>sprint_speed</code>, <code>swimming_speed</code>, <code>combat_swimming_speed</code>, '
    '<code>march_swimming_speed</code>, <code>sprint_swimming_speed</code>, '
    '<code>combat_fly_speed</code>, <code>march_fly_speed</code>, <code>sprint_fly_speed</code>.<br>'
    'JSON-Schlüssel und Textwerte müssen in doppelten Anführungszeichen stehen.'
    '</div></details>'
)


class CreatureSwarmProfileAdminForm(forms.ModelForm):
    class Meta:
        model = CreatureSwarmProfile
        fields = "__all__"
        help_texts = {
            "individual_overrides": _SWARM_JSON_HELP,
            "swarm_overrides": _SWARM_JSON_HELP,
        }


class CreatureSwarmProfileInline(admin.StackedInline):
    model = CreatureSwarmProfile
    form = CreatureSwarmProfileAdminForm
    extra = 0
    max_num = 1
    fields = (
        ("individual_mode_available", "swarm_mode_available", "default_display_mode"),
        ("individual_size_class", "swarm_size_class"),
        "image",
        ("individual_life_points", "individual_wound_thresholds"),
        ("swarm_life_points", "swarm_wound_thresholds"),
        ("min_swarm_count", "max_swarm_count"),
        "individual_overrides",
        "swarm_overrides",
        "notes",
    )


class CreatureSkillInline(admin.TabularInline):
    model = CreatureSkill
    extra = 0
    fields = (
        "skill",
        "attribute_modifier_preview",
        "gk_modifier_preview",
        "level",
        "deviation",
        "notes",
        "hide_from_creature_training",
    )
    readonly_fields = ("attribute_modifier_preview", "gk_modifier_preview")
    autocomplete_fields = ("skill",)

    @admin.display(description="Attribut-Mod")
    def attribute_modifier_preview(self, obj):
        if not obj or not obj.skill_id or not obj.creature_id:
            return "-"
        short_name = obj.skill.attribute.short_name
        modifier = CreatureEngine(obj.creature).attribute_mod(short_name)
        display = "0" if not modifier else f"{int(modifier):+d}"
        return f"{short_name} {display}"

    @admin.display(description="GK-Mod")
    def gk_modifier_preview(self, obj):
        if not obj or not obj.skill_id or not obj.creature_id:
            return "-"
        return _creature_skill_gk_modifier_preview(obj.creature, obj.skill)


class CreatureLanguageInline(admin.TabularInline):
    model = CreatureLanguage
    extra = 0
    fields = ("language", "levels", "can_write", "is_mother_tongue")
    autocomplete_fields = ("language",)


class CreatureSpecialSkillValueInline(admin.TabularInline):
    model = CreatureSpecialSkillValue
    extra = 0
    fields = ("skill", "value", "notes")
    autocomplete_fields = ("skill",)


class CreatureDaemonicPowerInline(admin.TabularInline):
    model = CreatureDaemonicPower
    extra = 0
    fields = ("power", "level")
    autocomplete_fields = ("power",)
    verbose_name = "Daemonic power"
    verbose_name_plural = "Daemonic powers"


class CreatureVampireTraitInline(admin.TabularInline):
    model = CreatureVampireTrait
    extra = 0
    fields = ("trait",)
    autocomplete_fields = ("trait",)


class CreatureVampirePowerInline(admin.TabularInline):
    model = CreatureVampirePower
    extra = 0
    fields = ("power", "level", "purchased_without_weakness", "weakness_bought_off")
    autocomplete_fields = ("power",)
    verbose_name = "Vampire power"
    verbose_name_plural = "Vampire powers"


class CreatureCommandReferenceInline(admin.TabularInline):
    model = CreatureCommandReference
    extra = 0
    fields = ("order", "command")
    autocomplete_fields = ("command",)


class CreatureTraitInline(admin.TabularInline):
    model = CreatureTrait
    extra = 0
    fields = ("trait", "trait_level", "trait_points", "trait_semantic_effects")
    readonly_fields = ("trait_points", "trait_semantic_effects")
    autocomplete_fields = ("trait",)

    def trait_points(self, obj):
        if not obj or not obj.trait_id:
            return "-"
        return obj.trait.cost_display()

    def trait_semantic_effects(self, obj):
        if not obj or not obj.trait_id:
            return format_html('<span style="color:#666;">{}</span>', "Pick a trait and save to preview semantic effects.")
        return _creature_trait_semantic_preview(obj.trait, level=obj.trait_level)


class CreatureTraitChoiceInline(
    SemanticTargetChoiceAdminMixin, admin.TabularInline,
):
    model = CreatureTraitChoice
    extra = 0
    fields = (
        "definition",
        "selected_attribute",
        "selected_skill",
        "selected_creature_special_skill",
        "selected_skill_category",
        "selected_derived_stat",
        "selected_resource",
        "selected_proficiency_group",
        "selected_item",
        "selected_item_category",
        "selected_creature_attack",
        "selected_specialization",
        "selected_text",
        "selected_content_type",
        "selected_object_id",
    )
    autocomplete_fields = (
        "definition",
        "selected_attribute",
        "selected_skill",
        "selected_creature_special_skill",
        "selected_skill_category",
        "selected_item",
        "selected_creature_attack",
        "selected_specialization",
    )


class CharacterCreatureTraitChoiceInline(
    SemanticTargetChoiceAdminMixin, admin.TabularInline,
):
    model = CharacterCreatureTraitChoice
    extra = 0
    fields = CreatureTraitChoiceInline.fields
    autocomplete_fields = CreatureTraitChoiceInline.autocomplete_fields


class CreatureTraitChoiceDefinitionAdminForm(forms.ModelForm):
    CREATURE_SPECIAL_SKILLS_CATEGORY_VALUE = "__creature_special_skills__"

    allowed_attributes = forms.MultipleChoiceField(
        required=False,
        label="Allowed attributes",
        help_text="Optional filter restricting attribute choices to one or more attributes.",
    )
    allowed_skill_categories = forms.MultipleChoiceField(
        required=False,
        label="Allowed skill categories",
        help_text="Optional filter restricting skill choices. Includes a virtual entry for all creature special skills.",
    )
    allowed_derived_stat = forms.MultipleChoiceField(
        required=False,
        label="Allowed derived stat",
        choices=semantic_stat_optgroups(STAT_SLUG_CHOICES),
        help_text="Optional filter restricting derived-stat choices to one or more stats.",
    )

    class Meta:
        model = CreatureTraitChoiceDefinition
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "allowed_attribute" in self.fields:
            self.fields["allowed_attribute"].required = False
            self.fields["allowed_attribute"].widget = forms.HiddenInput()
        attribute_choices = [
            (str(attribute.pk), f"{attribute.name} ({attribute.short_name})")
            for attribute in Attribute.objects.order_by("name", "short_name")
        ]
        self.fields["allowed_attributes"].choices = attribute_choices
        category_choices = [
            (str(category.pk), category.name)
            for category in SkillCategory.objects.order_by("name")
        ]
        self.fields["allowed_skill_categories"].choices = [
            *category_choices,
            (self.CREATURE_SPECIAL_SKILLS_CATEGORY_VALUE, "Kreatur-Spezialfertigkeiten"),
        ]
        if self.instance.pk and not self.is_bound:
            attribute_initial_values = [str(pk) for pk in self.instance.allowed_attributes.values_list("pk", flat=True)]
            if self.instance.allowed_attribute_id and str(self.instance.allowed_attribute_id) not in attribute_initial_values:
                attribute_initial_values.append(str(self.instance.allowed_attribute_id))
            self.initial["allowed_attributes"] = attribute_initial_values
            initial_values = [str(pk) for pk in self.instance.allowed_skill_categories.values_list("pk", flat=True)]
            if self.instance.allow_all_creature_special_skills:
                initial_values.append(self.CREATURE_SPECIAL_SKILLS_CATEGORY_VALUE)
            self.initial["allowed_skill_categories"] = initial_values
            self.initial["allowed_derived_stat"] = self.instance.allowed_derived_stat_values()

    def clean(self):
        cleaned_data = super().clean()
        target_kind = cleaned_data.get("target_kind")
        raw_allowed_attributes = cleaned_data.get("allowed_attributes") or []
        attribute_ids = [int(value) for value in raw_allowed_attributes]
        allowed_attributes = Attribute.objects.filter(pk__in=attribute_ids)
        raw_allowed_skill_categories = cleaned_data.get("allowed_skill_categories") or []
        allow_all_creature_special_skills = (
            self.CREATURE_SPECIAL_SKILLS_CATEGORY_VALUE in raw_allowed_skill_categories
        )
        category_ids = [
            int(value)
            for value in raw_allowed_skill_categories
            if value != self.CREATURE_SPECIAL_SKILLS_CATEGORY_VALUE
        ]
        allowed_skill_categories = SkillCategory.objects.filter(pk__in=category_ids)
        allowed_skills = cleaned_data.get("allowed_skills")
        allowed_creature_special_skills = cleaned_data.get("allowed_creature_special_skills")
        allowed_derived_stats = cleaned_data.get("allowed_derived_stat") or []
        cleaned_data["allowed_attributes"] = allowed_attributes
        cleaned_data["allowed_attribute"] = allowed_attributes.first()
        cleaned_data["allowed_skill_categories"] = allowed_skill_categories
        cleaned_data["allow_all_creature_special_skills"] = allow_all_creature_special_skills
        cleaned_data["allowed_derived_stat"] = ",".join(allowed_derived_stats)
        if target_kind != CreatureTraitChoiceDefinition.TargetKind.ATTRIBUTE and allowed_attributes:
            self.add_error(
                "allowed_attributes",
                "This filter is only valid for attribute choices.",
            )
        if target_kind != CreatureTraitChoiceDefinition.TargetKind.SKILL:
            if allowed_skill_categories:
                self.add_error(
                    "allowed_skill_categories",
                    "This filter is only valid for skill choices.",
                )
            if allowed_skills:
                self.add_error("allowed_skills", "This filter is only valid for skill choices.")
            if allowed_creature_special_skills:
                self.add_error(
                    "allowed_creature_special_skills",
                    "This filter is only valid for skill choices.",
                )
            if allow_all_creature_special_skills:
                self.add_error(
                    "allow_all_creature_special_skills",
                    "This filter is only valid for skill choices.",
                )
        if target_kind != CreatureTraitChoiceDefinition.TargetKind.DERIVED_STAT and allowed_derived_stats:
            self.add_error(
                "allowed_derived_stat",
                "This filter is only valid for derived-stat choices.",
            )
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.allow_all_creature_special_skills = self.cleaned_data.get(
            "allow_all_creature_special_skills",
            False,
        )
        if commit:
            instance.save()
            self.save_m2m()
        return instance

    def save_m2m(self):
        super().save_m2m()
        self.instance.allowed_attributes.set(self.cleaned_data.get("allowed_attributes", []))
        self.instance.allowed_skill_categories.set(self.cleaned_data.get("allowed_skill_categories", []))


class CreatureTraitChoiceDefinitionInline(
    SemanticTargetChoiceAdminMixin, admin.StackedInline,
):
    model = CreatureTraitChoiceDefinition
    form = CreatureTraitChoiceDefinitionAdminForm
    extra = 0
    fields = (
        "sort_order",
        "name",
        "target_kind",
        "min_choices",
        "max_choices",
        "is_required",
        "allow_duplicate_selections",
        "is_active",
        "allowed_attributes",
        "allowed_skill_categories",
        "allowed_skills",
        "allowed_creature_special_skills",
        "allowed_skill_family",
        "allowed_derived_stat",
        "allowed_resource",
        "allowed_proficiency_group",
    )
    autocomplete_fields = (
        "allowed_skills",
        "allowed_creature_special_skills",
    )


class CreatureTraitSemanticEffectInline(admin.StackedInline):
    model = CreatureTraitSemanticEffect
    form = CreatureTraitSemanticEffectAdminForm
    extra = 0
    ordering = ("sort_order", "id")

    class Media:
        js = (
            "charsheet/js/creature_trait_semantic_effect_admin_v9.js",
        )

    fieldsets = (
        (
            "Effekt bauen",
            {
                "fields": (
                    "sort_order",
                    "active_flag",
                    "effect_area",
                    "simple_target",
                    "target_choice_definition",
                    ("simple_operator", "simple_value", "scale_by_trait_level"),
                    "condition_text",
                ),
                "description": "Erst den Bereich waehlen, dann nur noch den passenden Wert und die Rechenart ausfuellen.",
            },
        ),
    )
    autocomplete_fields = ("target_choice_definition", "target_skills")


class CreatureSpecialSkillSemanticEffectInline(admin.StackedInline):
    model = CreatureSpecialSkillSemanticEffect
    form = CreatureSpecialSkillSemanticEffectAdminForm
    extra = 0
    ordering = ("sort_order", "id")

    class Media:
        js = (
            "charsheet/js/creature_trait_semantic_effect_admin_v9.js",
        )

    fieldsets = (
        (
            "Effekt bauen",
            {
                "fields": (
                    "sort_order",
                    "active_flag",
                    "effect_area",
                    "simple_target",
                    ("simple_operator", "simple_value", "scale_by_trait_level"),
                    "condition_text",
                ),
                "description": "Erst den Bereich waehlen, dann nur noch den passenden Wert und die Rechenart ausfuellen.",
            },
        ),
    )
    autocomplete_fields = ("target_skills",)


class DaemonicPowerSemanticEffectInline(admin.StackedInline):
    model = DaemonicPowerSemanticEffect
    form = DaemonicPowerSemanticEffectAdminForm
    extra = 0
    ordering = ("sort_order", "id")
    fieldsets = (
        (
            "Build effect",
            {
                "fields": (
                    ("application_scope", "sort_order", "active_flag"),
                    "effect_area",
                    "simple_target",
                    ("simple_operator", "simple_value"),
                    "scale_by_trait_level",
                    ("round_up", "round_down"),
                    "condition_races",
                    "condition_schools",
                    "target_schools",
                    "target_aspects",
                    "condition_text",
                ),
                "description": (
                    "Choose the application scope, effect area, target, operator, "
                    "value, and optional condition."
                ),
            },
        ),
    )
    autocomplete_fields = ("target_skills",)
    filter_horizontal = (
        "condition_races", "condition_schools", "target_schools",
        "target_aspects",
    )


class VampireTraitSemanticEffectInline(admin.StackedInline):
    model = VampireTraitSemanticEffect
    form = VampireTraitSemanticEffectAdminForm
    extra = 0
    ordering = ("sort_order", "id")
    fieldsets = (
        (
            "Build effect",
            {
                "fields": (
                    ("application_scope", "sort_order", "active_flag"),
                    "effect_area",
                    "simple_target",
                    "target_schools",
                    ("simple_operator", "simple_value"),
                    "vampire_scaling",
                    ("round_up", "round_down"),
                    "condition_races",
                    "condition_schools",
                    "condition_text",
                ),
                "description": (
                    "Choose the application scope, effect area, target, operator, "
                    "value, optional scaling, and condition."
                ),
            },
        ),
    )
    autocomplete_fields = ("target_skills",)
    filter_horizontal = (
        "condition_races", "condition_schools", "target_schools",
    )


class VampirePowerSemanticEffectInline(VampireTraitSemanticEffectInline):
    fk_name = "power"
    fieldsets = (
        (
            "Build effect",
            {
                "fields": (
                    ("application_scope", "power_component", "sort_order", "active_flag"),
                    "effect_area",
                    "simple_target",
                    "target_schools",
                    ("simple_operator", "simple_value"),
                    "vampire_scaling",
                    ("round_up", "round_down"),
                    "condition_text",
                ),
                "description": (
                    "Choose whether the effect belongs to the power or its weakness, "
                    "then configure its scope and calculation."
                ),
            },
        ),
    )


class CreatureAdminForm(forms.ModelForm):
    strength_mod = forms.IntegerField(label="Staerke", required=False)
    constitution_mod = forms.IntegerField(label="Konstitution", required=False)
    dexterity_mod = forms.IntegerField(label="Geschick", required=False)
    intelligence_mod = forms.IntegerField(label="Intelligenz", required=False)
    perception_mod = forms.IntegerField(label="Wahrnehmung", required=False)
    willpower_mod = forms.IntegerField(label="Willenskraft", required=False)
    charisma_mod = forms.IntegerField(label="Charisma", required=False)

    ATTRIBUTE_FORM_FIELDS = {
        "strength_mod": "ST",
        "constitution_mod": "KON",
        "dexterity_mod": "GE",
        "intelligence_mod": "INT",
        "perception_mod": "WA",
        "willpower_mod": "WILL",
        "charisma_mod": "CHA",
    }

    class Meta:
        model = Creature
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            return
        values_by_code = {
            row.attribute.short_name: row.base_value
            for row in self.instance.attributes.select_related("attribute")
        }
        for field_name, code in self.ATTRIBUTE_FORM_FIELDS.items():
            self.fields[field_name].initial = values_by_code.get(code)

    def save(self, commit=True):
        creature = super().save(commit=commit)
        if commit:
            self._save_attribute_values(creature)
        else:
            save_m2m = self.save_m2m

            def save_m2m_with_attributes():
                save_m2m()
                if self.instance.pk:
                    self._save_attribute_values(self.instance)

            self.save_m2m = save_m2m_with_attributes
        return creature

    def save_m2m(self):
        super().save_m2m()
        if self.instance.pk:
            self._save_attribute_values(self.instance)

    def _save_attribute_values(self, creature):
        attributes = {
            attribute.short_name: attribute
            for attribute in Attribute.objects.filter(short_name__in=self.ATTRIBUTE_FORM_FIELDS.values())
        }
        for field_name, code in self.ATTRIBUTE_FORM_FIELDS.items():
            attribute = attributes.get(code)
            if attribute is None:
                continue
            CreatureAttribute.objects.update_or_create(
                creature=creature,
                attribute=attribute,
                defaults={"base_value": self.cleaned_data.get(field_name)},
            )


@admin.register(CreatureSourceBinding)
class CreatureSourceBindingAdmin(admin.ModelAdmin):
    list_display = (
        "creature",
        "trigger_type",
        "trigger_label",
        "quality",
        "use_creature_overlay",
        "active",
    )
    search_fields = (
        "creature__name", "item_trigger__name", "technique_trigger__name",
        "trait_trigger__name", "note",
    )
    list_filter = (
        "trigger_type",
        "quality",
        "active",
        "use_creature_overlay",
        "creature_type_filter",
    )
    autocomplete_fields = (
        "creature", "creature_type_filter", "item_trigger",
        "technique_trigger", "trait_trigger",
    )


@admin.register(CreatureType)
class CreatureTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "sort_order")
    list_editable = ("sort_order",)
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
    ordering = ("sort_order", "name")


@admin.register(DaemonicPowerTier)
class DaemonicPowerTierAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "sort_number")
    list_editable = ("sort_number",)
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
    ordering = ("sort_number", "name")


@admin.register(VampireTrait)
class VampireTraitAdmin(SourceAdminMixin, admin.ModelAdmin):
    list_display = ("name", "trait_type", "is_active")
    list_filter = ("trait_type", "is_active")
    search_fields = ("name", "slug", "description")
    prepopulated_fields = {"slug": ("name",)}
    inlines = (VampireTraitSemanticEffectInline,)


@admin.register(VampirePower)
class VampirePowerAdmin(SourceAdminMixin, admin.ModelAdmin):
    list_display = ("name", "weakness", "blood_cost", "can_be_learned_multiple_times", "is_active")
    list_filter = ("can_be_learned_multiple_times", "is_active")
    search_fields = ("name", "slug", "description", "weakness")
    prepopulated_fields = {"slug": ("name",)}
    inlines = (VampirePowerSemanticEffectInline,)


@admin.register(VampireTraitSemanticEffect)
class VampireTraitSemanticEffectAdmin(admin.ModelAdmin):
    form = VampireTraitSemanticEffectAdminForm
    list_display = ("trait", "power", "application_scope", "target_domain", "target_key", "operator", "active_flag")
    list_filter = ("application_scope", "target_domain", "operator", "active_flag")
    search_fields = ("trait__name", "trait__slug", "power__name", "power__slug", "target_key", "condition_text")
    autocomplete_fields = ("trait", "power", "target_skills")
    filter_horizontal = (
        "condition_races", "condition_schools", "target_schools",
    )
    list_select_related = ("trait", "power")
    fieldsets = (("Source", {"fields": ("trait", "power")}),) + VampireTraitSemanticEffectInline.fieldsets


@admin.register(CharacterVampireTrait)
class CharacterVampireTraitAdmin(admin.ModelAdmin):
    list_display = ("character", "trait")
    search_fields = ("character__name", "trait__name")
    list_filter = ("trait__trait_type",)
    autocomplete_fields = ("character", "trait")


@admin.register(CharacterVampirePower)
class CharacterVampirePowerAdmin(admin.ModelAdmin):
    list_display = ("character", "power", "level", "purchased_without_weakness", "weakness_bought_off")
    search_fields = ("character__name", "power__name")
    list_filter = ("purchased_without_weakness", "weakness_bought_off")
    autocomplete_fields = ("character", "power")


@admin.register(CreatureVampireTrait)
class CreatureVampireTraitAdmin(admin.ModelAdmin):
    list_display = ("creature", "trait")
    search_fields = ("creature__name", "trait__name")
    list_filter = ("trait__trait_type",)
    autocomplete_fields = ("creature", "trait")


@admin.register(CreatureVampirePower)
class CreatureVampirePowerAdmin(admin.ModelAdmin):
    list_display = ("creature", "power", "level", "purchased_without_weakness", "weakness_bought_off")
    search_fields = ("creature__name", "power__name")
    list_filter = ("purchased_without_weakness", "weakness_bought_off")
    autocomplete_fields = ("creature", "power")


@admin.register(DaemonicPower)
class DaemonicPowerAdmin(SourceAdminMixin, admin.ModelAdmin):
    list_display = ("name", "tier", "slug")
    list_filter = ("tier",)
    search_fields = ("name", "slug", "description", "weakness_description", "tier__name")
    prepopulated_fields = {"slug": ("name",)}
    autocomplete_fields = ("tier",)
    list_select_related = ("tier",)
    inlines = (DaemonicPowerSemanticEffectInline,)
    fieldsets = (
        ("Core", {"fields": ("name", "slug", "tier")}),
        ("Description", {"fields": ("description",)}),
        ("Associated weakness", {"fields": ("weakness_description",)}),
    )


@admin.register(DaemonicPowerSemanticEffect)
class DaemonicPowerSemanticEffectAdmin(admin.ModelAdmin):
    form = DaemonicPowerSemanticEffectAdminForm
    list_display = (
        "power",
        "application_scope",
        "target_domain",
        "target_key",
        "operator",
        "active_flag",
        "sort_order",
    )
    list_filter = ("application_scope", "target_domain", "operator", "active_flag")
    search_fields = ("power__name", "power__slug", "target_key", "condition_text")
    autocomplete_fields = ("power", "target_skills")
    filter_horizontal = (
        "condition_races", "condition_schools", "target_schools",
        "target_aspects",
    )
    list_select_related = ("power", "power__tier")
    fieldsets = DaemonicPowerSemanticEffectInline.fieldsets


@admin.register(CharacterDaemonicPower)
class CharacterDaemonicPowerAdmin(admin.ModelAdmin):
    list_display = ("character", "power", "granting_technique")
    search_fields = (
        "character__name",
        "power__name",
        "granting_technique__name",
    )
    list_filter = ("power__tier", "granting_technique__school")
    autocomplete_fields = ("character", "power", "granting_technique")
    list_select_related = (
        "character",
        "power",
        "power__tier",
        "granting_technique",
    )


@admin.register(CharacterCreatureDaemonicPower)
class CharacterCreatureDaemonicPowerAdmin(admin.ModelAdmin):
    list_display = ("creature", "power")
    search_fields = (
        "creature__name_override",
        "creature__creature__name",
        "power__name",
    )
    list_filter = ("power__tier",)
    autocomplete_fields = ("creature", "power")
    list_select_related = ("creature", "creature__creature", "power", "power__tier")


class CreatureChangeList(ChangeList):
    """Keep creature types grouped while honoring column sorting within groups."""

    def get_ordering(self, request, queryset):
        ordering = list(super().get_ordering(request, queryset))
        group_fields = (
            "creature_type_group_order",
            "creature_type_group_name",
        )
        secondary_ordering = [
            field
            for field in ordering
            if not isinstance(field, str)
            or field.removeprefix("-") not in group_fields
        ]
        return [*group_fields, *secondary_ordering]


class CreatureSwarmAttackOverrideInline(admin.TabularInline):
    model = CreatureSwarmAttackOverride
    extra = 0
    autocomplete_fields = ("base_attack",)
    fields = (
        "base_attack",
        "name_override",
        "attack_value_override",
        "damage_dice_amount_override",
        "damage_dice_faces_override",
        "damage_flat_operator_override",
        "damage_flat_bonus_override",
        "damage_type_override",
        "notes",
    )


class CreatureSwarmCountEffectInline(admin.TabularInline):
    model = CreatureSwarmCountEffect
    extra = 0
    fields = ("order", "label", "target_key", "interval", "value_per_interval", "unit", "notes")


@admin.register(CreatureSwarmProfile)
class CreatureSwarmProfileAdmin(admin.ModelAdmin):
    form = CreatureSwarmProfileAdminForm
    list_display = (
        "creature",
        "default_display_mode",
        "individual_mode_available",
        "swarm_mode_available",
        "min_swarm_count",
        "max_swarm_count",
    )
    search_fields = ("creature__name", "notes")
    list_filter = ("individual_mode_available", "swarm_mode_available", "default_display_mode")
    autocomplete_fields = ("creature",)
    inlines = (CreatureSwarmAttackOverrideInline, CreatureSwarmCountEffectInline)


@admin.register(CreatureSwarmAttackOverride)
class CreatureSwarmAttackOverrideAdmin(admin.ModelAdmin):
    list_display = ("profile", "base_attack", "attack_value_override", "damage_flat_bonus_override")
    search_fields = ("profile__creature__name", "base_attack__name", "notes")
    autocomplete_fields = ("profile", "base_attack")


@admin.register(CreatureSwarmCountEffect)
class CreatureSwarmCountEffectAdmin(admin.ModelAdmin):
    list_display = ("profile", "label", "target_key", "interval", "value_per_interval")
    search_fields = ("profile__creature__name", "label", "target_key", "notes")
    autocomplete_fields = ("profile",)


class AssignCreatureTypeForm(forms.Form):
    """Choose the creature type applied by the creature bulk action."""

    creature_type = forms.ModelChoiceField(
        label="Kreaturentyp",
        queryset=CreatureType.objects.order_by("sort_order", "name"),
        required=False,
        empty_label="Ohne Kreaturentyp",
    )


@admin.register(Creature)
class CreatureAdmin(SourceAdminMixin, admin.ModelAdmin):
    form = CreatureAdminForm
    change_form_template = "admin/charsheet/creature/change_form.html"
    change_list_template = "admin/charsheet/creature/change_list.html"
    list_display = ("name", "is_swarm_creature", "size_class", "initiative_override", "natural_rs", "organization")
    search_fields = ("name", "slug", "climate_and_occurrence", "organization")
    list_filter = ("is_swarm_creature", "size_class")
    prepopulated_fields = {"slug": ("name",)}
    actions = ("assign_creature_type",)
    inlines = (
        CreatureSwarmProfileInline,
        CreatureAttackInline,
        CreatureSkillInline,
        CreatureLanguageInline,
        CreatureSpecialSkillValueInline,
        CreatureDaemonicPowerInline,
        CreatureVampireTraitInline,
        CreatureVampirePowerInline,
        CreatureCommandReferenceInline,
        CreatureTraitInline,
    )
    fieldsets = (
        ("Basis", {"fields": ("name", "slug", "creature_type", "image", "description", "is_swarm_creature")}),
        (
            "Kampfwerte",
            {
                "fields": (
                    "initiative_override",
                    ("vw_override", "sr_override", "gw_override"),
                    ("has_kp", "kp_override", "potential_override"),
                    ("has_bp", "vampire_blood_capacity_override"),
                    ("has_age_cycle", "vampire_age_cycle_default"),
                    ("natural_rs", "wound_step_override", "fear_resistance_bonus", "defense_extra_label"),
                    "wound_thresholds_override",
                )
            },
        ),
        ("Groesse", {"fields": ("size_class",)}),
        (
            "Bewegung",
            {
                "fields": (
                    ("combat_speed", "march_speed", "sprint_speed", "swimming_speed"),
                    ("combat_swimming_speed", "march_swimming_speed", "sprint_swimming_speed"),
                    ("combat_fly_speed", "march_fly_speed", "sprint_fly_speed"),
                    ("movement_mana_cost", "movement_note"),
                )
            },
        ),
        (
            "Eigenschaften",
            {
                "fields": (
                    ("strength_mod", "constitution_mod", "dexterity_mod"),
                    ("intelligence_mod", "perception_mod", "willpower_mod", "charisma_mod"),
                )
            },
        ),
        (
            "Vampire defaults",
            {
                "fields": (
                    "vampire_default_enabled",
                    "vampire_blood_capacity_bonus_default",
                    ("vampire_intelligent_blood_default", "vampire_animal_blood_default"),
                )
            },
        ),
        ("Vorkommen", {"fields": ("climate_and_occurrence", "organization")}),
    )

    class Media:
        css = {"all": ("charsheet/css/creature_admin.css",)}
        js = ("charsheet/js/creature_admin.js",)

    def render_change_form(
        self,
        request,
        context,
        add=False,
        change=False,
        form_url="",
        obj=None,
    ):
        """Pair the two ability formsets for the custom combined renderer."""

        inline_formsets = context.get("inline_admin_formsets", ())
        special_skills = next(
            (
                inline
                for inline in inline_formsets
                if inline.opts.model is CreatureSpecialSkillValue
            ),
            None,
        )
        daemonic_powers = next(
            (
                inline
                for inline in inline_formsets
                if inline.opts.model is CreatureDaemonicPower
            ),
            None,
        )
        vampire_powers = next(
            (
                inline
                for inline in inline_formsets
                if inline.opts.model is CreatureVampirePower
            ),
            None,
        )
        if special_skills is not None and daemonic_powers is not None and vampire_powers is not None:
            special_skills.combined_daemonic_power_inline = daemonic_powers
            special_skills.combined_vampire_power_inline = vampire_powers
            daemonic_powers.hide_in_combined_ability_list = True
            vampire_powers.hide_in_combined_ability_list = True

        return super().render_change_form(
            request,
            context,
            add=add,
            change=change,
            form_url=form_url,
            obj=obj,
        )

    def get_changelist(self, request, **kwargs):
        return CreatureChangeList

    @staticmethod
    def copy_related_objects(source, duplicate):
        """Copy the editable Creature inlines without copying live instances."""

        for attribute in source.attributes.all():
            duplicate.attributes.filter(attribute_id=attribute.attribute_id).update(
                base_value=attribute.base_value
            )

        relation_names = (
            "attacks",
            "skills",
            "languages",
            "special_skills",
            "daemonic_power_values",
            "vampire_trait_defaults",
            "vampire_power_defaults",
            "commands",
            "traits",
        )
        for relation_name in relation_names:
            for related in getattr(source, relation_name).all():
                values = {
                    field.attname: getattr(related, field.attname)
                    for field in related._meta.concrete_fields
                    if not field.primary_key and field.name != "creature"
                }
                type(related).objects.create(creature=duplicate, **values)

    @admin.action(description="Kreaturentyp zuweisen …", permissions=["change"])
    def assign_creature_type(self, request, queryset):
        """Assign one type, or no type, to all selected creatures."""

        is_confirmation = "_apply" in request.POST
        form = AssignCreatureTypeForm(
            request.POST if is_confirmation else None
        )
        if is_confirmation and form.is_valid():
            creature_type = form.cleaned_data["creature_type"]
            updated_count = queryset.update(creature_type=creature_type)
            target_label = (
                creature_type.name
                if creature_type is not None
                else "Ohne Kreaturentyp"
            )
            noun = "Kreatur wurde" if updated_count == 1 else "Kreaturen wurden"
            self.message_user(
                request,
                f"{updated_count} {noun} „{target_label}“ zugeordnet.",
            )
            return None

        context = {
            **self.admin_site.each_context(request),
            "title": "Kreaturentyp zuweisen",
            "opts": self.model._meta,
            "form": form,
            "queryset": queryset,
            "selected_ids": request.POST.getlist(ACTION_CHECKBOX_NAME),
            "action_checkbox_name": ACTION_CHECKBOX_NAME,
            "select_across": request.POST.get("select_across", "0"),
        }
        return TemplateResponse(
            request,
            "admin/charsheet/creature/assign_creature_type.html",
            context,
        )

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("creature_type")
            .annotate(
                creature_type_group_order=Coalesce(
                    "creature_type__sort_order",
                    Value(2147483647),
                ),
                creature_type_group_name=Coalesce(
                    "creature_type__name",
                    Value(""),
                )
            )
        )


class CharacterCreatureItemInline(admin.TabularInline):
    model = CharacterCreatureItem
    extra = 0
    fields = (
        "item",
        "amount",
        "equipped",
        "quality",
        "armor_rs_total_override",
        "armor_encumbrance_override",
        "armor_min_st_override",
        "notes"
        )
    autocomplete_fields = ("item",)


class CharacterCreatureSkillInline(admin.TabularInline):
    model = CharacterCreatureSkill
    extra = 0
    fields = ("skill", "attribute_modifier_preview", "gk_modifier_preview", "level_override", "deviation", "notes")
    readonly_fields = ("attribute_modifier_preview", "gk_modifier_preview")
    autocomplete_fields = ("skill",)

    @admin.display(description="Attribut-Mod")
    def attribute_modifier_preview(self, obj):
        if not obj or not obj.skill_id or not obj.creature_id:
            return "-"
        short_name = obj.skill.attribute.short_name
        modifier = CreatureEngine(obj.creature).attribute_mod(short_name)
        display = "0" if not modifier else f"{int(modifier):+d}"
        return f"{short_name} {display}"

    @admin.display(description="GK-Mod")
    def gk_modifier_preview(self, obj):
        if not obj or not obj.skill_id or not obj.creature_id:
            return "-"
        return _creature_skill_gk_modifier_preview(obj.creature, obj.skill)


class CharacterCreatureSpecialSkillInline(admin.TabularInline):
    model = CharacterCreatureSpecialSkill
    extra = 0
    fields = ("skill", "value_override", "notes")
    autocomplete_fields = ("skill",)


class CharacterCreatureDaemonicPowerInline(admin.TabularInline):
    model = CharacterCreatureDaemonicPower
    extra = 0
    fields = ("power",)
    autocomplete_fields = ("power",)


class CharacterCreatureVampireTraitInline(admin.TabularInline):
    model = CharacterCreatureVampireTrait
    extra = 0
    fields = ("trait", "mode")
    autocomplete_fields = ("trait",)


class CharacterCreatureVampirePowerInline(admin.TabularInline):
    model = CharacterCreatureVampirePower
    extra = 0
    fields = ("power", "mode", "level", "purchased_without_weakness", "weakness_bought_off")
    autocomplete_fields = ("power",)


class CharacterCreatureTraitInline(admin.TabularInline):
    model = CharacterCreatureTrait
    extra = 0
    fields = (
        "order",
        "base_trait",
        "trait",
        "trait_level",
        "active",
        "training_trait_type",
        "point_source",
        "point_cost_override",
        "trait_points",
        "trait_semantic_effects"
        )
    readonly_fields = ("trait_points", "trait_semantic_effects")
    autocomplete_fields = ("base_trait", "trait")

    def trait_points(self, obj):
        if not obj or not obj.trait_id:
            return "-"
        return obj.trait.cost_display()

    def trait_semantic_effects(self, obj):
        if not obj or not obj.trait_id:
            return format_html('<span style="color:#666;">{}</span>', "Pick a trait and save to preview semantic effects.")
        return _creature_trait_semantic_preview(obj.trait, level=obj.trait_level)


class CharacterCreatureCommandPrerequisiteInline(admin.TabularInline):
    model = CharacterCreatureCommandPrerequisite
    fk_name = "command"
    extra = 0
    fields = ("alternative_group", "order", "prerequisite")
    autocomplete_fields = ("prerequisite",)


class CharacterCreatureCommandInline(admin.TabularInline):
    model = CharacterCreatureCommand
    extra = 0
    fields = ("order", "command", "prerequisite_display")
    readonly_fields = ("prerequisite_display",)
    autocomplete_fields = ("command",)


class CharacterCreatureAttributeIncreaseInline(admin.TabularInline):
    model = CharacterCreatureAttributeIncrease
    extra = 0
    fields = ("attribute", "amount", "notes")


@admin.register(CharacterCreature)
class CharacterCreatureAdmin(admin.ModelAdmin):
    list_display = ("display_name", "owner", "creature", "trigger_label", "quality", "active", "current_damage")
    search_fields = (
        "name_override",
        "owner__name",
        "creature__name",
        "creature__slug",
        "source_binding__item_trigger__name",
        "source_binding__technique_trigger__name",
        "source_binding__trait_trigger__name",
        )
    list_filter = ("active", "quality", "creature__size_class", "source_binding__trigger_type")
    autocomplete_fields = ("owner", "creature", "source_binding", "source_character_item", "source_character_technique")
    list_select_related = ("owner", "creature", "source_binding", "quality")
    inlines = (
        CharacterCreatureItemInline,
        CharacterCreatureSkillInline,
        CharacterCreatureSpecialSkillInline,
        CharacterCreatureDaemonicPowerInline,
        CharacterCreatureVampireTraitInline,
        CharacterCreatureVampirePowerInline,
        CharacterCreatureTraitInline,
        CharacterCreatureCommandInline,
        CharacterCreatureAttributeIncreaseInline,
    )
    fieldsets = (
        ("Zuordnung", {"fields": (
            "owner",
            "creature",
            "source_binding", (
                "source_character_item",
                "source_character_technique"
                ),
            "active")}),
        ("Basis", {"fields": ("name_override", ("image_override", "swarm_image_override"), "quality", ("current_damage", "current_aggravated_damage"), "notes")}),
        ("Schwarm", {"fields": (("swarm_mode", "current_swarm_count"),)}),
        (
            "Vampire runtime and overrides",
            {
                "fields": (
                    ("vampire_mode", "vampire_age_cycle_override", "vampire_state"),
                    ("vampire_sacrament_age_bonus", "vampire_sacrament_rounds_remaining"),
                    ("vampire_intelligent_blood", "vampire_animal_blood"),
                    ("vampire_blood_capacity_bonus_override", "vampire_blood_capacity_override", "vampire_blood_capacity_loss"),
                    ("vampire_day_count", "vampire_last_qualifying_kill_day"),
                    ("vampire_regeneration_blood", "vampire_regeneration_target_cost", "vampire_pending_starvation"),
                )
            },
        ),
        ("Ausbildungsbudgets", {"fields": ("max_base_advantage_points", "max_base_disadvantage_points")}),
        ("Groesse", {"fields": ("size_class_override",)}),
        (
            "Eigenschafts-Overrides",
            {
                "fields": (
                    "strength_mod_override",
                    "constitution_mod_override",
                    "dexterity_mod_override",
                    "intelligence_mod_override",
                    "perception_mod_override",
                    "willpower_mod_override",
                    "charisma_mod_override",
                )
            },
        ),
        ("Werte-Overrides", {
            "fields":
                (
                    "initiative_override",
                    "vw_override",
                    "sr_override",
                    "gw_override",
                    (
                        "fear_resistance_bonus_override",
                        "defense_extra_label_override"
                        ),
                    "natural_rs_override",
                    "wound_step_override",
                    "wound_thresholds_override"
                    )}),
        ("Bewegungs-Overrides", {
            "fields":
                (
                    "combat_speed_override",
                    "march_speed_override",
                    "sprint_speed_override",
                    "swimming_speed_override",
                    (
                        "combat_swimming_speed_override",
                        "march_swimming_speed_override",
                        "sprint_swimming_speed_override"
                        ), "combat_fly_speed_override",
                    "march_fly_speed_override",
                    "sprint_fly_speed_override",
                    (
                        "movement_mana_cost_override",
                        "movement_note_override"
                        ))}),
    )


@admin.register(CharacterCreatureVampireTrait)
class CharacterCreatureVampireTraitAdmin(admin.ModelAdmin):
    list_display = ("creature", "trait", "mode")
    search_fields = ("creature__name_override", "creature__creature__name", "trait__name")
    list_filter = ("mode", "trait__trait_type")
    autocomplete_fields = ("creature", "trait")


@admin.register(CharacterCreatureVampirePower)
class CharacterCreatureVampirePowerAdmin(admin.ModelAdmin):
    list_display = ("creature", "power", "mode", "level", "purchased_without_weakness", "weakness_bought_off")
    search_fields = ("creature__name_override", "creature__creature__name", "power__name")
    list_filter = ("mode", "purchased_without_weakness", "weakness_bought_off")
    autocomplete_fields = ("creature", "power")


@admin.register(GameGroupCreatureVampireTrait)
class GameGroupCreatureVampireTraitAdmin(admin.ModelAdmin):
    list_display = ("creature", "trait", "mode")
    search_fields = ("creature__group__name", "creature__name_override", "trait__name")
    list_filter = ("mode", "trait__trait_type")
    autocomplete_fields = ("creature", "trait")


@admin.register(GameGroupCreatureVampirePower)
class GameGroupCreatureVampirePowerAdmin(admin.ModelAdmin):
    list_display = ("creature", "power", "mode", "level", "purchased_without_weakness", "weakness_bought_off")
    search_fields = ("creature__group__name", "creature__name_override", "power__name")
    list_filter = ("mode", "purchased_without_weakness", "weakness_bought_off")
    autocomplete_fields = ("creature", "power")


@admin.register(CharacterCreatureItem)
class CharacterCreatureItemAdmin(admin.ModelAdmin):
    list_display = ("creature", "item", "equipped", "quality", "amount")
    search_fields = ("creature__name_override", "creature__creature__name", "item__name")
    list_filter = ("equipped", "quality", "item__item_type")
    autocomplete_fields = ("creature", "item")
    list_select_related = ("creature", "creature__creature", "item")


@admin.register(CreatureAttack)
class CreatureAttackAdmin(admin.ModelAdmin):
    list_display = (
        "creature",
        "name",
        "attack_type",
        "attack_value",
        "damage_dice_amount",
        "damage_dice_faces",
        "damage_flat_operator",
        "damage_flat_bonus",
        "damage_type"
        )
    search_fields = ("creature__name", "name")
    list_filter = ("attack_type",)
    autocomplete_fields = ("creature", "attack_type")
    list_select_related = ("creature", "attack_type")


@admin.register(CreatureAttackType)
class CreatureAttackTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    search_fields = ("name", "slug", "description")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(CreatureSkill)
class CreatureSkillAdmin(admin.ModelAdmin):
    list_display = ("creature", "skill", "level", "deviation", "hide_from_creature_training")
    search_fields = ("creature__name", "skill__name", "skill__slug", "notes")
    list_filter = ("hide_from_creature_training",)
    autocomplete_fields = ("creature", "skill")
    list_select_related = ("creature", "skill", "skill__attribute", "skill__category")


@admin.register(CreatureLanguage)
class CreatureLanguageAdmin(admin.ModelAdmin):
    list_display = ("creature", "language", "levels", "can_write", "is_mother_tongue")
    search_fields = ("creature__name", "language__name", "language__slug")
    list_filter = ("can_write", "is_mother_tongue", "language")
    autocomplete_fields = ("creature", "language")
    list_select_related = ("creature", "language")


@admin.register(CreatureSpecialSkill)
class CreatureSpecialSkillAdmin(SourceAdminMixin, admin.ModelAdmin):
    list_display = ("name", "slug")
    search_fields = ("name", "slug", "description")
    prepopulated_fields = {"slug": ("name",)}
    inlines = (CreatureSpecialSkillSemanticEffectInline,)


@admin.register(CreatureSpecialSkillSemanticEffect)
class CreatureSpecialSkillSemanticEffectAdmin(admin.ModelAdmin):
    form = CreatureSpecialSkillSemanticEffectAdminForm
    list_display = ("special_skill", "target_domain", "target_key", "operator", "active_flag", "sort_order")
    search_fields = ("special_skill__name", "special_skill__slug", "target_key", "notes", "rules_text")
    list_filter = ("target_domain", "operator", "active_flag", "visibility")
    autocomplete_fields = ("special_skill", "target_skills")
    list_select_related = ("special_skill",)
    fieldsets = (
        (
            "Effekt bauen",
            {
                "fields": (
                    "special_skill",
                    "sort_order",
                    "active_flag",
                    "effect_area",
                    "simple_target",
                    ("simple_operator", "simple_value", "scale_by_trait_level"),
                    "condition_text",
                ),
            },
        ),
    )

    class Media:
        js = (
            "charsheet/js/creature_trait_semantic_effect_admin_v9.js",
        )


@admin.register(CreatureSpecialSkillValue)
class CreatureSpecialSkillValueAdmin(admin.ModelAdmin):
    list_display = ("creature", "skill", "value")
    search_fields = ("creature__name", "skill__name", "skill__slug")
    autocomplete_fields = ("creature", "skill")
    list_select_related = ("creature", "skill")


@admin.register(CreatureTraitDefinition)
class CreatureTraitDefinitionAdmin(SourceAdminMixin, admin.ModelAdmin):
    list_display = ("name", "slug", "trait_type", "min_level", "max_level", "cost_display", "hide_from_creature_training")
    search_fields = ("name", "slug", "description")
    list_filter = ("trait_type", "hide_from_creature_training")
    prepopulated_fields = {"slug": ("name",)}
    readonly_fields = ("semantic_effect_preview",)
    inlines = (CreatureTraitChoiceDefinitionInline, CreatureTraitSemanticEffectInline)
    fieldsets = (
        ("Basis", {"fields": ("name", "slug", "trait_type", "hide_from_creature_training", "description")}),
        ("Ranks & Costs", {"fields": ("min_level", "max_level", "points_per_level", "points_by_level")}),
        ("Semantic Preview", {"fields": ("semantic_effect_preview",)}),
    )

    class Media:
        js = (
            "charsheet/js/creature_trait_semantic_effect_admin_v9.js",
        )

    def semantic_effect_preview(self, obj):
        return _creature_trait_semantic_preview(obj)


@admin.register(CreatureTraitChoiceDefinition)
class CreatureTraitChoiceDefinitionAdmin(
    SemanticTargetChoiceAdminMixin, admin.ModelAdmin,
):
    form = CreatureTraitChoiceDefinitionAdminForm
    list_display = ("trait", "name", "target_kind", "min_choices", "max_choices", "allow_duplicate_selections", "is_active")
    search_fields = ("trait__name", "trait__slug", "name", "description")
    list_filter = ("target_kind", "is_required", "is_active")
    autocomplete_fields = (
        "trait",
        "allowed_skills",
        "allowed_creature_special_skills",
    )
    list_select_related = ("trait", "allowed_attribute")
    fieldsets = (
        (
            "Basis",
            {
                "fields": (
                    "trait",
                    "sort_order",
                    "name",
                    "target_kind",
                    "description",
                    ("min_choices", "max_choices"),
                    ("is_required", "allow_duplicate_selections", "is_active"),
                )
            },
        ),
        (
            "Erlaubte Ziele",
            {
                "fields": (
                    "allowed_attributes",
                    "allowed_skill_categories",
                    "allowed_skills",
                    "allowed_creature_special_skills",
                    "allowed_skill_family",
                    "allowed_derived_stat",
                    "allowed_resource",
                    "allowed_proficiency_group",
                )
            },
        ),
    )


@admin.register(CreatureTraitSemanticEffect)
class CreatureTraitSemanticEffectAdmin(admin.ModelAdmin):
    form = CreatureTraitSemanticEffectAdminForm
    list_display = ("trait", "target_domain", "target_key", "operator", "active_flag", "sort_order")
    search_fields = ("trait__name", "trait__slug", "target_key", "notes", "rules_text")
    list_filter = ("target_domain", "operator", "active_flag", "visibility")
    autocomplete_fields = ("trait", "target_choice_definition", "target_skills")
    list_select_related = ("trait", "target_choice_definition")
    fieldsets = (
        (
            "Effekt bauen",
            {
                "fields": (
                    "trait",
                    "sort_order",
                    "active_flag",
                    "effect_area",
                    "simple_target",
                    "target_choice_definition",
                    ("simple_operator", "simple_value", "scale_by_trait_level"),
                    "condition_text",
                ),
            },
        ),
    )


class CreatureCommandPrerequisiteInline(admin.TabularInline):
    model = CreatureCommandPrerequisite
    fk_name = "command"
    extra = 0
    fields = ("alternative_group", "order", "prerequisite")
    autocomplete_fields = ("prerequisite",)


@admin.register(CreatureCommand)
class CreatureCommandAdmin(SourceAdminMixin, admin.ModelAdmin):
    list_display = ("name", "slug", "ep_cost", "difficulty", "prerequisite_display")
    search_fields = ("name", "slug", "description")
    prepopulated_fields = {"slug": ("name",)}
    inlines = (CreatureCommandPrerequisiteInline,)


@admin.register(CharacterCreatureCommand)
class CharacterCreatureCommandAdmin(admin.ModelAdmin):
    list_display = ("creature", "command", "order")
    search_fields = ("creature__name_override", "creature__creature__name", "command__name", "command__slug")
    autocomplete_fields = ("creature", "command")
    list_select_related = ("creature", "creature__creature", "command")
    inlines = (CharacterCreatureCommandPrerequisiteInline,)


@admin.register(CharacterCreatureAttributeIncrease)
class CharacterCreatureAttributeIncreaseAdmin(admin.ModelAdmin):
    list_display = ("creature", "attribute", "amount")
    search_fields = ("creature__name_override", "creature__creature__name", "notes")
    autocomplete_fields = ("creature",)
    list_select_related = ("creature", "creature__creature")


@admin.register(CreatureCommandReference)
class CreatureCommandReferenceAdmin(admin.ModelAdmin):
    list_display = ("creature", "command", "order")
    search_fields = ("creature__name", "command__name", "command__slug")
    autocomplete_fields = ("creature", "command")
    list_select_related = ("creature", "command")


@admin.register(CreatureTrait)
class CreatureTraitAdmin(admin.ModelAdmin):
    list_display = ("creature", "trait", "trait_level")
    search_fields = ("creature__name", "trait__name")
    autocomplete_fields = ("creature", "trait")
    list_select_related = ("creature", "trait")
    inlines = (CreatureTraitChoiceInline,)


@admin.register(CreatureTraitChoice)
class CreatureTraitChoiceAdmin(
    SemanticTargetChoiceAdminMixin, admin.ModelAdmin,
):
    list_display = ("creature_trait", "definition", "selected_target_display")
    search_fields = ("creature_trait__creature__name", "creature_trait__trait__name", "definition__name")
    autocomplete_fields = CreatureTraitChoiceInline.autocomplete_fields
    list_select_related = ("creature_trait", "creature_trait__creature", "creature_trait__trait", "definition")


@admin.register(CharacterCreatureSkill)
class CharacterCreatureSkillAdmin(admin.ModelAdmin):
    list_display = ("creature", "skill", "level_override", "deviation")
    search_fields = ("creature__name_override", "creature__creature__name", "skill__name")
    autocomplete_fields = ("creature", "skill")
    list_select_related = ("creature", "creature__creature", "skill", "skill__attribute", "skill__category")


@admin.register(CharacterCreatureSpecialSkill)
class CharacterCreatureSpecialSkillAdmin(admin.ModelAdmin):
    list_display = ("creature", "skill", "value_override")
    search_fields = ("creature__name_override", "creature__creature__name", "skill__name", "skill__slug")
    autocomplete_fields = ("creature", "skill")
    list_select_related = ("creature", "creature__creature", "skill")


@admin.register(CharacterCreatureTrait)
class CharacterCreatureTraitAdmin(admin.ModelAdmin):
    list_display = ("creature", "trait", "trait_level", "active")
    search_fields = ("creature__name_override", "creature__creature__name", "trait__name", "base_trait__trait__name")
    autocomplete_fields = ("creature", "base_trait", "trait")
    list_select_related = ("creature", "creature__creature", "base_trait", "trait")
    inlines = (CharacterCreatureTraitChoiceInline,)


@admin.register(CharacterCreatureTraitChoice)
class CharacterCreatureTraitChoiceAdmin(
    SemanticTargetChoiceAdminMixin, admin.ModelAdmin,
):
    list_display = ("character_creature_trait", "definition", "selected_target_display")
    search_fields = (
        "character_creature_trait__creature__name_override",
        "character_creature_trait__creature__creature__name",
        "character_creature_trait__trait__name",
        "definition__name",
    )
    autocomplete_fields = CharacterCreatureTraitChoiceInline.autocomplete_fields
    list_select_related = (
        "character_creature_trait",
        "character_creature_trait__creature",
        "character_creature_trait__trait",
        "definition",
    )


@admin.register(UserSettings)
class UserSettingsAdmin(admin.ModelAdmin):
    """Admin configuration for per-user sheet integration settings."""

    list_display = (
        "user",
        "theme_mode",
        "print_include_inventory",
        "print_include_notes",
        "print_compact",
        "dice_enabled",
        "dddice_enabled",
        "dddice_room_id",
        "dddice_dice_box",
        "dddice_theme_id",
    )
    search_fields = ("user__username", "user__email", "dddice_room_id", "dddice_dice_box", "dddice_theme_id")
    list_filter = (
        "theme_mode", "print_compact", "dice_enabled", "dddice_enabled",
    )
    ordering = ("user",)
    fieldsets = (
        ("Benutzer", {"fields": ("user",)}),
        (
            "Charsheet",
            {
                "fields": (
                    "theme_mode",
                    "dice_enabled",
                    ("print_include_inventory", "print_include_notes", "print_compact"),
                    "password_changed_at",
                )
            },
        ),
        (
            "dddice",
            {
                "fields": (
                    "dddice_enabled",
                    "dddice_api_key",
                    "dddice_room_id",
                    "dddice_room_password",
                    "dddice_dice_box",
                    "dddice_theme_id",
                )
            },
        ),
    )
    autocomplete_fields = ("user",)
    list_select_related = ("user",)


@admin.register(Material)
class MaterialAdmin(SourceAdminMixin, admin.ModelAdmin):
    list_display = (
        "name",
        "slug",
        "price_multiplier",
        "ms_modifier",
        "weight_multiplier",
        "quality_overwrite",
        "quality_modifier",
        "apply_quality_effects",
    )
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


_install_inline_help(ProgressionRuleInline, help_texts=PROGRESSION_RULE_CHOICE_HELP)
_install_inline_help(TechniqueInline, help_texts=TECHNIQUE_CHOICE_HELP, labels=TECHNIQUE_LABELS)
_install_inline_help(
    TechniqueChoiceBlockInline,
    help_texts=TECHNIQUE_CHOICE_BLOCK_HELP,
    labels=TECHNIQUE_CHOICE_BLOCK_LABELS,
)
_install_inline_help(TechniqueChoiceDefinitionInline, help_texts=TECHNIQUE_CHOICE_DEFINITION_HELP)
_install_inline_help(RaceChoiceDefinitionInline, help_texts=RACE_CHOICE_DEFINITION_HELP, labels=RACE_CHOICE_DEFINITION_LABELS)
_install_inline_help(SpecializationInline, help_texts=SPECIALIZATION_CHOICE_HELP, labels=SPECIALIZATION_LABELS)
_install_inline_help(WeaponStatsInline, help_texts=WEAPON_CHOICE_HELP)
_install_inline_help(RangedWeaponStatsInline, help_texts=WEAPON_CHOICE_HELP)
_install_inline_help(ShieldStatsInline, help_texts=SHIELD_CHOICE_HELP)

_install_admin_help(AttributeAdmin, help_texts=ATTRIBUTE_CHOICE_HELP)
_install_admin_help(SkillCategoryAdmin, help_texts=SKILL_CATEGORY_CHOICE_HELP)
_install_admin_help(RaceAdmin, help_texts=SIZE_CLASS_HELP, labels=RACE_ADMIN_LABELS)
_install_admin_help(CharacterAdmin, help_texts=CHARACTER_CHOICE_HELP)
_install_admin_help(SchoolTypeAdmin, help_texts=SCHOOL_TYPE_CHOICE_HELP)
_install_admin_help(ProgressionRuleAdmin, help_texts=PROGRESSION_RULE_CHOICE_HELP)
_install_admin_help(SchoolAdmin, labels=SCHOOL_ADMIN_LABELS)
_install_admin_help(TechniqueAdmin, help_texts=TECHNIQUE_CHOICE_HELP, labels=TECHNIQUE_LABELS)
_install_admin_help(
    TechniqueChoiceBlockAdmin,
    help_texts=TECHNIQUE_CHOICE_BLOCK_HELP,
    labels=TECHNIQUE_CHOICE_BLOCK_LABELS,
)
_install_admin_help(TechniqueChoiceDefinitionAdmin, help_texts=TECHNIQUE_CHOICE_DEFINITION_HELP)
_install_admin_help(RaceChoiceDefinitionAdmin, help_texts=RACE_CHOICE_DEFINITION_HELP, labels=RACE_CHOICE_DEFINITION_LABELS)
_install_admin_help(SpecializationAdmin, help_texts=SPECIALIZATION_CHOICE_HELP, labels=SPECIALIZATION_LABELS)
_install_admin_help(ItemAdmin, help_texts=ITEM_CHOICE_HELP)
_install_admin_help(WeaponStatsAdmin, help_texts=WEAPON_CHOICE_HELP)
_install_admin_help(RangedWeaponStatsAdmin, help_texts=WEAPON_CHOICE_HELP)
_install_admin_help(ShieldStatsAdmin, help_texts=SHIELD_CHOICE_HELP)
_install_admin_help(TraitAdmin, help_texts=TRAIT_CHOICE_HELP)


class _ImmutableOwnershipAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(GameGroup)
class GameGroupAdmin(admin.ModelAdmin):
    list_display = ("name", "creator", "is_archived", "created_at")
    list_filter = ("is_archived",)
    search_fields = ("name", "creator__username")
    readonly_fields = ("name", "creator", "is_archived", "created_at")

    def has_delete_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False


@admin.register(GameGroupCreature)
class GameGroupCreatureAdmin(admin.ModelAdmin):
    list_display = ("id", "group", "creature", "character_creature", "vampire_mode", "vampire_state", "current_damage")
    list_filter = ("vampire_mode", "vampire_state")
    search_fields = ("group__name", "creature__name", "character_creature__name_override")
    autocomplete_fields = ("group", "creature", "character_creature")


@admin.register(GameGroupRole)
class GameGroupRoleAdmin(admin.ModelAdmin):
    list_display = ("group", "user", "role", "is_active", "granted_at", "revoked_at")
    list_filter = ("role", "is_active")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(GameGroupInvitation)
class GameGroupInvitationAdmin(admin.ModelAdmin):
    list_display = ("group", "character", "invited_by", "status", "created_at", "resolved_at")
    list_filter = ("status",)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(GameGroupMembership)
class GameGroupMembershipAdmin(admin.ModelAdmin):
    list_display = ("group", "character", "status", "joined_at", "ended_at")
    list_filter = ("status",)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ItemTransfer)
class ItemTransferAdmin(_ImmutableOwnershipAdmin):
    list_display = ("id", "item_provenance_id", "sender", "sender_group", "recipient", "status", "created_at", "expires_at")
    list_filter = ("status",)
    search_fields = ("item_provenance_id", "sender_snapshot", "recipient_snapshot", "item_snapshot")


@admin.register(ItemOwnershipEvent)
class ItemOwnershipEventAdmin(_ImmutableOwnershipAdmin):
    list_display = ("id", "item_provenance_id", "event_type", "actor", "from_character", "to_character", "created_at")
    list_filter = ("event_type",)
    search_fields = ("item_provenance_id", "details")


@admin.register(ItemPermissionGrant)
class ItemPermissionGrantAdmin(_ImmutableOwnershipAdmin):
    list_display = ("id", "item", "permission", "grantee", "ownership_version", "irrevocable", "granted_at", "revoked_at", "invalidated_at")
    list_filter = ("permission", "irrevocable")


@admin.register(ItemTransferNotification)
class ItemTransferNotificationAdmin(_ImmutableOwnershipAdmin):
    list_display = ("id", "user", "kind", "created_at", "read_at")
    list_filter = ("kind",)
