"""Reference models shared across the character sheet domain."""

from dataclasses import replace
import json
import re

from django.core.exceptions import ValidationError
from django.core.validators import (
    MaxValueValidator, MinValueValidator, validate_slug,
)
from django.db import models

from ..constants import (
    ATTRIBUTE_CODE_CHOICES,
    GK_AVERAGE,
    GK_CHOICES,
    MODIFIER_OPERATOR_CHOICES,
    MODIFIER_VISIBILITY_CHOICES,
    SKILL_CATEGORY_CHOICES,
    STACK_BEHAVIOR_CHOICES,
    TARGET_DOMAIN_CHOICES,
)
from .semantic_effects import SemanticEffectFields


class Attribute(models.Model):
    """A base attribute referenced by skills and character values."""

    name = models.CharField(max_length=100, unique=True)
    short_name = models.CharField(
        max_length=4, unique=True, choices=ATTRIBUTE_CODE_CHOICES)

    def __str__(self):
        return f"{self.name} ({self.short_name})"


class SkillCategory(models.Model):
    """A grouping for skills that can also receive shared modifiers."""

    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True,
                            choices=SKILL_CATEGORY_CHOICES)

    def __str__(self) -> str:
        return self.name


def validate_skill_families(value):
    """Validate each comma-separated family as an individual slug."""
    for family in value.split(","):
        family = family.strip()
        validate_slug(family)
        if len(family) > 50:
            raise ValidationError(
                "Eine Skill Family darf höchstens 50 Zeichen haben."
            )


class SkillQuerySet(models.QuerySet):
    def in_family(self, family):
        """Match complete names, including legacy single-family values."""
        return self.filter(
            family__regex=rf"(^|,)\s*{re.escape(family)}\s*(,|$)",
        )


class Skill(models.Model):
    """A learnable skill linked to one category and one governing attribute."""

    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True)
    category = models.ForeignKey(SkillCategory, on_delete=models.PROTECT)
    family = models.CharField(
        max_length=255, blank=True, validators=[validate_skill_families],
        help_text=(
            "Mehrere Skill Families mit Komma trennen, "
            "z. B. combat, knowledge."
        ),
    )
    attribute = models.ForeignKey(Attribute, on_delete=models.PROTECT)
    description = models.TextField(blank=True)
    requires_specification = models.BooleanField(default=False)
    related_skills = models.ManyToManyField(
        "self", through="SkillRelation", symmetrical=False,
        related_name="related_to_skills", blank=True,
        verbose_name="Verwandte Fertigkeiten",
    )
    related_skill_categories = models.ManyToManyField(
        SkillCategory, related_name="related_to_skills", blank=True,
        verbose_name="Verwandte Fertigkeitskategorien",
    )
    related_skills_text = models.TextField(
        blank=True, verbose_name="Verwandte Fertigkeiten (Text)",
    )

    objects = SkillQuerySet.as_manager()

    @property
    def families(self):
        return tuple(
            family.strip() for family in self.family.split(",")
            if family.strip()
        )

    def belongs_to_family(self, family):
        return family in self.families

    class Meta:
        ordering = ["category", "name"]

    def __str__(self):
        return self.name


class SkillRelation(models.Model):
    """A directed related-skill link with database integrity guarantees."""

    skill = models.ForeignKey(
        Skill, on_delete=models.CASCADE, related_name="related_skill_links",
    )
    related_skill = models.ForeignKey(
        Skill, on_delete=models.CASCADE, related_name="incoming_skill_links",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["skill", "related_skill"],
                name="unique_skill_relation",
            ),
            models.CheckConstraint(
                condition=~models.Q(skill=models.F("related_skill")),
                name="skill_relation_not_self",
            ),
        ]


