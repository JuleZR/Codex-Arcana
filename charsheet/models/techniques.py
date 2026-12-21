"""Technique rules and character technique choices."""

from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction

from ..constants import (
    MODIFIER_OPERATOR_CHOICES,
    MODIFIER_VISIBILITY_CHOICES,
    STACK_BEHAVIOR_CHOICES,
    TARGET_DOMAIN_CHOICES,
)
from .core import Skill, SkillCategory, Trait, Race, Attribute
from .items import Item
from .semantic_effects import SemanticEffectFields
from .progression import CharacterSchool, CharacterSchoolPath, School, SchoolPath, Specialization


class TechniqueChoiceBlock(models.Model):
    """A generic rule block that groups mutually limited technique picks."""

    school = models.ForeignKey(
        School,
        on_delete=models.CASCADE,
        related_name="technique_choice_blocks",
    )
    name = models.CharField(
        max_length=120,
        blank=True,
        default="",
        help_text="Short editor-facing label used to identify the rulebook choice block.",
    )
    level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Optional school level at which this choice block becomes relevant.",
    )
    path = models.ForeignKey(
        SchoolPath,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="technique_choice_blocks",
        help_text="Optional school path restriction for this block.",
    )
    min_choices = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(0)],
        help_text="Minimum number of techniques that must be learned from this block.",
    )
    max_choices = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        help_text="Maximum number of techniques that may be learned from this block.",
    )
    description = models.TextField(
        blank=True,
        default="",
        help_text="Rulebook wording that explains what the player must choose here.",
    )
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["school__name", "level", "sort_order", "name", "id"]

    def clean(self):
        """Keep school/path wiring and min/max choice semantics consistent."""
        super().clean()
        if self.path_id and self.school_id and self.path.school_id != self.school_id:
            raise ValidationError({"path": "The selected path must belong to the same school as the choice block."})
        if self.max_choices < self.min_choices:
            raise ValidationError({"max_choices": "max_choices must be greater than or equal to min_choices."})

    def __str__(self) -> str:
        label = self.name or self.description or "Choice Block"
        level = f" L{self.level}" if self.level is not None else ""
        path = f" [{self.path.name}]" if self.path_id else ""
        return f"{self.school.name}:{level}{path} {label}".strip()


class Technique(models.Model):
    """A school technique with acquisition, path, and activation metadata."""

    class TechniqueType(models.TextChoices):
        PASSIVE = "passive", "Passive"
        ACTIVE = "active", "Active"
        SITUATIONAL = "situational", "Situational"

    class AcquisitionType(models.TextChoices):
        AUTOMATIC = "automatic", "Automatic"
        CHOICE = "choice", "Choice"

    class ActionType(models.TextChoices):
        ACTION = "action", "Action"
        REACTION = "reaction", "Reaction"
        FREE = "free", "Free"
        PREPARATION = "preparation", "Preparation"

    class UsageType(models.TextChoices):
        AT_WILL = "at_will", "At Will"
        PER_SCENE = "per_scene", "Per Scene"
        PER_COMBAT = "per_combat", "Per Combat"
        PER_DAY = "per_day", "Per Day"

    class ChoiceTargetKind(models.TextChoices):
        """Describe which persistent build choice, if any, a technique requires."""

        NONE = "none", "None"
        SKILL = "skill", "Skill"
        SKILL_CATEGORY = "skill_category", "Skill Category"
        ITEM = "item", "Item"
        ITEM_CATEGORY = "item_category", "Item Category"
        SPECIALIZATION = "specialization", "Specialization"
        TEXT = "text", "Free Text"
        ENTITY = "entity", "Other Entity"

    name = models.CharField(max_length=200)
    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="techniques", blank=True, null=True)
    level = models.PositiveSmallIntegerField(blank=True, null=True)
    path = models.ForeignKey(SchoolPath, on_delete=models.PROTECT, null=True, blank=True, related_name="techniques")
    choice_block = models.ForeignKey(
        TechniqueChoiceBlock,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="techniques",
        help_text="Optional rule choice block that defines mandatory or limited technique picks.",
    )
    technique_type = models.CharField(max_length=20, choices=TechniqueType.choices, default=TechniqueType.PASSIVE)
    acquisition_type = models.CharField(max_length=20, choices=AcquisitionType.choices, default=AcquisitionType.AUTOMATIC)
    is_choice_placeholder = models.BooleanField(
        default=False,
        help_text="Mark placeholder rows such as 'choose one technique' or 'pick a skill'.",
    )
    choice_group = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text="Optional group key for alternative techniques or shared choice buckets on the same level.",
    )
    selection_notes = models.TextField(
        blank=True,
        default="",
        help_text="Short editor-facing note that explains what exactly must be chosen.",
    )
    choice_target_kind = models.CharField(
        max_length=20,
        choices=ChoiceTargetKind.choices,
        default=ChoiceTargetKind.NONE,
        help_text="Persistent choice type that must be stored for this technique, if any.",
    )
    choice_limit = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        help_text="How many persistent character choices this technique may store.",
    )
    choice_bonus_value = models.SmallIntegerField(
        default=0,
        help_text="Fixed computed bonus applied to the chosen skill.",
    )
    specialization_slot_grants = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "How many school-bound specialization slots this technique unlocks once it is "
            "learned and currently available."
        ),
    )
    granted_daemonic_power_tier = models.ForeignKey(
        "charsheet.DaemonicPowerTier",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="granting_techniques",
        verbose_name="Granted daemonic power tier",
        help_text="Grants exactly one character choice from this exact tier.",
    )
    target_choice_definition = models.ForeignKey(
        "TechniqueChoiceDefinition",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="targeting_techniques",
    )
    action_type = models.CharField(max_length=20, choices=ActionType.choices, null=True, blank=True)
    usage_type = models.CharField(max_length=20, choices=UsageType.choices, null=True, blank=True)
    activation_cost = models.PositiveSmallIntegerField(null=True, blank=True)
    activation_cost_resource = models.CharField(max_length=50, blank=True, default="")
    description = models.TextField(blank=True, default="")

    has_specification = models.BooleanField(default=False)

    class Meta:
        ordering = ["school__name", "level", "name"]
        constraints = [
            models.UniqueConstraint(fields=["school", "level", "name"], name="uniq_technique_school_level_name")
        ]

    def clean(self):
        """Validate path ownership, choice metadata, and activation consistency."""
        super().clean()
        if self.path_id and self.school_id and self.path.school_id != self.school_id:
            raise ValidationError({"path": "The selected path must belong to the technique school."})
        if self.choice_block_id:
            if self.choice_block.path_id is not None and self.choice_block.path_id != self.path_id:
                raise ValidationError({"choice_block": "A path-bound choice block must match the technique path."})
        if self.choice_target_kind == self.ChoiceTargetKind.NONE and self.choice_limit != 1:
            raise ValidationError({"choice_limit": "Non-choice techniques must keep the default choice limit of 1."})
        if self.is_choice_placeholder and not (self.choice_group or self.selection_notes):
            raise ValidationError(
                {
                    "selection_notes": (
                        "Choice placeholder techniques should explain the available choice "
                        "with an organizational group key or selection note."
                    )
                }
            )
        if self.choice_target_kind != self.ChoiceTargetKind.NONE and not (
            self.is_choice_placeholder or self.selection_notes or self.choice_group
        ):
            raise ValidationError(
                {
                    "selection_notes": (
                        "Choice techniques should document the permanent choice with notes "
                        "or an organizational choice group."
                    )
                }
            )
        if self.choice_bonus_value and self.choice_target_kind == self.ChoiceTargetKind.NONE:
            raise ValidationError({"choice_bonus_value": "Choice bonuses require an explicit choice target kind."})
        if self.choice_bonus_value and self.technique_type != self.TechniqueType.PASSIVE:
            raise ValidationError({"choice_bonus_value": "Fixed choice bonuses are only supported on passive techniques."})
        if self.technique_type == self.TechniqueType.PASSIVE:
            errors = {}
            if self.action_type:
                errors["action_type"] = "Passive techniques cannot define an action type."
            if self.usage_type:
                errors["usage_type"] = "Passive techniques cannot define a usage type."
            if self.activation_cost is not None:
                errors["activation_cost"] = "Passive techniques cannot define activation costs."
            if self.activation_cost_resource:
                errors["activation_cost_resource"] = "Passive techniques cannot define a cost resource."
            if errors:
                raise ValidationError(errors)
        if self.activation_cost_resource and self.activation_cost is None:
            raise ValidationError({"activation_cost": "Set an activation cost when a cost resource is defined."})

    def __str__(self) -> str:
        school_name = self.school.name if self.school_id and self.school else "RaceSkill"
        technique_name = self.name or "Unnamed Technique"
        path_suffix = f" [{self.path.name}]" if self.path_id and self.path else ""
        return f"{school_name}: {technique_name}{path_suffix}"


class TechniqueRequirement(models.Model):
    """One atomic prerequisite that must be met before a technique is available."""

    technique = models.ForeignKey(Technique, on_delete=models.CASCADE, related_name="requirements")
    minimum_school_level = models.PositiveSmallIntegerField(null=True, blank=True)
    required_technique = models.ForeignKey(
        Technique,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="required_for_requirements",
    )
    required_path = models.ForeignKey(
        SchoolPath,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="required_for_techniques",
    )
    required_skill = models.ForeignKey(
        Skill,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="required_for_techniques",
    )
    required_skill_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
    )
    required_trait = models.ForeignKey(
        Trait,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="required_for_techniques",
    )
    required_trait_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
    )

    class Meta:
        ordering = ["technique__school__name", "technique__level", "technique__name", "id"]

    def clean(self):
        """Require exactly one structured prerequisite family per requirement row."""
        super().clean()
        populated_fields = [
            self.minimum_school_level is not None,
            self.required_technique_id is not None,
            self.required_path_id is not None,
            self.required_skill_id is not None or self.required_skill_level is not None,
            self.required_trait_id is not None or self.required_trait_level is not None,
        ]
        if sum(populated_fields) != 1:
            raise ValidationError("Each technique requirement must define exactly one requirement type.")
        if self.required_technique_id and self.technique_id == self.required_technique_id:
            raise ValidationError({"required_technique": "A technique cannot require itself."})
        if (
            self.required_path_id
            and self.technique_id
            and self.required_path.school_id != self.technique.school_id
        ):
            raise ValidationError({"required_path": "A required path must belong to the same school as the technique."})
        if self.required_skill_id is None and self.required_skill_level is not None:
            raise ValidationError({"required_skill": "Set a skill when a required skill level is defined."})
        if self.required_skill_id is not None and self.required_skill_level is None:
            raise ValidationError({"required_skill_level": "Set a required skill level when a skill is defined."})
        if self.required_trait_id is None and self.required_trait_level is not None:
            raise ValidationError({"required_trait": "Set a trait when a required trait level is defined."})
        if self.required_trait_id is not None and self.required_trait_level is None:
            raise ValidationError({"required_trait_level": "Set a required trait level when a trait is defined."})

    def __str__(self) -> str:
        if self.minimum_school_level is not None:
            return f"{self.technique.name} requires school level {self.minimum_school_level}+"
        if self.required_technique_id is not None:
            return f"{self.technique.name} requires technique {self.required_technique.name}"
        if self.required_skill_id is not None:
            return f"{self.technique.name} requires skill {self.required_skill.name} {self.required_skill_level}+"
        if self.required_trait_id is not None:
            return f"{self.technique.name} requires trait {self.required_trait.name} {self.required_trait_level}+"
        return f"{self.technique.name} requires path {self.required_path.name}"


