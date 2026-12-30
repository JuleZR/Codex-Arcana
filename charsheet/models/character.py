"""Character-owned models and draft state."""
import json
from copy import copy

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from uuid import uuid4
from .items import (
    ArmorStats, Item, Rune, default_quality_pk, validate_inventory_size_classes,
)

from ..constants import (
    DAMAGE_TYPE_CHOICES,
    GK_CHOICES,
    LANGUAGE_LITERACY_MIN_LEVEL,
    PROFICIENCY_GROUP_CHOICES,
    RESOURCE_KEY_CHOICES,
    STAT_SLUG_CHOICES,
    is_allowed_trait_attribute_choice,
    VAMPIRE_STATE_ACTIVE,
    VAMPIRE_STATE_CHOICES,
    VAMPIRE_ANCHOR_TRAIT_SLUG,
    WEAPON_MANEUVER_ATTRIBUTE_CHOICES,
    WIELD_MODES,
)
from .core import (
    Attribute,
    CharacterGender,
    Country,
    DamageSource,
    Language,
    Organization,
    OrganizationType,
    OrganizationTypeRank,
    Race,
    Skill,
    SkillCategory,
    Trait,
)
from .progression import Specialization


class CharacterExperienceMode(models.Model):
    is_npc = models.BooleanField(default=False)
    npc_tracks_experience = models.BooleanField(default=False)

    class Meta:
        abstract = True

    @property
    def unlimited_ep(self):
        return self.is_npc and not self.npc_tracks_experience


class Character(CharacterExperienceMode):
    """A persisted player character with progression and status data."""

    Gender = CharacterGender

    cp_budget = models.PositiveIntegerField("CP", default=0)
    cp_spent = models.PositiveBigIntegerField(default=0, editable=False)

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=100, db_index=True)
    char_picture = models.ImageField(upload_to="characters/", blank=True, null=True)
    race = models.ForeignKey(Race, on_delete=models.PROTECT)
    gender = models.CharField(max_length=15, choices=Gender, null=True, blank=True)
    age = models.PositiveIntegerField(default=20, null=True, blank=True)
    height = models.IntegerField(default=170)
    skin_color = models.CharField(max_length=25, null=True, blank=True)
    hair_color = models.CharField(max_length=25, null=True, blank=True)
    eye_color = models.CharField(max_length=25, null=True, blank=True)
    country_of_origin = models.ForeignKey(
        Country,
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
        related_name="characters",
    )
    weight = models.IntegerField(default=60, null=True, blank=True)
    religion = models.CharField(max_length=25, null=True, blank=True)
    appearance = models.TextField(max_length=1000, null=True, blank=True)

    money = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    overall_experience = models.PositiveIntegerField(default=0)
    current_experience = models.PositiveIntegerField(default=0)
    used_experience = models.PositiveIntegerField(default=0)
    experience_effect_uses = models.JSONField(default=dict, editable=False)

    current_stun_damage = models.PositiveIntegerField(default=0)
    current_lethal_damage = models.PositiveIntegerField(default=0)
    current_aggravated_damage = models.PositiveIntegerField(
        default=0,
        help_text="Bereits im tödlichen Schaden enthaltener schwer heilbarer Anteil.",
    )
    current_arcane_power = models.IntegerField(null=True, blank=True, default=0)
    additional_arcane_power_current = models.JSONField(
        default=dict, blank=True,
    )

    vampire_age_cycle = models.PositiveSmallIntegerField(default=1)
    vampire_sacrament_age_bonus = models.PositiveSmallIntegerField(default=0)
    vampire_sacrament_rounds_remaining = models.PositiveSmallIntegerField(default=0)
    vampire_intelligent_blood = models.PositiveIntegerField(default=0)
    vampire_animal_blood = models.PositiveIntegerField(default=0)
    vampire_blood_capacity_bonus = models.PositiveIntegerField(default=0)
    vampire_blood_capacity_loss = models.PositiveIntegerField(default=0)
    vampire_state = models.CharField(
        max_length=12,
        choices=VAMPIRE_STATE_CHOICES,
        default=VAMPIRE_STATE_ACTIVE,
    )
    vampire_day_count = models.PositiveIntegerField(default=0)
    vampire_last_qualifying_kill_day = models.PositiveIntegerField(blank=True, null=True)
    vampire_regeneration_blood = models.PositiveIntegerField(default=0)
    vampire_regeneration_target_cost = models.PositiveSmallIntegerField(default=0)
    vampire_pending_starvation = models.PositiveIntegerField(default=0)
    vampire_baptism_confirmed = models.BooleanField(
        default=False,
        help_text="GM confirmation that a rule-compliant blood baptism permits the 15 EP acquisition.",
    )
    carry_load_enabled = models.BooleanField(default=False)
    int_bonus_languages = models.ManyToManyField(
        Language, blank=True, related_name="int_bonus_characters",
    )
    spent_spell_learning_slots = models.PositiveIntegerField(default=0)
    is_archived = models.BooleanField(default=False)
    last_opened_at = models.DateTimeField(null=True, blank=True)

    personal_fame_point = models.PositiveIntegerField(default=0, validators=[MaxValueValidator(10)])
    personal_fame_rank = models.PositiveIntegerField(default=0)
    reputation_personal_points = models.PositiveIntegerField(default=0)
    reputation_group_points = models.PositiveIntegerField(default=0)
    sacrifice_rank = models.PositiveIntegerField(default=0)
    artefact_rank = models.PositiveIntegerField(
        default=0,
        verbose_name="Dauerhaft in Artefakte investierte Ruhmränge",
        help_text="Der aktive Artefaktrang entsteht ausschließlich durch SemanticEffects.",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "name"], name="uniq_character_owner_name"),
            models.CheckConstraint(
                condition=models.Q(current_aggravated_damage__lte=models.F("current_lethal_damage")),
                name="character_aggravated_lte_lethal",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.race.name})"

    @property
    def is_vampire(self) -> bool:
        """Return whether the dedicated acquisition-anchor trait is owned."""
        cached = self.__dict__.get("_is_vampire_cache")
        if cached is None:
            cached = self.charactertrait_set.filter(trait__slug=VAMPIRE_ANCHOR_TRAIT_SLUG).exists()
            self.__dict__["_is_vampire_cache"] = bool(cached)
        return bool(cached)

    @property
    def is_at_vampire_baptism_threshold(self) -> bool:
        """Return whether the mortal has exactly zero LP, but is not yet dead."""
        if self.is_vampire:
            return False
        thresholds = self.get_engine(refresh=True).wound_thresholds()
        zero_lp_damage = max((int(value) for value in thresholds), default=0)
        return zero_lp_damage > 0 and int(self.current_damage) == zero_lp_damage

    @property
    def current_damage(self) -> int:
        """Return the wound-relevant sum of stun and lethal damage."""
        return int(self.current_stun_damage or 0) + int(self.current_lethal_damage or 0)

    def adjust_damage(
        self,
        *,
        damage_type: str,
        action: str,
        amount: int,
        stun_max: int,
        aggravated: bool = False,
    ) -> None:
        """Apply one damage operation with single-step-equivalent stun overflow."""
        amount = max(0, int(amount or 0))
        stun_max = max(0, int(stun_max or 0))

        if damage_type == "G":
            for _index in range(amount):
                self.adjust_damage(damage_type="B", action=action, amount=1, stun_max=stun_max)
                self.adjust_damage(damage_type="T", action=action, amount=1, stun_max=stun_max)
            return

        if damage_type == "T":
            if action == "damage":
                self.current_lethal_damage += amount
                if aggravated:
                    self.current_aggravated_damage += amount
            elif action == "heal":
                if aggravated:
                    healed = min(amount, int(self.current_aggravated_damage or 0))
                    self.current_aggravated_damage -= healed
                else:
                    normal_lethal = max(
                        0,
                        int(self.current_lethal_damage or 0)
                        - int(self.current_aggravated_damage or 0),
                    )
                    healed = min(amount, normal_lethal)
                self.current_lethal_damage = max(0, self.current_lethal_damage - healed)
            return

        if damage_type != "B":
            return
        if action == "heal":
            self.current_stun_damage = max(0, self.current_stun_damage - amount)
            return
        if action != "damage" or amount == 0:
            return

        # B may fill only while the combined track remains below the maximum.
        # Further points replace existing B with T and therefore preserve the sum.
        available_total = max(0, stun_max - self.current_damage)
        fill = min(amount, available_total)
        self.current_stun_damage += fill
        overflow_steps = amount - fill
        converted = min(overflow_steps, self.current_stun_damage)
        self.current_stun_damage -= converted
        self.current_lethal_damage += overflow_steps

    def wound_grade_life_points(self) -> int:
        """Return the current LP width of one wound grade."""
        thresholds = sorted(
            self.get_engine(refresh=True).wound_thresholds()
        )
        return max(1, int(thresholds[0])) if thresholds else 1

    def heal_life_points(self, amount: int) -> int:
        """Heal ordinary damage and return the actually healed LP."""
        amount = max(0, int(amount or 0))

        if amount == 0:
            return 0

        before = self.current_damage

        # Heal stun damage first.
        stun_healed = min(
            amount,
            int(self.current_stun_damage or 0),
        )

        self.current_stun_damage = max(
            0,
            int(self.current_stun_damage or 0) - stun_healed,
        )

        remaining = amount - stun_healed

        # Then heal normal lethal damage.
        # Aggravated damage is not healed by ordinary healing.
        normal_lethal = max(
            0,
            int(self.current_lethal_damage or 0)
            - int(self.current_aggravated_damage or 0),
        )

        lethal_healed = min(
            remaining,
            normal_lethal,
        )

        self.current_lethal_damage = max(
            0,
            int(self.current_lethal_damage or 0) - lethal_healed,
        )

        return before - self.current_damage

    def heal_wound_grades(self, wound_grades: int) -> int:
        """Heal a fixed number of complete wound grades."""
        wound_grades = max(0, int(wound_grades or 0))

        if wound_grades == 0:
            return 0

        return self.heal_life_points(
            self.wound_grade_life_points() * wound_grades
        )

    @property
    def engine(self):
        """Return the cached calculation engine for this character instance."""
        return self.get_engine()

    @property
    def available_cp(self):
        from charsheet.constants import CP_BUDGET

        total = self.engine.modifier_engine.resolve_numeric_total(
            "resource", CP_BUDGET, base_value=self.cp_budget,
        )
        return max(0, total - self.cp_spent)

    @property
    def additional_arcane_pools(self):
        """Return separate KP stores granted by active semantic effects."""
        from charsheet.arcane_pools import arcane_pools

        return arcane_pools(self)

    def get_engine(
        self,
        *,
        refresh: bool = False,
        modifier_resolution_mode: str | None = None,
        runtime_attribute_adjustments: dict[str, int] | None = None,
    ):
        """Return a reusable engine instance for repeated calculations."""
        cache_key = "_character_engine"
        cached_engine = self.__dict__.get(cache_key)
        normalized_mode = None if modifier_resolution_mode is None else str(modifier_resolution_mode).lower()
        cached_mode = getattr(cached_engine, "modifier_resolution_mode", None)
        cached_mode_value = getattr(cached_mode, "value", cached_mode)
        normalized_runtime_adjustments = (
            {
                str(short_name): int(adjustment)
                for short_name, adjustment in runtime_attribute_adjustments.items()
                if int(adjustment) != 0
            }
            if runtime_attribute_adjustments is not None
            else None
        )
        cached_runtime_adjustments = getattr(cached_engine, "runtime_attribute_adjustments", {})
        if (
            refresh
            or cached_engine is None
            or (
                modifier_resolution_mode is not None
                and str(cached_mode_value or "").lower() != normalized_mode
            )
            or (
                normalized_runtime_adjustments is not None
                and cached_runtime_adjustments != normalized_runtime_adjustments
            )
        ):
            from ..engine import CharacterEngine

            self.__dict__[cache_key] = CharacterEngine(
                self,
                modifier_resolution_mode=modifier_resolution_mode,
                runtime_attribute_adjustments=normalized_runtime_adjustments,
            )
        return self.__dict__[cache_key]

    def get_magic_engine(self, *, refresh: bool = False):
        """Return a reusable magic engine instance for spell, aspect, and casting rules."""
        cache_key = "_character_magic_engine"
        cached_engine = self.__dict__.get(cache_key)
        if refresh or cached_engine is None:
            from ..engine.magic_engine import MagicEngine

            self.__dict__[cache_key] = MagicEngine(self)
        return self.__dict__[cache_key]