class Race(models.Model):
    """Species template with movement and creation defaults."""

    name = models.CharField(max_length=100, unique=True)
    name_accusative = models.CharField(
        "Name im Akkusativ", max_length=100, blank=True,
        help_text=(
            "Ohne Artikel, z. B. Menschen oder Sidhe. "
            "Für {race_accusative}; leer verwendet den Namen."
        ),
    )
    name_plural = models.CharField(
        "Name im Plural", max_length=100, blank=True,
        help_text=(
            "Ohne Artikel, z. B. Menschen oder Sidhe. "
            "Für {race_plural}; leer verwendet den Namen."
        ),
    )
    description = models.TextField(blank=True)

    combat_speed = models.IntegerField(
        default=0, validators=[MinValueValidator(0)])
    march_speed = models.IntegerField(
        default=0, validators=[MinValueValidator(0)])
    sprint_speed = models.IntegerField(
        default=0, validators=[MinValueValidator(0)])
    swimming_speed = models.FloatField(
        default=0, validators=[MinValueValidator(0)])

    can_fly = models.BooleanField(default=False)
    combat_fly_speed = models.IntegerField(
        default=0, validators=[MinValueValidator(0)], null=True, blank=True)
    march_fly_speed = models.IntegerField(
        default=0, validators=[MinValueValidator(0)], null=True, blank=True)
    sprint_fly_speed = models.IntegerField(
        default=0, validators=[MinValueValidator(0)], null=True, blank=True)

    phase_1_points = models.PositiveIntegerField(default=40)
    phase_2_points = models.PositiveIntegerField(default=50)
    phase_3_points = models.PositiveIntegerField(
        default=20, validators=[MaxValueValidator(20)])
    phase_4_points = models.PositiveIntegerField(default=30)

    size_class = models.CharField(
        "SizeClass", max_length=5, choices=GK_CHOICES, default=GK_AVERAGE)

    def __str__(self):
        return self.name


class RaceSemanticEffect(SemanticEffectFields):
    """Persisted semantic effect attached directly to one race."""

    race = models.ForeignKey(
        Race, on_delete=models.CASCADE, related_name="semantic_effects")
    target_race_choice_definition = models.ForeignKey(
        "RaceChoiceDefinition",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="semantic_effects",
    )

    class Meta:
        ordering = ["race", "sort_order", "id"]

    def __str__(self):
        return (
            f"{self.race.name}: {self.target_domain}/{self.target_key} "
            f"({self.operator})"
        )

    def semantic_source_type(self) -> str:
        return "race"

    def semantic_source_id(self) -> str:
        return str(self.race_id)

    def semantic_source_label(self) -> str:
        return str(self.race)

    def semantic_effect_key_prefix(self) -> str:
        return "race_effect"

    def clean(self):
        super().clean()
        if (
            self.target_race_choice_definition_id
            and self.race_id
            and self.target_race_choice_definition.race_id != self.race_id
        ):
            raise ValidationError(
                {
                    "target_race_choice_definition": (
                        "Choice definition must belong to the same race "
                        "as the semantic effect."
                    )
                }
            )

    def to_modifier(self):
        modifier = super().to_modifier()
        if not self.target_race_choice_definition_id:
            return modifier
        metadata = {
            **modifier.metadata,
            "choice_binding": {
                "kind": "race_choice_definition",
                "id": int(self.target_race_choice_definition_id),
            },
        }
        return replace(modifier, metadata=metadata)


class RaceAttributeLimit(models.Model):
    """Allowed minimum and maximum values for one race/attribute pair."""

    race = models.ForeignKey(Race, on_delete=models.CASCADE)
    attribute = models.ForeignKey(Attribute, on_delete=models.PROTECT)
    min_value = models.IntegerField()
    max_value = models.IntegerField()

    class Meta:
        ordering = ["race", "attribute"]
        constraints = [
            models.UniqueConstraint(
                fields=["race", "attribute"], name="uniq_race_attribute_limit")
        ]

    def clean(self):
        """Ensure the configured minimum does not exceed the maximum."""
        if self.min_value > self.max_value:
            raise ValidationError("min_value must be <= max_value")

    def __str__(self):
        return (
            f"{self.race} - {self.attribute}: "
            f"{self.min_value} to {self.max_value}"
        )