class TechniqueExclusion(models.Model):
    """A symmetric exclusion relation between two techniques."""

    technique = models.ForeignKey(Technique, on_delete=models.CASCADE, related_name="exclusions")
    excluded_technique = models.ForeignKey(Technique, on_delete=models.CASCADE, related_name="excluded_by")

    class Meta:
        ordering = ["technique__school__name", "technique__name", "excluded_technique__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["technique", "excluded_technique"],
                name="uniq_technique_exclusion_direction",
            ),
        ]

    def clean(self):
        """Block self-references and mirrored duplicate exclusions."""
        super().clean()
        if self.technique_id and self.excluded_technique_id and self.technique_id == self.excluded_technique_id:
            raise ValidationError({"excluded_technique": "A technique cannot exclude itself."})
        if (
            self.technique_id
            and self.excluded_technique_id
            and TechniqueExclusion.objects.exclude(pk=self.pk).filter(
                technique_id=self.excluded_technique_id,
                excluded_technique_id=self.technique_id,
            ).exists()
        ):
            raise ValidationError("This exclusion pair already exists in reverse order.")

    def __str__(self) -> str:
        return f"{self.technique.name} excludes {self.excluded_technique.name}"


class TechniqueChoiceDefinition(models.Model):
    """A generic persistent decision that must be stored for one technique."""

    technique = models.ForeignKey(
        Technique,
        on_delete=models.CASCADE,
        related_name="choice_definitions",
    )
    name = models.CharField(
        max_length=120,
        help_text="Readable label that identifies this choice requirement in rulebook terms.",
    )
    target_kind = models.CharField(
        max_length=20,
        choices=Technique.ChoiceTargetKind.choices,
        help_text="What kind of thing must be selected for this technique decision.",
    )
    description = models.TextField(
        blank=True,
        default="",
        help_text="Short rulebook prompt that explains what exactly must be chosen.",
    )
    min_choices = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(0)],
        help_text="Minimum number of stored selections required for this one decision.",
    )
    max_choices = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        help_text="Maximum number of stored selections allowed for this one decision.",
    )
    is_required = models.BooleanField(
        default=True,
        help_text="If enabled, the technique stays incomplete until this decision reaches min_choices.",
    )
    allowed_skill_category = models.ForeignKey(
        SkillCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="technique_choice_definitions",
        )
    allowed_skills = models.ManyToManyField(
        Skill, blank=True, related_name="+",
        verbose_name="Erlaubte Fähigkeiten",
        help_text=(
            "Nur diese Fähigkeiten stehen zur Wahl. Leer = keine feste Liste. "
            "Kategorie und Familie gelten zusätzlich."
        ),
    )
    allowed_skill_family = models.SlugField(
        max_length=50,
        blank=True,
        default=""
        )
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = [
            "technique__school__name",
            "technique__level",
            "technique__name",
            "sort_order",
            "name",
            "id",
        ]

    def clean(self):
        """Prevent empty or contradictory decision definitions."""
        super().clean()
        if self.target_kind == Technique.ChoiceTargetKind.NONE:
            raise ValidationError({"target_kind": "Choice definitions must point at a concrete target kind."})
        if self.max_choices < self.min_choices:
            raise ValidationError({"max_choices": "max_choices must be greater than or equal to min_choices."})
        if not self.is_required and self.min_choices != 0:
            raise ValidationError({"min_choices": "Optional choice definitions must use min_choices = 0."})
        if self.target_kind != Technique.ChoiceTargetKind.SKILL:
            if self.allowed_skill_category_id:
                raise ValidationError({
                    "allowed_skill_category": "This filter is only valid for skill choices."
                })
            if self.allowed_skill_family:
                raise ValidationError({
                    "allowed_skill_family": "This filter is only valid for skill choices."
                })

    def __str__(self) -> str:
        return f"{self.technique.name}: {self.name}"


class TechniqueSemanticEffect(models.Model):
    """Persisted new-system semantic effect attached directly to one technique."""

    target_schools = models.ManyToManyField(
        "charsheet.School", blank=True, related_name="technique_focus_effects",
    )
    target_aspects = models.ManyToManyField(
        "charsheet.Aspect", blank=True, related_name="technique_focus_effects",
    )

    technique = models.ForeignKey(Technique, on_delete=models.CASCADE, related_name="semantic_effects")
    sort_order = models.PositiveIntegerField(default=0)
    target_choice_definition = models.ForeignKey(
        TechniqueChoiceDefinition,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="semantic_effects",
    )
    target_skills = models.ManyToManyField(
        Skill,
        blank=True,
        related_name="technique_semantic_effects",
        help_text="Optional concrete skill targets. Use this instead of target_key for multi-skill effects.",
    )

    target_domain = models.CharField(max_length=40, choices=TARGET_DOMAIN_CHOICES, default="skill")
    target_key = models.CharField(max_length=120, blank=True, default="")
    operator = models.CharField(max_length=40, choices=MODIFIER_OPERATOR_CHOICES, default="flat_add")
    mode = models.CharField(max_length=20, default="flat")

    value = models.CharField(max_length=200, blank=True, default="")
    value_min = models.IntegerField(null=True, blank=True)
    value_max = models.IntegerField(null=True, blank=True)
    formula = models.CharField(max_length=200, blank=True, default="")

    scaling = models.JSONField(default=dict, blank=True)
    round_up = models.BooleanField(default=False, verbose_name="Aufrunden")
    round_down = models.BooleanField(
        default=False, verbose_name="Abrunden",
        help_text=(
            "Standard: mathematisch runden – "
            "ab einschließlich 0,5 aufrunden."
        ),
    )
    stack_behavior = models.CharField(max_length=40, choices=STACK_BEHAVIOR_CHOICES, default="stack")
    condition_set = models.JSONField(default=dict, blank=True)
    condition_races = models.ManyToManyField(
        Race,
        blank=True,
        related_name="technique_semantic_effect_conditions",
        help_text="Optional race condition. Leave empty to apply to every race.",
    )
    condition_schools = models.ManyToManyField(
        "charsheet.School",
        blank=True,
        related_name="+",
        help_text="Optional school condition. Leave empty to apply to every school.",
    )
    active_flag = models.BooleanField(default=True)
    priority = models.IntegerField(default=0)
    notes = models.TextField(blank=True, default="")
    rules_text = models.TextField(blank=True, default="")
    visibility = models.CharField(max_length=20, choices=MODIFIER_VISIBILITY_CHOICES, default="public")
    hidden = models.BooleanField(default=False)
    sheet_relevant = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["technique", "sort_order", "id"]

    def __str__(self) -> str:
        return f"{self.technique.name}: {self.target_domain}/{self.target_key} ({self.operator})"

    @staticmethod
    def _coerce_scalar(raw_value):
        """Coerce admin-entered text values into bool, int, float, JSON, or plain text."""
        import json

        text = str(raw_value or "").strip()
        if text == "":
            return None
        lowered = text.lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
        if lowered == "null":
            return None
        try:
            return json.loads(text)
        except (TypeError, ValueError, json.JSONDecodeError):
            pass
        try:
            return int(text)
        except (TypeError, ValueError):
            pass
        try:
            return float(text)
        except (TypeError, ValueError):
            pass
        return text

    def clean(self):
        """Validate JSON-like admin payloads before save."""
        super().clean()
        if self.round_up and self.round_down:
            raise ValidationError(
                {
                    "round_down": "Nur eine Rundungsoption aktivieren."
                }
            )
        if self.scaling is not None and not isinstance(self.scaling, dict):
            raise ValidationError({"scaling": "Scaling must be a JSON object."})
        if self.condition_set is not None and not isinstance(self.condition_set, dict):
            raise ValidationError({"condition_set": "Condition set must be a JSON object."})
        if self.metadata is not None and not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Metadata must be a JSON object."})
        if self.target_choice_definition_id and self.target_choice_definition.technique_id != self.technique_id:
            raise ValidationError(
                {"target_choice_definition": "The selected technique choice definition must belong to the same technique."}
            )
        # target_skills is an M2M field and is saved after model.clean().
        # Admin form validation enforces that either target_key, target_skills,
        # or target_choice_definition is provided.

    def to_modifier(self):
        """Materialize this persisted effect as one typed modifier instance."""
        from ..modifiers.definitions import (
            AttributeCapModifier,
            AttributeModifier,
            BaseModifier,
            CombatModifier,
            ConditionSet,
            CreatureMovementModifier,
            DerivedStatModifier,
            EconomyModifier,
            LanguageModifier,
            LearningSlotModifier,
            MovementModifier,
            PerceptionModifier,
            ProficiencyGroupModifier,
            ResourceModifier,
            ResistanceModifier,
            RuleFlagModifier,
            SkillModifier,
            SocialModifier,
            TraitModifier,
            WeaponRangeModifier,
        )
        from ..modifiers.targets import TargetResolver

        modifier_map = {
            "skill": SkillModifier,
            "skill_category": SkillModifier,
            "skill_rank": SkillModifier,
            "skill_rank_cap": SkillModifier,
            "trait": TraitModifier,
            "language": LanguageModifier,
            "proficiency_group": ProficiencyGroupModifier,
            "attribute": AttributeModifier,
            "attribute_cap": AttributeCapModifier,
            "derived_stat": DerivedStatModifier,
            "resource": ResourceModifier,
            "resistance": ResistanceModifier,
            "movement": MovementModifier,
            "creature_movement": CreatureMovementModifier,
            "combat": CombatModifier,
            "weapon_range": WeaponRangeModifier,
            "perception": PerceptionModifier,
            "economy": EconomyModifier,
            "social": SocialModifier,
            "rule_flag": RuleFlagModifier,
            "learning_slot": LearningSlotModifier,
        }
        metadata = dict(self.metadata or {})
        if self.pk and self.target_domain == "spell_focus":
            metadata["target_school_ids"] = list(
                self.target_schools.values_list("pk", flat=True)
            )
            metadata["target_aspect_ids"] = list(
                self.target_aspects.values_list("pk", flat=True)
            )
        if self.pk:
            metadata["semantic_effect_key"] = f"technique_effect:{self.pk}"
            metadata["semantic_effect_label"] = self.technique.name
            condition_race_ids = sorted(
                race.pk for race in self.condition_races.all()
            )
            if condition_race_ids:
                metadata["condition_race_ids"] = condition_race_ids
            condition_school_ids = sorted(
                school.pk for school in self.condition_schools.all()
            )
            if condition_school_ids:
                metadata["condition_school_ids"] = condition_school_ids
        if self.target_choice_definition_id:
            metadata["choice_binding"] = {
                "kind": "technique_choice_definition",
                "id": int(self.target_choice_definition_id),
            }
        if self.pk:
            selected_skill_slugs = sorted(
                skill.slug for skill in self.target_skills.all()
            )
            if selected_skill_slugs:
                metadata["target_skill_slugs"] = selected_skill_slugs
        if self.technique.has_specification and "skill_specification_source" not in metadata:
            metadata["skill_specification_source"] = "technique_specification"
        resolved_target = TargetResolver.resolve(self.target_domain, self.target_key, metadata)
        for key, values in resolved_target.context_requirements.items():
            if key == "weapon_types":
                metadata.setdefault("target_weapon_type", list(values))
            elif key == "weapon_skill_slugs":
                metadata.setdefault("target_weapon_skill", list(values))
            elif key == "weapon_categories":
                metadata.setdefault("target_weapon_category", list(values))
            elif key == "weapon_ids":
                metadata.setdefault("target_weapon_id", list(values))
        modifier_cls = modifier_map.get(resolved_target.domain, BaseModifier)
        return modifier_cls(
            source_type="technique",
            source_id=str(self.technique_id),
            target_domain=resolved_target.domain,
            target_key=resolved_target.key,
            mode=self.mode,
            value=self._coerce_scalar(self.value),
            value_min=self.value_min,
            value_max=self.value_max,
            formula=self.formula,
            scaling={
                **dict(self.scaling or {}),
                "round_up": self.round_up,
                "round_down": self.round_down,
            },
            operator=self.operator,
            stack_behavior=self.stack_behavior,
            condition_set=ConditionSet(**dict(self.condition_set or {})),
            active_flag=bool(self.active_flag),
            priority=int(self.priority),
            notes=self.notes,
            rules_text=self.rules_text,
            visibility=self.visibility,
            hidden=bool(self.hidden),
            sheet_relevant=bool(self.sheet_relevant),
            metadata=metadata,
        )