class CharacterDiaryEntry(models.Model):
    """One persisted diary segment for a character's parchment-roll journal."""

    character = models.ForeignKey(
        Character,
        on_delete=models.CASCADE,
        related_name="diary_entries",
    )
    order_index = models.PositiveIntegerField(default=0)
    text = models.TextField(blank=True, default="")
    entry_date = models.DateField(null=True, blank=True)
    calendar_system = models.ForeignKey(
        "CalendarSystem", on_delete=models.PROTECT, null=True, blank=True,
        related_name="diary_entries",
    )
    calendar_absolute_day = models.BigIntegerField(null=True, blank=True)
    is_fixed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["character", "order_index", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["character", "order_index"],
                name="uniq_character_diary_entry_order",
            )
        ]

    def __str__(self) -> str:
        return f"{self.character.name} diary #{self.order_index + 1}"

    @property
    def is_empty(self) -> bool:
        """Return whether the entry currently contains no visible text."""
        return not (self.text or "").strip()


class CharacterAlmanacBrew(models.Model):
    """Alchemical brew knowledge recorded in a character's almanac."""

    character = models.ForeignKey(Character, on_delete=models.CASCADE, related_name="almanac_brews")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="known_in_almanacs")
    learned_at = models.DateTimeField(auto_now_add=True)
    notes = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["item__name", "id"]
        constraints = [
            models.UniqueConstraint(fields=["character", "item"], name="uniq_character_almanac_brew")
        ]

    def clean(self):
        """Only alchemical brew items may be stored as almanac knowledge."""
        super().clean()
        if self.item_id and not self.item.item_type.supports_alchemical_stats:
            raise ValidationError({"item": "Almanac knowledge is restricted to alchemical brews."})

    def __str__(self):
        return f"{self.character.name}: {self.item.name}"


class CharacterAttribute(models.Model):
    """Stores the purchased base value of one attribute for a character."""

    character = models.ForeignKey(Character, on_delete=models.CASCADE)
    attribute = models.ForeignKey(Attribute, on_delete=models.PROTECT)
    base_value = models.IntegerField()

    class Meta:
        ordering = ["character", "attribute"]
        constraints = [
            models.UniqueConstraint(fields=["character", "attribute"], name="uniq_character_attribute")
        ]

    def __str__(self):
        return f"{self.character} - {self.attribute}: {self.base_value}"


class CharacterSkill(models.Model):
    """Stores the learned rating of one skill for a character."""

    character = models.ForeignKey(Character, on_delete=models.CASCADE)
    skill = models.ForeignKey(Skill, on_delete=models.PROTECT)
    level = models.IntegerField(default=0, validators=[MinValueValidator(0), MaxValueValidator(10)])
    specification = models.CharField(max_length=25, blank=True, default="*")

    class Meta:
        ordering = ["character", "skill"]
        constraints = [
            models.UniqueConstraint(
                fields=["character", "skill", "specification"],
                name="uniq_character_skill_specification",
            )
        ]

    def __str__(self):
        return f"{self.character} learned {self.skill}: {self.level}"