class DamageSource(models.Model):
    """Damage type or source used by weapon definitions."""

    name = models.CharField(max_length=100, unique=True)
    short_name = models.CharField(max_length=50, unique=True)
    slug = models.SlugField(max_length=50, unique=True)

    def __str__(self):
        return self.name


class OrganizationType(models.Model):
    """An editable category for reusable organizations."""

    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True)

    class Meta:
        ordering = ["name", "id"]

    def __str__(self):
        return self.name


class Organization(models.Model):
    """Organization identity; membership rules belong to traits."""

    class SizeCategory(models.TextChoices):
        SMALL = "small", "Klein"
        MEDIUM = "medium", "Mittel"
        LARGE = "large", "Groß"

    name = models.CharField(max_length=200, unique=True)
    slug = models.SlugField(max_length=100, unique=True)
    description = models.TextField(blank=True, default="")
    organization_type = models.ForeignKey(
        OrganizationType, on_delete=models.PROTECT, null=True, blank=True,
        related_name="organizations",
    )
    size_category = models.CharField(
        max_length=100, choices=SizeCategory.choices,
    )
    source_reference = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["name", "id"]

    def __str__(self):
        return self.name


class OrganizationTypeRank(models.Model):
    """An optional rank name for a type, point value, and organization size."""

    organization_type = models.ForeignKey(
        OrganizationType, on_delete=models.CASCADE, related_name="ranks",
    )
    points = models.PositiveIntegerField(
        "Punkte", validators=[MinValueValidator(1)],
    )
    size_category = models.CharField(
        "Größe", max_length=100, choices=Organization.SizeCategory.choices,
        blank=True, default="",
    )
    name = models.CharField("Rang", max_length=200)

    class Meta:
        ordering = ["points", "size_category", "id"]
        verbose_name = "Rangzuordnung"
        verbose_name_plural = "Rangzuordnungen"
        constraints = [
            models.UniqueConstraint(
                fields=["organization_type", "points", "size_category"],
                name="uniq_org_type_rank_points_size",
            ),
            models.CheckConstraint(
                condition=models.Q(points__gte=1),
                name="org_type_rank_points_positive",
            ),
        ]

    def __str__(self):
        return (
            f"{self.organization_type}: {self.points} / "
            f"{self.get_size_category_display()} – {self.name}"
        )


class CharacterGender(models.TextChoices):
    M = "männlich", "Männlich"
    W = "weiblich", "Weiblich"