class RaceChoiceDefinition(models.Model):
    """A persistent decision that belongs directly to one race."""

    race = models.ForeignKey(
        Race,
        on_delete=models.CASCADE,
        related_name="choice_definitions",
    )
    name = models.CharField(
        max_length=120,
        help_text="Readable label that identifies this race choice in rulebook terms.",
    )
    target_kind = models.CharField(
        max_length=20,
        choices=Technique.ChoiceTargetKind.choices,
        help_text="What kind of thing must be selected for this race decision.",
    )
    description = models.TextField(
        blank=True,
        default="",
        help_text="Short rulebook prompt that explains what exactly must be chosen.",
    )
    min_choices = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(0)],
        help_text="Minimum number of stored selections required for this race decision.",
    )
    max_choices = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        help_text="Maximum number of stored selections allowed for this race decision.",
    )
    is_required = models.BooleanField(
        default=True,
        help_text="If enabled, the race stays incomplete until this decision reaches min_choices.",
    )
    allowed_skill_category = models.ForeignKey(
        SkillCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="race_choice_definitions",
    )
    allowed_skills = models.ManyToManyField(
        Skill, blank=True, related_name="+",
        verbose_name="Erlaubte Fähigkeiten",
        help_text=(
            "Nur diese Fähigkeiten stehen zur Wahl. Leer = keine feste Liste. "
            "Kategorie und Familie gelten zusätzlich."
        ),
    )
    allowed_skill_family = models.SlugField(
        max_length=50,
        blank=True,
        default="",
    )
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["race__name", "sort_order", "name", "id"]

    def clean(self):
        """Prevent empty or contradictory race decision definitions."""
        super().clean()
        if self.target_kind == Technique.ChoiceTargetKind.NONE:
            raise ValidationError({"target_kind": "Choice definitions must point at a concrete target kind."})
        if self.max_choices < self.min_choices:
            raise ValidationError({"max_choices": "max_choices must be greater than or equal to min_choices."})
        if not self.is_required and self.min_choices != 0:
            raise ValidationError({"min_choices": "Optional choice definitions must use min_choices = 0."})
        if self.target_kind != Technique.ChoiceTargetKind.SKILL:
            if self.allowed_skill_category_id:
                raise ValidationError({
                    "allowed_skill_category": "This filter is only valid for skill choices."
                })
            if self.allowed_skill_family:
                raise ValidationError({
                    "allowed_skill_family": "This filter is only valid for skill choices."
                })

    def __str__(self) -> str:
        return f"{self.race.name}: {self.name}"


class CharacterTechnique(models.Model):
    """Explicitly learned technique ownership for one character."""

    character = models.ForeignKey("Character", on_delete=models.CASCADE, related_name="learned_techniques")
    technique = models.ForeignKey(Technique, on_delete=models.CASCADE, related_name="character_techniques")
    learned_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    specification_value = models.CharField(max_length=100, blank=True, default="")

    class Meta:
        ordering = ["character", "technique__school__name", "technique__level", "technique__name"]
        constraints = [
            models.UniqueConstraint(fields=["character", "technique"], name="uniq_character_technique")
        ]

    def clean(self):
        """Validate that the character knows the school and persisted path fits."""
        super().clean()
        if self.character_id and self.technique_id and not CharacterSchool.objects.filter(
            character_id=self.character_id,
            school_id=self.technique.school_id,
        ).exists():
            raise ValidationError({"technique": "A character can only learn techniques from learned schools."})
        if self.character_id and self.technique_id and self.technique.path_id:
            selected_path = CharacterSchoolPath.objects.filter(
                character_id=self.character_id,
                school_id=self.technique.school_id,
            ).first()
            if (
                selected_path
                and selected_path.path_id != self.technique.path_id
            ):
                if not self.character.career_path_purchases.filter(
                    step__technique_id=self.technique_id
                ).exists():
                    raise ValidationError(
                        {
                            "technique": "The persisted school path does not allow this technique."
                        }
                    )

    def __str__(self) -> str:
        return f"{self.character.name} learned {self.technique.name}"


