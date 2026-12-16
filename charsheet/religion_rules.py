"""Shared rules for divine religion bindings and clerical school locks."""

from __future__ import annotations

from charsheet.constants import SCHOOL_DIVINE
from charsheet.sheet_loading import sheet_input


def _school_id(school_or_entry):
    school = getattr(school_or_entry, "school", school_or_entry)
    return getattr(school, "pk", None) or getattr(school, "id", None)


@sheet_input(key=_school_id)
def is_druid_school(school_or_entry) -> bool:
    """Return whether a school is backed by a druid circle."""
    school = getattr(school_or_entry, "school", school_or_entry)
    school_id = getattr(school, "id", None) or getattr(school, "pk", None)
    if not school_id:
        return False

    from charsheet.models import DruidCult

    if hasattr(school, "druid_cults"):
        return school.druid_cults.exists()
    return DruidCult.objects.filter(school_id=school_id).exists()


def has_active_druid_school(character) -> bool:
    """Return whether the character has learned a druid school level."""
    from charsheet.models import CharacterSchool, DruidCult

    learned_school_ids = CharacterSchool.objects.filter(
        character=character,
        level__gt=0,
    ).values_list("school_id", flat=True)
    return DruidCult.objects.filter(school_id__in=learned_school_ids).exists()


@sheet_input(key=_school_id)
def is_shaman_school(school_or_entry) -> bool:
    """Return whether a school is backed by a shaman patron."""
    school = getattr(school_or_entry, "school", school_or_entry)
    school_id = getattr(school, "id", None) or getattr(school, "pk", None)
    if not school_id:
        return False

    from charsheet.models import ShamanPatron

    if hasattr(school, "shaman_patrons"):
        return school.shaman_patrons.exists()
    return ShamanPatron.objects.filter(school_id=school_id).exists()


def is_cult_school(school_or_entry) -> bool:
    """Return whether a school belongs to the cultist progression."""
    school = getattr(school_or_entry, "school", school_or_entry)
    school_name = str(getattr(school, "name", "") or "").strip().casefold()
    school_type = getattr(school, "type", None)
    type_name = str(getattr(school_type, "name", "") or "").strip().casefold()
    type_slug = str(getattr(school_type, "slug", "") or "").strip().casefold()
    return (
        school_name.startswith(("kultist", "cultist"))
        or type_name in {"kult", "cult"}
        or type_slug in {"kult", "cult", "school_kult", "school_cult"}
    )


def is_clerical_school(school_or_entry) -> bool:
    """Return whether a school uses the clerical progression."""
    school = getattr(school_or_entry, "school", school_or_entry)
    if (
        is_cult_school(school)
        or is_druid_school(school)
        or is_shaman_school(school)
    ):
        return True
    school_type = getattr(school, "type", None)
    if school_type is None:
        return False
    slug = str(getattr(school_type, "slug", "") or "").strip().lower()
    name = str(getattr(school_type, "name", "") or "").strip().lower()
    return (
        slug in {SCHOOL_DIVINE, "school_divine"}
        or "kler" in name or "divin" in name or "priest" in name
    )


def is_divine_entity_school(school_or_entry) -> bool:
    """Return whether a clerical school is bound to a deity/demon entity."""
    return (
        is_clerical_school(school_or_entry)
        and not is_druid_school(school_or_entry)
        and not is_shaman_school(school_or_entry)
    )


@sheet_input()
def active_clerical_school_entries(character):
    """Return learned clerical school rows that currently lock religion."""
    from charsheet.models import CharacterSchool

    entries = list(
        CharacterSchool.objects.filter(
            character=character,
            level__gt=0,
        )
        .select_related("school", "school__type")
        .prefetch_related("school__druid_cults", "school__shaman_patrons")
        .order_by("school__name")
    )
    return [entry for entry in entries if is_divine_entity_school(entry)]