class CharacterItem(models.Model):
    """Ownership state of one item for one character."""

    item = models.ForeignKey("Item", on_delete=models.CASCADE)
    item_type_override = models.ForeignKey(
        "charsheet.ItemType", on_delete=models.PROTECT,
        null=True, blank=True, related_name="character_item_overrides",
    )
    owner = models.ForeignKey(Character, on_delete=models.CASCADE, null=True, blank=True)
    group_owner = models.ForeignKey(
        "charsheet.GameGroup",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inventory_items",
    )
    original_owner_character = models.ForeignKey(
        Character,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="originally_owned_items",
    )
    original_owner_group = models.ForeignKey(
        "charsheet.GameGroup",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="originally_owned_items",
    )
    group_origin_finalized = models.BooleanField(default=False, editable=False)
    provenance_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    ownership_version = models.PositiveIntegerField(default=1, editable=False)
    amount = models.PositiveIntegerField(default=1)
    structure_damage = models.PositiveIntegerField(default=0)
    equipped = models.BooleanField(default=False)
    equip_locked = models.BooleanField(default=False)
    stored = models.BooleanField(default=False)
    inventory_container = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="inventory_contents",
    )
    inventory_broken = models.BooleanField(default=False, editable=False)
    own_inventory_enabled = models.BooleanField(null=True, blank=True)
    own_inventory_allowed_size_classes = models.JSONField(
        default=list, blank=True, validators=[validate_inventory_size_classes],
    )
    own_inventory_capacity_kg = models.PositiveIntegerField(
        null=True, blank=True,
    )
    own_inventory_breaks_at = models.BooleanField(default=False)
    own_inventory_breaks_at_kg = models.PositiveIntegerField(
        null=True, blank=True,
    )
    quality = models.ForeignKey(
        "charsheet.Quality",
        db_column="quality",
        on_delete=models.PROTECT,
        related_name="character_items",
        default=default_quality_pk,
    )
    runes = models.ManyToManyField("Rune", blank=True, related_name="character_items")
    description = models.TextField(blank=True, default="")
    image_override = models.ImageField(upload_to="character_items/", blank=True, null=True)
    is_magic = models.BooleanField(default=False)
    magic_effects_without_equipping_override = models.BooleanField(
        null=True, blank=True,
    )
    rune_effects_without_equipping_override = models.BooleanField(
        null=True, blank=True,
    )
    magic_effect_summary = models.TextField(blank=True, default="")
    purchased_with_cp = models.BooleanField(default=False, editable=False)
    invested_cp = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Optional investierte CP fuer diesen konkreten Besitz-Eintrag.",
    )
    name_override = models.CharField(max_length=200, blank=True, default="")
    price_override = models.IntegerField(null=True, blank=True)
    homebrew_override = models.BooleanField(null=True, blank=True)
    base_values_are_size_adjusted_override = models.BooleanField(
        null=True, blank=True,
    )
    weight_override = models.DecimalField(max_digits=7, decimal_places=3, null=True, blank=True)
    size_class_override = models.CharField(max_length=5, choices=GK_CHOICES, blank=True, default="")
    weapon_type_override = models.ForeignKey(
        "charsheet.WeaponType",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_item_overrides",
    )
    weapon_min_st_override = models.PositiveIntegerField(null=True, blank=True)
    weapon_exclude_strength_modifier_override = models.BooleanField(
        "Keinen Stärkemodifikator auf Schaden anwenden",
        null=True, blank=True,
    )
    weapon_maneuver_attribute_override = models.CharField(
        max_length=10,
        choices=WEAPON_MANEUVER_ATTRIBUTE_CHOICES,
        blank=True,
        default="",
    )
    weapon_damage_source_override = models.ForeignKey(
        DamageSource,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_item_weapon_overrides",
    )
    weapon_damage_dice_amount_override = models.PositiveIntegerField(null=True, blank=True)
    weapon_damage_dice_faces_override = models.PositiveIntegerField(null=True, blank=True)
    weapon_damage_flat_bonus_override = models.IntegerField(null=True, blank=True)
    weapon_damage_flat_operator_override = models.CharField(max_length=1, blank=True, default="")
    weapon_damage_type_override = models.CharField(max_length=1, choices=DAMAGE_TYPE_CHOICES, blank=True, default="")
    weapon_wield_mode_override = models.CharField(max_length=2, choices=WIELD_MODES, blank=True, default="")
    weapon_h2_dice_amount_override = models.PositiveIntegerField(null=True, blank=True)
    weapon_h2_dice_faces_override = models.PositiveIntegerField(null=True, blank=True)
    weapon_h2_flat_bonus_override = models.IntegerField(null=True, blank=True)
    weapon_h2_flat_operator_override = models.CharField(max_length=1, blank=True, default="")
    weapon_h2_damage_type_override = models.CharField(max_length=1, choices=DAMAGE_TYPE_CHOICES, blank=True, default="")
    armor_rs_total_override = models.PositiveIntegerField(null=True, blank=True)
    armor_zone_rs_overrides = models.JSONField(blank=True, default=dict)
    armor_encumbrance_override = models.PositiveIntegerField(null=True, blank=True)
    armor_min_st_override = models.PositiveIntegerField(null=True, blank=True)
    shield_rs_override = models.PositiveIntegerField(null=True, blank=True)
    shield_encumbrance_override = models.PositiveIntegerField(null=True, blank=True)
    shield_min_st_override = models.PositiveIntegerField(null=True, blank=True)
    shield_parade_bonus_override = models.IntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(owner__isnull=False, group_owner__isnull=True)
                    | models.Q(owner__isnull=True, group_owner__isnull=False)
                ),
                name="character_item_exactly_one_owner",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(original_owner_character__isnull=False, original_owner_group__isnull=True)
                    | models.Q(original_owner_character__isnull=True, original_owner_group__isnull=False)
                ),
                name="character_item_exactly_one_origin",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(group_owner__isnull=True)
                    | models.Q(
                        owner__isnull=True,
                        original_owner_character__isnull=True,
                        original_owner_group=models.F("group_owner"),
                    )
                ),
                name="character_item_group_owns_origin",
            ),
        ]

    def clean(self):
        """Enforce stackability and equipment consistency."""
        if self.owner_id and not self.original_owner_character_id and not self.original_owner_group_id:
            self.original_owner_character_id = self.owner_id
        if self.group_owner_id and not self.original_owner_character_id and not self.original_owner_group_id:
            self.original_owner_group_id = self.group_owner_id
        super().clean()
        if bool(self.owner_id) == bool(self.group_owner_id):
            raise ValidationError("Exactly one current owner is required.")
        if bool(self.original_owner_character_id) == bool(self.original_owner_group_id):
            raise ValidationError("Exactly one original owner is required.")
        if self.group_owner_id and self.original_owner_group_id != self.group_owner_id:
            raise ValidationError({"original_owner_group": "A group-held item must originate from that group."})
        if self.inventory_container_id:
            container = self.inventory_container
            if (
                not self.owner_id or container.owner_id != self.owner_id
                or container.pk == self.pk or container.inventory_container_id
                or self.equipped or self.stored
                or container.amount != 1 or container.inventory_broken
                or not container.own_inventory_stat
            ):
                raise ValidationError({
                    "inventory_container": "Ungültige Inventarzuordnung.",
                })
            from charsheet.own_inventory import inventory_allows_size

            if not inventory_allows_size(container.own_inventory_stat, self):
                raise ValidationError({
                    "inventory_container": "Diese GK ist nicht erlaubt.",
                })
        if self.own_inventory_enabled:
            if self.inventory_container_id:
                raise ValidationError(
                    "Den Behälter zuerst ins normale Inventar legen."
                )
            if self.amount != 1 or self.effective_item.stackable:
                raise ValidationError(
                    "Eine eigene Ablage benötigt einen nicht stapelbaren "
                    "Einzelgegenstand."
                )
            if (self.own_inventory_breaks_at
                    and self.own_inventory_breaks_at_kg is None):
                raise ValidationError({
                    "own_inventory_breaks_at_kg": "Bruchgrenze erforderlich.",
                })
        if not self.effective_item.stackable and self.amount != 1:
            raise ValidationError({"amount": "Item is flagged non stackable. amount must be 1"})
        if self.effective_item.stackable and self.equipped:
            raise ValidationError({"equipped": "Stackable Items can't be equipped"})
        if self.equipped and not self.effective_item_type.is_equippable:
            raise ValidationError({
                "equipped": "This item type can't be equipped.",
            })
        from charsheet.engine.item_engine import ItemEngine

        destroyed = ItemEngine(self).get_structure_status() == "destroyed"
        if self.equipped and destroyed:
            raise ValidationError({
                "equipped": (
                    "Zerstörte Gegenstände können nicht ausgerüstet werden."
                ),
            })
        if self.equip_locked and not self.equipped and not destroyed:
            # Destruction can leave a locked entry unequipped. Repair must
            # preserve that valid state until it is explicitly equipped again.
            was_locked_unequipped = type(self).objects.filter(
                pk=self.pk, equip_locked=True, equipped=False,
            ).exists()
            if not was_locked_unequipped:
                raise ValidationError({
                    "equip_locked": "Locked equipment must remain equipped.",
                })

        if self.pk:
            original_owner = type(self).objects.filter(pk=self.pk).values_list(
                "original_owner_character_id", "original_owner_group_id"
            ).first()
            if original_owner and original_owner != (
                self.original_owner_character_id,
                self.original_owner_group_id,
            ):
                raise ValidationError("The original owner is immutable outside the transfer service.")

    def save(self, *args, **kwargs):
        from charsheet.engine.item_engine import ItemEngine

        if self.structure_damage < 0:
            raise ValidationError({
                "structure_damage": "Schaden darf nicht negativ sein.",
            })
        if (self.equipped
                and ItemEngine(self).get_structure_status() == "destroyed"):
            self.equipped = False
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = (
                    set(kwargs["update_fields"]) | {"equipped"}
                )
        if self.owner_id and not self.original_owner_character_id and not self.original_owner_group_id:
            self.original_owner_character_id = self.owner_id
        if self.group_owner_id and not self.original_owner_character_id and not self.original_owner_group_id:
            self.original_owner_group_id = self.group_owner_id
        if self.pk:
            original_owner = type(self).objects.filter(pk=self.pk).values_list(
                "original_owner_character_id", "original_owner_group_id"
            ).first()
            if original_owner and original_owner != (
                self.original_owner_character_id,
                self.original_owner_group_id,
            ):
                raise ValidationError("The original owner is immutable outside the transfer service.")
        super().save(*args, **kwargs)

        from charsheet.own_inventory import reconcile_inventory

        reconcile_inventory(self)

    def __str__(self):
        return f"{self.owner or self.group_owner} owns {self.item}"

    @property
    def own_inventory_stat(self):
        """Resolve instance settings with the catalog definition as fallback."""
        if self.own_inventory_enabled is None:
            return getattr(self.item, "owninventorystat", None)
        if not self.own_inventory_enabled:
            return None
        from .items import OwnInventoryStat

        return OwnInventoryStat(
            item=self.item, capacity_kg=self.own_inventory_capacity_kg,
            allowed_size_classes=self.own_inventory_allowed_size_classes,
            breaks_at=self.own_inventory_breaks_at,
            breaks_at_kg=self.own_inventory_breaks_at_kg,
        )

    @property
    def purchase_cp(self):
        return self.invested_cp if self.purchased_with_cp else None

    @property
    def effective_homebrew(self):
        if self.homebrew_override is None:
            return self.item.homebrew
        return self.homebrew_override

    @effective_homebrew.setter
    def effective_homebrew(self, value):
        self.homebrew_override = value if value != self.item.homebrew else None

    @property
    def effective_item_type(self):
        return self.item_type_override or self.item.item_type

    @staticmethod
    def magic_effects_active_filter(*, runes=False):
        field = (
            "rune_effects_without_equipping" if runes
            else "magic_effects_without_equipping"
        )
        return (
            models.Q(equipped=True)
            | models.Q(**{f"{field}_override": True})
            | models.Q(**{
                f"{field}_override__isnull": True,
                f"item__{field}": True,
            })
        )

    @staticmethod
    def type_filter(**capabilities):
        """Match the instance type, falling back to its catalog type."""
        return models.Q(**{
            f"item_type_override__{key}": value
            for key, value in capabilities.items()
        }) | (
            models.Q(item_type_override__isnull=True)
            & models.Q(**{
                f"item__item_type__{key}": value
                for key, value in capabilities.items()
            })
        )

    @property
    def effective_item(self):
        """Resolve instance metadata without changing the catalog item."""
        instance_armor = (
            self.effective_item_type.supports_armor_stats
            and getattr(self.item, "armorstats", None) is None
            and any(value is not None for value in (
                self.armor_rs_total_override, self.armor_encumbrance_override,
                self.armor_min_st_override,
            ))
        )
        if not self.item_type_override_id and not instance_armor:
            return self.item
        item = copy(self.item)
        if self.item_type_override_id:
            item.item_type = self.item_type_override
        if instance_armor:
            item.armorstats = ArmorStats(
                item=item, rs_total=self.armor_rs_total_override or 0,
                encumbrance=self.armor_encumbrance_override or 0,
                min_st=self.armor_min_st_override or 1,
                suppress_component_generation=True,
            )
        if item.item_type.forbids_stacking:
            item.stackable = False
        return item

    @property
    def magic_effects_without_equipping(self):
        if self.magic_effects_without_equipping_override is not None:
            return self.magic_effects_without_equipping_override
        return self.item.magic_effects_without_equipping

    @property
    def rune_effects_without_equipping(self):
        if self.rune_effects_without_equipping_override is not None:
            return self.rune_effects_without_equipping_override
        return self.item.rune_effects_without_equipping

    @property
    def is_magic_effective(self) -> bool:
        """Return whether this owned entry behaves as a magic item."""
        return bool(self.is_magic or self.effective_item.is_magic_effective)

    @property
    def effective_name(self) -> str:
        return (self.name_override or "").strip() or self.item.name

    @property
    def effective_image(self):
        return self.image_override or self.item.image

    @property
    def effective_image_url(self) -> str:
        image = self.effective_image
        if not image:
            return ""
        try:
            return str(image.url or "")
        except (ValueError, AttributeError):
            return ""

    @property
    def image_override_url(self) -> str:
        image = self.image_override
        if not image:
            return ""
        try:
            return str(image.url or "")
        except (ValueError, AttributeError):
            return ""

    def override_or_item_value(self, override_field: str, item_field: str):
        override_value = getattr(self, override_field)
        if override_value not in (None, ""):
            return override_value
        return getattr(self.item, item_field)