class CharacterTechniqueChoice(models.Model):
    """A persistent character-bound choice made for one technique."""

    character = models.ForeignKey("Character", on_delete=models.CASCADE, related_name="technique_choices")
    technique = models.ForeignKey(Technique, on_delete=models.CASCADE, related_name="character_choices")
    definition = models.ForeignKey(
        TechniqueChoiceDefinition,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="character_choices",
    )
    selected_skill = models.ForeignKey(
        Skill,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_technique_choices",
    )
    selected_specification = models.CharField(
        max_length=25, blank=True, default="",
    )
    selected_skill_category = models.ForeignKey(
        SkillCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_technique_choices",
    )
    selected_item = models.ForeignKey(
        "Item",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_technique_choices",
    )
    selected_item_category = models.CharField(max_length=30, blank=True, default="")
    selected_specialization = models.ForeignKey(
        Specialization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_technique_choices",
    )
    selected_text = models.CharField(max_length=255, blank=True, default="")
    selected_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="character_technique_choice_targets",
    )
    selected_object_id = models.PositiveBigIntegerField(null=True, blank=True)
    selected_entity = GenericForeignKey("selected_content_type", "selected_object_id")

    class Meta:
        ordering = ["character__name", "technique__school__name", "technique__level", "technique__name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "character", "technique", "selected_skill",
                    "selected_specification",
                ],
                condition=models.Q(selected_skill__isnull=False),
                name="uniq_character_technique_selected_skill",
            ),
            models.UniqueConstraint(
                fields=["character", "technique", "definition", "selected_skill_category"],
                condition=models.Q(selected_skill_category__isnull=False),
                name="uniq_character_technique_selected_category",
            ),
            models.UniqueConstraint(
                fields=["character", "technique", "definition", "selected_item"],
                condition=models.Q(selected_item__isnull=False),
                name="uniq_character_technique_selected_item",
            ),
            models.UniqueConstraint(
                fields=["character", "technique", "definition", "selected_item_category"],
                condition=~models.Q(selected_item_category=""),
                name="uniq_character_technique_selected_item_category",
            ),
            models.UniqueConstraint(
                fields=["character", "technique", "definition", "selected_content_type", "selected_object_id"],
                condition=models.Q(selected_object_id__isnull=False),
                name="uniq_character_technique_selected_entity",
            ),
        ]

    def clean(self):
        """Validate stored choice targets with model-local technique and school checks."""
        super().clean()
        if self.selected_content_type_id and self.selected_object_id is None:
            raise ValidationError({"selected_object_id": "Set an object id when selecting another entity."})
        if self.selected_object_id is not None and not self.selected_content_type_id:
            raise ValidationError({"selected_content_type": "Select a content type when using another entity."})
        populated_targets = [
            self.selected_skill_id is not None,
            self.selected_skill_category_id is not None,
            self.selected_item_id is not None,
            bool(self.selected_item_category),
            self.selected_specialization_id is not None,
            bool(self.selected_text),
            self.selected_object_id is not None,
        ]
        if sum(populated_targets) != 1:
            raise ValidationError("A technique choice must select exactly one persistent target.")
        if self.definition_id and self.technique_id and self.definition.technique_id != self.technique_id:
            raise ValidationError({"definition": "The selected choice definition must belong to the same technique."})
        expected_kind = self._expected_target_kind()
        if self.technique_id and expected_kind == Technique.ChoiceTargetKind.NONE:
            raise ValidationError({"technique": "This technique does not store persistent character choices."})
        self._validate_target_kind(expected_kind)
        self._validate_skill_specification()
        self._validate_allowed_skill()
        if (
            self.definition_id
            and expected_kind == Technique.ChoiceTargetKind.SKILL
            and self.selected_skill_id
        ):
            if (
                self.definition.allowed_skill_category_id
                and self.selected_skill.category_id != self.definition.allowed_skill_category_id
            ):
                raise ValidationError({
                    "selected_skill": "The selected skill does not belong to the allowed skill category."
                })

            if (
                self.definition.allowed_skill_family
                and not self.selected_skill.belongs_to_family(
                    self.definition.allowed_skill_family
                )
            ):
                raise ValidationError({
                    "selected_skill": "The selected skill does not belong to the allowed skill family."
                })
        if self.character_id and self.technique_id:
            if not CharacterSchool.objects.filter(
                character_id=self.character_id,
                school_id=self.technique.school_id,
            ).exists():
                raise ValidationError({"technique": "Persistent choices require the character to know the technique's school."})
            if self.technique.path_id:
                selected_path = CharacterSchoolPath.objects.filter(
                    character_id=self.character_id,
                    school_id=self.technique.school_id,
                ).first()
                if selected_path and selected_path.path_id != self.technique.path_id:
                    if not self.character.career_path_purchases.filter(
                        step__technique_id=self.technique_id,
                    ).exists():
                        raise ValidationError({
                            "technique": "Die Laufbahn erlaubt diese Technikwahl nicht.",
                        })
            if self.definition_id:
                existing_count = (
                    CharacterTechniqueChoice.objects.filter(
                        character_id=self.character_id,
                        technique_id=self.technique_id,
                        definition_id=self.definition_id,
                    )
                    .exclude(pk=self.pk)
                    .count()
                )
                if existing_count >= self.definition.max_choices:
                    raise ValidationError(
                        {"definition": "The configured choice limit for this technique decision has already been reached."}
                    )
            elif self.technique.choice_definitions.filter(is_active=True).exists():
                raise ValidationError({"definition": "This technique uses explicit choice definitions. Pick one definition."})
            existing_count = (
                CharacterTechniqueChoice.objects.filter(
                    character_id=self.character_id,
                    technique_id=self.technique_id,
                    definition__isnull=True,
                )
                .exclude(pk=self.pk)
                .count()
            )
            if not self.definition_id and existing_count >= self.technique.choice_limit:
                raise ValidationError({"technique": "The configured choice limit for this technique has already been reached."})
        if self.definition_id and self.character_id:
            existing = CharacterTechniqueChoice.objects.filter(
                character=self.character,
                technique=self.technique,
                definition=self.definition,
            )

            if self.pk:
                existing = existing.exclude(pk=self.pk)

        if (self.character_id and self.selected_specialization_id
                and not self.selected_specialization.allow_multiple):
            duplicate_specialization_choice = CharacterTechniqueChoice.objects.filter(
                character_id=self.character_id,
                selected_specialization_id=self.selected_specialization_id,
            ).exclude(pk=self.pk)
            if duplicate_specialization_choice.exists():
                raise ValidationError(
                    {"selected_specialization": "This specialization has already been chosen for this character."}
                )

    def save(self, *args, **kwargs):
        from .progression import CharacterSpecialization

        Character = self._meta.get_field("character").remote_field.model
        with transaction.atomic():
            Character.objects.select_for_update().get(pk=self.character_id)
            if self.selected_specialization_id:
                self.full_clean()
            result = super().save(*args, **kwargs)
            if self.selected_specialization_id:
                CharacterSpecialization.objects.filter(
                    source_choice=self,
                ).exclude(
                    specialization_id=self.selected_specialization_id,
                ).delete()
                CharacterSpecialization.objects.update_or_create(
                    source_choice=self,
                    defaults={
                        "character_id": self.character_id,
                        "specialization_id": self.selected_specialization_id,
                        "source_technique_id": self.technique_id,
                    },
                )
            else:
                CharacterSpecialization.objects.filter(
                    source_choice=self,
                ).delete()
            return result

    def _expected_target_kind(self):
        """Return the target kind enforced by the definition or legacy technique fields."""
        if self.definition_id:
            return self.definition.target_kind
        if self.technique_id:
            return self.technique.choice_target_kind
        return Technique.ChoiceTargetKind.NONE

    def _validate_allowed_skill(self):
        if self.definition_id and self.selected_skill_id:
            allowed = self.definition.allowed_skills.all()
            if allowed and self.selected_skill_id not in {
                s.pk for s in allowed
            }:
                raise ValidationError({
                    "selected_skill": "Diese Fähigkeit steht nicht zur Wahl."
                })

    def _validate_target_kind(self, expected_kind):
        """Ensure the selected target fields match the configured choice kind."""
        errors = {}
        allowed_item_categories = {
            choice for choice, _label in Item.type_choices()}
        target_field_by_kind = {
            Technique.ChoiceTargetKind.SKILL: "selected_skill",
            Technique.ChoiceTargetKind.SKILL_CATEGORY: "selected_skill_category",
            Technique.ChoiceTargetKind.ITEM: "selected_item",
            Technique.ChoiceTargetKind.ITEM_CATEGORY: "selected_item_category",
            Technique.ChoiceTargetKind.SPECIALIZATION: "selected_specialization",
            Technique.ChoiceTargetKind.TEXT: "selected_text",
            Technique.ChoiceTargetKind.ENTITY: "selected_content_type",
        }
        required_field = target_field_by_kind.get(expected_kind)
        if required_field is None:
            raise ValidationError({"technique": "Unsupported choice target kind."})
        if expected_kind == Technique.ChoiceTargetKind.ITEM_CATEGORY and (
            not self.selected_item_category or self.selected_item_category not in allowed_item_categories
        ):
            errors["selected_item_category"] = "Select a valid item category."
        elif expected_kind == Technique.ChoiceTargetKind.SPECIALIZATION:
            if self.selected_specialization_id is None:
                errors["selected_specialization"] = "This technique requires a specialization choice."
            elif self.technique_id and self.selected_specialization.school_id != self.technique.school_id:
                errors["selected_specialization"] = "The selected specialization must belong to the same school."
        elif expected_kind == Technique.ChoiceTargetKind.ENTITY:
            if not self.selected_content_type_id or self.selected_object_id is None:
                errors["selected_content_type"] = "This technique requires another entity target."
        elif expected_kind == Technique.ChoiceTargetKind.TEXT:
            if not self.selected_text:
                errors["selected_text"] = "This technique requires a free-text choice."
        elif getattr(self, f"{required_field}_id", None) is None and not getattr(self, required_field):
            errors[required_field] = f"This technique requires a {expected_kind.replace('_', ' ')} choice."

        disallowed_fields = {
            "selected_skill",
            "selected_skill_category",
            "selected_item",
            "selected_item_category",
            "selected_specialization",
            "selected_text",
            "selected_content_type",
            "selected_object_id",
        } - {required_field}
        if expected_kind == Technique.ChoiceTargetKind.ENTITY:
            disallowed_fields -= {"selected_object_id"}
        for field_name in disallowed_fields:
            value = getattr(self, field_name)
            if value not in (None, "", 0):
                errors[field_name] = "This field does not match the configured choice kind."
        if errors:
            raise ValidationError(errors)

    def _validate_skill_specification(self):
        """Keep specifications attached to a matching skill target."""
        self.selected_specification = self.selected_specification.strip()
        if self.selected_specification and (
            not self.selected_skill_id
            or not self.selected_skill.requires_specification
            or self.selected_specification == "*"
        ):
            raise ValidationError({
                "selected_specification": (
                    "Choose a concrete specification for a specified skill."
                ),
            })
        if self.selected_specification and self.character_id:
            scope = (
                {"technique_id": self.technique_id}
                if isinstance(self, CharacterTechniqueChoice)
                else {"definition_id": self.definition_id}
            )
            if type(self).objects.filter(
                character_id=self.character_id,
                selected_skill_id=self.selected_skill_id,
                selected_specification__iexact=self.selected_specification,
                **scope,
            ).exclude(pk=self.pk).exists():
                raise ValidationError({
                    "selected_specification": (
                        "This skill specification has already been chosen."
                    ),
                })

    def selected_target_display(self) -> str:
        """Return a readable label for the chosen target."""
        if self.selected_skill_id:
            specification = getattr(self, "selected_specification", "")
            if specification:
                name = self.selected_skill.name.replace(
                    "[Specification]", "",
                ).rstrip(": ")
                return f"{name}: {specification}"
            return self.selected_skill.name
        if self.selected_skill_category_id:
            return self.selected_skill_category.name
        if self.selected_item_id:
            return self.selected_item.name
        if self.selected_item_category:
            return self.selected_item_category
        if self.selected_specialization_id:
            return self.selected_specialization.name
        if self.selected_text:
            return self.selected_text
        if self.selected_entity is not None:
            return str(self.selected_entity)
        return "-"

    def __str__(self) -> str:
        return f"{self.character.name} -> {self.technique.name}: {self.selected_target_display()}"


class SpecializationChoiceDefinition(models.Model):
    """A persistent decision required by each specialization instance."""

    specialization = models.ForeignKey(
        Specialization,
        on_delete=models.CASCADE,
        related_name="choice_definitions",
    )
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    target_kind = models.CharField(
        max_length=20, choices=Technique.ChoiceTargetKind.choices
    )
    min_choices = models.PositiveSmallIntegerField(default=1)
    max_choices = models.PositiveSmallIntegerField(
        default=1, validators=[MinValueValidator(1)]
    )
    is_required = models.BooleanField(default=True)
    allowed_skill_category = models.ForeignKey(
        SkillCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="specialization_choice_definitions",
    )
    allowed_skills = models.ManyToManyField(
        Skill, blank=True, related_name="+",
        verbose_name="Erlaubte Fähigkeiten",
        help_text=(
            "Nur diese Fähigkeiten stehen zur Wahl. Leer = keine feste Liste. "
            "Kategorie und Familie gelten zusätzlich."
        ),
    )
    allowed_skill_family = models.SlugField(
        max_length=50, blank=True, default=""
    )
    unique_per_character = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["specialization", "sort_order", "name", "id"]

    def clean(self):
        super().clean()
        if self.target_kind == Technique.ChoiceTargetKind.NONE:
            raise ValidationError(
                {"target_kind": "Select a concrete target kind."}
            )
        if self.max_choices < self.min_choices:
            raise ValidationError(
                {"max_choices": "Maximum must be at least the minimum."}
            )
        if not self.is_required and self.min_choices != 0:
            raise ValidationError(
                {"min_choices": "Optional choices must use a minimum of zero."}
            )
        if self.target_kind != Technique.ChoiceTargetKind.SKILL:
            if self.allowed_skill_category_id or self.allowed_skill_family:
                raise ValidationError("Skill filters require a skill choice.")

    def __str__(self):
        return f"{self.specialization.name}: {self.name}"