class Trait(models.Model):
    """Advantage or disadvantage definition with level bounds."""

    class TraitType(models.TextChoices):
        ADV = "advantage", "Advantage"
        DIS = "disadvantage", "Disadvantage"

    class NameDisplayMode(models.TextChoices):
        NONE = "none", "Kein Namenszusatz"
        GENDERED_LINEAGE = "gendered_lineage", "Abstammung: Sohn / Tochter"
        NOBILITY_RANK = "nobility_rank", "Adelsrang und Spezifikation"

    name = models.CharField(max_length=200, unique=True)
    slug = models.SlugField(max_length=50, unique=True)
    trait_type = models.CharField(max_length=20, choices=TraitType.choices)
    description = models.TextField()
    has_specification = models.BooleanField(default=False)
    repeatable = models.BooleanField("Mehrfach erwerbbar", default=False)
    allow_repeated_choice_targets = models.BooleanField(
        "Auswahlziele mehrfach wählbar", default=True,
        help_text=(
            "Dasselbe Ziel in mehreren Instanzen dieses Traits erlauben."
        ),
    )
    allowed_gender = models.CharField(
        "Erlaubtes Geschlecht", max_length=15, blank=True, default="",
        choices=[("", "Alle"), *CharacterGender.choices],
    )
    allowed_races = models.ManyToManyField(
        Race,
        blank=True,
        related_name="allowed_traits",
        verbose_name="Erlaubte Rassen",
        help_text="Leer lassen, um den Trait für alle Rassen zu erlauben.",
    )
    name_display_mode = models.CharField(
        "Namensdarstellung", max_length=24,
        choices=NameDisplayMode.choices, default=NameDisplayMode.NONE,
        help_text="Nur Anzeige im Charakterkopf; unabhängig von Regelflags.",
    )

    min_level = models.PositiveIntegerField(default=1)
    max_level = models.PositiveIntegerField(
        default=1, null=True, blank=True,
        help_text="Leave empty for an unbounded maximum level.",
    )
    points_per_level = models.PositiveIntegerField(default=1)
    points_by_level = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text=(
            "Optional comma-separated per-level costs such as '1,3' or "
            "'2,4,6'. Overrides points_per_level."
        ),
    )
    excluded_traits = models.ManyToManyField(
        "self",
        through="TraitExclusion",
        symmetrical=False,
        related_name="excluded_by_traits",
        blank=True,
    )

    def clean(self):
        """Keep configured trait level bounds consistent."""
        super().clean()
        if self.max_level is not None and self.max_level < self.min_level:
            raise ValidationError("Max level < min level is prohibited.")
        if self.points_per_level < 0:
            raise ValidationError({
                "points_per_level": "Trait costs must be non-negative.",
            })
        try:
            curve = self.cost_curve()
        except ValueError:
            raise ValidationError(
                {"points_by_level": (
                    "Use a comma-separated list of whole numbers."
                )})
        if curve and self.max_level is None:
            raise ValidationError({
                "points_by_level": (
                    "Unbounded traits require linear per-level costs."
                ),
            })
        lengths = {self.max_level}
        if self.min_level == 0 and self.max_level is not None:
            lengths.add(self.max_level + 1)
        if curve and len(curve) not in lengths:
            raise ValidationError(
                {"points_by_level": (
                    "Provide exactly one cost per level up to max_level."
                )})
        if any(value < 0 for value in curve):
            raise ValidationError(
                {"points_by_level": "Trait costs must be non-negative."})
        if curve and self.min_level == 0 and (
            curve[0] != 0
            or any(right < left for left, right in zip(curve, curve[1:]))
        ):
            raise ValidationError({
                "points_by_level": (
                    "Zero-based traits require increasing total costs "
                    "starting with 0 for level 0."
                ),
            })

    def is_available_for_gender(self, gender):
        return not self.allowed_gender or self.allowed_gender == gender

    def is_available_for_race(self, race_id):
        """Unrestricted traits are available to every race."""
        races = self.allowed_races.all()
        return not races or any(race.pk == race_id for race in races)

    def cost_curve(self) -> tuple[int, ...]:
        """Return explicit per-level costs when configured."""
        raw = str(self.points_by_level or "").strip()
        if not raw:
            return ()
        values: list[int] = []
        for part in raw.split(","):
            token = str(part).strip()
            if not token:
                continue
            values.append(int(token))
        return tuple(values)

    def uses_cost_curve(self) -> bool:
        """Return whether this trait uses explicit per-level costs."""
        return bool(self.cost_curve())

    def progression_cost_curve(self) -> tuple[int, ...]:
        """Return paid step costs, excluding the free level-zero entry."""
        curve = self.cost_curve()
        if curve and self.min_level == 0:
            return tuple(
                right - left for left, right in zip(curve, curve[1:])
            )
        return curve

    @property
    def effective_max_level(self):
        """Limit zero-based curves to their configured paid ranks."""
        if self.min_level == 0 and self.cost_curve():
            maximum = len(self.cost_curve()) - 1
            return (
                maximum if self.max_level is None
                else min(self.max_level, maximum)
            )
        return self.max_level

    def cost_for_level(self, level: int) -> int:
        """Return the cumulative cost/refund for the selected level."""
        rank = int(level)
        if rank <= 0:
            return 0
        curve = self.progression_cost_curve()
        if curve:
            return int(sum(curve[:rank]))
        return rank * int(self.points_per_level)

    def level_cost(self, level: int) -> int:
        """Return the incremental cost of exactly one selected level."""
        rank = int(level)
        if rank <= 0:
            return 0
        curve = self.progression_cost_curve()
        if curve:
            return int(curve[rank - 1])
        return int(self.points_per_level)

    def cost_display(self) -> str:
        """Return a compact editor-facing cost label."""
        curve = self.cost_curve()
        if curve:
            return ",".join(str(value) for value in curve)
        return f"{int(self.points_per_level)}/Lvl"

    @property
    def uses_organization_choices(self):
        """Organization choices replace legacy membership specifications."""
        return bool(self.pk) and any(
            definition.is_active and definition.target_kind == "entity"
            and definition.has_organization_types
            for definition in self.choice_definitions.all()
        )

    def __str__(self):
        return self.name


