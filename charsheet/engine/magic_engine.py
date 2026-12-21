"""Central magic rules for spells, aspects, divine entities, and casting."""

from __future__ import annotations

from collections import defaultdict
import math
import re

from django.db import models, transaction
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from charsheet.constants import SCHOOL_ARCANE, SCHOOL_DIVINE
from charsheet.models import (
    Aspect,
    Character,
    CharacterAspect,
    CharacterDivineEntity,
    CharacterDruidCult,
    CharacterSchool,
    CharacterSpell,
    CharacterSpellSource,
    DivineEntity,
    DruidCultAspect,
    School,
    Spell,
    Trait,
)


BONUS_SPELL_TRAIT_SLUGS = (
    "zusatzzauber",
    "adv_zusatzzauber",
    "extra_spell",
    "adv_extra_spell",
)

BONUS_SPELL_TRAIT_NAMES = (
    "Zusatzzauber",
    "Extra Spell",
)

SPELL_LEARNING_SLOTS_PER_MAGIC_LEVEL = 2
SPELL_LEARNING_BONUS_SLOTS_PER_MAGIC_LEVEL = 1
ASPECT_SPELL_LEARNING_SLOTS_PER_GRADE = 1


def _aspect_spell_slot_source_key(aspect_id: int, grade: int) -> str:
    return f"aspect:{int(aspect_id)}:grade:{int(grade)}"


def _to_roman(value: int | None) -> str:
    """Return a compact roman numeral label used in grouped panel headers."""
    number = int(value or 0)
    mapping = (
        (10, "X"),
        (9, "IX"),
        (5, "V"),
        (4, "IV"),
        (1, "I"),
    )
    if number <= 0:
        return ""
    result: list[str] = []
    for arabic, roman in mapping:
        while number >= arabic:
            result.append(roman)
            number -= arabic
    return "".join(result)


def _escape_tooltip_table_cell(value: object) -> str:
    """Escape markdown-style table separators used by the shared tooltip renderer."""
    return str(value if value not in (None, "") else "-").replace("|", "\\|")


def _school_bound_spell_is_available(entry, school_levels) -> bool:
    """Check school/slot levels, keeping special divine grants independent."""
    if not entry.spell.school_id or entry.source_kind not in {
        CharacterSpell.SourceKind.ARCANE_FREE,
        CharacterSpell.SourceKind.ARCANE_EXTRA,
        CharacterSpell.SourceKind.ARCANE_BONUS,
        CharacterSpell.SourceKind.BASE,
    }:
        return True
    level = int(school_levels.get(entry.spell.school_id, 0))
    return (
        level > 0
        and int(entry.spell.grade) <= level
        and int(entry.granted_for_level or 0) <= level
    )


def _effective_spell_level(
    entry: CharacterSpell,
    *,
    school_levels: dict[int, int] | None = None,
    aspect_levels: dict[int, int] | None = None,
) -> int:
    """Resolve the effective magic level used by this spell entry."""
    spell = entry.spell
    if entry.uses_divine_school_level and entry.granted_by_entity_id:
        from charsheet.religion_rules import divine_school_for_entity

        school = divine_school_for_entity(
            entry.character, entry.granted_by_entity,
        )
        if school is None:
            return 0
        if school_levels is not None:
            return int(school_levels.get(school.pk, 0))
        if entry.character_id:
            engine = entry.character.get_engine()
            return engine.effective_school_level(school.pk)
        return 0
    if spell.school_id and school_levels is not None:
        return int(school_levels.get(spell.school_id, 0))
    if spell.aspect_id and aspect_levels is not None:
        return int(aspect_levels.get(spell.aspect_id, 0))
    if entry.character_id:
        if spell.school_id:
            engine = entry.character.get_engine()
            return engine.effective_school_level(spell.school_id)
        if spell.aspect_id:
            ca = CharacterAspect.objects.filter(character_id=entry.character_id, aspect_id=spell.aspect_id).first()
            return int(ca.level) if ca else 0
    return 0


def _spell_range_supplement(spell: Spell) -> str:
    """Keep range qualifiers without repeating the structured range formula."""
    text = str(spell.range_text or "").strip()
    if spell.range_number is None or not spell.range_unit:
        return text
    units = {spell.range_unit, spell.get_range_unit_display()}
    if spell.range_unit == Spell.RangeUnit.PERSON:
        units.add("Personen")
    unit_pattern = "|".join(re.escape(unit) for unit in sorted(units))
    pattern = (
        rf"^{spell.range_number}\s*(?:{unit_pattern})(?!\w)"
        rf"(?:\s*(?:/|pro)\s*Stufe\b)?"
    )
    return re.sub(pattern, "", text, count=1, flags=re.IGNORECASE).strip()


def _slots_per_level(has_bonus_trait):
    return SPELL_LEARNING_SLOTS_PER_MAGIC_LEVEL + (
        SPELL_LEARNING_BONUS_SLOTS_PER_MAGIC_LEVEL if has_bonus_trait else 0
    )


def _spell_focus(entry):
    """Use the spell's concrete school or its persisted aspect ownership."""
    from charsheet.focus import (
        active_focus_binding, aspect_focus_binding, focus_binding_key,
    )

    school_id = entry.spell.school_id
    aspect_entry = None
    if entry.uses_divine_school_level and entry.granted_by_entity_id:
        from charsheet.religion_rules import divine_school_for_entity

        school = divine_school_for_entity(
            entry.character, entry.granted_by_entity,
        )
        school_id = school.pk if school else None
    if school_id is None and entry.spell.aspect_id:
        aspect_entry = CharacterAspect.objects.filter(
            character_id=entry.character_id, aspect_id=entry.spell.aspect_id,
        ).first()
        school_id = aspect_entry.source_school_id if aspect_entry else None
        if school_id is None:
            owner = aspect_focus_binding(
                entry.character, entry.spell.aspect_id, aspect_entry,
            )
            school_id = owner["school_id"] if owner else None
    if not entry.character_id:
        return 0
    binding = active_focus_binding(entry.character, school_id)
    if binding and aspect_entry:
        source = binding["source"]
        entity_id = (
            source.pk if binding["kind"] == "divine_entity"
            else source.entity_id
        )
        if (aspect_entry.source_entity_id
                and aspect_entry.source_entity_id != entity_id):
            binding = None
        elif (aspect_entry.source_binding_id
              and (binding["kind"] != "divine_entity"
                   or aspect_entry.source_binding_id
                   != binding["binding"].pk)):
            binding = None
    if (binding and entry.granted_by_entity_id
            and binding["kind"] == "divine_entity"
            and entry.granted_by_entity_id != binding["object_id"]):
        binding = None
    return entry.character.get_engine().modifier_engine.resolve_spell_focus(
        school_id, aspect_id=entry.spell.aspect_id,
        bindings=[focus_binding_key(binding)] if binding else [],
    )