class CharacterSpecializationChoice(models.Model):
    """One chosen target owned by a concrete specialization instance."""

    character_specialization = models.ForeignKey(
        "CharacterSpecialization",
        on_delete=models.CASCADE,
        related_name="choices",
    )
    definition = models.ForeignKey(
        SpecializationChoiceDefinition,
        on_delete=models.CASCADE,
        related_name="character_choices",
    )
    selected_skill = models.ForeignKey(
        Skill,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    selected_character_skill = models.ForeignKey(
        "CharacterSkill",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="specialization_choices",
    )
    selected_skill_category = models.ForeignKey(
        SkillCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    selected_item = models.ForeignKey(
        Item, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    selected_item_category = models.CharField(
        max_length=30, blank=True, default=""
    )
    selected_specialization = models.ForeignKey(
        Specialization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    selected_text = models.CharField(max_length=255, blank=True, default="")
    selected_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
    )
    selected_object_id = models.PositiveBigIntegerField(null=True, blank=True)
    selected_entity = GenericForeignKey(
        "selected_content_type", "selected_object_id"
    )

    class Meta:
        ordering = ["character_specialization", "definition__sort_order", "id"]

    @property
    def technique(self):
        """Supply school ownership to the existing generic target validator."""
        return self.character_specialization.specialization

    @property
    def technique_id(self):
        return self.character_specialization.specialization_id

    def selected_target_display(self):
        if self.selected_character_skill_id:
            skill = self.selected_character_skill.skill
            name = skill.name.replace("[Specification]", "").rstrip(": ")
            return f"{name}: {self.selected_character_skill.specification}"
        return CharacterTechniqueChoice.selected_target_display(self)

    def clean(self):
        super().clean()
        if not self.definition_id:
            return
        if (
            not self.character_specialization_id
            and "character_specialization" not in self._state.fields_cache
        ):
            return
        entry = self.character_specialization
        if self.selected_character_skill_id:
            character_skill = self.selected_character_skill
            if (
                character_skill.character_id != entry.character_id
                or character_skill.skill_id != self.selected_skill_id
                or not character_skill.skill.requires_specification
                or character_skill.specification.strip() in {"", "*"}
            ):
                raise ValidationError({
                    "selected_character_skill": (
                        "Choose a specified skill belonging to this character."
                    ),
                })
        if self.definition.specialization_id != entry.specialization_id:
            raise ValidationError(
                {"definition": "Choice must belong to this specialization."}
            )
        if not self.definition.is_active:
            raise ValidationError(
                {"definition": "This choice definition is inactive."}
            )
        CharacterTechniqueChoice._validate_target_kind(
            self, self.definition.target_kind
        )
        CharacterTechniqueChoice._validate_allowed_skill(self)
        if self.selected_skill_id:
            if (
                self.definition.allowed_skill_category_id
                and self.selected_skill.category_id
                != self.definition.allowed_skill_category_id
            ):
                raise ValidationError(
                    {
                        "selected_skill": (
                            "Skill is outside the allowed category."
                        ),
                    }
                )
            if (
                self.definition.allowed_skill_family
                and not self.selected_skill.belongs_to_family(
                    self.definition.allowed_skill_family
                )
            ):
                raise ValidationError(
                    {"selected_skill": "Skill is outside the allowed family."}
                )
        if (
            self.definition.target_kind == Technique.ChoiceTargetKind.ENTITY
            and self.selected_entity is None
        ):
            raise ValidationError(
                {"selected_object_id": "The selected entity does not exist."}
            )
        if getattr(self, "_defer_choice_limits", False):
            return
        siblings = (
            type(self)
            .objects.filter(
                character_specialization=entry,
                definition=self.definition,
            )
            .exclude(pk=self.pk)
        )
        if siblings.count() >= self.definition.max_choices:
            raise ValidationError(
                {"definition": "Maximum number of choices reached."}
            )
        target_fields = (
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
        values = {field: getattr(self, field) for field in target_fields}
        duplicates = (
            type(self)
            .objects.filter(definition=self.definition, **values)
            .exclude(pk=self.pk)
        )
        if self.definition.unique_per_character:
            duplicates = duplicates.filter(
                character_specialization__character_id=entry.character_id
            )
        else:
            duplicates = duplicates.filter(character_specialization=entry)
        if duplicates.exists():
            raise ValidationError("This target has already been chosen.")

    def save(self, *args, **kwargs):
        Character = self.character_specialization._meta.get_field(
            "character"
        ).remote_field.model
        with transaction.atomic():
            Character.objects.select_for_update().get(
                pk=self.character_specialization.character_id
            )
            self._defer_choice_limits = False
            self.full_clean()
            return super().save(*args, **kwargs)

    def __str__(self):
        return (
            f"{self.character_specialization}: "
            f"{self.selected_target_display()}"
        )


class CharacterRaceChoice(models.Model):
    """A persistent character-bound choice made for the active race."""

    character = models.ForeignKey("Character", on_delete=models.CASCADE, related_name="race_choices")
    definition = models.ForeignKey(
        RaceChoiceDefinition,
        on_delete=models.CASCADE,
        related_name="character_choices",
    )
    selected_skill = models.ForeignKey(
        Skill,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_race_choices",
    )
    selected_specification = models.CharField(
        max_length=25, blank=True, default="",
    )
    selected_skill_category = models.ForeignKey(
        SkillCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_race_choices",
    )
    selected_item = models.ForeignKey(
        "Item",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_race_choices",
    )
    selected_item_category = models.CharField(max_length=30, blank=True, default="")
    selected_specialization = models.ForeignKey(
        Specialization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_race_choices",
    )
    selected_text = models.CharField(max_length=255, blank=True, default="")
    selected_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="character_race_choice_targets",
    )
    selected_object_id = models.PositiveBigIntegerField(null=True, blank=True)
    selected_entity = GenericForeignKey("selected_content_type", "selected_object_id")

    class Meta:
        ordering = ["character__name", "definition__race__name", "definition__sort_order", "definition__name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "character", "definition", "selected_skill",
                    "selected_specification",
                ],
                condition=models.Q(selected_skill__isnull=False),
                name="uniq_character_race_choice_selected_skill",
            ),
            models.UniqueConstraint(
                fields=["character", "definition", "selected_skill_category"],
                condition=models.Q(selected_skill_category__isnull=False),
                name="uniq_character_race_choice_selected_category",
            ),
            models.UniqueConstraint(
                fields=["character", "definition", "selected_item"],
                condition=models.Q(selected_item__isnull=False),
                name="uniq_character_race_choice_selected_item",
            ),
            models.UniqueConstraint(
                fields=["character", "definition", "selected_specialization"],
                condition=models.Q(selected_specialization__isnull=False),
                name="uniq_character_race_choice_selected_specialization",
            ),
            models.UniqueConstraint(
                fields=["character", "definition", "selected_item_category"],
                condition=~models.Q(selected_item_category=""),
                name="uniq_character_race_choice_selected_item_category",
            ),
            models.UniqueConstraint(
                fields=["character", "definition", "selected_content_type", "selected_object_id"],
                condition=models.Q(selected_object_id__isnull=False),
                name="uniq_character_race_choice_selected_entity",
            ),
        ]

    def clean(self):
        """Validate stored race choice targets with model-local checks only."""
        super().clean()
        if self.selected_content_type_id and self.selected_object_id is None:
            raise ValidationError({"selected_object_id": "Set an object id when selecting another entity."})
        if self.selected_object_id is not None and not self.selected_content_type_id:
            raise ValidationError({"selected_content_type": "Select a content type when using another entity."})
        populated_targets = [
            self.selected_skill_id is not None,
            self.selected_skill_category_id is not None,
            self.selected_item_id is not None,
            bool(self.selected_item_category),
            self.selected_specialization_id is not None,
            bool(self.selected_text),
            self.selected_object_id is not None,
        ]
        if sum(populated_targets) != 1:
            raise ValidationError("A race choice must select exactly one persistent target.")
        if self.character_id and self.definition_id and self.character.race_id != self.definition.race_id:
            raise ValidationError({"definition": "The selected race choice definition must belong to the character's race."})
        expected_kind = self.definition.target_kind if self.definition_id else Technique.ChoiceTargetKind.NONE
        if expected_kind == Technique.ChoiceTargetKind.NONE:
            raise ValidationError({"definition": "This race choice definition must point at a concrete target kind."})
        self._validate_target_kind(expected_kind)
        CharacterTechniqueChoice._validate_skill_specification(self)
        CharacterTechniqueChoice._validate_allowed_skill(self)
        if (
            self.definition_id
            and expected_kind == Technique.ChoiceTargetKind.SKILL
            and self.selected_skill_id
        ):
            if (
                self.definition.allowed_skill_category_id
                and self.selected_skill.category_id != self.definition.allowed_skill_category_id
            ):
                raise ValidationError({
                    "selected_skill": "The selected skill does not belong to the allowed skill category."
                })
            if (
                self.definition.allowed_skill_family
                and not self.selected_skill.belongs_to_family(
                    self.definition.allowed_skill_family
                )
            ):
                raise ValidationError({
                    "selected_skill": "The selected skill does not belong to the allowed skill family."
                })
        if self.definition_id and self.character_id:
            existing = CharacterRaceChoice.objects.filter(
                character=self.character,
                definition=self.definition,
            )
            if self.pk:
                existing = existing.exclude(pk=self.pk)
            if self.definition.max_choices and existing.count() >= self.definition.max_choices:
                raise ValidationError("Maximum number of choices for this race definition exceeded.")

    def _validate_target_kind(self, expected_kind):
        """Ensure the selected target fields match the configured race choice kind."""
        errors = {}
        allowed_item_categories = {
            choice for choice, _label in Item.type_choices()}
        target_field_by_kind = {
            Technique.ChoiceTargetKind.SKILL: "selected_skill",
            Technique.ChoiceTargetKind.SKILL_CATEGORY: "selected_skill_category",
            Technique.ChoiceTargetKind.ITEM: "selected_item",
            Technique.ChoiceTargetKind.ITEM_CATEGORY: "selected_item_category",
            Technique.ChoiceTargetKind.SPECIALIZATION: "selected_specialization",
            Technique.ChoiceTargetKind.TEXT: "selected_text",
            Technique.ChoiceTargetKind.ENTITY: "selected_content_type",
        }
        required_field = target_field_by_kind.get(expected_kind)
        if required_field is None:
            raise ValidationError({"definition": "Unsupported race choice target kind."})
        if expected_kind == Technique.ChoiceTargetKind.ITEM_CATEGORY and (
            not self.selected_item_category or self.selected_item_category not in allowed_item_categories
        ):
            errors["selected_item_category"] = "Select a valid item category."
        elif expected_kind == Technique.ChoiceTargetKind.ENTITY:
            if not self.selected_content_type_id or self.selected_object_id is None:
                errors["selected_content_type"] = "This race choice requires another entity target."
        elif expected_kind == Technique.ChoiceTargetKind.TEXT:
            if not self.selected_text:
                errors["selected_text"] = "This race choice requires a free-text choice."
        elif getattr(self, f"{required_field}_id", None) is None and not getattr(self, required_field):
            errors[required_field] = f"This race choice requires a {expected_kind.replace('_', ' ')} selection."

        disallowed_fields = {
            "selected_skill",
            "selected_skill_category",
            "selected_item",
            "selected_item_category",
            "selected_specialization",
            "selected_text",
            "selected_content_type",
            "selected_object_id",
        } - {required_field}
        if expected_kind == Technique.ChoiceTargetKind.ENTITY:
            disallowed_fields -= {"selected_object_id"}
        for field_name in disallowed_fields:
            value = getattr(self, field_name)
            if value not in (None, "", 0):
                errors[field_name] = "This field does not match the configured choice kind."
        if errors:
            raise ValidationError(errors)

    def selected_target_display(self) -> str:
        """Return a readable label for the chosen race target."""
        return CharacterTechniqueChoice.selected_target_display(self)

    def __str__(self) -> str:
        return f"{self.character.name} -> {self.definition.name}: {self.selected_target_display()}"


class RaceTechnique(models.Model):
    race = models.ForeignKey(
        Race,
        on_delete=models.CASCADE,
        related_name="techniques",
    )
    technique = models.ForeignKey(
        Technique,
        on_delete=models.CASCADE,
        related_name="race_links",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["race", "technique"],
                name="uniq_race_technique",
            )
        ]