class TraitSpecificationOption(models.Model):
    """One controlled specification value available for a trait."""

    trait = models.ForeignKey(
        Trait,
        on_delete=models.CASCADE,
        related_name="specification_options",
    )
    name = models.CharField(max_length=100)
    normalized_name = models.CharField(max_length=100, editable=False)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["trait__name", "sort_order", "name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["trait", "normalized_name"],
                name="uniq_trait_specification_option_normalized",
            ),
        ]

    @staticmethod
    def normalize(value) -> str:
        return str(value or "").strip().casefold()

    def clean(self):
        super().clean()
        self.name = str(self.name or "").strip()
        self.normalized_name = self.normalize(self.name)
        if not self.name:
            raise ValidationError(
                {"name": "A specification name is required."})
        if self.trait_id and not self.trait.has_specification:
            raise ValidationError(
                {"trait": (
                    "Controlled options require a trait with specifications."
                )}
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        if kwargs.get("update_fields") and "name" in kwargs["update_fields"]:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {
                "normalized_name"
            }
        result = super().save(*args, **kwargs)
        from charsheet.models.character import CharacterTrait

        CharacterTrait.objects.filter(specification_option=self).exclude(
            specification=self.name
        ).update(specification=self.name)
        legacy = list(
            CharacterTrait.objects.filter(
                trait_id=self.trait_id,
                specification_option__isnull=True,
            )
        )
        matched = [
            entry
            for entry in legacy
            if self.normalize(entry.specification) == self.normalized_name
        ]
        for entry in matched:
            entry.specification_option_id = self.pk
            entry.specification = self.name
        if matched:
            CharacterTrait.objects.bulk_update(
                matched, ["specification_option", "specification"]
            )
        return result

    def __str__(self) -> str:
        return f"{self.trait.name}: {self.name}"


class TraitExclusion(models.Model):
    """A symmetric exclusion relation between two traits."""

    trait = models.ForeignKey(
        Trait, on_delete=models.CASCADE, related_name="exclusions")
    excluded_trait = models.ForeignKey(
        Trait, on_delete=models.CASCADE, related_name="excluded_by")

    class Meta:
        ordering = ["trait__trait_type", "trait__name", "excluded_trait__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["trait", "excluded_trait"],
                name="uniq_trait_exclusion_direction",
            ),
        ]

    def clean(self):
        """Block self-references and mirrored duplicates."""
        super().clean()
        if (
            self.trait_id and self.excluded_trait_id
            and self.trait_id == self.excluded_trait_id
        ):
            raise ValidationError(
                {"excluded_trait": "A trait cannot exclude itself."})
        if (
            self.trait_id
            and self.excluded_trait_id
            and TraitExclusion.objects.exclude(pk=self.pk).filter(
                trait_id=self.excluded_trait_id,
                excluded_trait_id=self.trait_id,
            ).exists()
        ):
            raise ValidationError(
                "This exclusion pair already exists in reverse order.")

    def __str__(self) -> str:
        return f"{self.trait.name} excludes {self.excluded_trait.name}"