def selected_divine_entity(character):
    """Return the divine entity from binding or legacy display text."""
    from charsheet.models import CharacterDivineEntity, DivineEntity

    binding = (
        CharacterDivineEntity.objects.filter(character=character)
        .select_related("entity")
        .first()
    )
    if binding is not None:
        return binding.entity
    religion_name = str(getattr(character, "religion", "") or "").strip()
    if not religion_name:
        return None
    return DivineEntity.objects.filter(name=religion_name).first()


def divine_entities_for_school(school_id: int, *, catalog=None):
    """Use a sole fixed deity, otherwise the school's allowed entity types."""
    from charsheet.models import DivineEntity, School

    if catalog is None:
        assigned = DivineEntity.objects.filter(
            school_id=school_id,
        ).order_by("name")
        count = assigned.count()
    else:
        school, entities = catalog
        assigned = [e for e in entities if e.school_id == school_id]
        count = len(assigned)
    if count == 1:
        return assigned
    if catalog is not None:
        allowed = {t.pk for t in school.allowed_divine_entity_types.all()}
        return [e for e in entities if e.entity_type_id in allowed]
    school = School.objects.get(pk=school_id)
    allowed_types = school.allowed_divine_entity_types
    return DivineEntity.objects.filter(
        entity_type__in=allowed_types.all(),
    ).order_by("name")


@sheet_input()
def divine_school_for_entity(character, entity):
    """Resolve the learned school that permits this entity's type."""
    for entry in active_clerical_school_entries(character):
        if divine_entities_for_school(entry.school_id).filter(
            pk=entity.pk,
        ).exists():
            return entry.school
    return None


def unique_divine_entity_for_school(school_id: int):
    """Return the only entity for a school, or None if ambiguous."""
    entities = list(divine_entities_for_school(school_id)[:2])
    return entities[0] if len(entities) == 1 else None


def divine_entity_count_for_school(school_id: int) -> int:
    """Count the divine entities pointing to one clerical school."""
    return divine_entities_for_school(school_id).count()


def core_aspects_for_source(source, binding=None):
    """Resolve configured core aspects using the existing selection modes."""
    from charsheet.models import DruidCult, ShamanPatron

    is_shaman = isinstance(source, ShamanPatron)
    links = source.aspects.all()
    if source.aspect_selection_mode == "fixed":
        if is_shaman:
            aspects = list(links.order_by("name", "id"))
        else:
            aspects = [link.aspect for link in links.filter(
                is_starting_aspect=True,
            ).select_related("aspect").order_by("aspect__name", "aspect_id")]
        if not isinstance(source, DruidCult):
            return aspects
    elif binding is None:
        return []
    else:
        aspects = list(binding.core_aspects.all().order_by("name", "id"))
        if source.aspect_selection_mode == "choose_from_entity":
            key = "pk" if is_shaman else "aspect_id"
            allowed_ids = set(links.values_list(key, flat=True))
            aspects = [
                aspect for aspect in aspects if aspect.pk in allowed_ids
            ]
    limit = int(source.starting_aspect_count or 0)
    return aspects[:limit] if limit > 0 else aspects


def locked_religion_entity(character, *, repair: bool = False):
    """Return the entity locking religion for an active clerical school."""
    from charsheet.models import CharacterDivineEntity

    entries = active_clerical_school_entries(character)
    if not entries:
        return None

    entity = selected_divine_entity(character)
    if entity is not None and any(
        divine_entities_for_school(entry.school_id).filter(
            pk=entity.pk,
        ).exists()
        for entry in entries
    ):
        locked_entity = entity
    elif len(entries) == 1:
        locked_entity = unique_divine_entity_for_school(entries[0].school_id)
    else:
        locked_entity = None
    if locked_entity is None:
        return None

    if repair:
        CharacterDivineEntity.objects.update_or_create(
            character=character,
            defaults={"entity": locked_entity},
        )
        if (character.religion or "") != locked_entity.name:
            character.religion = locked_entity.name
            character.save(update_fields=["religion"])
    return locked_entity


def is_religion_locked(character) -> bool:
    """Return whether the character has an active clerical school lock."""
    return locked_religion_entity(character) is not None