class Aspect(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    opposite = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="opposed_by",
    )

    aspect_image = models.ImageField(
        upload_to="aspects/",
        blank=True,
        null=True,
        help_text="Optionales Symbolbild für diesen Aspekt.",
    )

    class Meta:
        ordering = ["name"]

    def clean(self):
        super().clean()
        if self.opposite_id and self.opposite_id == self.id:
            raise ValidationError({"opposite": "An aspect cannot oppose itself."})

    def __str__(self):
        return self.name


class DivineEntityType(models.Model):
    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=120, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Pantheon(models.Model):
    name = models.CharField(max_length=160, unique=True)
    slug = models.SlugField(max_length=160, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class DivineEntity(models.Model):
    class GrammaticalGender(models.TextChoices):
        MASCULINE = "masculine", "♂ — maskulin"
        FEMININE = "feminine", "♀ — feminin"
        NEUTER = "neuter", "⚲ — neutral"
        PLURAL = "plural", "♊︎ — plural"

    class AspectSelectionMode(models.TextChoices):
        FIXED = "fixed", "Fixed aspects"
        CHOOSE_FROM_ENTITY = "choose_from_entity", "Choose from entity aspects"
        FREE = "free", "Free aspect choice"

    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=120, unique=True)
    card_name = models.CharField(max_length=160, blank=True, default="")
    grammatical_gender = models.CharField(
        max_length=12,
        choices=GrammaticalGender.choices,
        default=GrammaticalGender.MASCULINE,
        verbose_name="Grammatisches Geschlecht",
    )

    @property
    def genitive_article(self):
        return {
            self.GrammaticalGender.MASCULINE: "des",
            self.GrammaticalGender.FEMININE: "der",
            self.GrammaticalGender.NEUTER: "des",
            self.GrammaticalGender.PLURAL: "der",
        }[self.grammatical_gender]

    entity_type = models.ForeignKey(
        DivineEntityType,
        on_delete=models.PROTECT,
        related_name="entities",
    )
    pantheon = models.ForeignKey(
        Pantheon,
        on_delete=models.PROTECT,
        related_name="entities",
        blank=True,
        null=True,
    )

    school = models.ForeignKey(
        School,
        on_delete=models.CASCADE,
        related_name="divine_entities",
        blank=True,
        null=True,
        help_text=(
            "Optional divine school; spiritual progression "
            "is configured separately."
        ),
    )

    aspect_selection_mode = models.CharField(
        max_length=24,
        choices=AspectSelectionMode.choices,
        default=AspectSelectionMode.FIXED,
        help_text=(
            "Controls whether character bindings use the entity's fixed aspects "
            "or may choose individual core aspects."
        ),
    )
    starting_aspect_count = models.PositiveSmallIntegerField(
        default=2,
        help_text="How many core aspects this entity grants or lets the character choose.",
    )
    is_customizable = models.BooleanField(
        default=False,
        help_text="If enabled, character bindings may customize the divine card on the sheet.",
    )

    divine_function = models.TextField(blank=True, default="")
    vow = models.TextField(blank=True, default="")
    fluff = models.TextField(blank=True, default="")
    description = models.TextField(blank=True, default="")
    goals = models.TextField(blank=True, default="")
    allies_and_enemies = models.TextField(blank=True, default="")
    worshippers = models.TextField(blank=True, default="")
    doctrines = models.TextField(blank=True, default="")
    granted_abilities = models.TextField(blank=True, default="")
    g_ability = models.TextField(blank=True, default="")

    symbol_image = models.ImageField(
        upload_to="divine_entities/",
        blank=True,
        null=True,
        help_text="Optionales Symbolbild fuer diese goettliche Entitaet.",
    )
    god_image = models.ImageField(
        upload_to="divine_entities/",
        blank=True,
        null=True,
        help_text="Optionales Karten-/Gottheitenbild fuer diese goettliche Entitaet.",
    )
    grants_arcane_spell_choice_per_level = models.BooleanField(
        default=False,
        help_text=(
            "Wenn aktiv, darf der Charakter pro Stufe in dieser goettlichen Schule "
            "einen arkanen Zauber des exakt gleichen Grades waehlen."
        ),
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class DivineEntitySemanticEffect(SemanticEffectFields):
    """Effects granted by a character's active divine binding."""

    entity = models.ForeignKey(
        DivineEntity,
        on_delete=models.CASCADE,
        related_name="semantic_effects",
    )

    class Meta:
        ordering = ["sort_order", "id"]

    def semantic_source_type(self):
        return "divine_entity"

    def semantic_source_id(self):
        return str(self.entity_id)

    def semantic_source_label(self):
        return self.entity.name

    def semantic_effect_key_prefix(self):
        return "divine_entity_effect"

    def __str__(self):
        return f"{self.entity}: {self.target_domain}:{self.target_key}"


class DruidCult(models.Model):
    """A druidic circle independent from divine worship."""

    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=120, unique=True)
    entity = models.ForeignKey(
        DivineEntity,
        on_delete=models.PROTECT,
        related_name="druid_cults",
        limit_choices_to={"entity_type__slug": "power-animal"},
    )
    school = models.ForeignKey(
        School,
        on_delete=models.PROTECT,
        related_name="druid_cults",
        blank=True,
        null=True,
        help_text="Optional druidic school this circle belongs to.",
    )
    is_customizable = models.BooleanField(
        default=False,
        help_text="If enabled, character bindings may customize the druid circle card on the sheet.",
    )
    aspect_selection_mode = models.CharField(
        max_length=24,
        choices=DivineEntity.AspectSelectionMode.choices,
        default=DivineEntity.AspectSelectionMode.FIXED,
        help_text=(
            "Controls whether character bindings use the circle's fixed aspects "
            "or may choose individual core aspects."
        ),
    )
    starting_aspect_count = models.PositiveSmallIntegerField(
        default=2,
        help_text="How many core aspects this circle grants or lets the character choose.",
    )

    class Meta:
        ordering = ["name"]

    def clean(self):
        super().clean()
        if self.entity_id and self.entity.entity_type.slug != "power-animal":
            raise ValidationError({
                "entity": "Ein Druidenkult benötigt ein Krafttier.",
            })

    def __str__(self):
        return self.name


class ShamanPatron(models.Model):
    """A shamanic totem or ancestor spirit independent from divine worship."""

    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=120, unique=True)
    entity = models.ForeignKey(
        DivineEntity,
        on_delete=models.PROTECT,
        related_name="shaman_patrons",
    )
    school = models.ForeignKey(
        School,
        on_delete=models.PROTECT,
        related_name="shaman_patrons",
        blank=True,
        null=True,
        help_text="Optional shamanic school this patron belongs to.",
    )
    is_customizable = models.BooleanField(
        default=False,
        help_text="If enabled, character bindings may customize the shaman patron card on the sheet.",
    )
    aspect_selection_mode = models.CharField(
        max_length=24,
        choices=DivineEntity.AspectSelectionMode.choices,
        default=DivineEntity.AspectSelectionMode.FIXED,
        help_text=(
            "Controls whether character bindings use the patron's fixed aspects "
            "or may choose individual core aspects."
        ),
    )
    starting_aspect_count = models.PositiveSmallIntegerField(
        default=2,
        help_text="How many core aspects this patron grants or lets the character choose.",
    )
    aspects = models.ManyToManyField(
        Aspect,
        blank=True,
        related_name="shaman_patrons",
    )

    class Meta:
        ordering = ["entity__entity_type__name", "name"]

    def __str__(self):
        return f"{self.entity.entity_type}: {self.name}"


class DivineEntityAspect(models.Model):
    entity = models.ForeignKey(
        DivineEntity,
        on_delete=models.CASCADE,
        related_name="aspects",
    )
    aspect = models.ForeignKey(
        Aspect,
        on_delete=models.CASCADE,
        related_name="divine_entities",
    )
    is_starting_aspect = models.BooleanField(
        default=True,
        help_text="Marks one of the default aspects granted by the entity.",
    )

    class Meta:
        ordering = ["entity__name", "aspect__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["entity", "aspect"],
                name="uniq_divine_entity_aspect",
            )
        ]

    def __str__(self):
        return f"{self.entity.name}: {self.aspect.name}"


class DruidCultAspect(models.Model):
    cult = models.ForeignKey(
        DruidCult,
        on_delete=models.CASCADE,
        related_name="aspects",
    )
    aspect = models.ForeignKey(
        Aspect,
        on_delete=models.CASCADE,
        related_name="druid_cults",
    )
    is_starting_aspect = models.BooleanField(
        default=True,
        help_text="Marks one of the default aspects granted by the druid circle.",
    )

    class Meta:
        ordering = ["cult__name", "aspect__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["cult", "aspect"],
                name="uniq_druid_cult_aspect",
            )
        ]

    def __str__(self):
        return f"{self.cult.name}: {self.aspect.name}"