class ItemRune(models.Model):
    """Concrete rune assignment on one owned item, used as modifier source."""

    item = models.ForeignKey(
        CharacterItem,
        on_delete=models.CASCADE,
        related_name="item_runes",
    )
    rune = models.ForeignKey(
        Rune,
        on_delete=models.PROTECT,
        related_name="item_assignments",
    )
    crafter_level = models.PositiveSmallIntegerField(
        default=0,
        help_text="Waffenmeister-Stufe beim Anbringen oder Verbessern dieser Rune.",
    )
    allows_duplicate = models.BooleanField(
        default=False,
        editable=False,
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["item", "rune__name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["item", "rune"],
                condition=models.Q(allows_duplicate=False),
                name="unique_non_duplicate_rune_per_item",
            )
        ]

    def save(self, *args, **kwargs):
        self.allows_duplicate = self.rune.allow_multiple
        super().save(*args, **kwargs)

    def __str__(self):
        level = f" L{self.crafter_level}" if self.crafter_level else ""
        return f"{self.item} - {self.rune}{level}"


class CharacterItemRuneSpec(models.Model):
    """Stores a character's chosen specialization text for one rune slot on one owned item."""

    character_item = models.ForeignKey(CharacterItem, on_delete=models.CASCADE, related_name="rune_specs")
    rune = models.ForeignKey(Rune, on_delete=models.CASCADE, related_name="character_item_specs")
    specification = models.CharField(max_length=100, blank=True, default="")
    slot = models.PositiveSmallIntegerField(
        default=1,
        help_text="Slot-Nummer für mehrfach angewandte Runen (allow_multiple). Beginnt bei 1.",
    )

    class Meta:
        unique_together = [("character_item", "rune", "slot")]
        ordering = ["rune__name", "slot"]

    def __str__(self):
        if self.specification:
            return f"{self.rune.name} (Slot {self.slot}): {self.specification}"
        return f"{self.rune.name} (Slot {self.slot})"


class CharacterTrait(models.Model):
    """Purchased trait level of a character."""

    trait = models.ForeignKey(Trait, on_delete=models.CASCADE)
    owner = models.ForeignKey(Character, on_delete=models.CASCADE)
    trait_level = models.PositiveIntegerField(default=1)
    specification = models.CharField(max_length=100, blank=True, default="")
    specification_is_full_title = models.BooleanField(default=False)
    specification_option = models.ForeignKey(
        "charsheet.TraitSpecificationOption",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_traits",
    )

    @property
    def resolved_nobility_rank(self):
        """Expose the derived title independently of name composition."""
        return next((
            title["rank"] for title in self.resolved_nobility_titles
            if title["rank"]
        ), "")

    @property
    def uses_nobility_ranks(self):
        definitions = self.trait.choice_definitions
        if "choice_definitions" in getattr(
            self.trait, "_prefetched_objects_cache", {},
        ):
            return any(
                row.is_active and row.uses_nobility_ranks
                for row in definitions.all()
            )
        return definitions.filter(
            is_active=True, uses_nobility_ranks=True,
        ).exists()

    @property
    def resolved_nobility_titles(self):
        """Resolve every authored title using the same invested trait CP."""
        if not self.uses_nobility_ranks:
            return []
        titles = list(self.nobility_titles.select_related(
            "country__nobility_rank_system",
        ))
        if titles:
            points = self.trait.cost_for_level(self.trait_level)
            result = []
            for title in titles:
                if title.is_custom_title:
                    result.append({
                        "country_id": None,
                        "specification": title.specification,
                        "selected_rank": "",
                        "rank": "",
                        "is_custom_title": True,
                    })
                    continue
                rank = ""
                if title.country_id and title.country.nobility_rank_system_id:
                    system = title.country.nobility_rank_system
                    if title.selected_rank:
                        if system.ranks.filter(
                            cp_threshold__lte=points,
                            title=title.selected_rank,
                        ).exists():
                            rank = title.selected_rank
                    else:
                        rank = system.resolve_rank(points)
                result.append({
                    "country_id": title.country_id,
                    "specification": title.specification,
                    "selected_rank": title.selected_rank,
                    "rank": rank,
                })
            return result
        result = []
        for choice in self.choices.filter(
            definition__is_active=True,
            definition__uses_nobility_ranks=True,
        ).select_related("definition", "selected_content_type"):
            result.append({
                "country_id": (
                    choice.selected_object_id
                    if isinstance(choice.selected_entity, Country) else None
                ),
                "specification": self.specification,
                "rank": choice.resolved_nobility_rank,
            })
        return result

    @property
    def effective_max_level(self):
        limits = [self.trait.effective_max_level]
        if self.pk:
            limits.extend(choice.maximum_trait_level for choice in
                          self.choices.select_related("definition"))
        return min((limit for limit in limits if limit is not None),
                   default=None)

    def clean(self):
        """Validate the chosen trait level against its allowed range."""
        super().clean()
        if self.owner_id and self.trait_id and not self.trait.repeatable:
            if CharacterTrait.objects.filter(
                owner_id=self.owner_id, trait_id=self.trait_id,
            ).exclude(pk=self.pk).exists():
                raise ValidationError({"trait": "Trait bereits erworben."})
        if (
            self.trait_id and self.owner_id
            and not self.trait.is_available_for_gender(self.owner.gender)
        ):
            raise ValidationError({
                "trait": "Dieser Trait ist für das Geschlecht nicht erlaubt.",
            })
        if (
            self.trait_id and self.owner_id
            and not self.trait.is_available_for_race(self.owner.race_id)
        ):
            raise ValidationError({
                "trait": "Dieser Trait ist für die Rasse nicht erlaubt.",
            })
        if (
            self.effective_max_level is not None
            and self.trait_level > self.effective_max_level
        ):
            raise ValidationError({"trait_level": "You can't purchase more levels of a trait than max level"})
        if self.trait_level < self.trait.min_level:
            raise ValidationError({"trait_level": f"Level must be at least {self.trait.min_level}."})
        if self.specification and not self.trait.has_specification:
            raise ValidationError({"specification": "This trait does not support a specification."})
        options = list(self.trait.specification_options.all())
        if options:
            if self.specification_option_id is None:
                normalized = self.trait.specification_options.model.normalize(
                    self.specification
                )
                matches = [
                    option
                    for option in options
                    if option.normalized_name == normalized
                ]
                if len(matches) == 1:
                    self.specification_option = matches[0]
            if (
                self.specification_option_id is None
                and not self.trait.uses_organization_choices
            ):
                raise ValidationError(
                    {"specification_option": "Choose a controlled specification."}
                )
            if (
                self.specification_option_id is not None
                and self.specification_option.trait_id != self.trait_id
            ):
                raise ValidationError(
                    {"specification_option": "The option must belong to this trait."}
                )
            if self.specification_option_id is not None:
                self.specification = self.specification_option.name
        elif self.specification_option_id is not None:
            raise ValidationError(
                {"specification_option": "This trait has no controlled options."}
            )
        if (self.owner_id and not self.trait.allow_repeated_choice_targets
                and self.specification.strip()):
            siblings = CharacterTrait.objects.filter(
                owner_id=self.owner_id, trait_id=self.trait_id,
            ).exclude(pk=self.pk)
            normalized = self.specification.strip().casefold()
            if any(entry.specification.strip().casefold() == normalized
                   for entry in siblings):
                raise ValidationError({
                    "specification": (
                        "Diese Spezifikation wurde bereits gewählt."
                    ),
                })

    def save(self, *args, **kwargs):
        with transaction.atomic():
            Character.objects.select_for_update().get(pk=self.owner_id)
            self.full_clean()
            if kwargs.get("update_fields"):
                kwargs["update_fields"] = set(kwargs["update_fields"]) | {
                    "specification",
                    "specification_option",
                }
            return super().save(*args, **kwargs)

    def __str__(self):
        suffix = f": {self.specification}" if self.specification else ""
        return f"{self.owner}: {self.trait}{suffix} ({self.trait_level})"


class CharacterTraitNobilityTitle(models.Model):
    """An independently authored country title on one acquired trait."""

    character_trait = models.ForeignKey(
        CharacterTrait, on_delete=models.CASCADE,
        related_name="nobility_titles",
    )
    country = models.ForeignKey(
        Country, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="character_nobility_titles",
    )
    specification = models.CharField(max_length=100, blank=True, default="")
    selected_rank = models.CharField(max_length=200, blank=True, default="")
    is_custom_title = models.BooleanField(default=False)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def clean(self):
        super().clean()
        if not self.character_trait.trait.choice_definitions.filter(
            is_active=True, uses_nobility_ranks=True,
        ).exists():
            raise ValidationError("Dieser Trait unterstützt keine Adelstitel.")
        if self.is_custom_title:
            if (
                self.country_id or self.selected_rank
                or not self.specification.strip()
            ):
                raise ValidationError(
                    "Einen eigenen Titel ohne Titelvorgabe eingeben.",
                )
            return
        if not Country.objects.filter(
            pk=self.country_id, nobility_rank_system__isnull=False,
        ).exists():
            raise ValidationError("Ein Land mit Adelsrangsystem auswählen.")
        if self.selected_rank:
            ranks = self.country.nobility_rank_system.ranks
            if not ranks.filter(
                cp_threshold__lte=self.character_trait.trait.cost_for_level(
                    self.character_trait.trait_level,
                ),
                title=self.selected_rank,
            ).exists():
                raise ValidationError(
                    "Einen Rang bis zu den aktuellen CP wählen.",
                )