class TraitSemanticEffect(models.Model):
    """Persisted new-system semantic effect attached directly to one trait."""

    target_schools = models.ManyToManyField(
        "charsheet.School", blank=True, related_name="trait_focus_effects",
    )
    target_aspects = models.ManyToManyField(
        "charsheet.Aspect", blank=True, related_name="trait_focus_effects",
    )

    trait = models.ForeignKey(
        Trait, on_delete=models.CASCADE, related_name="semantic_effects")
    sort_order = models.PositiveIntegerField(default=0)
    target_choice_definition = models.ForeignKey(
        "TraitChoiceDefinition",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="semantic_effects",
    )
    target_skills = models.ManyToManyField(
        "Skill",
        blank=True,
        related_name="trait_semantic_effects",
        help_text=(
            "Optional concrete skill targets. Use this instead of target_key "
            "for multi-skill effects."
        ),
    )

    target_domain = models.CharField(
        max_length=40,
        choices=TARGET_DOMAIN_CHOICES,
        default="rule_flag",
    )
    target_key = models.CharField(max_length=120, blank=True, default="")
    operator = models.CharField(
        max_length=40,
        choices=MODIFIER_OPERATOR_CHOICES,
        default="flat_add",
    )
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
    stack_behavior = models.CharField(
        max_length=40,
        choices=STACK_BEHAVIOR_CHOICES,
        default="stack",
    )
    condition_set = models.JSONField(default=dict, blank=True)
    condition_races = models.ManyToManyField(
        Race,
        blank=True,
        related_name="trait_semantic_effect_conditions",
        help_text=(
            "Optional race condition. Leave empty to apply to every race."
        ),
    )

    condition_schools = models.ManyToManyField(
        "charsheet.School",
        blank=True,
        related_name="+",
        help_text=(
            "Optional school condition. Leave empty to apply to every school."
        ),
    )

    active_flag = models.BooleanField(default=True)
    priority = models.IntegerField(default=0)
    notes = models.TextField(blank=True, default="")
    rules_text = models.TextField(blank=True, default="")
    visibility = models.CharField(
        max_length=20,
        choices=MODIFIER_VISIBILITY_CHOICES,
        default="public",
    )
    hidden = models.BooleanField(default=False)
    sheet_relevant = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["trait", "sort_order", "id"]

    def __str__(self):
        return (
            f"{self.trait.slug}: {self.target_domain}/{self.target_key} "
            f"({self.operator})"
        )

    @staticmethod
    def _coerce_scalar(raw_value):
        """Coerce admin text into bool, int, float, JSON, or plain text."""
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
            raise ValidationError(
                {"scaling": "Scaling must be a JSON object."})
        if (
            self.condition_set is not None
            and not isinstance(self.condition_set, dict)
        ):
            raise ValidationError(
                {"condition_set": "Condition set must be a JSON object."})
        if self.metadata is not None and not isinstance(self.metadata, dict):
            raise ValidationError(
                {"metadata": "Metadata must be a JSON object."})
        if (
            self.target_choice_definition_id
            and self.target_choice_definition.trait_id != self.trait_id
        ):
            raise ValidationError(
                {"target_choice_definition": (
                    "The selected trait choice definition must belong "
                    "to the same trait."
                )})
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
            MovementModifier,
            PerceptionModifier,
            ResourceModifier,
            ResistanceModifier,
            RuleFlagModifier,
            SkillModifier,
            SocialModifier,
            ProficiencyGroupModifier,
            TraitModifier,
            WeaponRangeModifier,
        )
        from ..modifiers.targets import TargetResolver

        modifier_map = {
            "skill": SkillModifier,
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
            metadata["semantic_effect_key"] = f"trait_effect:{self.pk}"
            metadata["semantic_effect_label"] = self.trait.name
            condition_school_ids = sorted(
                school.pk for school in self.condition_schools.all()
            )
            if condition_school_ids:
                metadata["condition_school_ids"] = condition_school_ids
            condition_race_ids = sorted(
                race.pk for race in self.condition_races.all()
            )
            if condition_race_ids:
                metadata["condition_race_ids"] = condition_race_ids
        if self.target_choice_definition_id:
            metadata["choice_binding"] = {
                "kind": "trait_choice_definition",
                "id": int(self.target_choice_definition_id),
            }
        if self.pk:
            selected_skill_slugs = sorted(
                skill.slug for skill in self.target_skills.all()
            )
            if selected_skill_slugs:
                metadata["target_skill_slugs"] = selected_skill_slugs
        resolved_target = TargetResolver.resolve(
            self.target_domain, self.target_key, metadata)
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
            source_type="trait",
            source_id=self.trait.slug,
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


class Language(models.Model):
    """Language definition with a configurable maximum mastery level."""

    class LanguageType(models.TextChoices):
        LANGUAGE = "language", "Sprache"
        SECRET = "secret", "Geheimsprache"

    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=50, unique=True)
    language_type = models.CharField(
        "Sprachtyp",
        max_length=10,
        choices=LanguageType.choices,
        default=LanguageType.LANGUAGE,
    )
    max_level = models.PositiveIntegerField(default=3)

    def __str__(self):
        return self.name