class CharacterAspect(models.Model):
    character = models.ForeignKey(
        "Character",
        on_delete=models.CASCADE,
        related_name="aspect_entries",
    )
    aspect = models.ForeignKey(
        Aspect,
        on_delete=models.PROTECT,
        related_name="character_entries",
    )
    level = models.PositiveSmallIntegerField(default=1)

    source_entity = models.ForeignKey(
        DivineEntity,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="granted_character_aspects",
    )
    source_binding = models.ForeignKey(
        "CharacterDivineEntity",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="chosen_aspects",
        help_text="Character-specific divine or spirit binding that chose this aspect.",
    )
    source_school = models.ForeignKey(
        School,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="granted_character_aspects",
        help_text="School whose level drives this aspect, if it tracks a school.",
    )
    tracks_school_level = models.BooleanField(
        default=False,
        help_text="If enabled, the aspect level is synchronized to source_school.",
    )
    is_bonus_aspect = models.BooleanField(
        default=False,
        help_text="True if this aspect was purchased separately instead of granted by entity.",
    )

    class Meta:
        ordering = ["character", "aspect__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["character", "aspect"],
                name="uniq_character_aspect",
            )
        ]

    def clean(self):
        super().clean()
        if self.level < 1:
            raise ValidationError({"level": "Aspect level must be at least 1."})

        if self.character_id and self.source_entity_id:
            from ..religion_rules import divine_school_for_entity

            if divine_school_for_entity(
                self.character, self.source_entity,
            ) is None:
                raise ValidationError(
                    {"source_entity": "The character does not know the school of the granting entity."}
                )

        if self.source_binding_id:
            if self.character_id and self.source_binding.character_id != self.character_id:
                raise ValidationError({"source_binding": "The binding must belong to this character."})
            if self.source_binding.entity.aspect_selection_mode == DivineEntity.AspectSelectionMode.FIXED:
                raise ValidationError({"source_binding": "This entity uses fixed aspects and cannot choose character aspects."})
            if (
                self.source_binding.entity.aspect_selection_mode == DivineEntity.AspectSelectionMode.CHOOSE_FROM_ENTITY
                and not DivineEntityAspect.objects.filter(
                    entity_id=self.source_binding.entity_id,
                    aspect_id=self.aspect_id,
                ).exists()
            ):
                raise ValidationError({"aspect": "This aspect is not available from the selected entity."})
            if self.source_entity_id and self.source_binding.entity_id != self.source_entity_id:
                raise ValidationError({"source_entity": "The source entity must match the source binding."})
            if (
                self.source_school_id
                and self.source_binding.school_id != self.source_school_id
            ):
                raise ValidationError({"source_school": "The source school must match the binding's entity school."})
            allowed_count = int(self.source_binding.entity.starting_aspect_count or 0)
            if allowed_count > 0:
                existing_count = CharacterAspect.objects.exclude(pk=self.pk).filter(
                    source_binding_id=self.source_binding_id,
                    is_bonus_aspect=False,
                ).count()
                if existing_count >= allowed_count:
                    raise ValidationError(
                        {"source_binding": f"This binding can choose at most {allowed_count} core aspects."}
                    )

        if self.tracks_school_level and self.source_school_id is None:
            raise ValidationError({"source_school": "School-tracked aspects require a source school."})

        if self.character_id and self.source_school_id:
            if not CharacterSchool.objects.filter(
                character_id=self.character_id,
                school_id=self.source_school_id,
            ).exists():
                raise ValidationError({"source_school": "The character does not know the source school."})

        if self.character_id and self.aspect_id:
            opposite = self.aspect.opposite_id
            if opposite and CharacterAspect.objects.exclude(pk=self.pk).filter(
                character_id=self.character_id,
                aspect_id=opposite,
            ).exists():
                raise ValidationError(
                    {"aspect": "The character already knows the opposing aspect."}
                )

    def __str__(self):
        return f"{self.character.name}: {self.aspect.name} {self.level}"


class CharacterDivineEntity(models.Model):
    @property
    def school(self):
        from ..religion_rules import divine_school_for_entity

        return divine_school_for_entity(self.character, self.entity)

    @property
    def school_id(self):
        school = self.school
        return school.pk if school is not None else None

    character = models.OneToOneField(
        "Character",
        on_delete=models.CASCADE,
        related_name="divine_entity_binding",
    )
    entity = models.ForeignKey(
        DivineEntity,
        on_delete=models.PROTECT,
        related_name="followers",
    )
    core_aspects = models.ManyToManyField(
        Aspect,
        blank=True,
        related_name="character_divine_bindings",
        help_text="Character-specific core aspects, used by flexible spirit bindings such as shamanism.",
    )
    custom_name = models.CharField(
        max_length=160,
        blank=True,
        default="",
        help_text="Personal name of this character's spirit or manifestation.",
    )
    custom_description = models.TextField(
        blank=True,
        default="",
        help_text="Character-specific description, taboo, form, or tradition notes.",
    )
    custom_g_ability = models.TextField(
        blank=True,
        default="",
        help_text="Character-specific rules text for the personal divine card.",
    )
    custom_fluff = models.TextField(
        blank=True,
        default="",
        help_text="Character-specific flavor quote for the personal divine card.",
    )
    custom_god_image = models.ImageField(
        upload_to="character_divine_entities/",
        blank=True,
        null=True,
        help_text="Character-specific card image for this divine entity or spirit.",
    )
    tradition_name = models.CharField(
        max_length=160,
        blank=True,
        default="",
        help_text="Optional cult, tribe, lineage, or local tradition name.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["character"],
                name="uniq_character_divine_entity",
            )
        ]

    def clean(self):
        super().clean()
        if not self.character_id or not self.entity_id:
            return
        from charsheet.religion_rules import (
            divine_entities_for_school, is_divine_entity_school,
        )

        active_divine_school_ids = set(
            entry.school_id
            for entry in CharacterSchool.objects.filter(
                character_id=self.character_id,
                level__gt=0,
            ).select_related("school", "school__type")
            if is_divine_entity_school(entry)
        )
        if active_divine_school_ids and not any(
            divine_entities_for_school(school_id).filter(
                pk=self.entity_id,
            ).exists()
            for school_id in active_divine_school_ids
        ):
            raise ValidationError(
                {"entity": "A character with a clerical school must worship an entity of that school."}
            )
        if self.custom_name and not self.entity.is_customizable:
            raise ValidationError({"custom_name": "This entity does not allow a character-specific name."})
        if self.custom_description and not self.entity.is_customizable:
            raise ValidationError({"custom_description": "This entity does not allow a character-specific description."})
        if self.custom_god_image and not self.entity.is_customizable:
            raise ValidationError({"custom_god_image": "This entity does not allow a character-specific card image."})

    def __str__(self):
        name = self.custom_name or self.entity.name
        return f"{self.character.name} -> {name}"


class CharacterDruidCult(models.Model):
    character = models.OneToOneField(
        "Character",
        on_delete=models.CASCADE,
        related_name="druid_cult_binding",
    )
    cult = models.ForeignKey(
        DruidCult,
        on_delete=models.PROTECT,
        related_name="members",
    )
    core_aspects = models.ManyToManyField(
        Aspect,
        blank=True,
        related_name="character_druid_cult_bindings",
        help_text="Character-specific core aspects chosen from this druid circle.",
    )
    custom_name = models.CharField(
        max_length=160,
        blank=True,
        default="",
        help_text="Character-specific card name for this druid circle.",
    )
    tradition_name = models.CharField(
        max_length=160,
        blank=True,
        default="",
        help_text="Optional character-specific druid circle or tradition name.",
    )
    custom_description = models.TextField(
        blank=True,
        default="",
        help_text="Character-specific description, taboo, form, or tradition notes.",
    )
    custom_g_ability = models.TextField(
        blank=True,
        default="",
        help_text="Character-specific rules text for the personal druid card.",
    )
    custom_fluff = models.TextField(
        blank=True,
        default="",
        help_text="Character-specific flavor quote for the personal druid card.",
    )
    custom_god_image = models.ImageField(
        upload_to="character_druid_cults/",
        blank=True,
        null=True,
        help_text="Character-specific card image for this druid circle.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["character"],
                name="uniq_character_druid_cult",
            )
        ]

    def __str__(self):
        return f"{self.character.name} -> {self.cult.name}"

    def clean(self):
        super().clean()
        if not self.cult_id or self.cult.is_customizable:
            return
        if self.custom_name:
            raise ValidationError({"custom_name": "This druid circle does not allow a character-specific name."})
        if self.custom_description:
            raise ValidationError({"custom_description": "This druid circle does not allow a character-specific description."})
        if self.custom_g_ability:
            raise ValidationError({"custom_g_ability": "This druid circle does not allow character-specific rules text."})
        if self.custom_fluff:
            raise ValidationError({"custom_fluff": "This druid circle does not allow character-specific flavor text."})
        if self.custom_god_image:
            raise ValidationError({"custom_god_image": "This druid circle does not allow a character-specific card image."})


class CharacterShamanPatron(models.Model):
    class PatronKindOverride(models.TextChoices):
        TOTEM = "totem", "Totem"
        ANCESTOR_SPIRIT = "ancestor_spirit", "Ahnengeist"

    character = models.OneToOneField(
        "Character",
        on_delete=models.CASCADE,
        related_name="shaman_patron_binding",
    )
    patron = models.ForeignKey(
        ShamanPatron,
        on_delete=models.PROTECT,
        related_name="members",
    )
    core_aspects = models.ManyToManyField(
        Aspect,
        blank=True,
        related_name="character_shaman_patron_bindings",
        help_text="Character-specific core aspects chosen from this shaman patron.",
    )
    custom_name = models.CharField(max_length=160, blank=True, null=True, default=None)
    patron_kind_override = models.CharField(
        max_length=24,
        blank=True,
        default="",
        choices=PatronKindOverride.choices,
    )
    tradition_name = models.CharField(max_length=160, blank=True, null=True, default=None)
    custom_description = models.TextField(blank=True, null=True, default=None)
    custom_g_ability = models.TextField(blank=True, null=True, default=None)
    custom_fluff = models.TextField(blank=True, null=True, default=None)
    custom_god_image = models.ImageField(
        upload_to="character_shaman_patrons/",
        blank=True,
        null=True,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["character"],
                name="uniq_character_shaman_patron",
            )
        ]

    def __str__(self):
        return f"{self.character.name} -> {self.patron.name}"

    def clean(self):
        super().clean()
        if not self.patron_id or self.patron.is_customizable:
            return
        if any((
            self.custom_name,
            self.patron_kind_override,
            self.tradition_name,
            self.custom_description,
            self.custom_g_ability,
            self.custom_fluff,
            self.custom_god_image,
        )):
            raise ValidationError("This shaman patron does not allow character-specific card data.")


class CharacterSpellSource(models.Model):
    class SourceKind(models.TextChoices):
        TRAIT = "trait", "Trait"
        ADMIN = "admin", "Admin"
        MANUAL = "manual", "Manual"

    character = models.ForeignKey(
        "Character",
        on_delete=models.CASCADE,
        related_name="spell_bonus_sources",
    )
    source_kind = models.CharField(max_length=20, choices=SourceKind.choices, default=SourceKind.TRAIT)
    trait = models.ForeignKey(
        Trait,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="character_spell_sources",
    )
    label = models.CharField(max_length=120, blank=True, default="")
    capacity = models.PositiveSmallIntegerField(default=1)
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["character", "source_kind", "label", "id"]

    def clean(self):
        super().clean()
        if self.capacity < 1:
            raise ValidationError({"capacity": "Bonus spell capacity must be at least 1."})
        if self.source_kind == self.SourceKind.TRAIT and self.trait_id is None:
            raise ValidationError({"trait": "Trait-based bonus spell sources require a trait."})

    def __str__(self):
        label = self.label or (self.trait.name if self.trait_id else self.get_source_kind_display())
        return f"{self.character.name}: {label} ({self.capacity})"