def _build_spell_tooltip(
    entry: CharacterSpell,
    *,
    school_levels: dict[int, int] | None = None,
    aspect_levels: dict[int, int] | None = None,
    focus_cache=None,
) -> str:
    """Return a structured tooltip with spell facts followed by the description."""
    spell = entry.spell
    attribute_label = "-"
    if spell.spell_attribute_id:
        raw_attribute_label = spell.spell_attribute.short_name or spell.spell_attribute.name
        attribute_label = str(raw_attribute_label).title()

    school_level = _effective_spell_level(entry, school_levels=school_levels, aspect_levels=aspect_levels)

    if spell.mw is None:
        mw_label = "-"
    elif spell.grade_adds_school_level:
        mw_label = str(int(spell.mw) + school_level)
    else:
        mw_label = str(int(spell.mw))
    resistance_label = str(spell.resistance_value or "-").strip() or "-"

    grade_label = str(int(spell.grade) + school_level) if spell.grade_adds_level else str(int(spell.grade))

    extra_cost = ""
    if spell.extra_cost_type == getattr(spell.ExtraCostType, "WOUND_GRADE", "") and spell.extra_cost_value:
        amount = int(spell.extra_cost_value)
        label = "Wundgrad" if amount == 1 else "Wundgrade"
        extra_cost = f"{amount} {label}"
    elif spell.extra_cost_type == getattr(spell.ExtraCostType, "SPECIAL", ""):
        extra_cost = spell.ExtraCostType.SPECIAL.label
    kp_cost_label = str(spell.kp_cost_label or "").strip()
    ep_cost_label = str(spell.ep_cost_label or "").strip()
    cost_parts = []
    if int(spell.kp_cost) > 0:
        cost_parts.append(f"{int(spell.kp_cost)} KP{kp_cost_label}")
    if spell.ep_cost:
        cost_parts.append(f"{int(spell.ep_cost)} EP{ep_cost_label}")
    if spell.personal_fame_rank_cost:
        amount = int(spell.personal_fame_rank_cost)
        unit = "Persönlicher Ruhmrang" if amount == 1 else "Persönliche Ruhmränge"
        cost_parts.append(f"{amount} {unit}")
    cost_label = " [[SUB:oder ]]".join(cost_parts)
    if extra_cost:
        cost_label += f" [[SUB:und {extra_cost}]]"
    rows: list[tuple[str, object]] = [
        ("Eigenschaft", attribute_label),
        ("Grad", grade_label),
        ("MW/Widerstandswert", f"{mw_label}/{resistance_label}"),
        ("Kosten", cost_label),
    ]
    _PLURAL = {
        "Aktion": "Aktionen",
        "Minute": "Minuten",
        "Stunde": "Stunden",
        "Nacht": "Nächte",
        "Person": "Personen",
        "Tag": "Tage",
        "Woche": "Wochen",
        "Jahr": "Jahre",
        "Runde": "Runden",
    }

    def _unit_label(unit_display: str, number: int) -> str:
        if number != 1 and unit_display in _PLURAL:
            return _PLURAL[unit_display]
        return unit_display

    def _cast_time_label(number, unit_key) -> str | None:
        if number is not None and unit_key:
            unit = spell.CastTimeUnit(unit_key).label
            return f"{number} {_unit_label(unit, number)}"
        return None

    cast_time1 = _cast_time_label(spell.cast_time_number, spell.cast_time_unit)
    cast_time2 = _cast_time_label(spell.cast_time2_number, spell.cast_time2_unit)
    if cast_time1 and cast_time2:
        rows.append(("Zeitaufwand", f"{cast_time1} [[SUB:oder {cast_time2}]]"))
    elif cast_time1:
        rows.append(("Zeitaufwand", cast_time1))
    elif cast_time2:
        rows.append(("Zeitaufwand", cast_time2))
    elif spell.cast_time:
        rows.append(("Zeitaufwand", spell.cast_time))

    range_text = _spell_range_supplement(spell)
    if spell.range_number is not None and spell.range_unit:
        unit = spell.get_range_unit_display()
        if spell.range_per_grade:
            total = spell.range_number * school_level
            range_unit_label = _unit_label(unit, total)
            note = f"[[SUB:Stufe {school_level} × {spell.range_number} {unit}]]"
            label = f"{total} {range_unit_label}"
            if range_text:
                label += f" {range_text}"
            rows.append(("Reichweite", f"{label} {note}"))
        else:
            label = f"{spell.range_number} {_unit_label(unit, spell.range_number)}"
            if range_text:
                label += f" {range_text}"
            rows.append(("Reichweite", label))
    elif spell.range_unit:
        label = spell.get_range_unit_display()
        if range_text:
            label += f" {range_text}"
        rows.append(("Reichweite", label))
    elif range_text:
        rows.append(("Reichweite", range_text))

    def _duration_label(number, unit_key, per_grade) -> str | None:
        if unit_key in ("sofort", "permanent", "Szene", "Konzentration"):
            from django.apps import apps
            return apps.get_model("charsheet", "Spell").DurationUnit(unit_key).label
        if number is not None and unit_key:
            from charsheet.models import Spell as _Spell
            unit = _Spell.DurationUnit(unit_key).label
            if per_grade:
                total = number * school_level
                note = f"[[SUB:Stufe {school_level} × {number} {unit}]]"
                return f"{total} {_unit_label(unit, total)} {note}"
            return f"{number} {_unit_label(unit, number)}"
        return None

    def _normalize_duration_text(value: str) -> str:
        return re.sub(r"\b([2-9]\d*)\s+Woche\b", r"\1 Wochen", value)

    dur1 = _duration_label(spell.duration_number, spell.duration_unit, spell.duration_per_grade)
    dur2 = _duration_label(spell.duration2_number, spell.duration2_unit, spell.duration2_per_grade)
    if not dur1 and spell.duration_text:
        dur1 = _normalize_duration_text(spell.duration_text)
    if not dur2 and spell.duration2_text:
        dur2 = _normalize_duration_text(spell.duration2_text)
    if dur1 and dur2:
        rows.append(("Wirkungsdauer", f"{dur1} [[SUB:oder {dur2}]]"))
    elif dur1:
        rows.append(("Wirkungsdauer", dur1))
    elif dur2:
        rows.append(("Wirkungsdauer", dur2))

    if focus_cache is None:
        focus = _spell_focus(entry)
    else:
        key = (
            entry.character_id, spell.school_id, spell.aspect_id,
            entry.uses_divine_school_level, entry.granted_by_entity_id,
        )
        if key not in focus_cache:
            focus_cache[key] = _spell_focus(entry)
        focus = focus_cache[key]
    if focus:
        rows.append(("Fokus", f"{focus:+d}"))
    lines = [
        "| Wert | Details |",
        "| --- | --- |",
    ]
    lines.extend(
        f"| {_escape_tooltip_table_cell(label)} | {_escape_tooltip_table_cell(value)} |"
        for label, value in rows
    )

    description = str(spell.description or "").strip()
    if description:
        lines.append("")
        lines.append(description)
    return "\n".join(lines)


def _spell_group_sort_key(group_kind: str, group_name: str) -> tuple[int, str]:
    """Keep base spells first, then arcane schools, then divine aspects."""
    order = {
        "base": 0,
        "arcane": 1,
        "divine": 2,
    }
    return (order.get(group_kind, 99), group_name)


def _spell_owner_accent(name: str) -> str:
    """Return a stable card accent that roughly matches common magic symbols."""
    normalized = str(name or "").strip().lower()
    accents = (
        (("wasser", "eis", "frost", "kaelte", "kalte"), "#67bde8"),
        (("feuer", "flamme", "brand"), "#d9793b"),
        (("erde", "stein", "fels"), "#8d7a48"),
        (("luft", "wind", "sturm"), "#a7c8d8"),
        (("licht", "sonne"), "#e4c766"),
        (("schatten", "nacht", "dunkel"), "#8d75bd"),
        (("leben", "heil", "natur"), "#79b66a"),
        (("tod", "nekro", "verfall"), "#9b8f78"),
        (("blut", "krieg"), "#b45a4c"),
        (("geist", "seele"), "#8bb7b0"),
    )
    for needles, color in accents:
        if any(needle in normalized for needle in needles):
            return color
    return "#b98f56"


def bonus_spell_options(character=None, schools=None, aspects=None):
    """Return selectable spells, optionally limited to a draft or character."""
    rows = Spell.objects.select_related("school", "aspect").filter(
        models.Q(school__isnull=False, is_base_spell=False)
        | models.Q(aspect__isnull=False, is_divine_extra=True)
    ).order_by("name", "grade", "pk")
    if character is not None:
        magic = character.get_magic_engine(refresh=True)
        schools = {
            e.school_id: e.level for e in magic._arcane_school_entries()
        }
        aspects = {e.aspect_id: e.level for e in magic._aspect_entries()}
        rows = rows.exclude(pk__in=character.known_spells.values("spell_id"))
        if aspects:
            bindings = CharacterDivineEntity.objects.filter(
                character=character,
            ).values("entity_id")
            rows = rows.filter(
                models.Q(divine_entities__isnull=True)
                | models.Q(divine_entities__in=bindings)
                | models.Q(is_divine_extra=False)
            ).distinct()
    if schools is None and aspects is None:
        return rows
    eligible = models.Q(pk__in=[])
    for key, level in (schools or {}).items():
        if int(level) > 0:
            eligible |= models.Q(school_id=key, grade__lte=level)
    for key, level in (aspects or {}).items():
        if int(level) > 0:
            eligible |= models.Q(aspect_id=key, grade__lte=level)
    return rows.filter(eligible)


def validate_spell_choices(character, *, previous_ids=()):
    from charsheet.models import CharacterTraitChoice

    choices = CharacterTraitChoice.objects.filter(
        character_trait__owner=character, selected_spell__isnull=False,
    )
    new = list(choices.exclude(pk__in=previous_ids).values_list(
        "selected_spell_id", flat=True,
    ))
    if not new:
        return
    existing = choices.filter(pk__in=previous_ids).values("selected_spell_id")
    available = bonus_spell_options(character).exclude(pk__in=existing)
    if available.filter(pk__in=new).count() != len(new):
        raise ValidationError(
            "Wähle pro Vorteil einen unbekannten Zauber bis zur Stufe "
            "der zugehörigen arkanen Schule oder des Aspekts."
        )