class TraitChoiceDefinition(models.Model):
    """A persistent decision that belongs directly to one trait."""

    class TargetKind(models.TextChoices):
        ATTRIBUTE = "attribute", "Attribute"
        SKILL = "skill", "Skill"
        SKILL_CATEGORY = "skill_category", "Skill Category"
        LANGUAGE = "language", "Sprache"
        DERIVED_STAT = "derived_stat", "Derived Stat"
        RESOURCE = "resource", "Resource"
        PROFICIENCY_GROUP = "proficiency_group", "Proficiency Group"
        ITEM = "item", "Item"
        ITEM_CATEGORY = "item_category", "Item Category"
        SPECIALIZATION = "specialization", "Specialization"
        TEXT = "text", "Free Text"
        ENTITY = "entity", "Other Entity"

    trait = models.ForeignKey(
        Trait,
        on_delete=models.CASCADE,
        related_name="choice_definitions",
    )
    name = models.CharField(
        max_length=120,
        help_text="Readable label that identifies this trait choice in rulebook terms.",
    )
    target_kind = models.CharField(
        max_length=20,
        choices=TargetKind.choices,
        help_text="What kind of thing must be selected for this trait decision.",
    )
    additional_target_kinds = models.JSONField(
        default=list, blank=True, verbose_name="Weitere Zieltypen",
        help_text=(
            "Zusätzliche Zieltypen; Mindest- und Höchstanzahl "
            "gelten gemeinsam."
        ),
    )
    max_levels_by_target = models.JSONField(
        "Stufenbegrenzungen nach Auswahlziel", default=dict, blank=True,
        help_text='Zieltyp:Zielschlüssel und maximale Stufe, z. B. '
                  '{"proficiency_group:foreign_languages": 3}.',
    )
    description = models.TextField(
        blank=True,
        default="",
        help_text="Short rulebook prompt that explains what exactly must be chosen.",
    )
    min_choices = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(0)],
        help_text="Minimum number of stored selections required for this trait decision.",
    )
    max_choices = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        help_text="Maximum number of stored selections allowed for this trait decision.",
    )
    is_required = models.BooleanField(
        default=True,
        help_text="If enabled, the trait stays incomplete until this decision reaches min_choices.",
    )
    allowed_attribute = models.ForeignKey(
        Attribute,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="trait_choice_definitions",
    )
    allowed_skill_category = models.ForeignKey(
        SkillCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="trait_choice_definitions",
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
    allowed_derived_stat = models.CharField(max_length=50, blank=True, default="", choices=STAT_SLUG_CHOICES)
    allowed_resource = models.CharField(max_length=50, blank=True, default="", choices=RESOURCE_KEY_CHOICES)
    allowed_proficiency_group = models.CharField(max_length=50, blank=True, default="", choices=PROFICIENCY_GROUP_CHOICES)
    allowed_organization_types = models.ManyToManyField(
        OrganizationType, blank=True,
        related_name="trait_choice_definitions",
        verbose_name="Erlaubte Organisationstypen",
        help_text=(
            "Bietet vorhandene oder eigene Organisationen dieser Typen an. "
            "Ränge ergeben sich aus Punkten und Organisationsgröße."
        ),
    )
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    uses_nobility_ranks = models.BooleanField(
        default=False,
        verbose_name="Titelland mit Adelsrangsystem auswählen",
        help_text="Entitätsauswahl eines Landes; Rang aus investierten CP.",
    )

    class Meta:
        ordering = ["trait__trait_type", "trait__name", "sort_order", "name", "id"]

    def clean(self):
        """Prevent contradictory trait choice filters."""
        super().clean()
        if self.max_levels_by_target is None:
            self.max_levels_by_target = {}
        if not isinstance(self.max_levels_by_target, dict) or any(
            not isinstance(key, str) or ":" not in key
            or not isinstance(value, int) or isinstance(value, bool)
            or value < self.trait.min_level
            for key, value in self.max_levels_by_target.items()
        ):
            raise ValidationError({
                "max_levels_by_target": (
                    "Zielschlüssel und gültige Stufen angeben."
                ),
            })
        if (
            not isinstance(self.additional_target_kinds, list)
            or any(kind not in self.TargetKind.values
                   for kind in self.additional_target_kinds)
            or (self.additional_target_kinds and any(
                kind in {"text", "entity"} for kind in self.target_kinds
            ))
        ):
            raise ValidationError({
                "additional_target_kinds": (
                    "Gültige kombinierbare Zieltypen wählen."
                ),
            })
        if self.uses_nobility_ranks and (
            self.target_kind != self.TargetKind.ENTITY
            or self.has_organization_types
            or self.min_choices != 1 or self.max_choices != 1
            or not self.is_required
            or (self.pk and self.entity_options.exists())
        ):
            raise ValidationError({
                "uses_nobility_ranks": (
                    "Titelländer erfordern genau eine verpflichtende "
                    "Entitätsauswahl ohne Organisationstypen "
                    "oder Einzeloptionen."
                ),
            })
        if self.has_organization_types:
            if self.target_kind != self.TargetKind.ENTITY:
                raise ValidationError({
                    "allowed_organization_types":
                        "Organisationstypen erfordern eine Entitätsauswahl.",
                })
            if self.pk and self.entity_options.exists():
                raise ValidationError({
                    "allowed_organization_types":
                        "Einzelne Entitätsoptionen zuerst entfernen.",
                })
        if self.max_choices < self.min_choices:
            raise ValidationError({"max_choices": "max_choices must be greater than or equal to min_choices."})
        if not self.is_required and self.min_choices != 0:
            raise ValidationError({"min_choices": "Optional choice definitions must use min_choices = 0."})
        if (self.TargetKind.ATTRIBUTE not in self.target_kinds
                and self.allowed_attribute_id):
            raise ValidationError({"allowed_attribute": "This filter is only valid for attribute choices."})
        if self.TargetKind.SKILL not in self.target_kinds:
            if self.allowed_skill_category_id:
                raise ValidationError({"allowed_skill_category": "This filter is only valid for skill choices."})
            if self.allowed_skill_family:
                raise ValidationError({"allowed_skill_family": "This filter is only valid for skill choices."})
        if (self.TargetKind.DERIVED_STAT not in self.target_kinds
                and self.allowed_derived_stat):
            raise ValidationError({"allowed_derived_stat": "This filter is only valid for derived-stat choices."})
        if (self.TargetKind.RESOURCE not in self.target_kinds
                and self.allowed_resource):
            raise ValidationError({"allowed_resource": "This filter is only valid for resource choices."})
        if (self.TargetKind.PROFICIENCY_GROUP not in self.target_kinds
                and self.allowed_proficiency_group):
            raise ValidationError({"allowed_proficiency_group": "This filter is only valid for proficiency-group choices."})

    @property
    def target_kinds(self):
        return list(dict.fromkeys([
            self.target_kind, *self.additional_target_kinds,
        ]))

    @property
    def has_combined_targets(self):
        return len(self.target_kinds) > 1

    @property
    def uses_target_options(self):
        return self.has_combined_targets or self.target_kind in {
            "skill", "skill_category", "language", "proficiency_group",
            "derived_stat", "item", "item_category", "specialization",
        } or (self.max_choices > 1
              and self.target_kind in {"attribute", "resource"})

    def target_options(self):
        """Offer typed targets using the existing choice storage fields."""
        options = []
        for kind in self.target_kinds:
            if kind == "attribute":
                rows = Attribute.objects.all()
                if self.allowed_attribute_id:
                    rows = rows.filter(pk=self.allowed_attribute_id)
                values = [
                    (row.short_name, row.name) for row in rows
                    if is_allowed_trait_attribute_choice(
                        self.trait.slug, row.short_name,
                    )
                ]
            elif kind == "skill":
                rows = Skill.objects.all()
                if self.pk and self.allowed_skills.exists():
                    rows = rows.filter(pk__in=self.allowed_skills.all())
                if self.allowed_skill_category_id:
                    rows = rows.filter(
                        category_id=self.allowed_skill_category_id,
                    )
                if self.allowed_skill_family:
                    rows = rows.in_family(self.allowed_skill_family)
                values = [(str(row.pk), row.name) for row in rows]
            elif kind in {
                "skill_category", "language", "item", "specialization",
            }:
                model = {"skill_category": SkillCategory, "language": Language,
                         "item": Item, "specialization": Specialization}[kind]
                values = [
                    (str(row.pk), str(row)) for row in model.objects.all()
                ]
            else:
                values, allowed = {
                    "derived_stat": (
                        STAT_SLUG_CHOICES, self.allowed_derived_stat,
                    ),
                    "resource": (
                        RESOURCE_KEY_CHOICES, self.allowed_resource,
                    ),
                    "proficiency_group": (
                        PROFICIENCY_GROUP_CHOICES,
                        self.allowed_proficiency_group,
                    ),
                    "item_category": (Item.type_choices(), ""),
                }.get(kind, ([], ""))
                values = [(value, label) for value, label in values
                          if not allowed or value == allowed]
            options.extend({
                "value": (f"{kind}:{value}" if self.has_combined_targets
                          else str(value)),
                "label": label, "meta": "",
            } for value, label in values)
        return options

    def target_selection_payload(self, value):
        value = str(value)
        if value not in {option["value"] for option in self.target_options()}:
            raise ValidationError("Ungültiges Auswahlziel.")
        kind = self.target_kind
        if self.has_combined_targets:
            kind, value = value.split(":", 1)
        if kind == "attribute":
            return {
                "selected_attribute": Attribute.objects.get(short_name=value),
            }
        if kind in {
            "skill", "skill_category", "language", "item", "specialization",
        }:
            return {f"selected_{kind}_id": int(value)}
        return {f"selected_{kind}": value}

    def selection_value(self, choice):
        for kind in self.target_kinds:
            value = getattr(choice, f"selected_{kind}_id", None)
            if kind == "attribute" and value is not None:
                value = choice.selected_attribute.short_name
            if value is None:
                value = getattr(choice, f"selected_{kind}", "")
            if value:
                return (f"{kind}:{value}" if self.has_combined_targets
                        else str(value))
        return ""

    def __str__(self) -> str:
        return f"{self.trait.name}: {self.name}"

    @property
    def has_organization_types(self):
        return bool(self.pk and self.allowed_organization_types.exists())

    def entity_choice_options(self):
        """Offer catalog and private organizations of the configured type."""
        if self.uses_nobility_ranks:
            return [
                {"value": str(country.pk), "label": country.name, "meta": ""}
                for country in Country.objects.filter(
                    nobility_rank_system__isnull=False,
                )
            ]
        if not self.has_organization_types:
            return [
                {"value": str(option.pk), "label": str(option.entity),
                 "meta": ""}
                for option in self.entity_options.all()
                if option.entity is not None
            ]
        church_rank = self.trait.slug == "adv_church_rank"
        size_prefixes = {
            Organization.SizeCategory.SMALL: "K",
            Organization.SizeCategory.MEDIUM: "M",
            Organization.SizeCategory.LARGE: "G",
        }
        options = [
            {
                "value": f"organization:{organization.pk}",
                "label": (
                    organization.name if church_rank else
                    f"{size_prefixes.get(organization.size_category, '')} "
                    f"{organization.name}"
                ),
                "meta": "",
            }
            for organization in Organization.objects.filter(
                organization_type__in=self.allowed_organization_types.all(),
            )
        ]
        types = list(self.allowed_organization_types.all())
        options.extend(
            {
                "value": (f"custom:{size}" if len(types) == 1
                          else f"custom:{organization_type.pk}:{size}"),
                "label": (
                    (f"{size_prefixes[size]} " if label else "")
                    + (
                        f"Eigene Organisation: {organization_type.name}"
                        if len(types) > 1 else "Eigene Organisation"
                    )
                ),
                "meta": organization_type.name,
                "requires_specification": True,
                "specification_max_length": 200,
            }
            for organization_type in types
            for size, label in (
                [(Organization.SizeCategory.SMALL, "")]
                if church_rank else Organization.SizeCategory.choices
            )
        )
        return options

    @staticmethod
    def serialize_entity_selection(value, specification=""):
        """Keep a private organization's name and size in the draft."""
        value = str(value).strip()
        if value.startswith("custom:") and not value.startswith("custom:{"):
            selection = value.removeprefix("custom:").split(":")
            return "custom:" + json.dumps({
                "size_category": selection[-1],
                "organization_type": (
                    selection[0] if len(selection) == 2 else None
                ),
                "name": str(specification).strip(),
            }, ensure_ascii=False)
        return value

    def entity_selection_value(self, choice):
        """Restore the editor value of one independently stored entity."""
        if choice.custom_organization_name:
            prefix = "custom:"
            if self.allowed_organization_types.count() > 1:
                prefix += f"{choice.custom_organization_type_id}:"
            return prefix + choice.custom_organization_size
        if self.has_organization_types:
            return f"organization:{choice.selected_object_id}"
        if self.uses_nobility_ranks:
            return str(choice.selected_object_id)
        option = self.entity_options.filter(
            content_type_id=choice.selected_content_type_id,
            object_id=choice.selected_object_id,
        ).first()
        return str(option.pk) if option else ""

    def entity_selection_payload(self, option_id, specification=""):
        """Resolve a configured option into the entity binding fields."""
        if self.target_kind != self.TargetKind.ENTITY or not self.is_active:
            raise ValidationError("This is not an active entity choice.")
        if self.uses_nobility_ranks:
            try:
                country = Country.objects.get(
                    pk=int(option_id), nobility_rank_system__isnull=False,
                )
            except (TypeError, ValueError, Country.DoesNotExist):
                raise ValidationError(
                    "Ein Land mit Adelsrangsystem auswählen."
                )
            return {
                "selected_content_type": ContentType.objects.get_for_model(
                    Country,
                ),
                "selected_object_id": country.pk,
            }
        if self.has_organization_types:
            value = self.serialize_entity_selection(option_id, specification)
            if value.startswith("custom:"):
                try:
                    data = json.loads(value.removeprefix("custom:"))
                    name = data["name"]
                    size = data["size_category"]
                    types = self.allowed_organization_types.all()
                    type_id = data.get("organization_type")
                    if type_id is None and types.count() == 1:
                        type_id = types.get().pk
                    type_id = int(type_id)
                    if (
                        not isinstance(name, str) or not name.strip()
                        or len(name.strip()) > 200
                        or size not in Organization.SizeCategory.values
                        or not types.filter(pk=type_id).exists()
                    ):
                        raise ValueError
                except (ValueError, KeyError, TypeError):
                    raise ValidationError(
                        "Name und Größe der eigenen Organisation angeben."
                    )
                return {
                    "custom_organization_name": name.strip(),
                    "custom_organization_size": size,
                    "custom_organization_type_id": type_id,
                }
            try:
                if not value.startswith("organization:"):
                    raise ValueError
                organization = Organization.objects.get(
                    pk=int(value.removeprefix("organization:")),
                    organization_type__in=(
                        self.allowed_organization_types.all()
                    ),
                )
            except (ValueError, Organization.DoesNotExist):
                raise ValidationError(
                    "Eine Organisation des erlaubten Typs auswählen."
                )
            return {
                "selected_content_type": ContentType.objects.get_for_model(
                    Organization,
                ),
                "selected_object_id": organization.pk,
            }
        try:
            option = self.entity_options.get(pk=int(option_id))
        except (TypeError, ValueError, TraitChoiceEntityOption.DoesNotExist):
            raise ValidationError("Choose a configured entity option.")
        if option.entity is None:
            raise ValidationError("The configured entity no longer exists.")
        return {
            "selected_content_type": option.content_type,
            "selected_object_id": option.object_id,
        }


class TraitChoiceEntityOption(models.Model):
    """A reusable entity offered by a generic trait decision."""

    definition = models.ForeignKey(
        TraitChoiceDefinition, on_delete=models.CASCADE,
        related_name="entity_options",
    )
    content_type = models.ForeignKey(ContentType, on_delete=models.PROTECT)
    object_id = models.PositiveBigIntegerField()
    entity = GenericForeignKey("content_type", "object_id")

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["definition", "content_type", "object_id"],
                name="uniq_trait_choice_entity_option",
            ),
        ]

    def clean(self):
        super().clean()
        if (
            self.definition_id
            and (self.definition.has_organization_types
                 or self.definition.uses_nobility_ranks)
        ):
            raise ValidationError(
                "Organisationstypen und Titelländer ersetzen Einzeloptionen."
            )
        if self.definition_id and self.definition.target_kind != "entity":
            raise ValidationError({
                "definition": "Entity options require an entity choice.",
            })
        if self.content_type_id and self.object_id and self.entity is None:
            raise ValidationError({"object_id": "Select an existing entity."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return str(self.entity or "Missing entity")


class CharacterTraitChoice(models.Model):
    """A persistent character-bound choice made for one owned trait."""

    character_trait = models.ForeignKey(
        CharacterTrait,
        on_delete=models.CASCADE,
        related_name="choices",
    )
    definition = models.ForeignKey(
        TraitChoiceDefinition,
        on_delete=models.CASCADE,
        related_name="character_choices",
    )
    selected_attribute = models.ForeignKey(
        Attribute,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_trait_choices",
    )
    selected_skill = models.ForeignKey(
        Skill,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_trait_choices",
    )
    selected_skill_category = models.ForeignKey(
        SkillCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_trait_choices",
    )
    selected_language = models.ForeignKey(
        Language, on_delete=models.PROTECT, null=True, blank=True,
        related_name="character_trait_choices",
    )
    selected_derived_stat = models.CharField(max_length=50, blank=True, default="", choices=STAT_SLUG_CHOICES)
    selected_resource = models.CharField(max_length=50, blank=True, default="", choices=RESOURCE_KEY_CHOICES)
    selected_proficiency_group = models.CharField(max_length=50, blank=True, default="", choices=PROFICIENCY_GROUP_CHOICES)
    selected_item = models.ForeignKey(
        Item,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_trait_choices",
    )
    selected_item_category = models.CharField(max_length=30, blank=True, default="")
    selected_specialization = models.ForeignKey(
        Specialization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_trait_choices",
    )
    selected_text = models.CharField(max_length=255, blank=True, default="")
    selected_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="character_trait_choice_targets",
    )
    selected_object_id = models.PositiveBigIntegerField(null=True, blank=True)
    selected_entity = GenericForeignKey("selected_content_type", "selected_object_id")
    custom_organization_name = models.CharField(
        "Eigene Organisation", max_length=200, blank=True, default="",
    )
    selected_organization_rank = models.CharField(
        "Gewählter Rang", max_length=200, blank=True, default="",
    )
    organization_connector = models.CharField(
        "Verbindungswort zur Organisation", max_length=50,
        blank=True, default="",
    )
    custom_organization_size = models.CharField(
        "Organisationsgröße", max_length=100, blank=True, default="",
        choices=Organization.SizeCategory.choices,
    )
    custom_organization_type = models.ForeignKey(
        OrganizationType, on_delete=models.PROTECT, null=True, blank=True,
        related_name="private_trait_choices",
        verbose_name="Typ der eigenen Organisation",
    )

    class Meta:
        ordering = ["character_trait__owner__name", "character_trait__trait__name", "definition__sort_order", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["character_trait", "definition", "selected_attribute"],
                condition=models.Q(selected_attribute__isnull=False),
                name="uniq_character_trait_choice_selected_attribute",
            ),
            models.UniqueConstraint(
                fields=["character_trait", "definition", "selected_skill"],
                condition=models.Q(selected_skill__isnull=False),
                name="uniq_character_trait_choice_selected_skill",
            ),
            models.UniqueConstraint(
                fields=["character_trait", "definition", "selected_skill_category"],
                condition=models.Q(selected_skill_category__isnull=False),
                name="uniq_character_trait_choice_selected_category",
            ),
            models.UniqueConstraint(
                fields=["character_trait", "definition", "selected_item"],
                condition=models.Q(selected_item__isnull=False),
                name="uniq_character_trait_choice_selected_item",
            ),
            models.UniqueConstraint(
                fields=["character_trait", "definition", "selected_specialization"],
                condition=models.Q(selected_specialization__isnull=False),
                name="uniq_character_trait_choice_selected_specialization",
            ),
            models.UniqueConstraint(
                fields=["character_trait", "definition", "selected_item_category"],
                condition=~models.Q(selected_item_category=""),
                name="uniq_character_trait_choice_selected_item_category",
            ),
            models.UniqueConstraint(
                fields=["character_trait", "definition", "selected_content_type", "selected_object_id"],
                condition=models.Q(selected_object_id__isnull=False),
                name="uniq_character_trait_choice_selected_entity",
            ),
        ]

    def clean(self):
        """Validate stored trait choice targets against their definition."""
        super().clean()
        if self.selected_content_type_id and self.selected_object_id is None:
            raise ValidationError({"selected_object_id": "Set an object id when selecting another entity."})
        if self.selected_object_id is not None and not self.selected_content_type_id:
            raise ValidationError({"selected_content_type": "Select a content type when using another entity."})
        populated_targets = [
            self.selected_attribute_id is not None,
            self.selected_skill_id is not None,
            self.selected_skill_category_id is not None,
            self.selected_language_id is not None,
            bool(self.selected_resource),
            bool(self.selected_derived_stat),
            bool(self.selected_proficiency_group),
            self.selected_item_id is not None,
            bool(self.selected_item_category),
            self.selected_specialization_id is not None,
            bool(self.selected_text),
            self.selected_object_id is not None,
            bool(self.custom_organization_name),
        ]
        if sum(populated_targets) != 1:
            raise ValidationError("A trait choice must select exactly one persistent target.")
        if (
            self.character_trait_id
            and self.definition_id
            and self.character_trait.trait_id != self.definition.trait_id
        ):
            raise ValidationError({"definition": "The selected trait choice definition must belong to the same trait."})
        expected_kind = (
            self.definition.target_kind if self.definition_id else ""
        )
        if self.definition_id and self.definition.has_combined_targets:
            expected_kind = next((
                kind for kind in self.definition.target_kinds
                if getattr(self, f"selected_{kind}_id", None) is not None
                or bool(getattr(self, f"selected_{kind}", None))
            ), "")
        self._validate_target_kind(expected_kind)
        if self.definition_id and self.definition.uses_nobility_ranks:
            if (
                not isinstance(self.selected_entity, Country)
                or not Country.objects.filter(
                    pk=self.selected_object_id,
                    nobility_rank_system__isnull=False,
                ).exists()
            ):
                raise ValidationError(
                    "Ein Land mit Adelsrangsystem auswählen."
                )
        if self.definition_id and self.definition.target_kind == "entity":
            if self.definition.has_organization_types:
                types = self.definition.allowed_organization_types.all()
                if self.custom_organization_name:
                    if (
                        not self.custom_organization_type_id
                        and types.count() == 1
                    ):
                        self.custom_organization_type = types.get()
                    if (
                        self.custom_organization_size
                        not in Organization.SizeCategory.values
                        or not types.filter(
                            pk=self.custom_organization_type_id,
                        ).exists()
                    ):
                        raise ValidationError(
                            "Organisationstyp und Größe auswählen."
                        )
                elif (
                    not isinstance(self.selected_entity, Organization)
                    or not types.filter(
                        pk=self.selected_entity.organization_type_id,
                    ).exists()
                ):
                    raise ValidationError(
                        "Eine Organisation des erlaubten Typs auswählen."
                    )
            elif self.custom_organization_name:
                raise ValidationError(
                    "Eigene Organisationen erfordern einen Organisationstyp."
                )
        if self.custom_organization_size and not self.custom_organization_name:
            raise ValidationError("Name der eigenen Organisation angeben.")
        if (
            self.custom_organization_type_id
            and not self.custom_organization_name
        ):
            raise ValidationError("Name der eigenen Organisation angeben.")
        if (
            self.definition_id and self.definition.target_kind == "entity"
            and not self.custom_organization_name
        ):
            if self.selected_entity is None:
                raise ValidationError("Select an existing entity.")
            options = self.definition.entity_options.all()
            if options.exists() and not options.filter(
                content_type_id=self.selected_content_type_id,
                object_id=self.selected_object_id,
            ).exists():
                raise ValidationError(
                    "Select an entity configured for this trait."
                )
        if (
            self.definition_id
            and expected_kind == TraitChoiceDefinition.TargetKind.ATTRIBUTE
            and self.selected_attribute_id
            and self.definition.allowed_attribute_id
            and self.selected_attribute_id != self.definition.allowed_attribute_id
        ):
            raise ValidationError({"selected_attribute": "The selected attribute does not match the allowed attribute."})
        if (
            self.definition_id
            and expected_kind == TraitChoiceDefinition.TargetKind.SKILL
            and self.selected_skill_id
        ):
            allowed = self.definition.allowed_skills.all()
            if allowed and self.selected_skill_id not in {
                s.pk for s in allowed
            }:
                raise ValidationError({
                    "selected_skill": "Diese Fähigkeit steht nicht zur Wahl."
                })
            if (
                self.definition.allowed_skill_category_id
                and self.selected_skill.category_id != self.definition.allowed_skill_category_id
            ):
                raise ValidationError({"selected_skill": "The selected skill does not belong to the allowed skill category."})
            if (
                self.definition.allowed_skill_family
                and not self.selected_skill.belongs_to_family(
                    self.definition.allowed_skill_family
                )
            ):
                raise ValidationError({"selected_skill": "The selected skill does not belong to the allowed skill family."})
        if (
            self.definition_id
            and expected_kind == TraitChoiceDefinition.TargetKind.DERIVED_STAT
            and self.definition.allowed_derived_stat
            and self.selected_derived_stat != self.definition.allowed_derived_stat
        ):
            raise ValidationError({"selected_derived_stat": "The selected derived stat does not match the allowed derived stat."})
        if (
            self.definition_id
            and expected_kind == TraitChoiceDefinition.TargetKind.RESOURCE
            and self.definition.allowed_resource
            and self.selected_resource != self.definition.allowed_resource
        ):
            raise ValidationError({"selected_resource": "The selected resource does not match the allowed resource."})
        if (
            self.definition_id
            and expected_kind == "proficiency_group"
            and self.definition.allowed_proficiency_group
            and self.selected_proficiency_group != self.definition.allowed_proficiency_group
        ):
            raise ValidationError({"selected_proficiency_group": "The selected proficiency group does not match the allowed group."})
        if self.definition_id and self.character_trait_id:
            existing = CharacterTraitChoice.objects.filter(
                character_trait=self.character_trait,
                definition=self.definition,
            )
            if self.pk:
                existing = existing.exclude(pk=self.pk)
            if self.definition.max_choices and existing.count() >= self.definition.max_choices:
                raise ValidationError({"definition": "Maximum number of choices for this trait definition exceeded."})

            target = self.target_identity
            if any(choice.target_identity == target
                   for choice in existing):
                raise ValidationError("Dieses Ziel wurde bereits ausgewählt.")
            if not self.character_trait.trait.allow_repeated_choice_targets:
                siblings = CharacterTraitChoice.objects.filter(
                    character_trait__owner_id=self.character_trait.owner_id,
                    character_trait__trait_id=self.character_trait.trait_id,
                ).exclude(character_trait_id=self.character_trait_id)
                if any(choice.target_identity == target
                       for choice in siblings):
                    raise ValidationError("Dieses Ziel wurde bereits ausgewählt.")
            maximum = self.maximum_trait_level
            if (maximum is not None
                    and self.character_trait.trait_level > maximum):
                raise ValidationError(
                    "Stufenbegrenzung des Auswahlziels überschritten.",
                )

    @property
    def target_identity(self):
        """Compare equivalent selections across definitions and instances."""
        target = self.resolved_modifier_target()
        if target and target[0] == "proficiency_group":
            return ("language" if target[1] == "foreign_languages"
                    else "skill_category", target[1])
        if self.custom_organization_name:
            return ("organization", self.custom_organization_type_id,
                    self.custom_organization_name.strip().casefold())
        return target

    @property
    def maximum_trait_level(self):
        target = self.resolved_modifier_target()
        if target is None:
            return None
        keys = {":".join(target), ":".join(self.target_identity)}
        if (self.target_identity[0] == "skill_category"
                or self.target_identity == ("language", "foreign_languages")):
            keys.add(f"proficiency_group:{self.target_identity[1]}")
        limits = self.definition.max_levels_by_target
        return min(
            (limits[key] for key in keys if key in limits), default=None,
        )

    def save(self, *args, **kwargs):
        with transaction.atomic():
            Character.objects.select_for_update().get(
                pk=self.character_trait.owner_id,
            )
            if (self.character_trait.trait.repeatable
                    or self.definition.max_levels_by_target):
                self.full_clean()
            return super().save(*args, **kwargs)

    def _validate_target_kind(self, expected_kind: str):
        """Ensure the selected target fields match the configured trait choice kind."""
        errors = {}
        allowed_item_categories = {
            choice for choice, _label in Item.type_choices()}
        target_field_by_kind = {
            TraitChoiceDefinition.TargetKind.ATTRIBUTE: "selected_attribute",
            TraitChoiceDefinition.TargetKind.SKILL: "selected_skill",
            TraitChoiceDefinition.TargetKind.LANGUAGE: "selected_language",
            TraitChoiceDefinition.TargetKind.SKILL_CATEGORY: "selected_skill_category",
            TraitChoiceDefinition.TargetKind.DERIVED_STAT: "selected_derived_stat",
            TraitChoiceDefinition.TargetKind.RESOURCE: "selected_resource",
            TraitChoiceDefinition.TargetKind.PROFICIENCY_GROUP: "selected_proficiency_group",
            TraitChoiceDefinition.TargetKind.ITEM: "selected_item",
            TraitChoiceDefinition.TargetKind.ITEM_CATEGORY: "selected_item_category",
            TraitChoiceDefinition.TargetKind.SPECIALIZATION: "selected_specialization",
            TraitChoiceDefinition.TargetKind.TEXT: "selected_text",
            TraitChoiceDefinition.TargetKind.ENTITY: "selected_content_type",
        }
        required_field = target_field_by_kind.get(expected_kind)
        if required_field is None:
            raise ValidationError({"definition": "Unsupported trait choice target kind."})
        if expected_kind == TraitChoiceDefinition.TargetKind.ITEM_CATEGORY and (
            not self.selected_item_category or self.selected_item_category not in allowed_item_categories
        ):
            errors["selected_item_category"] = "Select a valid item category."
        elif expected_kind == TraitChoiceDefinition.TargetKind.ENTITY:
            if not self.custom_organization_name and (
                not self.selected_content_type_id
                or self.selected_object_id is None
            ):
                errors["selected_content_type"] = "This trait choice requires another entity target."
        elif expected_kind == TraitChoiceDefinition.TargetKind.TEXT:
            if not self.selected_text:
                errors["selected_text"] = "This trait choice requires a free-text choice."
        elif getattr(self, f"{required_field}_id", None) is None and not getattr(self, required_field):
            errors[required_field] = f"This trait choice requires a {expected_kind.replace('_', ' ')} selection."

        disallowed_fields = {
            "selected_attribute",
            "selected_skill",
            "selected_language",
            "selected_skill_category",
            "selected_derived_stat",
            "selected_resource",
            "selected_proficiency_group",
            "selected_item",
            "selected_item_category",
            "selected_specialization",
            "selected_text",
            "selected_content_type",
            "selected_object_id",
            "custom_organization_name",
            "custom_organization_size",
            "custom_organization_type",
        } - {required_field}
        if expected_kind == TraitChoiceDefinition.TargetKind.ENTITY:
            disallowed_fields -= {
                "selected_object_id", "custom_organization_name",
                "custom_organization_size",
                "custom_organization_type",
            }
        for field_name in disallowed_fields:
            value = getattr(self, field_name)
            if value not in (None, "", 0):
                errors[field_name] = "This field does not match the configured choice kind."
        if errors:
            raise ValidationError(errors)

    @property
    def owner(self):
        """Return the owning character for admin display convenience."""
        return self.character_trait.owner

    @property
    def trait(self):
        """Return the owning trait for admin display convenience."""
        return self.character_trait.trait

    def selected_target_display(self) -> str:
        """Return a readable label for the chosen trait target."""
        if self.custom_organization_name:
            name = self.custom_organization_name
        elif isinstance(self.selected_entity, Organization):
            name = self.selected_entity.name
        else:
            name = ""
        if name:
            rank = self.organization_rank
            return f"{name} ({rank})" if rank else name
        if self.selected_attribute is not None:
            return f"{self.selected_attribute.name} ({self.selected_attribute.short_name})"
        if self.selected_skill is not None:
            return self.selected_skill.name
        if self.selected_skill_category is not None:
            return self.selected_skill_category.name
        if self.selected_derived_stat:
            return dict(STAT_SLUG_CHOICES).get(self.selected_derived_stat, self.selected_derived_stat)
        if self.selected_resource:
            return dict(RESOURCE_KEY_CHOICES).get(self.selected_resource, self.selected_resource)
        if self.selected_language_id:
            return self.selected_language.name
        if self.selected_proficiency_group:
            return dict(PROFICIENCY_GROUP_CHOICES).get(self.selected_proficiency_group, self.selected_proficiency_group)
        if self.selected_item is not None:
            return self.selected_item.name
        if self.selected_item_category:
            return self.selected_item_category
        if self.selected_specialization is not None:
            return self.selected_specialization.name
        if self.selected_text:
            return self.selected_text
        if self.selected_entity is not None:
            return str(self.selected_entity)
        return "-"

    @property
    def has_valid_title_country(self):
        """Check eligibility independently of the CP threshold reached."""
        return (
            self.definition.is_active
            and self.definition.uses_nobility_ranks
            and self.definition.target_kind == "entity"
            and isinstance(self.selected_entity, Country)
            and Country.objects.filter(
                pk=self.selected_object_id,
                nobility_rank_system__isnull=False,
            ).exists()
        )

    @property
    def resolved_nobility_rank(self):
        """Resolve from current country data, with no title fallback."""
        if not self.has_valid_title_country:
            return ""
        country = (
            Country.objects.select_related("nobility_rank_system")
            .filter(pk=self.selected_object_id).first()
        )
        if country is None or country.nobility_rank_system_id is None:
            return ""
        return country.nobility_rank_system.resolve_rank(
            self.trait.cost_for_level(self.character_trait.trait_level),
        )

    @property
    def organization_ranks(self):
        """Return rank thresholds using the organization's size fallback."""
        if self.custom_organization_name:
            type_id = self.custom_organization_type_id
            size = self.custom_organization_size
        elif isinstance(self.selected_entity, Organization):
            type_id = self.selected_entity.organization_type_id
            size = self.selected_entity.size_category
        else:
            return OrganizationTypeRank.objects.none()
        sizes = list(Organization.SizeCategory.values)
        eligible_sizes = (
            list(reversed(sizes[:sizes.index(size) + 1])) if size in sizes else []
        )
        eligible_sizes.append("")
        ranks = OrganizationTypeRank.objects.filter(
            organization_type_id=type_id,
            size_category__in=eligible_sizes,
        )
        available_sizes = set(ranks.values_list("size_category", flat=True))
        selected_size = next(
            (value for value in eligible_sizes if value in available_sizes),
            "",
        )
        return ranks.filter(size_category=selected_size)

    @property
    def organization_name_connector(self):
        """Return the stored legacy connector or its default."""
        if self.organization_connector.strip():
            return self.organization_connector.strip()
        return "der"

    @property
    def organization_rank_options(self):
        """Return individual names at the current rank threshold."""
        ranks = self.organization_ranks
        points = self.trait.cost_for_level(self.character_trait.trait_level)
        names = (
            ranks.filter(points__lte=points).order_by("-points")
            .values_list("name", flat=True).first()
            or ranks.order_by("points").values_list("name", flat=True).first()
            or ""
        )
        return list(dict.fromkeys(
            name.strip() for name in names.split(";") if name.strip()
        ))

    @property
    def organization_rank(self):
        """Use the player's selection while it belongs to the current tier."""
        options = self.organization_rank_options
        if self.selected_organization_rank in options:
            return self.selected_organization_rank
        return next(iter(options), "")

    def resolved_modifier_target(self) -> tuple[str, str] | None:
        """Return the concrete modifier target tuple derived from this stored choice."""
        if self.selected_attribute is not None:
            return ("attribute", self.selected_attribute.short_name)
        if self.selected_skill is not None:
            return ("skill", self.selected_skill.slug)
        if self.selected_skill_category is not None:
            return ("skill_category", self.selected_skill_category.slug)
        if self.selected_derived_stat:
            return ("derived_stat", self.selected_derived_stat)
        if self.selected_resource:
            return ("resource", self.selected_resource)
        if self.selected_language_id:
            return ("language", self.selected_language.slug)
        if self.selected_proficiency_group:
            return ("proficiency_group", self.selected_proficiency_group)
        if self.selected_item is not None:
            return ("item", str(self.selected_item_id))
        if self.selected_item_category:
            return ("item_category", self.selected_item_category)
        if self.selected_specialization is not None:
            return ("specialization", str(self.selected_specialization_id))
        if self.selected_text:
            return ("metadata", self.selected_text)
        if self.selected_object_id is not None:
            return ("entity", f"{self.selected_content_type_id}:{self.selected_object_id}")
        return None

    def __str__(self) -> str:
        return f"{self.character_trait.owner.name} -> {self.definition.name}: {self.selected_target_display()}"