class NobilityRankSystem(models.Model):
    """A shared, configurable hierarchy of noble titles."""

    name = models.CharField(max_length=200, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name", "id"]

    def __str__(self):
        return self.name

    def resolve_rank(self, invested_cp):
        """Return only a title whose threshold has actually been reached."""
        return (
            self.ranks.filter(cp_threshold__lte=invested_cp)
            .order_by("-cp_threshold").values_list("title", flat=True).first()
            or ""
        )


class NobilityRank(models.Model):
    """A title available at a CP threshold within a nobility hierarchy."""

    rank_system = models.ForeignKey(
        NobilityRankSystem, on_delete=models.CASCADE, related_name="ranks",
    )
    cp_threshold = models.PositiveIntegerField(
        validators=[MinValueValidator(0)],
    )
    title = models.CharField(max_length=200)

    class Meta:
        ordering = ["cp_threshold", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cp_threshold__gte=0),
                name="nobility_rank_threshold_nonnegative",
            ),
        ]

    def __str__(self):
        return f"{self.rank_system}: {self.cp_threshold} / {self.title}"


class Country(models.Model):
    """Country of origin with its commonly spoken languages."""

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    nobility_rank_system = models.ForeignKey(
        NobilityRankSystem, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="countries",
    )
    spoken_languages = models.ManyToManyField(
        Language,
        blank=True,
        related_name="countries",
    )
    default_native_language = models.ForeignKey(
        Language,
        blank=True,
        null=True,
        on_delete=models.PROTECT,
        related_name="default_for_countries",
    )

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "countries"

    def clean(self):
        """Keep the default native language within the spoken-language set."""
        super().clean()
        if not self.default_native_language_id:
            return
        pending_ids = getattr(self, "_pending_spoken_language_ids", None)
        if pending_ids is not None:
            contains_default = self.default_native_language_id in pending_ids
        elif self.pk:
            contains_default = self.spoken_languages.filter(
                pk=self.default_native_language_id
            ).exists()
        else:
            contains_default = False
        if not contains_default:
            raise ValidationError(
                {
                    "default_native_language": (
                        "The default native language must be one of the "
                        "country's spoken languages."
                    )
                }
            )

    def __str__(self):
        return self.name