class MagicEngine:
    """Resolve magic progression, known spells, and casting for one character."""

    @staticmethod
    def _spell_group_symbol(group_kind: str, spell: Spell | None = None) -> str:
        if group_kind == "arcane" and spell is not None and spell.school_id:
            return str(getattr(spell.school, "panel_symbol", "") or "").strip() or "▶"
        if group_kind == "divine" and spell is not None and spell.aspect_id:
            return str(spell.aspect.name or "?").strip()[:1] or "*"
        if group_kind == "divine":
            return "✧"
        if group_kind == "base":
            return "✦"
        return ""

    @staticmethod
    def _spell_group_symbol_image_url(group_kind: str, spell: Spell | None = None) -> str:
        if spell is None:
            return ""
        if group_kind == "arcane" and spell.school_id:
            image = getattr(spell.school, "symbol_image", None)
        elif group_kind == "divine" and spell.aspect_id:
            image = getattr(spell.aspect, "aspect_image", None)
        else:
            image = None
        if not image:
            return ""
        try:
            return str(image.url or "")
        except ValueError:
            return ""

    @staticmethod
    def _image_url(image) -> str:
        if not image:
            return ""
        try:
            return str(image.url or "")
        except ValueError:
            return ""

    @classmethod
    def _spell_owner_symbol_data(cls, spell: Spell) -> dict[str, str]:
        if spell.school_id:
            return {
                "owner_symbol": str(getattr(spell.school, "panel_symbol", "") or "").strip() or "*",
                "owner_symbol_image_url": cls._image_url(getattr(spell.school, "symbol_image", None)),
            }
        if spell.aspect_id:
            return {
                "owner_symbol": str(spell.aspect.name or "?").strip()[:1] or "*",
                "owner_symbol_image_url": cls._image_url(getattr(spell.aspect, "aspect_image", None)),
            }
        return {"owner_symbol": "*", "owner_symbol_image_url": ""}

    def __init__(self, character: Character) -> None:
        self.character = character

    @staticmethod
    def _school_matches_magic_type(school_or_entry, expected_slug: str) -> bool:
        """Handle small legacy naming differences in school type data."""
        school = getattr(school_or_entry, "school", school_or_entry)
        school_type = getattr(school, "type", None)
        if school_type is None:
            return False
        slug = str(getattr(school_type, "slug", "") or "").strip().lower()
        name = str(getattr(school_type, "name", "") or "").strip().lower()
        if expected_slug == SCHOOL_ARCANE:
            return slug == SCHOOL_ARCANE or "arkan" in name or "magie" in name or "magic" in name
        if expected_slug == SCHOOL_DIVINE:
            return slug == SCHOOL_DIVINE or "kler" in name or "divin" in name or "priest" in name
        return False

    def _school_entries(self) -> list[CharacterSchool]:
        return sorted(
            self.character.get_engine().effective_school_entries().values(),
            key=lambda entry: (entry.school.type.name, entry.school.name),
        )

    def _school_level_map(self) -> dict[int, int]:
        return {entry.school_id: int(entry.level) for entry in self._school_entries()}

    def _arcane_school_entries(self) -> list[CharacterSchool]:
        return [entry for entry in self._school_entries() if self._school_matches_magic_type(entry, SCHOOL_ARCANE)]

    def _divine_school_entries(self) -> list[CharacterSchool]:
        return [entry for entry in self._school_entries() if self._school_matches_magic_type(entry, SCHOOL_DIVINE)]

    def _magic_school_entries(self) -> list[CharacterSchool]:
        return [
            entry
            for entry in self._school_entries()
            if self._school_matches_magic_type(entry, SCHOOL_ARCANE)
            or self._school_matches_magic_type(entry, SCHOOL_DIVINE)
        ]

    def _divine_binding(self) -> CharacterDivineEntity | None:
        binding = (
            CharacterDivineEntity.objects.filter(character=self.character)
            .select_related("entity", "entity__school", "entity__school__type")
            .prefetch_related("core_aspects")
            .first()
        )
        return binding if binding is not None and binding.school else None

    def _divine_arcane_grant_entities(self) -> list[DivineEntity]:
        binding = self._divine_binding()
        if (
            binding is not None
            and binding.entity.grants_arcane_spell_choice_per_level
        ):
            return [binding.entity]
        return []

    def _aspect_entries(self) -> list[CharacterAspect]:
        return list(
            self.character.aspect_entries.select_related("aspect", "source_entity", "source_school", "source_binding").order_by(
                "aspect__name",
            )
        )

    def _known_spell_entries(self) -> list[CharacterSpell]:
        entries = list(
            self.character.known_spells.select_related(
                "spell",
                "spell__school",
                "spell__school__type",
                "spell__aspect",
                "spell__spell_attribute",
                "bonus_source",
                "bonus_source__trait",
                "granted_by_entity",
                "granted_by_entity__school",
            ).order_by("spell__school__name", "spell__aspect__name", "spell__grade", "spell__name")
        )
        school_levels = self._school_level_map()
        return [
            entry for entry in entries
            if _school_bound_spell_is_available(entry, school_levels)
        ]

    def _trait_bonus_spell_rows(self):
        return (
            self.character.charactertrait_set.select_related("trait")
            .filter(
                trait__trait_type=Trait.TraitType.ADV,
                trait_level__gt=0,
            )
            .filter(
                models.Q(trait__slug__in=BONUS_SPELL_TRAIT_SLUGS)
                | models.Q(trait__name__in=BONUS_SPELL_TRAIT_NAMES)
            )
            .exclude(trait__semantic_effects__target_domain="spell_grant")
        )

    def _has_bonus_spell_trait(self, *, planned_trait_levels: dict[str, int] | None = None) -> bool:
        if planned_trait_levels is not None:
            for slug, level in planned_trait_levels.items():
                if slug in BONUS_SPELL_TRAIT_SLUGS and int(level or 0) > 0:
                    return True
            return False
        return bool(
            self.character.get_engine(refresh=True).resolve_flags().get("bonus_spell_slots_per_magic_level", False)
        )

    def project_spell_learning_slot_summary(
        self,
        *,
        planned_school_levels: dict[int, int] | None = None,
        planned_trait_levels: dict[str, int] | None = None,
    ) -> dict[str, int | bool]:
        if planned_school_levels is None:
            magic_levels = sum(int(entry.level)
                               for entry in self._arcane_school_entries())
        else:
            magic_levels = 0
            engine = self.character.get_engine()
            for entry in self._arcane_school_entries():
                purchased = planned_school_levels.get(
                    entry.school_id, engine.school_level(entry.school_id),
                )
                magic_levels += engine.effective_school_level(
                    entry.school, learned_level=purchased,
                )

        has_bonus_trait = self._has_bonus_spell_trait(planned_trait_levels=planned_trait_levels)
        slots_per_level = _slots_per_level(has_bonus_trait)
        total = max(0, magic_levels * slots_per_level)
        spent = max(0, int(self.character.spent_spell_learning_slots or 0))
        remaining = max(0, total - spent)
        return {
            "magic_levels": magic_levels,
            "slots_per_level": slots_per_level,
            "has_bonus_trait": has_bonus_trait,
            "total": total,
            "spent": spent,
            "remaining": remaining,
        }

    def get_spell_learning_slot_summary(self) -> dict[str, int | bool]:
        has_bonus = self._has_bonus_spell_trait()
        summary = {
            "has_bonus_trait": has_bonus,
            "slots_per_level": _slots_per_level(has_bonus),
        }
        source_summaries = self.get_spell_learning_slot_source_summaries(
            has_bonus_trait=has_bonus,
        )
        total = sum(int(source["total"]) for source in source_summaries.values())
        spent = sum(int(source["spent"]) for source in source_summaries.values())
        summary.update(
            {
                "magic_levels": sum(
                    1 if source["kind"] == "school" else int(source["level"])
                    for source in source_summaries.values()
                ),
                "total": total,
                "spent": spent,
                "remaining": max(0, total - spent),
                "sources": source_summaries,
            }
        )
        return summary

    def get_spell_learning_slot_source_summaries(
        self, *, has_bonus_trait: bool | None = None,
    ) -> dict[str, dict[str, object]]:
        if has_bonus_trait is None:
            has_bonus_trait = self._has_bonus_spell_trait()
        slots_per_level = _slots_per_level(has_bonus_trait)
        sources: dict[str, dict[str, object]] = {}
        for entry in self._arcane_school_entries():
            for level in range(1, max(0, int(entry.level)) + 1):
                key = f"school:{entry.school_id}:level:{level}"
                sources[key] = {
                    "key": key,
                    "kind": "school",
                    "id": entry.school_id,
                    "name": f"{entry.school.name} – Stufe {level}",
                    "symbol": str(getattr(entry.school, "panel_symbol", "") or "").strip() or "*",
                    "symbol_image_url": self._image_url(getattr(entry.school, "symbol_image", None)),
                    "level": level,
                    "slots_per_level": slots_per_level,
                    "total": slots_per_level,
                    "spent": 0,
                    "remaining": slots_per_level,
                }
        bonus_aspect_ids = CharacterSpell.objects.filter(
            character=self.character, source_kind=CharacterSpell.SourceKind.DIVINE_BONUS,
        ).values_list("spell__aspect_id", flat=True)
        for entry in self._aspect_entries():
            if entry.aspect_id not in bonus_aspect_ids:
                continue
            level = max(0, int(entry.level))
            for grade in range(1, level + 1):
                key = _aspect_spell_slot_source_key(entry.aspect_id, grade)
                sources[key] = {
                    "key": key,
                    "kind": "aspect",
                    "id": entry.aspect_id,
                    "grade": grade,
                    "name": f"{entry.aspect.name} Bonuszauber Grad {grade}",
                    "symbol": str(entry.aspect.name or "?").strip()[:1] or "*",
                    "symbol_image_url": self._image_url(getattr(entry.aspect, "aspect_image", None)),
                    "level": 1,
                    "slots_per_level": ASPECT_SPELL_LEARNING_SLOTS_PER_GRADE,
                    "total": ASPECT_SPELL_LEARNING_SLOTS_PER_GRADE,
                    "spent": 0,
                    "remaining": ASPECT_SPELL_LEARNING_SLOTS_PER_GRADE,
                }

        slot_spells = CharacterSpell.objects.filter(
            character=self.character,
            source_kind__in=(
                CharacterSpell.SourceKind.ARCANE_FREE,
                CharacterSpell.SourceKind.ARCANE_EXTRA,
                CharacterSpell.SourceKind.ARCANE_BONUS,
                CharacterSpell.SourceKind.DIVINE_BONUS,
            ),
        ).select_related("spell")
        # Reserve explicit grants before assigning older, unbound selections.
        slot_spells = sorted(slot_spells, key=lambda entry: (entry.granted_for_level is None, -entry.spell.grade, entry.pk))
        for entry in slot_spells:
            spell = entry.spell
            if spell.school_id:
                if (
                    entry.source_kind == CharacterSpell.SourceKind.ARCANE_EXTRA
                    and entry.granted_for_level is None
                    and entry.notes == "Für 2 EP gelernt."
                ):
                    continue
                if entry.granted_for_level:
                    key = f"school:{spell.school_id}:level:{entry.granted_for_level}"
                else:
                    # Existing slot purchases have no recorded source level.
                    candidates = [
                        source for source in sources.values()
                        if source["kind"] == "school" and source["id"] == spell.school_id
                        and int(source["level"]) >= int(spell.grade)
                        and int(source["spent"]) < int(source["total"])
                    ]
                    if not candidates:
                        # Keep historical excess grades from creating new claims.
                        candidates = [
                            source for source in sources.values()
                            if source["kind"] == "school" and source["id"] == spell.school_id
                            and int(source["spent"]) < int(source["total"])
                        ]
                    if not candidates:
                        continue
                    key = str(candidates[0]["key"])
            elif spell.aspect_id:
                key = _aspect_spell_slot_source_key(spell.aspect_id, spell.grade)
            else:
                continue
            if key not in sources:
                continue
            sources[key]["spent"] = int(sources[key]["spent"]) + 1

        for source in sources.values():
            source["remaining"] = max(0, int(source["total"]) - int(source["spent"]))
        for choice_row in self.get_divine_arcane_spell_choices():
            key = f"divine-arcane:{choice_row['entity_id']}"
            if key not in sources:
                total = max(0, int(choice_row["divine_level"]))
                spent = CharacterSpell.objects.filter(
                    character=self.character,
                    source_kind=CharacterSpell.SourceKind.DIVINE_ARCANE_GRANTED,
                    granted_by_entity_id=int(choice_row["entity_id"]),
                ).count()
                sources[key] = {
                    "key": key,
                    "kind": "divine_arcane",
                    "id": int(choice_row["entity_id"]),
                    "name": f"{choice_row['school_name']} Arkane Gabe",
                    "symbol": str(getattr(choice_row.get("school"), "panel_symbol", "") or "").strip() or "*",
                    "symbol_image_url": str(choice_row.get("symbol_image_url") or ""),
                    "level": int(choice_row["divine_level"]),
                    "slots_per_level": 1,
                    "total": total,
                    "spent": spent,
                    "remaining": 0,
                }
            sources[key]["remaining"] = int(sources[key]["remaining"]) + 1
        return sources

    def get_spell_learning_options(self) -> list[dict[str, object]]:
        known_spell_ids = set(self.character.known_spells.values_list("spell_id", flat=True))
        groups: dict[str, list[dict[str, object]]] = {}
        slot_sources = self.get_spell_learning_slot_source_summaries()

        for school_entry in self._arcane_school_entries():
            school_sources = [
                source for source in slot_sources.values()
                if source["kind"] == "school" and source["id"] == school_entry.school_id
                and int(source["remaining"]) > 0
            ]
            rows: list[dict[str, object]] = []
            spells = (
                Spell.objects.filter(
                    school_id=school_entry.school_id,
                    grade__lte=school_entry.level,
                    is_divine_extra=False,
                )
                .exclude(id__in=known_spell_ids)
                .order_by("grade", "name")
            )
            for slot_source in school_sources:
                rows = []
                for spell in spells:
                    if int(spell.grade) > int(slot_source["level"]):
                        continue
                    rows.append(
                        {
                            "kind": "magic_spell",
                            "spell_id": spell.id,
                            "granted_level": int(slot_source["level"]),
                            "name": spell.name,
                            "owner_name": school_entry.school.name,
                            **self._spell_owner_symbol_data(spell),
                            "filter_source_key": f"school:{spell.school_id}",
                            "filter_source_name": spell.school.name,
                            "slot_source_key": str(slot_source.get("key", "")),
                            "slot_source_name": str(slot_source.get("name", school_entry.school.name)),
                            "slot_source_remaining": int(slot_source.get("remaining", 0) or 0),
                            "grade": int(spell.grade),
                            "grade_label": f"{int(spell.grade)} + Stufe" if spell.grade_adds_level else str(int(spell.grade)),
                            "description": (spell.description or "").replace("\r\n", "\n").replace("\r", "\n"),
                            "search_tokens": f"{spell.name.lower()}"
                            f"{school_entry.school.name.lower()} grad {int(spell.grade)} zauber arkane magie",
                        }
                    )
                if rows:
                    groups[str(slot_source["name"])] = rows

            paid_rows = []
            for spell in spells:
                if any(int(spell.grade) <= int(source["level"]) for source in school_sources):
                    continue
                paid_rows.append({
                    "kind": "magic_spell",
                    "spell_id": spell.id,
                    "name": spell.name,
                    "owner_name": school_entry.school.name,
                    **self._spell_owner_symbol_data(spell),
                    "filter_source_key": f"school:{spell.school_id}",
                    "filter_source_name": school_entry.school.name,
                    "slot_source_key": "",
                    "slot_source_name": school_entry.school.name,
                    "slot_source_remaining": 0,
                    "slot_cost": 0,
                    "slot_source_cost": 0,
                    "learning_cost": 2,
                    "grade": int(spell.grade),
                    "grade_label": f"{int(spell.grade)} + Stufe" if spell.grade_adds_level else str(int(spell.grade)),
                    "description": (spell.description or "").replace("\r\n", "\n").replace("\r", "\n"),
                    "search_tokens": f"{spell.name.lower()} {school_entry.school.name.lower()} grad {int(spell.grade)} zauber",
                })
            if paid_rows:
                groups[f"{school_entry.school.name} – Zusatzzauber (2 EP)"] = paid_rows

        divine_rows_by_aspect: dict[str, list[dict[str, object]]] = {}
        spells = (
            Spell.objects.filter(is_divine_extra=True)
            .exclude(id__in=known_spell_ids)
            .select_related("aspect")
            .prefetch_related("divine_entities")
            .order_by("aspect__name", "grade", "name")
        )
        for spell in spells:
            eligibility = self.divine_extra_eligibility(spell)
            if not eligibility["allowed"]:
                continue
            owner_name = spell.aspect.name if spell.aspect_id else "Glaubenszauber"
            divine_rows_by_aspect.setdefault(owner_name, []).append(
                {
                    "kind": "magic_spell",
                    "spell_id": spell.id,
                    "name": spell.name,
                    "owner_name": owner_name,
                    **self._spell_owner_symbol_data(spell),
                    "filter_source_key": f"aspect:{spell.aspect_id}" if spell.aspect_id else "faith",
                    "filter_source_name": owner_name,
                    "slot_cost": 0,
                    "slot_source_key": "",
                    "slot_source_name": owner_name,
                    "slot_source_remaining": 0,
                    "slot_source_cost": 0,
                    "learning_cost": eligibility["learning_cost"],
                    "grade": int(spell.grade),
                    "grade_label": f"{int(spell.grade)} + Stufe" if spell.grade_adds_level else str(int(spell.grade)),
                    "description": (spell.description or "").replace("\r\n", "\n").replace("\r", "\n"),
                    "search_tokens": f"{spell.name.lower()} {owner_name.lower()} grad {int(spell.grade)} zauber klerikal",
                }
            )
        groups.update(divine_rows_by_aspect)
        return [{"name": group_name, "rows": rows} for group_name, rows in groups.items() if rows]

    def divine_extra_eligibility(self, spell: Spell, *, available_ep=None, reward=False) -> dict:
        """Single source of access rules; rewards waive only the EP price."""
        cost = 0 if reward else int(spell.grade)

        def result(code="", reason=""):
            return {"allowed": not code, "code": code, "reason": reason, "learning_cost": cost}

        if not spell.is_divine_extra:
            return result("not_divine_extra", "Kein zusätzlicher göttlicher Zauber.")
        entities = {entity.pk for entity in spell.divine_entities.all()}
        if spell.school_id or (not spell.aspect_id and not entities):
            return result("invalid_source", "Aspekt oder Glaubensbindung erforderlich; keine arkane Schule erlaubt.")
        if self.character.known_spells.filter(spell=spell).exists():
            return result("already_known", "Zauber bereits bekannt.")
        if spell.aspect_id:
            aspect = CharacterAspect.objects.filter(
                character=self.character, aspect_id=spell.aspect_id).first()
            if aspect is None:
                return result("missing_aspect", "Erforderlicher Aspekt fehlt.")
            if aspect.level < spell.grade:
                return result("aspect_level", "Aspektstufe zu niedrig.")
        if entities and not CharacterDivineEntity.objects.filter(
            character=self.character, entity_id__in=entities,
        ).exists():
            return result("wrong_faith", "Erforderliche Glaubensbindung fehlt.")
        ep = self.character.current_experience if available_ep is None else available_ep
        if not self.character.is_npc and int(ep) < cost:
            return result("insufficient_ep", "Nicht genügend EP.")
        return result()

    def grant_divine_extra(self, spell: Spell, *, actor, reason: str) -> CharacterSpell:
        """Admin-only reward entry point, never exposed as a player purchase flag."""
        if not actor.is_active or not actor.is_staff or not actor.has_perm("charsheet.add_characterspell"):
            raise PermissionDenied(
                "Keine Berechtigung für göttliche Belohnungen.")
        if not reason.strip():
            raise ValidationError("Eine Begründung ist erforderlich.")
        with transaction.atomic():
            character = Character.objects.select_for_update().get(pk=self.character.pk)
            eligibility = character.get_magic_engine(
                refresh=True).divine_extra_eligibility(spell, reward=True)
            if not eligibility["allowed"]:
                raise ValidationError(eligibility["reason"])
            entry = CharacterSpell(
                character=character, spell=spell,
                source_kind=CharacterSpell.SourceKind.DIVINE_EXTRA,
                learned_at=timezone.now(), notes=f"Göttliche Belohnung durch {actor.pk}: {reason.strip()}",
            )
            entry.full_clean()
            entry.save()
            return entry

    def get_divine_arcane_spell_choices(self) -> list[dict[str, object]]:
        known_spell_ids = set(self.character.known_spells.values_list("spell_id", flat=True))
        rows: list[dict[str, object]] = []
        arcane_school_ids = [
            school.id
            for school in School.objects.select_related("type").all()
            if self._school_matches_magic_type(school, SCHOOL_ARCANE)
        ]
        for entity in self._divine_arcane_grant_entities():
            from charsheet.religion_rules import divine_school_for_entity

            school = divine_school_for_entity(self.character, entity)
            divine_level = int(self._school_level_map().get(school.pk, 0))
            if divine_level <= 0:
                continue
            existing_rows = (
                CharacterSpell.objects.filter(
                    character=self.character,
                    source_kind=CharacterSpell.SourceKind.DIVINE_ARCANE_GRANTED,
                    granted_by_entity=entity,
                )
                .select_related("spell")
                .order_by("granted_for_level", "spell__name")
            )
            granted_levels = {int(entry.granted_for_level) for entry in existing_rows if entry.granted_for_level}
            symbol_image_url = self._image_url(getattr(entity, "symbol_image", None)) or self._image_url(
                getattr(school, "symbol_image", None)
            )
            for granted_level in range(1, divine_level + 1):
                if granted_level in granted_levels:
                    continue
                options = list(
                    Spell.objects.filter(
                        school_id__in=arcane_school_ids,
                        grade=granted_level,
                    )
                    .exclude(id__in=known_spell_ids)
                    .select_related("school")
                    .order_by("school__name", "name")
                )
                if not options:
                    continue
                rows.append(
                    {
                        "entity_id": entity.id,
                        "entity_name": entity.name,
                        "school_id": school.pk,
                        "school": school,
                        "school_name": school.display_name_for(
                            self.character, entity,
                        ),
                        "symbol_image_url": symbol_image_url,
                        "divine_level": divine_level,
                        "granted_level": granted_level,
                        "options": options,
                    }
                )
        return rows

    def _ensure_bonus_spell_sources(self) -> list[CharacterSpellSource]:
        source_ids_to_keep: set[int] = set()
        for trait_row in self._trait_bonus_spell_rows():
            source, _created = CharacterSpellSource.objects.update_or_create(
                character=self.character,
                trait=trait_row.trait,
                source_kind=CharacterSpellSource.SourceKind.TRAIT,
                defaults={
                    "label": trait_row.trait.name,
                    "capacity": int(trait_row.trait_level),
                    "is_active": int(trait_row.trait_level) > 0,
                },
            )
            source_ids_to_keep.add(source.id)

        CharacterSpellSource.objects.filter(character=self.character, source_kind=CharacterSpellSource.SourceKind.TRAIT).exclude(
            id__in=source_ids_to_keep
        ).delete()
        return list(
            CharacterSpellSource.objects.filter(character=self.character, is_active=True).select_related("trait").order_by(
                "source_kind",
                "label",
                "id",
            )
        )

    def bonus_spell_sources(self) -> list[dict[str, object]]:
        sources = self._ensure_bonus_spell_sources()
        used_counts = defaultdict(int)
        for entry in self.character.known_spells.exclude(bonus_source__isnull=True).values_list("bonus_source_id", flat=True):
            used_counts[int(entry)] += 1
        rows: list[dict[str, object]] = []
        for source in sources:
            capacity = int(source.capacity)
            used = int(used_counts.get(source.id, 0))
            rows.append(
                {
                    "id": source.id,
                    "label": source.label or (source.trait.name if source.trait_id else source.get_source_kind_display()),
                    "capacity": capacity,
                    "used": used,
                    "remaining": max(0, capacity - used),
                    "source_kind": source.source_kind,
                }
            )
        return rows

    def sync_character_magic(self) -> dict[str, int]:
        """Synchronize automatic divine aspects, base spells, and granted divine spells."""
        summary = {"aspects_created": 0, "aspects_updated": 0, "spells_created": 0, "spells_deleted": 0}
        current_engine = self.character.get_engine()
        self.character.get_engine(
            refresh=True,
            modifier_resolution_mode=current_engine.modifier_resolution_mode,
            runtime_attribute_adjustments=(
                current_engine.runtime_attribute_adjustments
            ),
        )
        self._ensure_bonus_spell_sources()

        school_levels = self._school_level_map()
        invalid_arcane = [
            entry
            for entry in CharacterSpell.objects.filter(
                character=self.character,
                source_kind__in=(
                    CharacterSpell.SourceKind.ARCANE_FREE,
                    CharacterSpell.SourceKind.ARCANE_EXTRA,
                    CharacterSpell.SourceKind.ARCANE_BONUS,
                ),
                spell__school__isnull=False,
            ).select_related("spell")
            if not _school_bound_spell_is_available(entry, school_levels)
        ]
        if invalid_arcane:
            released = sum(
                not (
                    entry.source_kind == CharacterSpell.SourceKind.ARCANE_EXTRA
                    and entry.granted_for_level is None
                    and entry.notes == "Für 2 EP gelernt."
                )
                for entry in invalid_arcane
            )
            CharacterSpell.objects.filter(
                pk__in=[entry.pk for entry in invalid_arcane],
            ).delete()
            summary["spells_deleted"] += len(invalid_arcane)
            self.character.spent_spell_learning_slots = max(
                0,
                int(self.character.spent_spell_learning_slots or 0) - released,
            )
            self.character.save(update_fields=["spent_spell_learning_slots"])
        binding = self._divine_binding()
        granted_aspect_ids: set[int] = set()
        druid_binding = (
            CharacterDruidCult.objects.filter(character=self.character)
            .select_related("cult", "cult__school")
            .prefetch_related("core_aspects")
            .first()
        )
        druid_granted_aspect_ids: set[int] = set()
        druid_school_id = int(druid_binding.cult.school_id) if druid_binding is not None and druid_binding.cult.school_id else None
        druid_school_level = int(school_levels.get(druid_school_id, 0)) if druid_school_id is not None else 0
        if druid_binding is not None and druid_school_level <= 0:
            druid_binding.delete()
            druid_binding = None
            druid_school_id = None
            druid_school_level = 0
        divine_school_level = 0
        if binding is not None:
            divine_school_level = int(school_levels.get(binding.school_id, 0))
            if divine_school_level > 0:
                if binding.entity.aspect_selection_mode == DivineEntity.AspectSelectionMode.FIXED:
                    entity_aspect_links = binding.entity.aspects.filter(is_starting_aspect=True).select_related("aspect")
                else:
                    entity_aspect_links = binding.entity.aspects.none()
                for link in entity_aspect_links:
                    granted_aspect_ids.add(link.aspect_id)
                    aspect_entry, created = CharacterAspect.objects.get_or_create(
                        character=self.character,
                        aspect=link.aspect,
                        defaults={
                            "level": divine_school_level,
                            "source_entity": binding.entity,
                            "source_school": binding.school,
                            "tracks_school_level": True,
                            "is_bonus_aspect": False,
                        },
                    )
                    changed_fields: list[str] = []
                    if aspect_entry.level != divine_school_level:
                        aspect_entry.level = divine_school_level
                        changed_fields.append("level")
                    if aspect_entry.source_entity_id != binding.entity_id:
                        aspect_entry.source_entity = binding.entity
                        changed_fields.append("source_entity")
                    if aspect_entry.source_school_id != binding.school_id:
                        aspect_entry.source_school = binding.school
                        changed_fields.append("source_school")
                    if not aspect_entry.tracks_school_level:
                        aspect_entry.tracks_school_level = True
                        changed_fields.append("tracks_school_level")
                    if aspect_entry.is_bonus_aspect:
                        aspect_entry.is_bonus_aspect = False
                        changed_fields.append("is_bonus_aspect")
                    if changed_fields:
                        aspect_entry.full_clean()
                        aspect_entry.save(update_fields=changed_fields)
                        summary["aspects_updated"] += 1
                    elif created:
                        summary["aspects_created"] += 1

                from charsheet.religion_rules import core_aspects_for_source

                chosen_aspects = (
                    [] if binding.entity.aspect_selection_mode == "fixed"
                    else core_aspects_for_source(binding.entity, binding)
                )
                for aspect in chosen_aspects:
                    aspect_entry, created = CharacterAspect.objects.get_or_create(
                        character=self.character,
                        aspect=aspect,
                        defaults={
                            "level": divine_school_level,
                            "source_entity": binding.entity,
                            "source_binding": binding,
                            "source_school": binding.school,
                            "tracks_school_level": True,
                            "is_bonus_aspect": False,
                        },
                    )
                    changed_fields = []
                    if aspect_entry.level != divine_school_level:
                        aspect_entry.level = divine_school_level
                        changed_fields.append("level")
                    if aspect_entry.source_entity_id != binding.entity_id:
                        aspect_entry.source_entity = binding.entity
                        changed_fields.append("source_entity")
                    if aspect_entry.source_binding_id != binding.id:
                        aspect_entry.source_binding = binding
                        changed_fields.append("source_binding")
                    if aspect_entry.source_school_id != binding.school_id:
                        aspect_entry.source_school = binding.school
                        changed_fields.append("source_school")
                    if not aspect_entry.tracks_school_level:
                        aspect_entry.tracks_school_level = True
                        changed_fields.append("tracks_school_level")
                    if aspect_entry.is_bonus_aspect:
                        aspect_entry.is_bonus_aspect = False
                        changed_fields.append("is_bonus_aspect")
                    if changed_fields:
                        aspect_entry.full_clean()
                        aspect_entry.save(update_fields=changed_fields)
                        summary["aspects_updated"] += 1
                    elif created:
                        summary["aspects_created"] += 1

        if druid_binding is not None and druid_school_id is not None and druid_school_level > 0:
            cult = druid_binding.cult
            from charsheet.religion_rules import core_aspects_for_source

            chosen_aspects = core_aspects_for_source(cult, druid_binding)
            for aspect in chosen_aspects:
                druid_granted_aspect_ids.add(aspect.id)
                aspect_entry, created = CharacterAspect.objects.get_or_create(
                    character=self.character,
                    aspect=aspect,
                    defaults={
                        "level": druid_school_level,
                        "source_school": cult.school,
                        "tracks_school_level": True,
                        "is_bonus_aspect": False,
                    },
                )
                changed_fields = []
                if aspect_entry.level != druid_school_level:
                    aspect_entry.level = druid_school_level
                    changed_fields.append("level")
                if aspect_entry.source_school_id != cult.school_id:
                    aspect_entry.source_school = cult.school
                    changed_fields.append("source_school")
                if not aspect_entry.tracks_school_level:
                    aspect_entry.tracks_school_level = True
                    changed_fields.append("tracks_school_level")
                if aspect_entry.is_bonus_aspect:
                    aspect_entry.is_bonus_aspect = False
                    changed_fields.append("is_bonus_aspect")
                if changed_fields:
                    aspect_entry.full_clean()
                    aspect_entry.save(update_fields=changed_fields)
                    summary["aspects_updated"] += 1
                elif created:
                    summary["aspects_created"] += 1

        stale_druid_aspects = CharacterAspect.objects.filter(
            character=self.character,
            is_bonus_aspect=False,
            source_entity__isnull=True,
            source_binding__isnull=True,
            tracks_school_level=True,
        )
        if druid_school_id is not None and druid_school_level > 0:
            stale_druid_aspects = stale_druid_aspects.filter(source_school_id=druid_school_id).exclude(
                aspect_id__in=druid_granted_aspect_ids,
            )
        else:
            druid_school_ids = DruidCultAspect.objects.values_list("cult__school_id", flat=True)
            stale_druid_aspects = stale_druid_aspects.filter(source_school_id__in=druid_school_ids)
        if stale_druid_aspects.exists():
            stale_druid_aspects.delete()

        if binding is None or divine_school_level <= 0:
            removed_granted_aspects = CharacterAspect.objects.filter(
                character=self.character,
                is_bonus_aspect=False,
            ).filter(models.Q(source_entity__isnull=False) | models.Q(source_binding__isnull=False))
            if removed_granted_aspects.exists():
                removed_granted_aspects.delete()
            CharacterSpell.objects.filter(
                character=self.character,
                source_kind=CharacterSpell.SourceKind.DIVINE_ARCANE_GRANTED,
            ).delete()

        CharacterAspect.objects.filter(
            character=self.character,
            is_bonus_aspect=False,
            source_binding__isnull=True,
        ).exclude(source_entity__isnull=True).exclude(
            aspect_id__in=granted_aspect_ids,
        ).delete()

        CharacterAspect.objects.filter(
            character=self.character,
            source_binding__isnull=False,
            is_bonus_aspect=False,
        ).exclude(
            source_binding=binding,
            aspect_id__in=[aspect.id for aspect in binding.core_aspects.all()] if binding is not None else [],
        ).delete()

        bonus_aspect_max_level = 0
        if binding is not None and divine_school_level > 0:
            bonus_aspect_max_level = max(bonus_aspect_max_level, divine_school_level)
        if druid_binding is not None and druid_school_level > 0:
            bonus_aspect_max_level = max(bonus_aspect_max_level, druid_school_level)
        bonus_aspect_entries = list(
            CharacterAspect.objects.filter(character=self.character, is_bonus_aspect=True)
            .select_related("aspect")
            .order_by("id")
        )
        for aspect_entry in bonus_aspect_entries:
            current_level = int(aspect_entry.level)
            if bonus_aspect_max_level <= 0:
                aspect_entry.delete()
                continue
            capped_level = min(current_level, bonus_aspect_max_level)
            if capped_level != current_level:
                aspect_entry.level = capped_level
                aspect_entry.full_clean()
                aspect_entry.save(update_fields=["level"])

        if binding is not None and divine_school_level > 0:
            CharacterSpell.objects.filter(
                character=self.character,
                source_kind=CharacterSpell.SourceKind.DIVINE_ARCANE_GRANTED,
            ).exclude(granted_by_entity_id=binding.entity_id).delete()
            CharacterSpell.objects.filter(
                character=self.character,
                source_kind=CharacterSpell.SourceKind.DIVINE_ARCANE_GRANTED,
                granted_by_entity_id=binding.entity_id,
                granted_for_level__gt=divine_school_level,
            ).delete()

        valid_aspect_levels = {
            entry.aspect_id: int(entry.level)
            for entry in CharacterAspect.objects.filter(character=self.character)
        }
        invalid_aspect_spell_ids = []
        released_bonus_slots = 0
        for spell_entry in CharacterSpell.objects.filter(
            character=self.character,
            source_kind__in=(
                CharacterSpell.SourceKind.DIVINE_EXTRA,
                CharacterSpell.SourceKind.DIVINE_BONUS,
            ),
            spell__aspect_id__isnull=False,
        ).select_related("spell"):
            allowed_level = int(valid_aspect_levels.get(spell_entry.spell.aspect_id, 0))
            if allowed_level <= 0 or int(spell_entry.spell.grade) > allowed_level:
                invalid_aspect_spell_ids.append(spell_entry.id)
                if spell_entry.source_kind == CharacterSpell.SourceKind.DIVINE_BONUS:
                    released_bonus_slots += 1
        if invalid_aspect_spell_ids:
            deleted_count, _ = CharacterSpell.objects.filter(id__in=invalid_aspect_spell_ids).delete()
            summary["spells_deleted"] += deleted_count
            current_spent_slots = max(0, int(self.character.spent_spell_learning_slots or 0))
            self.character.spent_spell_learning_slots = max(
                0, current_spent_slots - released_bonus_slots)
            self.character.save(update_fields=["spent_spell_learning_slots"])

        desired_auto_spells: dict[int, dict[str, object]] = {}
        arcane_schools = self._arcane_school_entries()
        for school_entry in arcane_schools:
            for spell in Spell.objects.filter(
                school_id=school_entry.school_id,
                is_base_spell=True,
                is_divine_extra=False,
                grade__lte=school_entry.level,
            ).select_related("school"):
                desired_auto_spells[spell.id] = {
                    "source_kind": CharacterSpell.SourceKind.BASE,
                    "bonus_source": None,
                }

        for aspect_entry in CharacterAspect.objects.filter(character=self.character).select_related("aspect"):
            # Regular aspect spells follow aspect progression independently
            # of the base-spell flag used by the other magic systems.
            spell_queryset = Spell.objects.filter(
                aspect_id=aspect_entry.aspect_id,
                grade__lte=aspect_entry.level,
                is_divine_extra=False,
            )
            if aspect_entry.is_bonus_aspect:
                source_kind = CharacterSpell.SourceKind.BASE
            else:
                source_kind = CharacterSpell.SourceKind.DIVINE_GRANTED
            for spell in spell_queryset.select_related("aspect"):
                desired_auto_spells[spell.id] = {
                    "source_kind": source_kind,
                    "bonus_source": None,
                }

        if arcane_schools or valid_aspect_levels:
            for spell in Spell.objects.filter(
                is_base_spell=True, is_divine_extra=False, school__isnull=True, aspect__isnull=True,
            ):
                desired_auto_spells.setdefault(spell.id, {
                    "source_kind": CharacterSpell.SourceKind.BASE,
                    "bonus_source": None,
                })

        modifiers = self.character.get_engine().modifier_engine
        for effect in modifiers.collect_active_modifiers():
            if effect.target_domain != "spell_grant":
                continue
            key = str(effect.target_key)
            if not key.isdecimal():
                continue
            spell = Spell.objects.filter(pk=int(key)).first()
            if not spell:
                continue
            if effect.metadata.get("choice_binding"):
                level = (school_levels.get(spell.school_id, 0)
                         if spell.school_id else
                         valid_aspect_levels.get(spell.aspect_id, 0))
                if level <= 0 or spell.grade > level:
                    continue
            desired_auto_spells.setdefault(spell.pk, {
                "source_kind": CharacterSpell.SourceKind.SEMANTIC,
                "bonus_source": None,
            })

        existing_auto_entries = list(
            CharacterSpell.objects.filter(
                character=self.character,
                source_kind__in=(
                    CharacterSpell.SourceKind.BASE,
                    CharacterSpell.SourceKind.DIVINE_GRANTED,
                    CharacterSpell.SourceKind.SEMANTIC,
                ),
            ).select_related("spell")
        )
        existing_auto_by_spell_id = {entry.spell_id: entry for entry in existing_auto_entries}

        for spell_id, defaults in desired_auto_spells.items():
            if spell_id in existing_auto_by_spell_id:
                entry = existing_auto_by_spell_id[spell_id]
                if entry.source_kind != defaults["source_kind"]:
                    entry.source_kind = defaults["source_kind"]
                    entry.save(update_fields=["source_kind"])
                continue
            if self.character.known_spells.filter(spell_id=spell_id).exists():
                continue
            CharacterSpell.objects.create(
                character=self.character,
                spell_id=spell_id,
                source_kind=defaults["source_kind"],
                bonus_source=defaults["bonus_source"],
            )
            summary["spells_created"] += 1

        removable_ids = [
            entry.id for entry in existing_auto_entries if entry.spell_id not in desired_auto_spells
        ]
        if removable_ids:
            CharacterSpell.objects.filter(id__in=removable_ids).delete()
            summary["spells_deleted"] += len(removable_ids)
        return summary

    def get_known_spells(self) -> list[CharacterSpell]:
        return self._known_spell_entries()

    def get_character_aspects(self) -> list[CharacterAspect]:
        return self._aspect_entries()

    def get_available_arcane_spell_choices(self, school) -> dict[str, object]:
        school_id = school.id if hasattr(school, "id") else int(school)
        school_entry = next((entry for entry in self._arcane_school_entries() if entry.school_id == school_id), None)
        if school_entry is None:
            return {"school_id": school_id, "remaining": 0, "options": []}
        sources = [
            source for source in self.get_spell_learning_slot_source_summaries().values()
            if source["kind"] == "school" and source["id"] == school_id
        ]
        known_spell_ids = set(self.character.known_spells.values_list("spell_id", flat=True))
        spells = list(
            Spell.objects.filter(school_id=school_id, grade__lte=school_entry.level, is_divine_extra=False)
            .exclude(id__in=known_spell_ids).order_by("grade", "name")
        )
        levels = [
            {
                "granted_level": int(source["level"]),
                "remaining": int(source["remaining"]),
                "options": [spell for spell in spells if int(spell.grade) <= int(source["level"])],
            }
            for source in sources if int(source["remaining"]) > 0
        ]
        return {
            "school_id": school_id,
            "school_name": school_entry.school.name,
            "school_level": int(school_entry.level),
            "capacity": sum(int(source["total"]) for source in sources),
            "used": sum(int(source["spent"]) for source in sources),
            "remaining": sum(int(source["remaining"]) for source in sources),
            "levels": levels,
            "options": [spell for spell in spells if any(spell in level["options"] for level in levels)],
        }

    def get_available_bonus_spells(self) -> list[dict[str, object]]:
        known_spell_ids = set(self.character.known_spells.values_list("spell_id", flat=True))
        eligible_arcane = Spell.objects.filter(
            school_id__in=[entry.school_id for entry in self._arcane_school_entries()],
        )
        school_levels = self._school_level_map()
        arcane_options = [
            spell
            for spell in eligible_arcane.select_related("school").order_by("school__name", "grade", "name")
            if spell.id not in known_spell_ids and spell.grade <= int(school_levels.get(spell.school_id, 0))
        ]

        aspect_levels = {entry.aspect_id: int(entry.level) for entry in self._aspect_entries()}
        divine_options = [
            spell
            for spell in Spell.objects.filter(aspect_id__in=aspect_levels.keys()).select_related("aspect").order_by(
                "aspect__name",
                "grade",
                "name",
            )
            if spell.id not in known_spell_ids and spell.grade <= int(aspect_levels.get(spell.aspect_id, 0))
        ]

        rows: list[dict[str, object]] = []
        for source in self.bonus_spell_sources():
            if int(source["remaining"]) <= 0:
                continue
            rows.append(
                {
                    "source": source,
                    "options": [*arcane_options, *divine_options],
                }
            )
        return rows

    def get_divine_magic_summary(self) -> dict[str, object]:
        binding = self._divine_binding()
        school_level = (
            self.character.engine.effective_school_level(binding.school_id)
            if binding else 0
        )
        aspect_rows = []
        for entry in self._aspect_entries():
            aspect_rows.append(
                {
                    "aspect_id": entry.aspect_id,
                    "source_school_id": entry.source_school_id,
                    "name": entry.aspect.name,
                    "level": int(entry.level),
                    "is_bonus_aspect": bool(entry.is_bonus_aspect),
                    "tracks_school_level": bool(entry.tracks_school_level),
                    "source_entity_name": entry.source_entity.name if entry.source_entity_id else "",
                    "source_binding_name": (
                        entry.source_binding.custom_name or entry.source_binding.entity.name
                        if entry.source_binding_id
                        else ""
                    ),
                    "image_url": self._image_url(
                        getattr(entry.aspect, "aspect_image", None)
                    ),
                }
            )
        return {
            "has_divine_magic": binding is not None,
            "entity_name": (binding.custom_name or binding.entity.name) if binding else "",
            "entity_template_name": binding.entity.name if binding else "",
            "entity_kind": "Gottheit" if binding else "",
            "tradition_name": binding.tradition_name if binding else "",
            "custom_description": binding.custom_description if binding else "",
            "school_id": binding.school_id if binding else None,
            "school_name": binding.school.display_name_for(
                self.character, binding.entity,
            ) if binding else "",
            "school_level": school_level,
            "school_level_label": _to_roman(school_level) if binding else "",
            "aspects": aspect_rows,
        }

    def get_available_bonus_aspects(self) -> dict[str, object]:
        binding = self._divine_binding()
        school_level = (
            self.character.engine.effective_school_level(binding.school_id)
            if binding is not None else 0
        )
        druid_binding = (
            CharacterDruidCult.objects.filter(character=self.character)
            .select_related("cult")
            .first()
        )
        if druid_binding is not None and druid_binding.cult.school_id:
            school_level = max(
                school_level,
                self.character.engine.effective_school_level(
                    druid_binding.cult.school_id,
                ),
            )
        if school_level <= 0:
            return {"school_level": 0, "options": []}
        known_aspect_ids = set(self.character.aspect_entries.values_list("aspect_id", flat=True))
        opposed_ids = {
            entry.aspect.opposite_id
            for entry in self.character.aspect_entries.select_related("aspect")
            if entry.aspect.opposite_id
        }
        options = list(
            Aspect.objects.exclude(id__in=known_aspect_ids)
            .exclude(id__in=opposed_ids)
            .order_by("name")
        )
        return {"school_level": school_level, "remaining_levels": school_level, "options": options}

    def normalize_current_arcane_power(
        self,
        *,
        previous_max: int | None = None,
        persist: bool = True,
    ) -> dict[str, int | bool]:
        """Shift current KP alongside max changes and never allow values above max."""
        from .vampire_engine import VampireRules

        vampire_rules = VampireRules(self.character)
        if vampire_rules.is_vampire():
            state = vampire_rules.resource_state()
            return {
                "current_arcane_power": state.intelligent,
                "current_arcane_power_max": state.maximum,
                "changed": False,
                "resource_type": "blood",
            }
        current_max = max(
            0,
            self.character.get_engine(refresh=True).calculate_arcane_power(),
        )
        if math.isinf(current_max):
            return {
                "current_arcane_power": math.inf,
                "current_arcane_power_max": math.inf,
                "changed": False,
            }
        stored_current = self.character.current_arcane_power

        if stored_current is None:
            normalized_current = current_max
        else:
            normalized_current = max(0, int(stored_current))
            if previous_max is not None and not math.isinf(previous_max):
                max_delta = current_max - max(0, int(previous_max))
                normalized_current += max_delta
            normalized_current = min(normalized_current, current_max)

        changed = stored_current is None or int(stored_current) != normalized_current
        self.character.current_arcane_power = normalized_current
        if persist and changed:
            self.character.save(update_fields=["current_arcane_power"])

        return {
            "current_arcane_power": normalized_current,
            "current_arcane_power_max": current_max,
            "changed": changed,
        }

    def can_cast_spell(self, spell, cost_type="kp") -> dict[str, object]:
        spell_obj = spell if isinstance(spell, Spell) else Spell.objects.select_related("school", "aspect").filter(pk=spell).first()
        if spell_obj is None:
            return {"ok": False, "error": "spell_not_found", "message": "Zauber nicht gefunden."}
        entry = CharacterSpell.objects.filter(
            character=self.character, spell=spell_obj,
        ).select_related("spell").first()
        if entry is None or not _school_bound_spell_is_available(
            entry, self._school_level_map(),
        ):
            return {"ok": False, "error": "unknown_spell", "message": "Der Charakter kennt diesen Zauber nicht."}
        if cost_type not in {"kp", "ep", "rank"} or (
            cost_type == "kp" and int(spell_obj.kp_cost) <= 0
        ) or (
            cost_type == "ep" and not spell_obj.ep_cost
        ) or (
            cost_type == "rank" and not spell_obj.personal_fame_rank_cost
        ):
            return {
                "ok": False,
                "error": "invalid_cost_selection",
                "message": "Ungültige Kostenauswahl für diesen Zauber.",
            }
        if cost_type == "rank":
            from charsheet.sheet_context import build_fame_partial_context

            available = build_fame_partial_context(self.character)["effective_personal_fame_rank"]
            if available < int(spell_obj.personal_fame_rank_cost):
                return {
                    "ok": False,
                    "error": "not_enough_personal_fame_rank",
                    "message": "Nicht genug freier Persönlicher Ruhmrang.",
                }
            return {"ok": True, "spell": spell_obj}
        if cost_type == "ep":
            if (
                not self.character.is_npc
                and self.character.current_experience < int(spell_obj.ep_cost)
            ):
                return {
                    "ok": False,
                    "error": "not_enough_ep",
                    "message": "Nicht genug EP für diesen Zauber.",
                }
            return {"ok": True, "spell": spell_obj}
        normalized_resource = self.normalize_current_arcane_power()
        current_arcane_power = normalized_resource["current_arcane_power"]
        if current_arcane_power < int(spell_obj.kp_cost):
            return {"ok": False, "error": "not_enough_kp", "message": "Nicht genug KP fuer diesen Zauber."}
        if normalized_resource.get("resource_type") == "blood":
            from .vampire_engine import VampireRules

            if int(spell_obj.kp_cost) > VampireRules(self.character).potential():
                return {
                    "ok": False,
                    "error": "potential_exceeded",
                    "message": "Die Blutkosten überschreiten das Potential dieser Handlung.",
                }
        return {"ok": True, "spell": spell_obj, "current_arcane_power": current_arcane_power}

    def cast_spell(self, spell, cost_type="kp") -> dict[str, object]:
        spell_id = spell.id if isinstance(spell, Spell) else int(spell)
        with transaction.atomic():
            character = Character.objects.select_for_update().get(pk=self.character.pk)
            engine = character.get_magic_engine(refresh=True)
            if character.known_spells.filter(
                spell_id=spell_id,
                source_kind=CharacterSpell.SourceKind.SEMANTIC,
            ).exists():
                engine.sync_character_magic()
            result = engine.can_cast_spell(spell_id, cost_type=cost_type)
            if not result["ok"]:
                return result
            spell_obj = result["spell"]
            roll_load_penalty = engine.spell_roll_load_penalty()
            if cost_type == "rank":
                from charsheet.fame import spend_personal_fame_rank

                spent_rank = int(spell_obj.personal_fame_rank_cost)
                for _ in range(spent_rank):
                    if not spend_personal_fame_rank(character):
                        raise ValueError("Persönlicher Ruhmrang nicht verfügbar.")
                return {
                    "ok": True,
                    "spell_id": spell_obj.id,
                    "spell_name": spell_obj.name,
                    "roll_load_penalty": roll_load_penalty,
                    "spent_kp": 0,
                    "spent_ep": 0,
                    "spent_personal_fame_rank": spent_rank,
                }
            if cost_type == "ep":
                spent_ep = int(spell_obj.ep_cost)
                if character.is_npc:
                    character.used_experience += spent_ep
                    character.save(update_fields=["used_experience"])
                else:
                    character.current_experience -= spent_ep
                    character.save(update_fields=["current_experience"])
                return {
                    "ok": True,
                    "spell_id": spell_obj.id,
                    "spell_name": spell_obj.name,
                    "roll_load_penalty": roll_load_penalty,
                    "spent_kp": 0,
                    "spent_ep": spent_ep,
                }
            normalized_arcane_power = engine.normalize_current_arcane_power(persist=False)
            calculated_arcane_power = (
                normalized_arcane_power["current_arcane_power_max"]
            )
            current_arcane_power = (
                normalized_arcane_power["current_arcane_power"]
            )
            spent_kp = int(spell_obj.kp_cost)
            if normalized_arcane_power.get("resource_type") == "blood":
                from .vampire_engine import VampireRules

                vampire_state = VampireRules(character).spend_intelligent_blood(
                    spent_kp,
                    enforce_potential=True,
                )
                current_arcane_power = vampire_state.intelligent
                calculated_arcane_power = vampire_state.maximum
            elif not math.isinf(calculated_arcane_power):
                projected_arcane_power = current_arcane_power - spent_kp
                if projected_arcane_power < 0:
                    return {"ok": False, "error": "not_enough_kp", "message": "Nicht genug KP fuer diesen Zauber."}
                current_arcane_power = projected_arcane_power
                character.current_arcane_power = current_arcane_power
                character.save(update_fields=["current_arcane_power"])
            display_arcane_power_max = max(calculated_arcane_power, current_arcane_power)
            return {
                "ok": True,
                "spell_id": spell_obj.id,
                "spell_name": spell_obj.name,
                "roll_load_penalty": roll_load_penalty,
                "current_arcane_power": (
                    "∞" if math.isinf(current_arcane_power)
                    else current_arcane_power
                ),
                "current_arcane_power_max": (
                    "∞" if math.isinf(display_arcane_power_max)
                    else display_arcane_power_max
                ),
                "spent_kp": spent_kp,
                "spent_ep": 0,
                "resource_type": normalized_arcane_power.get("resource_type", "arcane_power"),
            }

    def spell_roll_load_penalty(self) -> int:
        """Return armor and optional carrying penalties for all spells."""
        engine = self.character.get_engine()
        return engine.load_penalty() + engine.carry_penalty("spell")

    def get_spell_panel_data(self) -> dict[str, object]:
        character_engine = self.character.get_engine()
        armor_penalty = character_engine.load_penalty()
        carry_penalty = character_engine.carry_penalty("spell")
        known_entries = self.get_known_spells()
        school_entries = sorted(
            character_engine.effective_school_entries().values(),
            key=lambda entry: (entry.school.type.name, entry.school.name),
        )
        school_level_map = {
            entry.school_id: entry.level for entry in school_entries
        }
        focus_cache = {}
        arcane_school_levels = {
            entry.school.name: school_level_map[entry.school_id]
            for entry in school_entries
            if self._school_matches_magic_type(entry, SCHOOL_ARCANE)
        }
        aspect_level_map: dict[int, int] = {
            entry.aspect_id: int(entry.level) for entry in self._aspect_entries()
        }
        grouped_rows: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)
        for entry in known_entries:
            spell = entry.spell
            owner_symbol_data = self._spell_owner_symbol_data(spell)
            if entry.source_kind == CharacterSpell.SourceKind.DIVINE_ARCANE_GRANTED and entry.granted_by_entity_id:
                group_kind = "divine"
                group_name = entry.granted_by_entity.name
                owner_name = spell.school.name
            elif spell.school_id:
                group_kind = "arcane"
                group_name = spell.school.name
                owner_name = spell.school.name
            elif spell.aspect_id:
                group_kind = "divine"
                group_name = spell.aspect.name
                owner_name = spell.aspect.name
            elif spell.is_divine_extra:
                group_kind = "divine"
                group_name = "Glaubenszauber"
                owner_name = group_name
            else:
                group_kind = "base"
                group_name = "Basiszauber"
                owner_name = "Basiszauber"
            grouped_rows[(group_kind, group_name)].append(
                {
                    "_spell_obj": spell,
                    "spell_id": spell.id,
                    "name": spell.name,
                    "owner_name": owner_name,
                    "level": int(spell.grade),
                    "effective_level": _effective_spell_level(
                        entry,
                        school_levels=school_level_map,
                        aspect_levels=aspect_level_map,
                    ),
                    "kp_cost": int(spell.kp_cost),
                    "cost_display": (
                        " oder ".join(
                            part
                            for part in (
                                (
                                    f"{int(spell.kp_cost)} KP"
                                    f"{str(spell.kp_cost_label or '').strip()}"
                                    if int(spell.kp_cost) > 0
                                    else ""
                                ),
                                (
                                    f"{int(spell.ep_cost)} EP"
                                    f"{str(spell.ep_cost_label or '').strip()}"
                                    if spell.ep_cost
                                    else ""
                                ),
                                (
                                    f"{int(spell.personal_fame_rank_cost)} "
                                    + ("Persönlicher Ruhmrang" if int(spell.personal_fame_rank_cost) == 1 else "Persönliche Ruhmränge")
                                    if spell.personal_fame_rank_cost
                                    else ""
                                ),
                            )
                            if part
                        )
                        + (
                            f" + {int(spell.extra_cost_value)} "
                            + ("Wundgrad" if int(spell.extra_cost_value) == 1 else "Wundgrade")
                            if spell.extra_cost_type == getattr(spell.ExtraCostType, "WOUND_GRADE", "") and spell.extra_cost_value
                            else f" + {spell.ExtraCostType.SPECIAL.label}"
                            if spell.extra_cost_type == getattr(spell.ExtraCostType, "SPECIAL", "")
                            else ""
                        )
                    ),
                    "source_kind": entry.source_kind,
                    "is_base_spell": bool(spell.is_base_spell),
                    "is_bonus_spell": entry.source_kind in {
                        CharacterSpell.SourceKind.ARCANE_BONUS,
                        CharacterSpell.SourceKind.DIVINE_BONUS,
                        CharacterSpell.SourceKind.ARCANE_EXTRA,
                        CharacterSpell.SourceKind.DIVINE_EXTRA,
                    },
                    "source_label": self._source_label(entry),
                    "badge_label": (spell.panel_badge_label or "").strip(),
                    "owner_symbol": owner_symbol_data["owner_symbol"],
                    "owner_symbol_image_url": owner_symbol_data["owner_symbol_image_url"],
                    "owner_accent": _spell_owner_accent(owner_name),
                    "description": spell.description or "",
                    "tooltip_text": _build_spell_tooltip(
                        entry, school_levels=school_level_map,
                        aspect_levels=aspect_level_map,
                        focus_cache=focus_cache,
                    ),
                    "castable_kind": "spell",
                }
            )
        for rows in grouped_rows.values():
            for row in rows:
                spell = row["_spell_obj"]
                row["roll_load_penalty"] = armor_penalty + carry_penalty
                row["roll_load_base"] = armor_penalty
                if row["roll_load_penalty"]:
                    load_rows = [
                        "", "**Belastung auf Zauberwürfe**",
                        "| Quelle | Malus |", "| --- | --- |",
                        f"| Rüstung/Schild | {armor_penalty:+d} |",
                    ]
                    if carry_penalty:
                        load_rows.append(f"| Traglast | {carry_penalty:+d} |")
                    load_rows.append(
                        "| **= Gesamt** | "
                        f"`**{row['roll_load_penalty']:+d}**` |"
                    )
                    row["tooltip_text"] += "\n".join(load_rows)
                row["cost_groups"] = []
                if int(spell.kp_cost) > 0:
                    row["cost_groups"].append({
                        "type": "kp",
                        "kp_cost": int(spell.kp_cost),
                        "label": (
                            f"{int(spell.kp_cost)} KP"
                            f"{str(spell.kp_cost_label or '').strip()}"
                        ),
                    })
                if spell.ep_cost:
                    row["cost_groups"].append({
                        "type": "ep",
                        "kp_cost": 0,
                        "label": (
                            f"{int(spell.ep_cost)} EP"
                            f"{str(spell.ep_cost_label or '').strip()}"
                        ),
                    })
                if spell.personal_fame_rank_cost:
                    amount = int(spell.personal_fame_rank_cost)
                    row["cost_groups"].append({
                        "type": "rank",
                        "kp_cost": 0,
                        "label": (
                            f"{amount} "
                            + ("Persönlicher Ruhmrang" if amount == 1 else "Persönliche Ruhmränge")
                        ),
                    })
                row["extra_cost_display"] = ""
                if (
                    spell.extra_cost_type == Spell.ExtraCostType.WOUND_GRADE
                    and spell.extra_cost_value
                ):
                    amount = int(spell.extra_cost_value)
                    unit = "Wundgrad" if amount == 1 else "Wundgrade"
                    row["extra_cost_display"] = f"{amount} {unit}"
                elif spell.extra_cost_type == Spell.ExtraCostType.SPECIAL:
                    row["extra_cost_display"] = (
                        Spell.ExtraCostType.SPECIAL.label
                    )
                row["grade_label"] = (
                    str(int(row["level"]) + int(row["effective_level"]))
                    if spell.grade_adds_level
                    else str(int(row["level"]))
                )
        groups = [
            {
                "kind": group_kind,
                "name": group_name,
                "symbol": self._spell_group_symbol(group_kind, rows[0]["_spell_obj"]) if rows else "",
                "symbol_image_url": self._spell_group_symbol_image_url(group_kind, rows[0]["_spell_obj"]) if rows else "",
                "rank_label": (
                    _to_roman(arcane_school_levels.get(group_name, 0))
                    if group_kind == "arcane"
                    else ""
                ),
                "level_label": (
                    _to_roman(aspect_level_map.get(rows[0]["_spell_obj"].aspect_id, 0))
                    if group_kind == "divine" and rows and rows[0]["_spell_obj"].aspect_id
                    else ""
                ),
                "rows": sorted(
                    [{key: value for key, value in row.items() if key != "_spell_obj"} for row in rows],
                    key=lambda row: (row["level"], row["name"]),
                ),
            }
            for (group_kind, group_name), rows in sorted(
                grouped_rows.items(),
                key=lambda item: _spell_group_sort_key(item[0][0], item[0][1]),
            )
        ]
        filter_groups = [
            {
                "name": group["name"],
                "symbol": group["symbol"],
                "symbol_image_url": group["symbol_image_url"],
                "level_label": group.get("level_label", ""),
            }
            for group in groups
            if group["rows"]
        ]
        has_entries = any(group["rows"] for group in groups)
        return {
            "spell_panel_enabled": has_entries,
            "spell_and_lessons_panel_enabled": has_entries,
            "has_castable_entries": has_entries,
            "groups": groups,
            "filter_groups": filter_groups if len(filter_groups) > 1 else [],
            "arcane_schools": [
                {
                    "id": int(entry.school_id),
                    "name": entry.school.name,
                    "level": school_level_map[entry.school_id],
                    "level_label": _to_roman(
                        school_level_map[entry.school_id],
                    ),
                }
                for entry in school_entries
                if self._school_matches_magic_type(entry, SCHOOL_ARCANE)
            ],
            "divine_summary": self.get_divine_magic_summary(),
        }

    def _source_label(self, entry: CharacterSpell) -> str:
        return self._source_label_static(entry)

    @staticmethod
    def _source_label_static(entry: CharacterSpell) -> str:
        """Static helper so spell tooltips can reuse source labels without an engine instance."""
        if entry.source_kind == CharacterSpell.SourceKind.SEMANTIC:
            return "Gewährter Zauber"
        if entry.source_kind == CharacterSpell.SourceKind.BASE:
            return "Basis"
        if entry.source_kind == CharacterSpell.SourceKind.ARCANE_FREE:
            return "Zauber"
        if entry.source_kind == CharacterSpell.SourceKind.ARCANE_EXTRA:
            return "Zusatzzauber"
        if entry.source_kind == CharacterSpell.SourceKind.ARCANE_BONUS:
            return entry.bonus_source.label if entry.bonus_source_id else "Bonuszauber"
        if entry.source_kind == CharacterSpell.SourceKind.DIVINE_GRANTED:
            return "Automatisch"
        if entry.source_kind == CharacterSpell.SourceKind.DIVINE_ARCANE_GRANTED:
            if entry.granted_by_entity_id:
                return f"{entry.granted_by_entity.name}-Gabe"
            return "Goettliche Arkangabe"
        if entry.source_kind == CharacterSpell.SourceKind.DIVINE_EXTRA:
            return "Zusatzzauber"
        if entry.source_kind == CharacterSpell.SourceKind.DIVINE_BONUS:
            return entry.bonus_source.label if entry.bonus_source_id else "Bonuszauber"
        return "Manuell"