class Spell(models.Model):
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=150, unique=True)

    school = models.ForeignKey(
        School,
        on_delete=models.CASCADE,
        related_name="spells",
        null=True,
        blank=True,
        help_text="Used for arcane spells.",
    )
    aspect = models.ForeignKey(
        Aspect,
        on_delete=models.CASCADE,
        related_name="spells",
        null=True,
        blank=True,
        help_text="Used for divine spells.",
    )

    spell_attribute = models.ForeignKey(
        Attribute,
        on_delete=models.PROTECT,
        related_name="spells",
        null=True,
        blank=True,
        )
    grade = models.PositiveSmallIntegerField()
    grade_adds_level = models.BooleanField(
        default=False,
        verbose_name="Grad + Stufe",
        help_text="Wenn aktiv, wird der Grad in Anzeigen als Grad + aktuelle Stufe dargestellt.",
    )
    grade_adds_school_level = models.BooleanField(
        default=False,
        help_text=(
            "Wenn aktiv, berechnet sich der effektive Grad als Grad + aktuelle Schulstufe des Charakters. "
            "Z.B. Grad 2 bei Schulstufe 3 = effektiver Grad 5."
        ),
    )
    is_base_spell = models.BooleanField(default=False)
    is_divine_extra = models.BooleanField(default=False)
    divine_entities = models.ManyToManyField(
        DivineEntity, blank=True, related_name="restricted_spells",
    )

    description = models.TextField(blank=True, default="")
    panel_badge_label = models.CharField(max_length=30, blank=True, default="Zauber")
    kp_cost = models.PositiveSmallIntegerField(default=0, blank=True)
    kp_cost_label = models.CharField("KP-Label", max_length=50, blank=True, default="")
    ep_cost = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="EP-Kosten")
    ep_cost_label = models.CharField("EP-Label", max_length=50, blank=True, default="")
    personal_fame_rank_cost = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)],
        verbose_name="Persönliche Ruhmränge",
    )

    class ExtraCostType(models.TextChoices):
        WOUND_GRADE = "wound_grade", "Wundgrad"
        SPECIAL = "special", "spez."

    extra_cost_type = models.CharField(
        max_length=30,
        blank=True,
        default="",
        choices=ExtraCostType.choices,
        verbose_name="Zusatzkosten-Art",
    )
    extra_cost_value = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Zusatzkosten-Wert")
    cast_time = models.CharField(max_length=100, blank=True, default="")  # legacy

    class CastTimeUnit(models.TextChoices):
        ACTION = "Aktion", "Aktion"
        ROUND = "Runde", "Runde"
        MINUTE = "Minute", "Minute"
        HOUR = "Stunde", "Stunde"

    cast_time_number = models.PositiveIntegerField(null=True, blank=True, verbose_name="Zeitaufwand")
    cast_time_unit = models.CharField(
        max_length=20, blank=True, default="", choices=CastTimeUnit.choices, verbose_name="Einheit",
    )
    cast_time2_number = models.PositiveIntegerField(null=True, blank=True, verbose_name="Zeitaufwand 2")
    cast_time2_unit = models.CharField(
        max_length=20, blank=True, default="", choices=CastTimeUnit.choices, verbose_name="Einheit 2",
    )
    range_text = models.CharField(max_length=100, blank=True, default="")  # legacy

    class RangeUnit(models.TextChoices):
        METER = "m", "Meter"
        KM = "km", "Kilometer"
        SQUARE_KM = "km²", "Quadratkilometer"
        SIGHT = "Sichtweite", "Sichtweite"
        HEARING = "Hörweite", "Hörweite"
        TOUCH = "Berührung", "Berührung"
        SELF = "selbst", "Selbst"
        PERSON = "Person", "Person"

    range_number = models.PositiveIntegerField(null=True, blank=True, verbose_name="Reichweite")
    range_unit = models.CharField(
        max_length=20,
        blank=True,
        default="",
        choices=RangeUnit.choices,
        verbose_name="Einheit",
    )
    range_per_grade = models.BooleanField(default=False, verbose_name="pro Stufe")
    duration_text = models.CharField(max_length=100, blank=True, default="")  # legacy

    class DurationUnit(models.TextChoices):
        INSTANT = "sofort", "Sofort"
        ROUND = "Runde", "Runde"
        SCENE = "Szene", "Szene"
        CONCENTRATION = "Konzentration", "Konzentration"
        PERMANENT = "permanent", "Permanent"
        NIGHT = "Nacht", "Nacht"
        DAY = "Tag", "Tag"
        WEEK = "Woche", "Woche"
        YEAR = "Jahr", "Jahr"
        HOUR = "Stunde", "Stunde"
        MINUTE = "Minute", "Minute"

    duration_number = models.PositiveIntegerField(null=True, blank=True, verbose_name="Wirkungsdauer")
    duration_unit = models.CharField(
        max_length=20, blank=True, default="", choices=DurationUnit.choices, verbose_name="Einheit",
    )
    duration_per_grade = models.BooleanField(default=False, verbose_name="pro Stufe")
    duration2_number = models.PositiveIntegerField(null=True, blank=True, verbose_name="Wirkungsdauer 2")
    duration2_unit = models.CharField(
        max_length=20, blank=True, default="", choices=DurationUnit.choices, verbose_name="Einheit 2",
    )
    duration2_per_grade = models.BooleanField(default=False, verbose_name="pro Stufe")
    duration2_text = models.CharField(max_length=100, blank=True, default="")  # legacy
    mw = models.PositiveSmallIntegerField("MW", null=True, blank=True)
    resistance_value = models.CharField("Widerstandswert", max_length=100, blank=True, default="")

    class Meta:
        ordering = ["school__name", "aspect__name", "grade", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["school", "slug"],
                condition=models.Q(school__isnull=False),
                name="uniq_spell_school_slug",
            ),
            models.UniqueConstraint(
                fields=["aspect", "slug"],
                condition=models.Q(aspect__isnull=False),
                name="uniq_spell_aspect_slug",
            ),
        ]

    def clean(self):
        super().clean()
        if self.is_divine_extra and self.school_id:
            raise ValidationError({"school": "Göttliche Zusatzzauber haben keine arkane Schule."})
        if not self.is_base_spell and not self.is_divine_extra:
            if not self.school_id and not self.aspect_id:
                raise ValidationError("A spell must belong to either a school or an aspect.")
            if self.school_id and self.aspect_id:
                raise ValidationError("A spell cannot belong to both a school and an aspect.")
        if not self.kp_cost and not self.ep_cost and not self.personal_fame_rank_cost:
            raise ValidationError(
                {
                    "kp_cost": "Setze KP-, EP- oder Ruhmrang-Kosten.",
                    "ep_cost": "Setze KP-, EP- oder Ruhmrang-Kosten.",
                }
            )

    def __str__(self):
        if self.school_id:
            owner = self.school.name
        elif self.aspect_id:
            owner = self.aspect.name
        else:
            owner = "Basis"
        return f"{owner} G{self.grade}: {self.name}"


class CharacterSpell(models.Model):
    class SourceKind(models.TextChoices):
        SEMANTIC = "semantic", "Gewährter Zauber"
        ARCANE_FREE = "arcane_free", "Arcane Free Choice"
        ARCANE_EXTRA = "arcane_extra", "Arcane Extra Spell"
        ARCANE_BONUS = "arcane_bonus", "Arcane Bonus Spell"
        DIVINE_GRANTED = "divine_granted", "Divine Granted"
        DIVINE_ARCANE_GRANTED = "divine_arcane_granted", "Divine Arcane Granted"
        DIVINE_EXTRA = "divine_extra", "Divine Extra Spell"
        DIVINE_BONUS = "divine_bonus", "Divine Bonus Spell"
        BASE = "base", "Base Spell"
        MANUAL = "manual", "Manual"

    character = models.ForeignKey(
        "Character",
        on_delete=models.CASCADE,
        related_name="known_spells",
    )
    spell = models.ForeignKey(
        Spell,
        on_delete=models.PROTECT,
        related_name="character_entries",
    )
    source_kind = models.CharField(
        max_length=30,
        choices=SourceKind.choices,
        default=SourceKind.MANUAL,
    )
    bonus_source = models.ForeignKey(
        CharacterSpellSource,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="granted_spells",
    )
    granted_by_entity = models.ForeignKey(
        DivineEntity,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="granted_arcane_spells",
    )
    granted_for_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Stores the divine school level that unlocked this special granted spell.",
    )
    uses_divine_school_level = models.BooleanField(
        default=False,
        help_text="If true, this spell uses the granting divine entity's school level as effective casting level.",
    )
    ignore_critical_fumble_table = models.BooleanField(
        default=False,
        help_text="If true, critical failures with this spell skip the fumble table.",
    )
    learned_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["character", "spell__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["character", "spell"],
                name="uniq_character_spell",
            )
        ]

    def clean(self):
        super().clean()

        if self.bonus_source_id and self.bonus_source.character_id != self.character_id:
            raise ValidationError({"bonus_source": "Bonus spell source must belong to the same character."})

        is_divine_arcane_grant = self.source_kind == self.SourceKind.DIVINE_ARCANE_GRANTED
        if is_divine_arcane_grant:
            if self.spell_id and not self.spell.school_id:
                raise ValidationError({"spell": "This special divine grant must point to an arcane school spell."})
            if self.granted_by_entity_id is None:
                raise ValidationError({"granted_by_entity": "This special divine grant requires a granting entity."})
            if not self.uses_divine_school_level:
                raise ValidationError(
                    {"uses_divine_school_level": "This special divine grant must use the divine school level."}
                )
            if not self.ignore_critical_fumble_table:
                raise ValidationError(
                    {
                        "ignore_critical_fumble_table": (
                            "This special divine grant must ignore the critical failure table."
                        )
                    }
                )
            if self.granted_for_level is None or int(self.granted_for_level) < 1:
                raise ValidationError({"granted_for_level": "This special divine grant requires a granted level."})
            if self.spell_id and self.granted_for_level is not None and int(self.spell.grade) != int(self.granted_for_level):
                raise ValidationError(
                    {"spell": "This special divine grant must use a spell whose grade matches the granted level."}
                )
            if self.character_id and self.granted_by_entity_id:
                from ..religion_rules import divine_school_for_entity

                if divine_school_for_entity(
                    self.character, self.granted_by_entity,
                ) is None:
                    raise ValidationError(
                        {"granted_by_entity": "The character does not know the divine school of the granting entity."}
                    )
            if self.granted_by_entity_id and not self.granted_by_entity.grants_arcane_spell_choice_per_level:
                raise ValidationError(
                    {"granted_by_entity": "The granting entity does not grant special arcane spell choices."}
                )

        if self.character_id and self.spell_id and self.spell.school_id:
            if not is_divine_arcane_grant:
                level = self.character.get_engine(
                    refresh=True,
                ).effective_school_level(self.spell.school_id)
                if level <= 0 or int(self.spell.grade) > level:
                    raise ValidationError({
                        "spell": (
                            "Der Zaubergrad überschreitet die wirksame "
                            "Schulstufe des Charakters."
                        ),
                    })

        if self.character_id and self.spell_id and self.spell.aspect_id:
            if not CharacterAspect.objects.filter(
                character_id=self.character_id,
                aspect_id=self.spell.aspect_id,
            ).exists():
                raise ValidationError(
                    {"spell": "A character can only know divine spells from learned aspects."}
                )

    def __str__(self):
        return f"{self.character.name} knows {self.spell.name}"