class CharacterLanguage(models.Model):
    """Language proficiency entry for one character."""

    language = models.ForeignKey(Language, on_delete=models.PROTECT)
    owner = models.ForeignKey(Character, on_delete=models.PROTECT)
    levels = models.PositiveIntegerField(default=1, validators=[MinValueValidator(0)])
    can_write = models.BooleanField(default=False)
    is_mother_tongue = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "language"], name="unique_language_per_charater")
        ]

    def clean(self):
        """Validate level bounds and mother-tongue requirements."""
        super().clean()
        if self.levels > self.language.max_level:
            raise ValidationError({"levels": "levels can't be greater dan max_level"})
        if self.levels == 0 and not self.can_write:
            raise ValidationError({
                "levels": "A language entry requires proficiency or literacy.",
            })
        spoken_level = self.levels
        if self.owner_id and self.language_id:
            spoken_level = max(
                spoken_level,
                self.owner.get_engine(refresh=True).free_language_level(
                    self.language.slug,
                ),
            )
        if self.can_write and spoken_level < LANGUAGE_LITERACY_MIN_LEVEL:
            raise ValidationError({"can_write": "Reading and writing requires language level 3."})
        if self.is_mother_tongue and self.levels != self.language.max_level:
            raise ValidationError({"levels": "Levels of mother tongue must be max_ level"})

    def __str__(self):
        suffix = " (Mother tongue)" if self.is_mother_tongue else ""
        return f"{self.owner} speaks {self.language.name}{suffix}"


class CharacterCreationDraft(CharacterExperienceMode):
    """Persisted in-progress state for the character creation flow."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="character_drafts",
    )
    race = models.ForeignKey(Race, on_delete=models.CASCADE)
    current_phase = models.PositiveIntegerField(default=1, validators=[MaxValueValidator(4)])
    state = models.JSONField(default=dict, blank=True)
