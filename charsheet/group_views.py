"""HTTP endpoints for game groups and the dedicated game-master UI."""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from html import escape
from html.parser import HTMLParser

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F, Max, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import (
    require_GET, require_POST, require_http_methods,
)

from charsheet.catalog_items import catalog_item_editor

from charsheet.game_groups import (
    GroupError,
    accept_invitation,
    active_role_for,
    add_game_master,
    archive_group,
    create_group,
    create_invitation,
    decline_invitation,
    delete_group,
    end_membership,
    reactivate_group,
    rename_group,
    require_game_master,
    require_leader,
    require_sl_character_access,
    revoke_game_master,
    transfer_leadership,
    user_can_view_group,
    withdraw_invitation,
)
from charsheet.item_transfers import (
    TransferError,
    complete_gm_edit_transfer,
    create_group_transfer,
    recall_group_transfer,
)
from charsheet.item_disclosure import (
    DISCLOSURE_FIELD_KEYS,
    hide_all_character_item,
    initialize_item_identification,
    item_identification_initialized,
    relevant_item_effects,
    reveal_all_character_item,
    resolve_character_item_display,
    set_effect_identifications,
    set_item_disclosures,
)
from charsheet.substances import save_substance_stats
from charsheet.engine import ItemEngine
from charsheet.engine.creature_engine import CreatureEngine
from charsheet.models import (
    ArmorStats,
    Character,
    CharacterCreature,
    CharacterDiaryEntry,
    CharacterItemDisclosure,
    CharacterItemEffectIdentification,
    CharacterItem,
    DamageSource,
    Creature,
    GameGroup,
    GameGroupCreature,
    GameGroupInvitation,
    GameGroupMembership,
    GameGroupRole,
    GameGroupTable,
    GameGroupTableCell,
    GameGroupTableColumn,
    GameGroupTableRow,
    Item,
    ItemType,
    ItemSemanticEffect,
    ItemOwnershipEvent,
    ItemTransfer,
    Race,
    Rune,
    Quality,
    School,
    Skill,
    SkillCategory,
    Specialization,
    WeaponType,
)
from charsheet.constants import (
    ATTRIBUTE_CODE_CHOICES,
    DAMAGE_TYPE_CHOICES,
    GK_CHOICES,
    RULE_FLAG_CHOICES,
    STAT_SLUG_CHOICES,
    VAMPIRE_STATE_UI_LABELS,
    WEAPON_MANEUVER_ATTRIBUTE_CHOICES,
    RELOAD_TIME_CHOICES,
    WEAPON_MANEUVER_DAMAGE,
    WEAPON_MASTERY_BONUS,
    WEAPON_MASTERY_EFFECT_DESCRIPTION,
)
from charsheet.shop import (
    _cp_matches_steps,
    _read_magic_modifier_payloads,
    _save_magic_modifiers,
    apply_character_item_modifications,
    create_custom_shop_item,
)
from charsheet.sheet_context import (
    _load_character_item_modifier_payloads,
    _merge_magic_effect_payloads,
    _serialize_item_semantic_effect_payload,
    _serialize_character_item_rune_specs,
    _rune_image_url,
    _rune_inline_description,
    build_character_item_card_context,
)
from charsheet.views import (
    ITEM_SEMANTIC_EFFECT_FALLBACK_PARTIAL_KEYS,
    SHEET_MAIN_PARTIAL_KEYS,
    _build_sheet_context_for_request,
    _render_sheet_partials,
    _serialize_diary_entry,
    _temporary_attribute_adjustments,
    _temporary_attribute_response,
)
from charsheet.view_utils import format_modifier, format_thousands


GROUP_INVENTORY_MOVEMENT_TARGET_CHOICES = (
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


def _request_wants_json(request) -> bool:
    return (
        request.POST.get("_response_format") == "json"
        or request.headers.get("x-requested-with") == "XMLHttpRequest"
        or "application/json" in request.headers.get("accept", "")
    )


def _group_character_item_or_404(group, character_item_id: int):
    """Return a CharacterItem the group GM is allowed to inspect or configure."""
    item = get_object_or_404(
        CharacterItem.objects.select_related(
            "item__item_type", "item", "owner", "group_owner"),
        pk=character_item_id,
    )
    if item.group_owner_id == group.id:
        return item
    if item.owner_id and GameGroupMembership.objects.filter(
        group=group,
        character_id=item.owner_id,
        status=GameGroupMembership.Status.ACTIVE,
    ).exists():
        return item
    if item.owner_id and ItemTransfer.objects.filter(
        item=item,
        sender_id=item.owner_id,
        recipient_group=group,
        transfer_kind=ItemTransfer.TransferKind.GM_EDIT,
        status=ItemTransfer.Status.PENDING,
    ).exists():
        return item
    raise PermissionDenied


def _group_character_item_sheet_partials(request, group, character_item, partial_keys):
    character = getattr(character_item, "owner", None)
    if character is None:
        return []
    if not GameGroupMembership.objects.filter(
        group=group,
        character=character,
        status=GameGroupMembership.Status.ACTIVE,
    ).exists():
        return []
    context = _build_sheet_context_for_request(
        request,
        character,
        read_only=True,
        sl_effect_group_id=group.pk,
    )
    return _render_sheet_partials(request, context, partial_keys)


def _group_action(view):
    """Convert domain errors into user-facing messages without weakening services."""
    def wrapped(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except (GroupError, TransferError) as exc:
            if _request_wants_json(request):
                return JsonResponse(
                    {"ok": False, "error": exc.message},
                    status=exc.status,
                )
            messages.error(request, exc.message)
            group_id = kwargs.get("group_id")
            if request.POST.get("_sl_screen") == "1" and group_id:
                anchor = request.POST.get("_sl_anchor")
                if anchor not in {"sl-charaktere", "sl-inventar", "sl-tabellen"}:
                    anchor = "sl-inventar"
                screen_url = reverse("game_master_screen", args=[group_id])
                edit_table_id = request.POST.get("_edit_table_id")
                if anchor == "sl-tabellen" and str(edit_table_id or "").isdigit():
                    screen_url = f"{screen_url}?edit_table={edit_table_id}"
                return redirect(f"{screen_url}#{anchor}")
            if request.POST.get("_dashboard") == "1":
                return redirect(f"{reverse('dashboard')}#sl-inventar")
            return redirect("game_group_detail", group_id=group_id) if group_id else redirect("dashboard")
    return wrapped


@login_required
@require_POST
@_group_action
def create_game_group(request):
    group = create_group(creator=request.user, name="")
    messages.success(request, "Spielgruppe erstellt.")
    return redirect(f"{reverse('dashboard')}?open_group={group.pk}")


@login_required
@require_POST
@_group_action
def rename_game_group(request, group_id: int):
    group = rename_group(
        group_id=group_id,
        actor=request.user,
        name=request.POST.get("name", ""),
    )
    messages.success(request, "Gruppenname gespeichert.")
    return redirect("game_group_detail", group_id=group.pk)


@login_required
@require_GET
def game_group_detail(request, group_id: int):
    group = get_object_or_404(GameGroup, pk=group_id)
    if not user_can_view_group(request.user, group):
        raise PermissionDenied
    role = active_role_for(request.user, group)
    is_gm = bool(role)
    is_leader = bool(role and role.role == GameGroupRole.Role.LEADER)
    memberships = list(
        group.memberships.filter(status=GameGroupMembership.Status.ACTIVE)
        .select_related("character", "character__owner", "character__race")
        .order_by("character__name")
    )
    context = {
        "group": group,
        "role": role,
        "is_gm": is_gm,
        "is_leader": is_leader,
        "memberships": memberships,
        "roles": group.role_assignments.filter(is_active=True).select_related("user"),
        "invitations": (
            group.invitations.filter(status=GameGroupInvitation.Status.PENDING)
            .select_related("character", "invited_by")
            if is_gm
            else []
        ),
    }
    return render(request, "charsheet/game_group.html", context)


@login_required
@require_GET
def group_character_search(request, group_id: int):
    group = get_object_or_404(GameGroup, pk=group_id)
    require_game_master(request.user, group, write=False)
    query = str(request.GET.get("q") or "").strip()
    if len(query) < 2:
        return JsonResponse({"results": []})
    mode = str(request.GET.get("mode") or "invite").strip()
    characters = Character.objects.filter(
        is_archived=False,
        name__istartswith=query,
    ).select_related("race", "owner")
    if mode == "recipient":
        if request.GET.get("include_outside_group") != "1":
            characters = characters.filter(
                game_group_memberships__group=group,
                game_group_memberships__status=(
                    GameGroupMembership.Status.ACTIVE
                ),
            )
    else:
        active_ids = GameGroupMembership.objects.filter(
            group=group,
            status=GameGroupMembership.Status.ACTIVE,
        ).values("character_id")
        pending_ids = GameGroupInvitation.objects.filter(
            group=group,
            status=GameGroupInvitation.Status.PENDING,
        ).values("character_id")
        characters = characters.exclude(pk__in=active_ids).exclude(pk__in=pending_ids)
    results = [
        {
            "id": character.pk,
            "name": character.name,
            "race": character.race.name,
            "username": character.owner.get_username(),
        }
        for character in characters.order_by("name", "owner__username", "id").distinct()[:20]
    ]
    return JsonResponse({"results": results})


@login_required
@require_GET
def group_character_search(request, group_id: int):
    group = get_object_or_404(GameGroup, pk=group_id)
    require_game_master(request.user, group, write=False)
    query = str(request.GET.get("q") or "").strip()
    if len(query) < 2:
        return JsonResponse({"results": []})
    mode = str(request.GET.get("mode") or "invite").strip()
    characters = Character.objects.filter(
        is_archived=False,
        name__istartswith=query,
    ).select_related("race", "owner")
    if mode == "recipient":
        if request.GET.get("include_outside_group") != "1":
            characters = characters.filter(
                game_group_memberships__group=group,
                game_group_memberships__status=(
                    GameGroupMembership.Status.ACTIVE
                ),
            )
    else:
        active_ids = GameGroupMembership.objects.filter(
            group=group,
            status=GameGroupMembership.Status.ACTIVE,
        ).values("character_id")
        pending_ids = GameGroupInvitation.objects.filter(
            group=group,
            status=GameGroupInvitation.Status.PENDING,
        ).values("character_id")
        characters = characters.exclude(pk__in=active_ids).exclude(pk__in=pending_ids)
    results = [
        {
            "id": character.pk,
            "name": character.name,
            "race": character.race.name,
            "username": character.owner.get_username(),
        }
        for character in characters.order_by("name", "owner__username", "id").distinct()[:20]
    ]
    return JsonResponse({"results": results})


@login_required
@require_POST
@_group_action
def invite_group_character(request, group_id: int):
    character = get_object_or_404(Character, pk=request.POST.get("character_id"))
    create_invitation(
        group_id=group_id,
        actor=request.user,
        character=character,
        message=request.POST.get("message", ""),
    )
    messages.success(request, "Einladung versendet.")
    return redirect(f"{reverse('game_group_detail', args=[group_id])}?dashboard_refresh=quiet")


@login_required
@require_POST
@_group_action
def accept_group_invitation(request, invitation_id: int):
    accept_invitation(invitation_id=invitation_id, user=request.user)
    messages.success(request, "Einladung angenommen.")
    return redirect("dashboard")


@login_required
@require_POST
@_group_action
def decline_group_invitation(request, invitation_id: int):
    decline_invitation(invitation_id=invitation_id, user=request.user)
    messages.success(request, "Einladung abgelehnt.")
    return redirect("dashboard")


@login_required
@require_POST
@_group_action
def withdraw_group_invitation(request, group_id: int, invitation_id: int):
    withdraw_invitation(invitation_id=invitation_id, actor=request.user)
    messages.success(request, "Einladung zurückgezogen.")
    return redirect(f"{reverse('game_group_detail', args=[group_id])}?dashboard_refresh=quiet")


@login_required
@require_POST
@_group_action
def leave_game_group(request, group_id: int, membership_id: int):
    end_membership(membership_id=membership_id, owner=request.user)
    messages.success(request, "Gruppe verlassen.")
    group = get_object_or_404(GameGroup, pk=group_id)
    if user_can_view_group(request.user, group):
        return redirect(f"{reverse('game_group_detail', args=[group_id])}?dashboard_refresh=quiet")
    return redirect("dashboard")


@login_required
@require_POST
@_group_action
def remove_group_member(request, group_id: int, membership_id: int):
    end_membership(membership_id=membership_id, actor=request.user)
    messages.success(request, "Mitglied entfernt.")
    return redirect(f"{reverse('game_group_detail', args=[group_id])}?dashboard_refresh=quiet")


@login_required
@require_POST
@_group_action
def add_group_gm(request, group_id: int):
    user = get_object_or_404(get_user_model(), username=request.POST.get("username", "").strip())
    add_game_master(group_id=group_id, actor=request.user, user=user)
    messages.success(request, "SL-Rolle vergeben.")
    return redirect("game_group_detail", group_id=group_id)


@login_required
@require_POST
@_group_action
def revoke_group_gm(request, group_id: int, user_id: int):
    user = get_object_or_404(get_user_model(), pk=user_id)
    revoke_game_master(group_id=group_id, actor=request.user, user=user)
    messages.success(request, "SL-Rolle entzogen.")
    return redirect("game_group_detail", group_id=group_id)


@login_required
@require_POST
@_group_action
def transfer_group_leader(request, group_id: int, user_id: int):
    user = get_object_or_404(get_user_model(), pk=user_id)
    transfer_leadership(group_id=group_id, actor=request.user, new_leader=user)
    messages.success(request, "Gruppenleitung übertragen.")
    return redirect("game_group_detail", group_id=group_id)


@login_required
@require_POST
@_group_action
def archive_game_group(request, group_id: int):
    archive_group(group_id=group_id, actor=request.user)
    messages.success(request, "Spielgruppe archiviert.")
    return redirect("game_group_detail", group_id=group_id)


@login_required
@require_POST
@_group_action
def reactivate_game_group(request, group_id: int):
    reactivate_group(group_id=group_id, actor=request.user)
    messages.success(request, "Spielgruppe reaktiviert.")
    return redirect("game_group_detail", group_id=group_id)


@login_required
@require_POST
@_group_action
def delete_game_group(request, group_id: int):
    name = delete_group(group_id=group_id, actor=request.user)
    messages.success(request, f"Spielgruppe {name} wurde gelöscht.")
    return redirect("dashboard")


@login_required
@require_GET
def game_master_screen(request, group_id: int):
    group = get_object_or_404(GameGroup, pk=group_id)
    require_game_master(request.user, group)
    roster = []
    memberships = (
        group.memberships.filter(
            status=GameGroupMembership.Status.ACTIVE,
            character__is_archived=False,
        )
        .select_related("character", "character__race")
        .order_by(
            F("screen_position").asc(nulls_last=True),
            "character__name",
            "id",
        )
    )
    for membership in memberships:
        character = membership.character
        runtime_attribute_adjustments = _temporary_attribute_adjustments(request, character.pk)
        engine = character.get_engine(
            refresh=True,
            runtime_attribute_adjustments=runtime_attribute_adjustments,
        )
        thresholds = engine.wound_thresholds()
        max_lp = max(thresholds, default=0)
        stun_damage = max(0, int(character.current_stun_damage or 0))
        lethal_damage = max(0, int(character.current_lethal_damage or 0))
        displayed_stun_damage = min(stun_damage, max_lp)
        displayed_lethal_damage = min(lethal_damage, max(0, max_lp - displayed_stun_damage))
        from charsheet.engine.vampire_engine import VampireRules

        character_vampire = VampireRules(character)
        character_is_vampire = character_vampire.is_vampire()
        character_blood = character_vampire.resource_state() if character_is_vampire else None
        max_kp = character_blood.maximum if character_blood else max(0, int(engine.calculate_arcane_power()))
        current_kp = (
            character_blood.total
            if character_blood
            else min(max_kp, max(0, int(character.current_arcane_power or 0)))
        )
        initiative_with_load = engine.calculate_initiative()
        load_penalty = engine.load_penalty() + engine.carry_penalty("load")
        initiative = initiative_with_load - load_penalty
        wound_stage, _wound_stage_penalty = engine.current_wound_stage()
        wound_penalty = engine.current_wound_penalty()
        is_dead = wound_stage == "Tod"
        is_incapacitated = engine.is_wound_incapacitated(wound_stage)
        attributes = engine.attributes()
        subtitle = character.race.name
        if character_is_vampire:
            subtitle += f" · Vampir · Alter {character_vampire.age_cycle()}"
        if wound_stage != "-":
            subtitle += f" · {wound_stage}"
            if format_modifier(wound_penalty) != "0":
                subtitle += f" ({format_modifier(wound_penalty)})"
        roster.append(
            {
                "card_kind": "character",
                "card_id": f"character:{membership.id}",
                "screen_position": membership.screen_position,
                "screen_is_collapsed": membership.screen_is_collapsed,
                "screen_state_url": reverse(
                    "set_group_membership_screen_state",
                    args=[group.id, membership.id],
                ),
                "kind_label": "Charakter",
                "name": character.name,
                "subtitle": subtitle,
                "image": character.char_picture,
                "fallback_letter": character.name[:1],
                "potential_label": "Pot",
                "resource_label": "BP" if character_is_vampire else "KP",
                "show_arcane": True,
                "footer_label": "Vollständigen Bogen öffnen",
                "detail_url": reverse(
                    "game_master_character_sheet",
                    args=[group.id, character.id],
                ),
                "membership": membership,
                "character": character,
                "attributes": {
                    key: {
                        "value": value,
                        "modifier": format_modifier(engine.attribute_modifier(key)),
                        "runtime_adjustment": int(runtime_attribute_adjustments.get(key, 0)),
                    }
                    for key, value in attributes.items()
                },
                "vw": engine.vw(),
                "gw": engine.gw(),
                "sr": engine.sr(),
                "potential": character_blood.potential if character_blood else engine.calculate_potential(),
                "total_armor": engine.get_grs(),
                "initiative": initiative,
                "initiative_with_load": initiative_with_load,
                "initiative_display": format_modifier(initiative),
                "initiative_with_load_display": format_modifier(
                    initiative_with_load
                ),
                "load_penalty": load_penalty,
                "wound_stage": wound_stage,
                "wound_penalty_display": format_modifier(wound_penalty),
                "is_incapacitated": is_incapacitated,
                "is_dead": is_dead,
                "current_kp": current_kp,
                "max_kp": max_kp,
                "max_lp": max_lp,
                "current_lp": max(0, max_lp - stun_damage - lethal_damage),
                "stun_damage": stun_damage,
                "lethal_damage": lethal_damage,
                "aggravated_damage": int(character.current_aggravated_damage or 0),
                "is_vampire": character_is_vampire,
                "intelligent_blood": character_blood.intelligent if character_blood else 0,
                "animal_blood": character_blood.animal if character_blood else 0,
                "intelligent_blood_percent": (
                    f"{character_blood.intelligent / character_blood.maximum * 100:.4f}"
                    if character_blood and character_blood.maximum
                    else "0"
                ),
                "animal_blood_percent": (
                    f"{character_blood.animal / character_blood.maximum * 100:.4f}"
                    if character_blood and character_blood.maximum
                    else "0"
                ),
                "vampire_warnings": character_vampire.warnings(),
                "stun_damage_percent": f"{displayed_stun_damage / max_lp * 100:.4f}" if max_lp else "0",
                "lethal_damage_percent": f"{displayed_lethal_damage / max_lp * 100:.4f}" if max_lp else "0",
                "runtime_attribute_adjustments": runtime_attribute_adjustments,
            }
        )
    creature_cards = list(
        group.screen_creatures.select_related(
            "creature",
            "creature__creature_type",
            "creature__quality",
            "character_creature",
            "character_creature__owner",
            "character_creature__creature",
            "character_creature__creature__creature_type",
            "character_creature__quality",
            "character_creature__source_binding",
        ).prefetch_related(
            "creature__attributes__attribute",
        )
    )
    for creature_card in creature_cards:
        creature = creature_card.creature
        character_creature = creature_card.character_creature
        creature_source = character_creature or creature
        engine = creature_card.get_engine()
        from charsheet.engine.vampire_engine import VampireRules

        vampire_rules = VampireRules(creature_card)
        is_vampire = vampire_rules.is_vampire()
        vampire_resource = vampire_rules.resource_state() if is_vampire else None
        base_creature = engine.creature
        wound_rows = engine.wound_rows()
        max_lp = wound_rows[-1]["threshold"] if wound_rows else 0
        stun_damage = max(0, int(creature_card.current_stun_damage or 0))
        lethal_damage = max(0, int(creature_card.current_lethal_damage or 0))
        current_damage = stun_damage + lethal_damage
        displayed_stun_damage = min(stun_damage, max_lp)
        displayed_lethal_damage = min(
            lethal_damage,
            max(0, max_lp - displayed_stun_damage),
        )
        wound_stage = "-"
        wound_penalty = 0
        for wound_row in wound_rows:
            if current_damage < int(wound_row["threshold"]):
                break
            wound_stage = wound_row["label"]
            wound_penalty = int(wound_row["penalty"])
        if max_lp and current_damage > max_lp:
            if is_vampire:
                wound_stage = VAMPIRE_STATE_UI_LABELS.get(creature_card.vampire_state, creature_card.vampire_state)
            else:
                wound_stage = "Tod"
                wound_penalty = 0
        is_dead = wound_stage == "Tod"
        is_incapacitated = engine.is_wound_incapacitated(wound_stage)
        creature_attributes = {}
        for attribute in engine.attribute_rows():
            modifier = attribute["value"]
            creature_attributes[attribute["label"]] = {
                "value": "-" if modifier is None else int(modifier) + 5,
                "modifier": attribute["display"],
            }
        subtitle_parts = []
        if character_creature:
            subtitle_parts.append(character_creature.owner.name)
        if wound_stage != "-":
            wound_status = wound_stage
            if format_modifier(wound_penalty) != "0":
                wound_status += f" ({format_modifier(wound_penalty)})"
            subtitle_parts.append(wound_status)
        subtitle = " · ".join(subtitle_parts)
        movement = engine.movement_display()
        movement_values = [
            movement.get(key)
            for key in ("combat", "march", "sprint")
            if movement.get(key) not in (None, "")
        ]
        creature_kp = (
            vampire_resource.maximum
            if vampire_resource
            else engine.bp()
            if engine.creature.has_bp
            else engine.kp()
        )
        creature_potential = (
            vampire_resource.potential
            if vampire_resource
            else VampireRules(engine.source).potential()
            if engine.creature.has_bp
            else engine.potential()
        )
        has_creature_kp = creature_kp is not None
        creature_kp_max = max(0, int(creature_kp or 0))
        creature_current_kp = (
            vampire_resource.intelligent
            if vampire_resource
            else creature_kp_max
            if creature_card.current_kp is None
            else max(0, min(creature_kp_max, int(creature_card.current_kp)))
        )
        roster.append(
            {
                "card_kind": "creature",
                "card_id": f"creature:{creature_card.id}",
                "screen_position": creature_card.screen_position,
                "screen_is_collapsed": creature_card.screen_is_collapsed,
                "screen_state_url": reverse(
                    "set_group_creature_screen_state",
                    args=[group.id, creature_card.id],
                ),
                "kind_label": (
                    "Kraftbestie"
                    if getattr(engine.creature, "_kraftbestie", False)
                    else character_creature.source_binding.choice_label
                    if character_creature
                    and character_creature.source_binding
                    and character_creature.source_binding.choice_label
                    else "Kreatur"
                ),
                "name": creature_card.display_name,
                "subtitle": subtitle,
                "image": creature_source.image,
                "fallback_letter": creature_card.display_name[:1],
                "can_rename_creature": character_creature is None,
                "rename_creature_url": reverse(
                    "rename_group_creature",
                    args=[group.id, creature_card.id],
                ),
                "potential_label": "Pot" if has_creature_kp else "GK",
                "show_arcane": has_creature_kp,
                "resource_label": "BP" if is_vampire or engine.creature.has_bp else "KP",
                "secondary_status_label": "Bewegung",
                "secondary_status_value": " / ".join(movement_values) or "–",
                "creature_damage_rows": (
                    ("B", stun_damage),
                    ("T", lethal_damage),
                    *((("S", int(creature_card.current_aggravated_damage or 0)),) if is_vampire else ()),
                ),
                "footer_label": (
                    base_creature.organization.strip()
                    or f"Kreatur · {character_creature.quality.name if character_creature else base_creature.quality.name}"
                ),
                "detail_url": "",
                "group_creature": creature_card,
                "creature": creature,
                "character_creature": character_creature,
                "attributes": creature_attributes,
                "vw": engine.vw(),
                "gw": engine.gw(),
                "sr": engine.sr(),
                "potential": creature_potential if has_creature_kp else engine.size_class(),
                "total_armor": engine.armor_totals().total_rs,
                "initiative": engine.initiative(),
                "initiative_with_load": engine.initiative(),
                "initiative_display": format_modifier(engine.initiative()),
                "initiative_with_load_display": format_modifier(engine.initiative()),
                "load_penalty": 0,
                "wound_stage": wound_stage,
                "wound_penalty_display": format_modifier(wound_penalty),
                "is_incapacitated": is_incapacitated,
                "is_dead": is_dead,
                "current_kp": creature_current_kp,
                "max_kp": creature_kp_max,
                "is_vampire": is_vampire,
                "vampire_state": VAMPIRE_STATE_UI_LABELS.get(creature_card.vampire_state, creature_card.vampire_state) if is_vampire else "",
                "animal_blood": vampire_resource.animal if vampire_resource else 0,
                "vampire_age_cycle": vampire_rules.age_cycle() if is_vampire else 0,
                "vampire_traits": (
                    [
                        {
                            "name": entry.trait.name,
                            "rank": entry.rank,
                            "type": entry.trait.get_trait_type_display(),
                        }
                        for entry in vampire_rules.effective_traits(include_weaknesses=True)
                    ] + [
                        {"name": entry.power.name, "rank": 1, "type": "Power"}
                        for entry in vampire_rules.effective_powers()
                    ]
                    if is_vampire
                    else []
                ),
                "vampire_warnings": vampire_rules.warnings(),
                "max_lp": max_lp,
                "current_lp": max(0, max_lp - current_damage),
                "stun_damage": stun_damage,
                "lethal_damage": lethal_damage,
                "stun_damage_percent": (
                    f"{displayed_stun_damage / max_lp * 100:.4f}"
                    if max_lp
                    else "0"
                ),
                "lethal_damage_percent": (
                    f"{displayed_lethal_damage / max_lp * 100:.4f}"
                    if max_lp
                    else "0"
                ),
            }
        )
    roster.sort(
        key=lambda row: (
            row["screen_position"] is None,
            row["screen_position"] if row["screen_position"] is not None else 0,
            row["name"].casefold(),
            row["card_id"],
        )
    )
    inventory_items = list(
        CharacterItem.objects.filter(group_owner=group)
        .select_related(
            "item_type_override",
            "item",
            "quality",
            "item__armorstats",
            "item__shieldstats",
        )
        .prefetch_related(
            "runes",
            "item_runes",
            "rune_specs",
            "item__weapon_stats",
            "item__weapon_stats__weapon_type",
            "item__weapon_stats__damage_source",
        )
        .order_by("item__name", "id")
    )
    shared_edit_transfers = list(
        ItemTransfer.objects.filter(
            recipient_group=group,
            transfer_kind=ItemTransfer.TransferKind.GM_EDIT,
            status=ItemTransfer.Status.PENDING,
            item__owner__is_archived=False,
            item__owner__game_group_memberships__group=group,
            item__owner__game_group_memberships__status=GameGroupMembership.Status.ACTIVE,
        )
        .select_related(
            "item__owner",
            "item__item_type_override",
            "item__item",
            "item__quality",
            "item__item__armorstats",
            "item__item__shieldstats",
        )
        .prefetch_related(
            "item__runes",
            "item__item_runes",
            "item__rune_specs",
            "item__item__weapon_stats",
            "item__item__weapon_stats__weapon_type",
            "item__item__weapon_stats__damage_source",
        )
    )
    known_item_ids = {row.id for row in inventory_items}
    for edit_transfer in shared_edit_transfers:
        if (
            not edit_transfer.item_id
            or edit_transfer.item_id in known_item_ids
            or edit_transfer.sender_id != edit_transfer.item.owner_id
        ):
            continue
        edit_transfer.item.sl_edit_access = True
        edit_transfer.item.sl_edit_owner_name = edit_transfer.item.owner.name
        edit_transfer.item.sl_edit_transfer_id = edit_transfer.id
        inventory_items.append(edit_transfer.item)
        known_item_ids.add(edit_transfer.item_id)
    for inventory_item in inventory_items:
        item = inventory_item.effective_item
        weapon = getattr(item, "weaponstats", None)
        armor = getattr(item, "armorstats", None)
        shield = getattr(item, "shieldstats", None)
        inventory_item.base_values = {
            "price": item.price,
            "weight": item.weight,
            "size_class": item.get_size_class_display(),
            "weapon_type": getattr(getattr(weapon, "weapon_type", None), "name", "Nicht festgelegt"),
            "weapon_damage_source": getattr(getattr(weapon, "damage_source", None), "name", "Nicht festgelegt"),
            "weapon_maneuver_attribute": weapon.get_maneuver_attribute_mode_display() if weapon else "Nicht festgelegt",
            "weapon_wield_mode": weapon.get_wield_mode_display() if weapon else "Nicht festgelegt",
            "weapon_damage_dice_amount": getattr(weapon, "damage_dice_amount", ""),
            "weapon_damage_dice_faces": getattr(weapon, "damage_dice_faces", ""),
            "weapon_damage_flat_bonus": getattr(weapon, "damage_flat_bonus", ""),
            "weapon_damage_flat_operator": (
                weapon.get_damage_flat_operator_display() if weapon else "Kein Operator"
            ),
            "weapon_damage_type": weapon.get_damage_type_display() if weapon else "Nicht festgelegt",
            "weapon_min_st": getattr(weapon, "min_st", ""),
            "weapon_h2_dice_amount": getattr(weapon, "h2_dice_amount", "") or "Nicht festgelegt",
            "weapon_h2_dice_faces": getattr(weapon, "h2_dice_faces", "") or "Nicht festgelegt",
            "weapon_h2_flat_bonus": getattr(weapon, "h2_flat_bonus", "") if weapon else "",
            "weapon_h2_flat_operator": (
                weapon.get_h2_flat_operator_display() if weapon else "Kein Operator"
            ),
            "weapon_h2_damage_type": weapon.get_h2_damage_type_display() if weapon else "Nicht festgelegt",
            "armor_rs_total": getattr(armor, "rs_total", ""),
            "armor_encumbrance": getattr(armor, "encumbrance", ""),
            "armor_min_st": getattr(armor, "min_st", ""),
            "shield_rs": getattr(shield, "rs", ""),
            "shield_encumbrance": getattr(shield, "encumbrance", ""),
            "shield_min_st": getattr(shield, "min_st", ""),
            "invested_cp": item.invested_cp or "",
            "invested_cp_steps": item.invested_cp_steps or "",
        }
    modifier_payloads_by_item = _load_character_item_modifier_payloads(
        inventory_items,
        include_unidentified=True,
    )
    editor_modifier_payloads_by_item = _load_character_item_modifier_payloads(
        inventory_items,
        include_unidentified=True,
        include_inactive=True,
        include_base_with_standalone=True,
    )
    for inventory_item in inventory_items:
        _visible_summary, magic_payloads = _merge_magic_effect_payloads(
            effect_summary=inventory_item.magic_effect_summary or "",
            modifier_payloads=modifier_payloads_by_item.get(inventory_item.id, []),
        )
        (
            _editor_visible_summary,
            editor_magic_payloads,
        ) = _merge_magic_effect_payloads(
            effect_summary=inventory_item.magic_effect_summary or "",
            modifier_payloads=editor_modifier_payloads_by_item.get(
                inventory_item.id,
                [],
            ),
        )
        item = inventory_item.effective_item
        engine = ItemEngine(inventory_item)
        workshop_values = {
            "homebrew": inventory_item.effective_homebrew,
            "is_ranged_weapon": engine._get_ranged_weapon_stats() is not None,
            "name": inventory_item.effective_name,
            "price": engine.get_base_price(),
            "weight": str(engine._get_override_value(
                "weight_override", item.weight,
            )),
            "size_class": engine.get_size_class(),
            "base_values_are_size_adjusted": engine._get_override_value(
                "base_values_are_size_adjusted_override",
                item.base_values_are_size_adjusted,
            ),
            "invested_cp": (
                inventory_item.invested_cp or item.invested_cp or ""
            ),
            "invested_cp_steps": item.invested_cp_steps or "",
            "not_buyable": item.not_buyable,
            "not_sellable": item.not_sellable,
            "magic_effects_without_equipping": (
                inventory_item.magic_effects_without_equipping
            ),
            "rune_effects_without_equipping": (
                inventory_item.rune_effects_without_equipping
            ),
            "amount": inventory_item.amount,
        }
        for prefix, stats in (
            ("weapon", engine._get_weapon_stats()),
            ("armor", getattr(item, "armorstats", None)),
            ("shield", getattr(item, "shieldstats", None)),
        ):
            if stats is None:
                continue
            for field in stats._meta.concrete_fields:
                if field.name in {"id", "item"}:
                    continue
                name = (
                    "maneuver_attribute"
                    if field.name == "maneuver_attribute_mode" else field.name
                )
                override = f"{prefix}_{name}_override"
                if hasattr(inventory_item, override):
                    value = engine._get_override_value(
                        override, getattr(stats, field.name),
                    )
                    if field.is_relation:
                        value = getattr(
                            value,
                            "slug" if field.name == "weapon_type" else "pk",
                            "",
                        )
                    workshop_values[f"{prefix}_{name}"] = value
        from charsheet.own_inventory import inventory_settings_payload

        workshop_values.update(inventory_settings_payload(inventory_item))
        inventory_item.workshop_values = workshop_values
        inventory_item.workshop_payload_json = json.dumps(workshop_values)
        inventory_item.workshop_rune_specs_json = json.dumps(
            _serialize_character_item_rune_specs(inventory_item)
        )
        inventory_item.workshop_rune_ids = ",".join(
            str(rune.pk) for rune in inventory_item.runes.all()
        )
        inventory_item.magic_modifier_payloads_json = json.dumps(magic_payloads)
        inventory_item.editor_magic_modifier_payloads_json = json.dumps(
            editor_magic_payloads
        )
        inventory_item.sl_player_preview = resolve_character_item_display(
            inventory_item,
            request.user,
            preview_player=True,
        )
        inventory_item.sl_player_item_card = build_character_item_card_context(
            inventory_item,
            request.user,
            preview_player=True,
            include_controls=True,
        )
        inventory_item.sl_disclosure_form_id = f"disclosure-fields-{inventory_item.id}"
        inventory_item.sl_effect_form_id = f"disclosure-effects-{inventory_item.id}"
        disclosures_by_key = {
            disclosure.field_key: disclosure
            for disclosure in CharacterItemDisclosure.objects.filter(character_item=inventory_item)
        }
        inventory_item.sl_disclosure_rows = [
            {
                "field_key": field_key,
                "label": field_key.replace("_", " ").title(),
                "revealed": disclosures_by_key.get(field_key).revealed if field_key in disclosures_by_key else True,
                "alternative_text": disclosures_by_key.get(field_key).alternative_text if field_key in disclosures_by_key else "",
                "alternative_image_url": (
                    disclosures_by_key.get(field_key).alternative_image.url
                    if (
                        field_key in disclosures_by_key
                        and disclosures_by_key.get(field_key).alternative_image
                    )
                    else ""
                ),
            }
            for field_key in DISCLOSURE_FIELD_KEYS
        ]
        item_effects, character_item_effects = relevant_item_effects(inventory_item)
        identifications = {
            ("item", row.item_effect_id): row
            for row in CharacterItemEffectIdentification.objects.filter(
                character_item=inventory_item,
                item_effect_id__isnull=False,
            )
        }
        identifications.update(
            {
                ("character_item", row.character_item_effect_id): row
                for row in CharacterItemEffectIdentification.objects.filter(
                    character_item=inventory_item,
                    character_item_effect_id__isnull=False,
                )
            }
        )
        identification_initialized = item_identification_initialized(inventory_item)
        inventory_item.sl_effect_identification_rows = [
            {
                "source": "item",
                "effect_id": effect.id,
                "label": str(effect.notes or effect.rules_text or effect),
                "identified": (
                    identifications[("item", effect.id)].identified
                    if ("item", effect.id) in identifications
                    else not identification_initialized
                ),
                "alternative_text": identifications[("item", effect.id)].alternative_text if ("item", effect.id) in identifications else "",
            }
            for effect in item_effects
        ] + [
            {
                "source": "character_item",
                "effect_id": effect.id,
                "label": str(effect.notes or effect.rules_text or effect),
                "identified": (
                    identifications[("character_item", effect.id)].identified
                    if ("character_item", effect.id) in identifications
                    else not identification_initialized
                ),
                "alternative_text": identifications[("character_item", effect.id)].alternative_text if ("character_item", effect.id) in identifications else "",
            }
            for effect in character_item_effects
        ]
        disclosure_by_key = {
            row["field_key"]: row
            for row in inventory_item.sl_disclosure_rows
        }
        for card_row in inventory_item.sl_player_item_card.get("detail_rows", []):
            field_key = card_row.get("field_key")
            if field_key:
                card_row["disclosure"] = disclosure_by_key.get(field_key)
        card_effect_rows = inventory_item.sl_player_item_card.get("effect_rows", [])
        for index, control_row in enumerate(inventory_item.sl_effect_identification_rows):
            if index < len(card_effect_rows):
                card_effect_rows[index]["control"] = control_row
        inventory_item.sl_player_item_card.update(
            {
                "controls": True,
                "disclosure_rows": inventory_item.sl_disclosure_rows,
                "field_controls": disclosure_by_key,
                "effect_identification_rows": inventory_item.sl_effect_identification_rows,
            }
        )
    pending_transfers = list(
        ItemTransfer.objects.filter(
            sender_group=group,
            status=ItemTransfer.Status.PENDING,
        )
        .select_related("recipient", "item__item")
        .order_by("-created_at")
    )
    pending_transfer_by_item_id = {
        transfer.item_id: transfer
        for transfer in pending_transfers
        if transfer.item_id
    }
    for inventory_item in inventory_items:
        inventory_item.sl_pending_transfer = pending_transfer_by_item_id.get(
            inventory_item.id
        )
    screen_state_signature = "|".join(
        [
            ",".join(str(transfer.id) for transfer in pending_transfers),
            ";".join(
                f"{row['character'].id}:{row['character'].current_stun_damage}:"
                f"{row['character'].current_lethal_damage}:"
                f"{row['character'].current_arcane_power}:"
                f"{row['character'].vampire_intelligent_blood}:"
                f"{row['character'].vampire_animal_blood}:"
                f"{row['load_penalty']}:{row['total_armor']}:"
                f"{int(row['character'].carry_load_enabled)}:"
                + ",".join(
                    f"{key}={value}"
                    for key, value in sorted(row["runtime_attribute_adjustments"].items())
                )
                for row in roster
                if row["card_kind"] == "character"
            ),
        ]
    )
    catalog_items = list(Item.objects.filter(catalog_group=group).order_by("name"))
    catalog_effects = (
        ItemSemanticEffect.objects.filter(item__in=catalog_items)
        .prefetch_related("condition_races", "condition_schools")
        .order_by("item_id", "sort_order", "id")
    )
    catalog_payloads_by_item: dict[int, list[dict[str, object]]] = {
        item.id: []
        for item in catalog_items
    }
    for effect in catalog_effects:
        catalog_payloads_by_item.setdefault(effect.item_id, []).append(
            _serialize_item_semantic_effect_payload(effect, invested_cp=effect.item.invested_cp)
        )
    for catalog_item in catalog_items:
        catalog_item.magic_modifier_payloads_json = json.dumps(
            catalog_payloads_by_item.get(catalog_item.id, [])
        )
    inventory_row = {
        "group": group,
        "memberships": list(memberships),
        "inventory_items": inventory_items,
        "catalog_items": catalog_items,
        "pending_transfers": pending_transfers,
        "screen_state_signature": screen_state_signature,
    }
    all_data_tables = list(
        GameGroupTable.objects.filter(
            _accessible_table_filter(request.user)
        ).select_related(
            "creator",
            "group",
        ).prefetch_related(
            "columns",
            "rows__cells",
        )
    )
    data_tables = [
        data_table
        for data_table in all_data_tables
        if data_table.is_visible
    ]
    hidden_data_tables = sorted(
        (
            data_table
            for data_table in all_data_tables
            if (
                not data_table.is_visible
                and data_table.creator_id == request.user.id
            )
        ),
        key=lambda data_table: (data_table.title.casefold(), data_table.id),
    )
    has_stacked_tables = any(
        data_table.is_stacked
        and not data_table.is_detached
        for data_table in data_tables
    )
    for data_table in data_tables:
        _prepare_data_table_for_render(data_table)
    try:
        editing_table_id = int(request.GET.get("edit_table") or 0)
    except (TypeError, ValueError):
        editing_table_id = 0
    character_creature_options = (
        CharacterCreature.objects.filter(
            owner_id__in=[membership.character_id for membership in memberships],
            active=True,
        )
        .exclude(
            Q(creature__isnull=True)
            & Q(source_selection_completed=False)
        )
        .select_related(
            "owner",
            "creature",
            "creature__creature_type",
            "quality",
            "source_binding",
        )
        .order_by(
            "owner__name",
            "name_override",
            "creature__name",
            "id",
        )
    )
    return render(
        request,
        "charsheet/game_master_screen.html",
        {
            "group": group,
            "roster": roster,
            "character_count": len(memberships),
            "creature_count": len(creature_cards),
            "creature_options": (
                Creature.objects.select_related("quality", "creature_type")
                .order_by("name")
            ),
            "character_creature_options": character_creature_options,
            "has_collapsed_roster": any(row["screen_is_collapsed"] for row in roster),
            "data_tables": data_tables,
            "has_stacked_tables": has_stacked_tables,
            "hidden_data_tables": hidden_data_tables,
            "hidden_screen_item_count": (
                len(hidden_data_tables)
                + (0 if group.screen_note_is_visible else 1)
            ),
            "editing_table_id": editing_table_id,
            "sl_inventory_groups": [inventory_row],
            "group_inventory_global_items": Item.objects.filter(
                catalog_group__isnull=True
            ).order_by("name"),
            "group_inventory_qualities": Quality.objects.all(),
            "group_inventory_item_types": Item.type_choices(active_only=True),
            "group_inventory_size_classes": GK_CHOICES,
            "group_inventory_size_class_options": [
                {
                    "value": value,
                    "display_label": label,
                }
                for value, label in GK_CHOICES
            ],
            "group_inventory_damage_types": DAMAGE_TYPE_CHOICES,
            "group_inventory_maneuver_attributes": WEAPON_MANEUVER_ATTRIBUTE_CHOICES,
            "group_inventory_damage_sources": DamageSource.objects.order_by("name"),
            "group_inventory_weapon_types": WeaponType.objects.order_by("sort_order", "name"),
            "group_inventory_weapon_skills": Skill.objects.select_related("category").order_by("name"),
            "shop_quality_choices": [
                {"value": quality.code, "label": quality.name,
                 "color": quality.hex_color}
                for quality in Quality.objects.all()
            ],
            "shop_weapon_type_choices": [
                ("", "Nicht festgelegt"),
                *WeaponType.objects.order_by("sort_order", "name").values_list(
                    "slug", "name",
                ),
            ],
            "rune_retrofit_choices": [
                {
                    "id": rune.pk, "name": rune.name,
                    "description": _rune_inline_description(rune),
                    "image": _rune_image_url(rune),
                    "has_specialization": rune.has_specialization,
                    "specialization_label": (
                        rune.specialization_label or "Bezeichnung"
                    ),
                    "allow_multiple": rune.allow_multiple,
                    "allowed_item_types": rune.allowed_item_types,
                    "is_level_scaled": rune.is_level_scaled,
                }
                for rune in Rune.objects.order_by("name")
            ],
            "group_inventory_runes": Rune.objects.order_by("name"),
            "group_inventory_effect_kinds": [
                ("trait", "Trait vergeben / erhöhen"),
                ("text", "Nur Beschreibung"),
                ("counter", "Zähler"),
                ("school_level", "Erlernte Schulstufen"),
                ("school_level_grant", "Schulstufen"),
                ("bonus_spell", "Zusatzzauber"),
                ("spell_focus", "Fokus"),
                ("rule_flag", "Regel aktivieren"),
                ("attribute", "Attribut"),
                ("stat", "Abgeleiteter Wert"),
                ("combat", "Kampf / Waffe"),
                ("wound_stage", "Wundstufe einfügen"),
                ("wound_penalty_mod", "Wundabzüge"),
                *RELOAD_TIME_CHOICES,
                ("artefact_rank", "Artefaktrang"),
                ("cp_budget", "CP"),
                ("additional_arcane_power", "Zusätzlicher KP-Vorrat"),
                ("skill", "Einzelne Fertigkeit"),
                ("category", "Fertigkeitskategorie"),
                ("weapon_maneuver", "Bonus/Malus auf Manöver"),
                ("weapon_damage", "Bonus/Malus auf Schaden"),
                ("weapon_damage_dice", "Zusätzliche Schadenswürfel"),
                (WEAPON_MANEUVER_DAMAGE, "Bonus/Malus auf Manöver und Schaden"),
                (WEAPON_MASTERY_BONUS, WEAPON_MASTERY_EFFECT_DESCRIPTION),
                ("movement", "Bewegung"),
                ("specialization", "Spezialisierung"),
            ],
            "group_inventory_effect_attributes": ATTRIBUTE_CODE_CHOICES,
            "group_inventory_effect_stats": STAT_SLUG_CHOICES,
            "group_inventory_effect_movements": GROUP_INVENTORY_MOVEMENT_TARGET_CHOICES,
            "group_inventory_effect_rules": RULE_FLAG_CHOICES,
            "group_inventory_effect_items": Item.objects.filter(
                Q(catalog_group__isnull=True) | Q(catalog_group=group)
            ).order_by("name"),
            "group_inventory_skill_categories": SkillCategory.objects.order_by("name"),
            "group_inventory_specializations": Specialization.objects.order_by("name"),
            "group_inventory_races": Race.objects.order_by("name"),
            "group_inventory_schools": School.objects.order_by("name"),
        },
    )


@login_required
@require_POST
@_group_action
def add_group_creature(request, group_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        is_kraftbestie = request.POST.get("is_kraftbestie", "").lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        creature_reference = str(request.POST.get("creature_ref", "")).strip()
        character_creature = None
        if creature_reference.startswith("character:"):
            try:
                character_creature_id = int(
                    creature_reference.partition(":")[2]
                )
            except (TypeError, ValueError) as exc:
                raise GroupError(
                    "creature_required",
                    "Bitte eine Kreatur auswählen.",
                ) from exc
            character_creature = get_object_or_404(
                CharacterCreature.objects.select_related(
                    "creature",
                    "creature__creature_type",
                ),
                pk=character_creature_id,
                active=True,
                owner__game_group_memberships__group=group,
                owner__game_group_memberships__status=GameGroupMembership.Status.ACTIVE,
                owner__is_archived=False,
            )
            if (
                character_creature.creature_id is None
                and not character_creature.source_selection_completed
            ):
                raise GroupError(
                    "creature_required",
                    "Unvollständige Tierformen können nicht hinzugefügt werden.",
                )
            creature = character_creature.creature
        else:
            raw_creature_id = (
                creature_reference.partition(":")[2]
                if creature_reference.startswith("base:")
                else request.POST.get("creature_id", "")
            )
            try:
                creature_id = int(raw_creature_id)
            except (TypeError, ValueError) as exc:
                raise GroupError(
                    "creature_required",
                    "Bitte eine Kreatur auswählen.",
                ) from exc
            creature = get_object_or_404(
                Creature.objects.select_related("creature_type"),
                pk=creature_id,
            )
        if is_kraftbestie and (
            creature is None
            or getattr(creature.creature_type, "slug", "") != "tier"
        ):
            raise GroupError(
                "invalid_kraftbestie",
                "Nur Kreaturen vom Typ Tier können als Kraftbestie hinzugefügt werden.",
            )
        membership_position = (
            GameGroupMembership.objects.filter(
                group=group,
                status=GameGroupMembership.Status.ACTIVE,
                character__is_archived=False,
            ).aggregate(value=Max("screen_position"))["value"]
        )
        creature_position = group.screen_creatures.aggregate(
            value=Max("screen_position")
        )["value"]
        last_position = max(
            value
            for value in (membership_position, creature_position, -1)
            if value is not None
        )
        source_engine = CreatureEngine(
            character_creature or creature,
            force_kraftbestie=is_kraftbestie,
        )
        creature_kp = source_engine.bp() if source_engine.creature.has_bp else source_engine.kp()
        source_actor = character_creature or creature
        from charsheet.engine.vampire_engine import VampireRules
        from charsheet.models import (
            GameGroupCreatureVampirePower,
            GameGroupCreatureVampireTrait,
            VampirePower,
            VampireTrait,
        )
        from charsheet.models.vampirism import VampireTraitOverrideMode
        from charsheet.constants import VAMPIRE_MODE_ENABLE

        source_vampire = VampireRules(source_actor)
        vampire_enabled = source_vampire.is_vampire()
        vampire_resource = source_vampire.resource_state() if vampire_enabled else None
        creature_card = GameGroupCreature.objects.create(
            group=group,
            creature=creature,
            character_creature=character_creature,
            is_kraftbestie=is_kraftbestie,
            screen_position=last_position + 1,
            current_kp=(
                max(0, int(creature_kp))
                if creature_kp is not None
                else None
            ),
            vampire_mode=VAMPIRE_MODE_ENABLE if vampire_enabled else "inherit",
            vampire_age_cycle=(
                max(
                    1,
                    source_vampire.age_cycle()
                    - int(getattr(source_actor, "vampire_sacrament_age_bonus", 0) or 0),
                )
                if vampire_enabled
                else 1
            ),
            vampire_sacrament_age_bonus=(
                int(getattr(source_actor, "vampire_sacrament_age_bonus", 0) or 0) if vampire_enabled else 0
            ),
            vampire_sacrament_rounds_remaining=(
                int(getattr(source_actor, "vampire_sacrament_rounds_remaining", 0) or 0) if vampire_enabled else 0
            ),
            vampire_intelligent_blood=vampire_resource.intelligent if vampire_resource else 0,
            vampire_animal_blood=vampire_resource.animal if vampire_resource else 0,
            vampire_blood_capacity_override=vampire_resource.maximum if vampire_resource else None,
            vampire_state=getattr(source_actor, "vampire_state", "active"),
            vampire_day_count=int(getattr(source_actor, "vampire_day_count", 0) or 0),
            vampire_last_qualifying_kill_day=getattr(source_actor, "vampire_last_qualifying_kill_day", None),
        )
        if vampire_enabled:
            GameGroupCreatureVampireTrait.objects.bulk_create(
                GameGroupCreatureVampireTrait(
                    creature=creature_card,
                    trait=entry.trait,
                    mode=VampireTraitOverrideMode.ADD,
                )
                for entry in source_vampire.effective_traits(include_weaknesses=False)
            )
            GameGroupCreatureVampirePower.objects.bulk_create(
                GameGroupCreatureVampirePower(
                    creature=creature_card,
                    power=entry.power,
                    mode=VampireTraitOverrideMode.ADD,
                    purchased_without_weakness=entry.purchased_without_weakness,
                    weakness_bought_off=entry.weakness_bought_off,
                )
                for entry in source_vampire.effective_powers()
            )

    return redirect(
        f"{reverse('game_master_screen', args=[group.id])}#sl-charaktere"
    )


@login_required
@require_POST
@_group_action
def rename_group_creature(request, group_id: int, creature_card_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        creature_card = get_object_or_404(
            GameGroupCreature.objects.select_for_update(of=("self",)).select_related(
                "creature",
                "character_creature",
            ),
            pk=creature_card_id,
            group=group,
        )
        if creature_card.character_creature_id:
            raise GroupError(
                "character_creature_name",
                "Der Name dieser Kreatur wird vom Charakter festgelegt.",
            )
        name = str(request.POST.get("name", "")).strip()
        if len(name) > 160:
            raise GroupError(
                "creature_name_too_long",
                "Der Kreaturenname darf höchstens 160 Zeichen lang sein.",
            )
        creature_card.name_override = (
            "" if not name or name == creature_card.default_display_name else name
        )
        creature_card.save(update_fields=["name_override"])

    if _request_wants_json(request):
        return JsonResponse({"ok": True, "name": creature_card.display_name})
    return redirect(
        f"{reverse('game_master_screen', args=[group.id])}#sl-charaktere"
    )


@login_required
@require_POST
@_group_action
def delete_group_creature(request, group_id: int, creature_card_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        creature_card = get_object_or_404(
            GameGroupCreature.objects.select_for_update(),
            pk=creature_card_id,
            group=group,
        )
        creature_card.delete()

    return redirect(
        f"{reverse('game_master_screen', args=[group.id])}#sl-charaktere"
    )


def _group_creature_vital_payload(
    creature_card: GameGroupCreature,
    engine: CreatureEngine,
) -> dict:
    """Return the complete client-side state after a creature damage change."""
    wound_rows = engine.wound_rows()
    max_lp = int(wound_rows[-1]["threshold"]) if wound_rows else 0
    stun_damage = max(0, int(creature_card.current_stun_damage or 0))
    lethal_damage = max(0, int(creature_card.current_lethal_damage or 0))
    current_damage = stun_damage + lethal_damage
    displayed_stun_damage = min(stun_damage, max_lp)
    displayed_lethal_damage = min(
        lethal_damage,
        max(0, max_lp - displayed_stun_damage),
    )
    wound_stage = "-"
    wound_penalty = 0
    for wound_row in wound_rows:
        if current_damage < int(wound_row["threshold"]):
            break
        wound_stage = wound_row["label"]
        wound_penalty = int(wound_row["penalty"])
    if max_lp and current_damage > max_lp:
        wound_stage = "Tod"
        wound_penalty = 0

    subtitle_parts = []
    if creature_card.character_creature_id:
        subtitle_parts.append(creature_card.character_creature.owner.name)
    if wound_stage != "-":
        wound_status = wound_stage
        if format_modifier(wound_penalty) != "0":
            wound_status += f" ({format_modifier(wound_penalty)})"
        subtitle_parts.append(wound_status)

    return {
        "ok": True,
        "kind": "damage",
        "current_lp": max(0, max_lp - current_damage),
        "max_lp": max_lp,
        "stun_damage": stun_damage,
        "lethal_damage": lethal_damage,
        "stun_damage_percent": (
            f"{displayed_stun_damage / max_lp * 100:.4f}"
            if max_lp
            else "0"
        ),
        "lethal_damage_percent": (
            f"{displayed_lethal_damage / max_lp * 100:.4f}"
            if max_lp
            else "0"
        ),
        "subtitle": " · ".join(subtitle_parts),
        "is_dead": wound_stage == "Tod",
        "is_incapacitated": engine.is_wound_incapacitated(wound_stage),
    }


@login_required
@require_POST
@_group_action
def adjust_group_creature_damage(request, group_id: int, creature_card_id: int):
    from charsheet.engine.vampire_engine import VampireRules

    payload = None
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        creature_card = get_object_or_404(
            GameGroupCreature.objects.select_for_update(of=("self",)).select_related(
                "creature",
                "character_creature",
                "character_creature__creature",
                "character_creature__owner",
            ),
            pk=creature_card_id,
            group=group,
        )
        action = request.POST.get("action")
        damage_type = request.POST.get("damage_type")
        try:
            amount = max(1, int(request.POST.get("amount", "1")))
        except (TypeError, ValueError):
            amount = 1
        wound_rows = creature_card.get_engine().wound_rows()
        max_lp = int(wound_rows[-1]["threshold"]) if wound_rows else 0
        if damage_type in {"B", "T", "S"} and action in {"damage", "heal"}:
            creature_card.adjust_damage(
                damage_type="T" if damage_type == "S" else damage_type,
                action=action,
                amount=amount,
                stun_max=max_lp,
                aggravated=damage_type == "S" or request.POST.get("aggravated") == "1",
            )
            creature_card.save(
                update_fields=[
                    "current_stun_damage",
                    "current_lethal_damage",
                    "current_aggravated_damage",
                ]
            )
            if VampireRules(creature_card).is_vampire():
                VampireRules(creature_card).evaluate_life_state()
        payload = _group_creature_vital_payload(
            creature_card,
            creature_card.get_engine(),
        )

    if _request_wants_json(request):
        return JsonResponse(payload)

    return redirect(
        f"{reverse('game_master_screen', args=[group.id])}#sl-charaktere"
    )


@login_required
@require_POST
@_group_action
def adjust_group_creature_kp(request, group_id: int, creature_card_id: int):
    current_kp = 0
    maximum = 0
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        creature_card = get_object_or_404(
            GameGroupCreature.objects.select_for_update(of=("self",)).select_related(
                "creature",
                "character_creature",
                "character_creature__creature",
                "character_creature__owner",
            ),
            pk=creature_card_id,
            group=group,
        )
        from charsheet.engine.vampire_engine import VampireRules

        vampire_rules = VampireRules(creature_card)
        if vampire_rules.is_vampire():
            blood = vampire_rules.resource_state()
            maximum = blood.maximum
            current_kp = blood.intelligent
        else:
            source_engine = creature_card.get_engine()
            maximum = source_engine.bp() if source_engine.creature.has_bp else source_engine.kp()
        if maximum is not None:
            try:
                amount = max(1, int(request.POST.get("amount", "1")))
            except (TypeError, ValueError):
                amount = 1
            if vampire_rules.is_vampire():
                action = str(request.POST.get("action") or "")
                if action == "spend":
                    vampire_rules.spend_intelligent_blood(amount, enforce_potential=False)
                elif action == "restore":
                    vampire_rules.gain_blood(amount, intelligent=True)
                current_kp = vampire_rules.resource_state().intelligent
            else:
                creature_card.adjust_kp(
                    action=str(request.POST.get("action") or ""),
                    amount=amount,
                    maximum=max(0, int(maximum)),
                )
                creature_card.save(update_fields=["current_kp"])
                current_kp = max(0, min(int(maximum), int(creature_card.current_kp or 0)))

    if _request_wants_json(request):
        response_payload = {
            "ok": True,
            "kind": "kp",
            "current_kp": current_kp,
            "max_kp": max(0, int(maximum or 0)),
        }
        if VampireRules(creature_card).is_vampire():
            response_payload["resource_type"] = "blood"
        return JsonResponse(response_payload)

    return redirect(
        f"{reverse('game_master_screen', args=[group.id])}#sl-charaktere"
    )


@login_required
@require_POST
@_group_action
def vampire_group_creature_action(request, group_id: int, creature_card_id: int, action: str):
    """Execute one explicit vampire action on an independent GM-screen card."""
    from charsheet.engine.vampire_engine import VampireRuleError, VampireRules

    def number(name: str, default: int = 0) -> int:
        try:
            return int(request.POST.get(name, default))
        except (TypeError, ValueError):
            return int(default)

    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        card = get_object_or_404(
            GameGroupCreature.objects.select_for_update().select_related(
                "creature", "character_creature", "character_creature__creature"
            ),
            pk=creature_card_id,
            group=group,
        )
        rules = VampireRules(card)
        try:
            if action == "gain-blood":
                rules.gain_blood(number("amount", 1), intelligent=request.POST.get("blood_type") != "animal")
            elif action == "spend-blood":
                rules.spend_intelligent_blood(number("amount", 1), enforce_potential=False)
            elif action == "sunrise":
                rules.sunrise(animal_blood=number("animal_blood"), intelligent_blood=number("intelligent_blood"))
            elif action == "record-kill":
                rules.record_qualifying_kill()
            elif action == "activate-power":
                rules.activate_power(number("trait_id"), blood_amount=number("blood_amount"))
            elif action == "regenerate":
                rules.invest_regeneration(
                    number("blood_amount", 1),
                    hard_to_heal=request.POST.get("hard_to_heal") == "1",
                    wound_grade=number("wound_grade", 1),
                    damage_type=request.POST.get("damage_type", "T"),
                    aggravated=request.POST.get("aggravated") == "1",
                )
            elif action == "resolve-starvation":
                rules.resolve_starvation(
                    damage_type=request.POST.get("damage_type", "T"),
                    wound_grade=number("wound_grade", 1),
                )
            elif action in {"sunlight", "holy-symbol", "aggravated-damage"}:
                rules.apply_damage(number("amount", 1), aggravated=True)
            elif action == "stake":
                rules.stake(net_damage=number("net_damage"), constitution=number("constitution"))
            elif action == "behead":
                rules.behead(confirmed=request.POST.get("confirmed") == "1")
            elif action == "blood-baptism":
                rules.blood_baptism(success=request.POST.get("success") == "1", extra_blood=number("extra_blood"))
            elif action == "blood-sacrament":
                rules.blood_sacrament(number("blood_amount", 1), duration_rounds=(number("duration_rounds") or None))
            elif action == "advance-round":
                rules.advance_round()
            elif action == "blood-ritual":
                rules.blood_ritual(
                    request.POST.getlist("candidate_power_ids"),
                    victim_destroyed=request.POST.get("victim_destroyed") == "1",
                )
            elif action == "set-state":
                state = str(request.POST.get("state") or "")
                valid_states = {choice for choice, _label in card._meta.get_field("vampire_state").choices}
                if state not in valid_states:
                    raise VampireRuleError("Unbekannter Vampirzustand.")
                card.vampire_state = state
                card.save(update_fields=["vampire_state"])
            else:
                raise VampireRuleError("Unbekannte Vampiraktion.")
        except VampireRuleError as exc:
            if _request_wants_json(request):
                return JsonResponse({"ok": False, "error": " ".join(exc.messages)}, status=400)
            messages.error(request, " ".join(exc.messages))
            return redirect(f"{reverse('game_master_screen', args=[group.id])}#sl-charaktere")

    if _request_wants_json(request):
        state = VampireRules(card).resource_state()
        return JsonResponse(
            {
                "ok": True,
                "intelligent_blood": state.intelligent,
                "animal_blood": state.animal,
                "blood_capacity": state.maximum,
                "vampire_state": card.vampire_state,
            }
        )
    return redirect(f"{reverse('game_master_screen', args=[group.id])}#sl-charaktere")


@login_required
@require_POST
def reorder_group_memberships(request, group_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        try:
            require_game_master(request.user, group, write=True)
        except GroupError as exc:
            return JsonResponse(
                {"ok": False, "error": exc.message},
                status=exc.status,
            )
        memberships = list(
            GameGroupMembership.objects.select_for_update()
            .filter(
                group=group,
                status=GameGroupMembership.Status.ACTIVE,
                character__is_archived=False,
            )
            .order_by(
                F("screen_position").asc(nulls_last=True),
                "character__name",
                "id",
            )
        )
        creature_cards = list(
            GameGroupCreature.objects.select_for_update()
            .filter(group=group)
            .order_by(
                F("screen_position").asc(nulls_last=True),
                "id",
            )
        )
        ordered_tokens = request.POST.getlist("ordered_ids")
        if (
            not creature_cards
            and ordered_tokens
            and all(str(token).isdigit() for token in ordered_tokens)
        ):
            ordered_tokens = [
                f"character:{token}"
                for token in ordered_tokens
            ]

        membership_by_token = {
            f"character:{membership.id}": membership
            for membership in memberships
        }
        creature_by_token = {
            f"creature:{creature_card.id}": creature_card
            for creature_card in creature_cards
        }
        expected_tokens = set(membership_by_token) | set(creature_by_token)
        if (
            len(ordered_tokens) != len(expected_tokens)
            or len(ordered_tokens) != len(set(ordered_tokens))
            or set(ordered_tokens) != expected_tokens
        ):
            return JsonResponse(
                {"ok": False, "error": "Die Kartenreihenfolge ist unvollständig."},
                status=400,
            )

        for position, token in enumerate(ordered_tokens):
            if token in membership_by_token:
                membership_by_token[token].screen_position = position
            else:
                creature_by_token[token].screen_position = position
        GameGroupMembership.objects.bulk_update(
            memberships,
            ["screen_position"],
        )
        GameGroupCreature.objects.bulk_update(
            creature_cards,
            ["screen_position"],
        )

    return JsonResponse({"ok": True})


@login_required
@require_POST
def set_group_membership_screen_state(
    request,
    group_id: int,
    membership_id: int,
):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        try:
            require_game_master(request.user, group, write=True)
        except GroupError as exc:
            return JsonResponse(
                {"ok": False, "error": exc.message},
                status=exc.status,
            )
        membership = get_object_or_404(
            GameGroupMembership.objects.select_for_update(),
            pk=membership_id,
            group=group,
            status=GameGroupMembership.Status.ACTIVE,
            character__is_archived=False,
        )
        membership.screen_is_collapsed = (
            request.POST.get("is_collapsed", "").lower()
            in {"1", "true", "yes", "on"}
        )
        membership.save(update_fields=["screen_is_collapsed"])

    return JsonResponse(
        {
            "ok": True,
            "membership_id": membership.id,
            "is_collapsed": membership.screen_is_collapsed,
        }
    )


@login_required
@require_POST
def set_group_creature_screen_state(
    request,
    group_id: int,
    creature_card_id: int,
):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        try:
            require_game_master(request.user, group, write=True)
        except GroupError as exc:
            return JsonResponse(
                {"ok": False, "error": exc.message},
                status=exc.status,
            )
        creature_card = get_object_or_404(
            GameGroupCreature.objects.select_for_update(),
            pk=creature_card_id,
            group=group,
        )
        creature_card.screen_is_collapsed = (
            request.POST.get("is_collapsed", "").lower()
            in {"1", "true", "yes", "on"}
        )
        creature_card.save(update_fields=["screen_is_collapsed"])

    return JsonResponse(
        {
            "ok": True,
            "card_id": f"creature:{creature_card.id}",
            "is_collapsed": creature_card.screen_is_collapsed,
        }
    )


@login_required
@require_POST
def set_group_inventory_screen_state(request, group_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        try:
            require_game_master(request.user, group, write=True)
        except GroupError as exc:
            return JsonResponse(
                {"ok": False, "error": exc.message},
                status=exc.status,
            )
        group.screen_inventory_is_collapsed = (
            request.POST.get("is_collapsed", "").lower()
            in {"1", "true", "yes", "on"}
        )
        group.save(update_fields=["screen_inventory_is_collapsed"])

    return JsonResponse(
        {
            "ok": True,
            "is_collapsed": group.screen_inventory_is_collapsed,
        }
    )


class _GroupNoteHTMLSanitizer(HTMLParser):
    allowed_tags = {
        "b",
        "blockquote",
        "br",
        "div",
        "em",
        "h1",
        "h2",
        "h3",
        "i",
        "li",
        "ol",
        "p",
        "strong",
        "u",
        "ul",
    }
    void_tags = {"br"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        normalized_tag = str(tag or "").lower()
        if normalized_tag in self.allowed_tags:
            self.parts.append(f"<{normalized_tag}>")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        normalized_tag = str(tag or "").lower()
        if (
            normalized_tag in self.allowed_tags
            and normalized_tag not in self.void_tags
        ):
            self.parts.append(f"</{normalized_tag}>")

    def handle_data(self, data):
        self.parts.append(escape(data, quote=False))


def _sanitize_group_note_html(raw_html: str) -> str:
    sanitizer = _GroupNoteHTMLSanitizer()
    sanitizer.feed(str(raw_html or "")[:50000])
    sanitizer.close()
    return "".join(sanitizer.parts)[:50000]


def _table_screen_redirect(group_id: int, *, edit_table_id: int | None = None):
    url = reverse("game_master_screen", args=[group_id])
    if edit_table_id:
        url = f"{url}?edit_table={edit_table_id}"
    return redirect(f"{url}#sl-tabellen")


def _user_is_system_game_master(user) -> bool:
    if not getattr(user, "is_authenticated", False):
        return False
    return GameGroupRole.objects.filter(
        user=user,
        is_active=True,
        role__in=[GameGroupRole.Role.LEADER, GameGroupRole.Role.GM],
    ).exists()


def _accessible_table_filter(user) -> Q:
    access_filter = Q(creator=user)
    if _user_is_system_game_master(user):
        access_filter |= Q(is_shared=True)
    return access_filter


def _require_table_owner(user, data_table: GameGroupTable):
    if data_table.creator_id == getattr(user, "id", None):
        return
    raise PermissionDenied


def _prepare_data_table_for_render(data_table: GameGroupTable):
    data_table.render_columns = list(data_table.columns.all())
    data_table.render_rows = list(data_table.rows.all())
    data_table.has_custom_column_widths = any(
        column.width is not None
        for column in data_table.render_columns
    )
    for column in data_table.render_columns:
        column.render_preview_width = column.width or 140
        column.render_editor_width = max(column.width or 180, 180)
        (
            column.render_heading,
            column.render_heading_title,
        ) = _table_column_heading_parts(column.heading)
    data_table.render_preview_table_width = sum(
        column.render_preview_width
        for column in data_table.render_columns
    )
    data_table.render_editor_table_width = (
        sum(
            column.render_editor_width
            for column in data_table.render_columns
        )
        + 92
    )
    data_table.render_automatic_editor_width = max(
        1,
        data_table.render_editor_table_width + 2,
    )
    data_table.render_automatic_card_width = max(
        1,
        data_table.render_preview_table_width + 2,
    )
    data_table.render_card_width = (
        data_table.window_width or data_table.render_automatic_card_width
    )
    data_table.render_editor_width = (
        data_table.window_width or data_table.render_automatic_editor_width
    )
    occupied_coordinates = set()
    for data_row in data_table.render_rows:
        cells_by_column = {
            cell.column_id: cell
            for cell in data_row.cells.all()
        }
        data_row.render_cells = [
            cells_by_column.get(column.id)
            for column in data_table.render_columns
        ]
    for row_index, data_row in enumerate(data_table.render_rows):
        data_row.render_display_cells = []
        for column_index, cell in enumerate(data_row.render_cells):
            if cell is None:
                continue
            cell.render_row_index = row_index
            cell.render_column_index = column_index
            cell.render_is_covered = (
                row_index,
                column_index,
            ) in occupied_coordinates
            if cell.render_is_covered:
                continue
            row_span = min(
                max(1, int(cell.row_span or 1)),
                len(data_table.render_rows) - row_index,
            )
            column_span = min(
                max(1, int(cell.column_span or 1)),
                len(data_table.render_columns) - column_index,
            )
            while any(
                (covered_row, covered_column) in occupied_coordinates
                for covered_row in range(row_index, row_index + row_span)
                for covered_column in range(
                    column_index,
                    column_index + column_span,
                )
            ):
                if column_span > 1:
                    column_span -= 1
                elif row_span > 1:
                    row_span -= 1
                else:
                    break
            cell.render_row_span = row_span
            cell.render_column_span = column_span
            data_row.render_display_cells.append(cell)
            occupied_coordinates.update(
                (covered_row, covered_column)
                for covered_row in range(row_index, row_index + row_span)
                for covered_column in range(
                    column_index,
                    column_index + column_span,
                )
            )
    return data_table


def _normalized_table_title(raw_title: str) -> str:
    title = " ".join(str(raw_title or "").split())[:150]
    if not title:
        raise GroupError("table_title_required", "Bitte eine Tabellenüberschrift angeben.")
    return title


def _table_column_heading_parts(raw_heading: str) -> tuple[str, str]:
    heading = str(raw_heading or "").strip()
    abbreviation_match = re.fullmatch(
        r"(?P<title>.+?)\s*\{(?P<abbreviation>[^{}]+)\}",
        heading,
    )
    if abbreviation_match:
        title = abbreviation_match.group("title").strip()
        abbreviation = abbreviation_match.group("abbreviation").strip()
        if title and abbreviation:
            return abbreviation, title
    return heading, ""


def _bounded_table_size(raw_value, *, default: int) -> int:
    try:
        value = int(raw_value or default)
    except (TypeError, ValueError) as exc:
        raise GroupError("invalid_table_size", "Zeilen und Spalten müssen als Zahl angegeben werden.") from exc
    return max(1, min(value, 20))


def _split_markdown_table_row(raw_row: str) -> list[str]:
    row = str(raw_row or "").strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|") and not row.endswith(r"\|"):
        row = row[:-1]
    return [
        cell.strip().replace(r"\|", "|")
        for cell in re.split(r"(?<!\\)\|", row)
    ]


def _parse_markdown_table(raw_markdown: str) -> tuple[list[str], list[list[str]]]:
    lines = [
        line.strip()
        for line in str(raw_markdown or "").splitlines()
        if line.strip() and not line.strip().startswith("```")
    ]
    if len(lines) < 3:
        raise GroupError(
            "invalid_markdown_table",
            "Die Zwischenablage enthält keine vollständige Markdown-Tabelle.",
        )

    headings = _split_markdown_table_row(lines[0])
    separators = _split_markdown_table_row(lines[1])
    separator_pattern = re.compile(r"^:?-{3,}:?$")
    if (
        not headings
        or len(separators) != len(headings)
        or not all(separator_pattern.fullmatch(cell.replace(" ", "")) for cell in separators)
    ):
        raise GroupError(
            "invalid_markdown_table",
            "Die zweite Zeile muss die Markdown-Trennzeile der Tabelle sein.",
        )
    if len(headings) > 20:
        raise GroupError(
            "table_column_limit",
            "Eine Tabelle kann höchstens 20 Spalten enthalten.",
        )

    rows = []
    for raw_row in lines[2:]:
        cells = _split_markdown_table_row(raw_row)
        if len(cells) > len(headings):
            raise GroupError(
                "invalid_markdown_table",
                "Eine importierte Zeile enthält mehr Zellen als die Kopfzeile.",
            )
        rows.append(cells + [""] * (len(headings) - len(cells)))
    if not rows:
        raise GroupError(
            "invalid_markdown_table",
            "Die Markdown-Tabelle benötigt mindestens eine Datenzeile.",
        )
    if len(rows) > 20:
        raise GroupError(
            "table_row_limit",
            "Eine Tabelle kann höchstens 20 Zeilen enthalten.",
        )

    normalized_headings = [
        " ".join(heading.split())[:100] or f"Spalte {position + 1}"
        for position, heading in enumerate(headings)
    ]
    return normalized_headings, rows


def _replace_group_table_from_markdown(
    data_table: GameGroupTable,
    raw_markdown: str,
) -> None:
    headings, imported_rows = _parse_markdown_table(raw_markdown)
    data_table.rows.all().delete()
    data_table.columns.all().delete()
    columns = GameGroupTableColumn.objects.bulk_create(
        [
            GameGroupTableColumn(
                table=data_table,
                heading=heading,
                position=position,
            )
            for position, heading in enumerate(headings)
        ]
    )
    rows = GameGroupTableRow.objects.bulk_create(
        [
            GameGroupTableRow(table=data_table, position=position)
            for position in range(len(imported_rows))
        ]
    )
    GameGroupTableCell.objects.bulk_create(
        [
            GameGroupTableCell(
                row=row,
                column=column,
                text_value=imported_rows[row_index][column_index],
            )
            for row_index, row in enumerate(rows)
            for column_index, column in enumerate(columns)
        ]
    )


def _optional_bounded_table_width(raw_value) -> int | None:
    normalized_value = str(raw_value or "").strip()
    if not normalized_value:
        return None
    try:
        value = int(normalized_value)
    except (TypeError, ValueError) as exc:
        raise GroupError(
            "invalid_table_width",
            "Die Tabellenbreite muss als Zahl angegeben werden.",
        ) from exc
    return max(320, min(value, 6000))


def _optional_bounded_column_width(raw_value) -> int | None:
    normalized_value = str(raw_value or "").strip()
    if not normalized_value:
        return None
    try:
        value = int(normalized_value)
    except (TypeError, ValueError) as exc:
        raise GroupError(
            "invalid_table_column_width",
            "Die Spaltenbreite muss als Zahl angegeben werden.",
        ) from exc
    return max(60, min(value, 1200))


def _bounded_cell_span(raw_value) -> int:
    try:
        value = int(raw_value or 1)
    except (TypeError, ValueError) as exc:
        raise GroupError("invalid_cell_span", "Rowspan und Colspan müssen Zahlen sein.") from exc
    return max(1, min(value, 20))


@login_required
@require_POST
@_group_action
def create_group_table(request, group_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        title = _normalized_table_title(request.POST.get("title", ""))
        column_count = _bounded_table_size(request.POST.get("column_count"), default=3)
        row_count = _bounded_table_size(request.POST.get("row_count"), default=3)
        max_position = GameGroupTable.objects.filter(
            _accessible_table_filter(request.user)
        ).aggregate(value=Max("position"))["value"]
        data_table = GameGroupTable.objects.create(
            group=group,
            creator=request.user,
            title=title,
            position=(max_position + 1) if max_position is not None else 0,
        )
        columns = GameGroupTableColumn.objects.bulk_create(
            [
                GameGroupTableColumn(
                    table=data_table,
                    heading=f"Spalte {position + 1}",
                    position=position,
                )
                for position in range(column_count)
            ]
        )
        rows = GameGroupTableRow.objects.bulk_create(
            [
                GameGroupTableRow(table=data_table, position=position)
                for position in range(row_count)
            ]
        )
        GameGroupTableCell.objects.bulk_create(
            [
                GameGroupTableCell(row=row, column=column)
                for row in rows
                for column in columns
            ]
        )
    return _table_screen_redirect(group_id)


@login_required
@require_POST
def update_group_note(request, group_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        try:
            require_game_master(request.user, group, write=True)
        except GroupError as exc:
            return JsonResponse(
                {"ok": False, "error": exc.message},
                status=exc.status,
            )
        update_fields = []
        if "note_html" in request.POST:
            group.screen_note_html = _sanitize_group_note_html(
                request.POST.get("note_html", "")
            )
            update_fields.append("screen_note_html")

        boolean_layout_fields = {
            "note_is_wide": "screen_note_is_wide",
            "note_is_detached": "screen_note_is_detached",
        }
        for request_name, field_name in boolean_layout_fields.items():
            if request_name not in request.POST:
                continue
            setattr(
                group,
                field_name,
                request.POST.get(request_name, "").lower()
                in {"1", "true", "yes", "on"},
            )
            update_fields.append(field_name)

        coordinate_fields = {
            "note_x": "screen_note_x",
            "note_y": "screen_note_y",
        }
        for request_name, field_name in coordinate_fields.items():
            if request_name not in request.POST:
                continue
            try:
                coordinate = int(request.POST.get(request_name, "24"))
            except (TypeError, ValueError):
                coordinate = 24
            setattr(group, field_name, max(0, min(coordinate, 10000)))
            update_fields.append(field_name)

        if update_fields:
            group.save(update_fields=update_fields)

    return JsonResponse(
        {
            "ok": True,
            "html": group.screen_note_html,
            "is_wide": group.screen_note_is_wide,
            "is_detached": group.screen_note_is_detached,
            "x": group.screen_note_x,
            "y": group.screen_note_y,
        }
    )


@login_required
@require_POST
def reorder_group_tables(request, group_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        try:
            require_game_master(request.user, group, write=True)
        except GroupError as exc:
            return JsonResponse(
                {"ok": False, "error": exc.message},
                status=exc.status,
            )
        tables = list(
            GameGroupTable.objects.select_for_update()
            .filter(_accessible_table_filter(request.user))
            .order_by("position", "id")
        )
        note_position = (
            group.screen_note_position
            if group.screen_note_position is not None
            else max([table.position for table in tables], default=-1) + 1
        )
        screen_items = [
            ("table", table)
            for table in tables
        ] + [("note", group)]
        screen_items.sort(
            key=lambda item: (
                item[1].position if item[0] == "table" else note_position,
                0 if item[0] == "table" else 1,
                item[1].id,
            )
        )

        visible_items = [
            item
            for item in screen_items
            if (
                group.screen_note_is_visible
                if item[0] == "note"
                else item[1].is_visible
            )
        ]
        item_tokens = {
            (
                f"table:{item[1].id}"
                if item[0] == "table"
                else "note"
            ): item
            for item in visible_items
        }
        ordered_tokens = request.POST.getlist("ordered_ids")
        if (
            len(ordered_tokens) != len(visible_items)
            or len(ordered_tokens) != len(set(ordered_tokens))
            or set(ordered_tokens) != set(item_tokens)
        ):
            return JsonResponse(
                {"ok": False, "error": "Die Kartenreihenfolge ist unvollständig."},
                status=400,
            )

        ordered_visible = iter(item_tokens[token] for token in ordered_tokens)
        normalized_items = [
            next(ordered_visible)
            if (
                group.screen_note_is_visible
                if item[0] == "note"
                else item[1].is_visible
            )
            else item
            for item in screen_items
        ]
        for position, item in enumerate(normalized_items):
            if item[0] == "table":
                if item[1].creator_id == request.user.id:
                    item[1].position = position
            else:
                group.screen_note_position = position
        GameGroupTable.objects.bulk_update(
            [
                data_table
                for data_table in tables
                if data_table.creator_id == request.user.id
            ],
            ["position"],
        )
        group.save(update_fields=["screen_note_position"])

    return JsonResponse({"ok": True})


@login_required
@require_POST
@_group_action
def update_group_table(request, group_id: int, table_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        data_table = get_object_or_404(
            GameGroupTable.objects.select_for_update(),
            pk=table_id,
        )
        _require_table_owner(request.user, data_table)
        data_table.title = _normalized_table_title(request.POST.get("title", ""))
        update_fields = ["title", "updated_at"]
        if data_table.creator_id == request.user.id:
            data_table.is_shared = (
                request.POST.get("is_shared", "").lower()
                in {"1", "true", "yes", "on"}
            )
            update_fields.append("is_shared")
        if "window_width" in request.POST:
            data_table.window_width = _optional_bounded_table_width(
                request.POST.get("window_width")
            )
            update_fields.append("window_width")
        data_table.full_clean()
        data_table.save(update_fields=update_fields)

        table_action = request.POST.get("_table_action", "")
        if table_action == "import_markdown":
            _replace_group_table_from_markdown(
                data_table,
                request.POST.get("markdown_table", ""),
            )
            return _table_screen_redirect(
                group_id,
                edit_table_id=data_table.id,
            )

        columns = list(data_table.columns.all())
        rows = list(data_table.rows.all())
        for column in columns:
            update_fields = ["heading"]
            heading = " ".join(
                str(request.POST.get(f"column_{column.id}_heading", "")).split()
            )[:100]
            column.heading = heading or f"Spalte {column.position + 1}"
            width_field_name = f"column_{column.id}_width"
            if width_field_name in request.POST:
                column.width = _optional_bounded_column_width(
                    request.POST.get(width_field_name)
                )
                update_fields.append("width")
            column.full_clean()
            column.save(update_fields=update_fields)

        existing_cells = {
            (cell.row_id, cell.column_id): cell
            for cell in GameGroupTableCell.objects.filter(
                row__table=data_table,
                column__table=data_table,
            )
        }
        for row in rows:
            for column in columns:
                cell = existing_cells.get((row.id, column.id))
                if cell is None:
                    cell = GameGroupTableCell(row=row, column=column)
                field_prefix = f"cell_{row.id}_{column.id}"
                if (
                    f"{field_prefix}_alignment" not in request.POST
                    and f"{field_prefix}_type" not in request.POST
                    and f"{field_prefix}_value" not in request.POST
                ):
                    continue
                alignment = request.POST.get(
                    f"{field_prefix}_alignment",
                    cell.alignment or GameGroupTableCell.Alignment.LEFT,
                )
                valid_alignments = {
                    choice
                    for choice, _label in GameGroupTableCell.Alignment.choices
                }
                cell.alignment = (
                    alignment
                    if alignment in valid_alignments
                    else GameGroupTableCell.Alignment.LEFT
                )
                raw_value = str(request.POST.get(f"{field_prefix}_value", "")).strip()
                cell.row_span = _bounded_cell_span(
                    request.POST.get(f"{field_prefix}_rowspan")
                )
                cell.column_span = _bounded_cell_span(
                    request.POST.get(f"{field_prefix}_colspan")
                )
                number_match = (
                    re.fullmatch(
                        r"([+-]?)(\d+(?:[.,]\d+)?)\s*(.*)",
                        raw_value,
                    )
                    if raw_value
                    else None
                )
                # A bare number followed by words is usually ordinary table
                # text (for example, "1 Zusatzaktion"), not a numeric value
                # with a suffix.  Require an explicit sign for that suffix
                # form; plain numbers and signed values remain numeric.
                if (
                    number_match
                    and number_match.group(3).strip()
                    and not number_match.group(1)
                ):
                    number_match = None
                if number_match:
                    try:
                        cell.number_value = Decimal(
                            f"{number_match.group(1)}{number_match.group(2)}".replace(
                                ",",
                                ".",
                            )
                        )
                    except InvalidOperation as exc:
                        raise GroupError(
                            "invalid_table_number",
                            f"„{raw_value}“ ist keine gültige Zahl.",
                        ) from exc
                    cell.value_type = GameGroupTableCell.ValueType.NUMBER
                    cell.text_value = ""
                    cell.number_show_plus = number_match.group(1) == "+"
                    cell.number_suffix = number_match.group(3).strip()[:100]
                else:
                    cell.value_type = GameGroupTableCell.ValueType.TEXT
                    cell.text_value = raw_value
                    cell.number_value = None
                    cell.number_show_plus = False
                    cell.number_suffix = ""
                try:
                    cell.full_clean()
                except ValidationError as exc:
                    raise GroupError("invalid_table_cell", "Ein Tabellenwert ist ungültig.") from exc
                cell.save()
        if table_action == "add_row":
            if data_table.rows.count() >= 20:
                raise GroupError("table_row_limit", "Eine Tabelle kann höchstens 20 Zeilen enthalten.")
            max_position = data_table.rows.aggregate(value=Max("position"))["value"]
            new_row = GameGroupTableRow.objects.create(
                table=data_table,
                position=(max_position + 1) if max_position is not None else 0,
            )
            GameGroupTableCell.objects.bulk_create(
                [
                    GameGroupTableCell(row=new_row, column=column)
                    for column in data_table.columns.all()
                ]
            )
        elif table_action == "add_column":
            if data_table.columns.count() >= 20:
                raise GroupError("table_column_limit", "Eine Tabelle kann höchstens 20 Spalten enthalten.")
            max_position = data_table.columns.aggregate(value=Max("position"))["value"]
            position = (max_position + 1) if max_position is not None else 0
            new_column = GameGroupTableColumn.objects.create(
                table=data_table,
                heading=f"Spalte {position + 1}",
                position=position,
            )
            GameGroupTableCell.objects.bulk_create(
                [
                    GameGroupTableCell(row=row, column=new_column)
                    for row in data_table.rows.all()
                ]
            )
        elif table_action.startswith("delete_row:"):
            if data_table.rows.count() <= 1:
                raise GroupError("last_table_row", "Eine Tabelle benötigt mindestens eine Zeile.")
            try:
                row_id = int(table_action.partition(":")[2])
            except (TypeError, ValueError) as exc:
                raise GroupError("invalid_table_row", "Die Tabellenzeile ist ungültig.") from exc
            get_object_or_404(GameGroupTableRow, pk=row_id, table=data_table).delete()
        elif table_action.startswith("delete_column:"):
            if data_table.columns.count() <= 1:
                raise GroupError("last_table_column", "Eine Tabelle benötigt mindestens eine Spalte.")
            try:
                column_id = int(table_action.partition(":")[2])
            except (TypeError, ValueError) as exc:
                raise GroupError("invalid_table_column", "Die Tabellenspalte ist ungültig.") from exc
            get_object_or_404(GameGroupTableColumn, pk=column_id, table=data_table).delete()
        elif table_action.startswith(("move_row_up:", "move_row_down:")):
            direction, _, raw_row_id = table_action.partition(":")
            try:
                row_id = int(raw_row_id)
            except (TypeError, ValueError) as exc:
                raise GroupError("invalid_table_row", "Die Tabellenzeile ist ungültig.") from exc
            ordered_rows = list(data_table.rows.select_for_update().order_by("position", "id"))
            row_index = next(
                (index for index, candidate in enumerate(ordered_rows) if candidate.id == row_id),
                None,
            )
            if row_index is None:
                raise GroupError("invalid_table_row", "Die Tabellenzeile wurde nicht gefunden.")
            target_index = row_index - 1 if direction == "move_row_up" else row_index + 1
            if 0 <= target_index < len(ordered_rows):
                moving_row = ordered_rows[row_index]
                target_row = ordered_rows[target_index]
                moving_position = moving_row.position
                target_position = target_row.position
                temporary_position = (
                    data_table.rows.aggregate(value=Max("position"))["value"] or 0
                ) + 1
                moving_row.position = temporary_position
                moving_row.save(update_fields=["position"])
                target_row.position = moving_position
                target_row.save(update_fields=["position"])
                moving_row.position = target_position
                moving_row.save(update_fields=["position"])
    return _table_screen_redirect(
        group_id,
        edit_table_id=data_table.id if table_action else None,
    )


@login_required
@require_POST
def update_group_table_layout(request, group_id: int, table_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        try:
            require_game_master(request.user, group, write=True)
        except GroupError as exc:
            return JsonResponse(
                {"ok": False, "error": exc.message},
                status=exc.status,
            )
        data_table = get_object_or_404(
            GameGroupTable.objects.select_for_update(),
            pk=table_id,
        )
        _require_table_owner(request.user, data_table)
        update_fields = []
        if "is_detached" in request.POST:
            data_table.is_detached = (
                request.POST.get("is_detached", "").lower()
                in {"1", "true", "yes", "on"}
            )
            update_fields.append("is_detached")
        if "is_stacked" in request.POST:
            data_table.is_stacked = (
                request.POST.get("is_stacked", "").lower()
                in {"1", "true", "yes", "on"}
            )
            update_fields.append("is_stacked")

        coordinate_fields = {
            "x": "detached_x",
            "y": "detached_y",
        }
        for request_name, field_name in coordinate_fields.items():
            if request_name not in request.POST:
                continue
            try:
                coordinate = int(request.POST.get(request_name, "24"))
            except (TypeError, ValueError):
                coordinate = 24
            setattr(data_table, field_name, max(0, min(coordinate, 10000)))
            update_fields.append(field_name)

        if update_fields:
            update_fields.append("updated_at")
            data_table.save(update_fields=update_fields)

    return JsonResponse(
        {
            "ok": True,
            "is_detached": data_table.is_detached,
            "is_stacked": data_table.is_stacked,
            "x": data_table.detached_x,
            "y": data_table.detached_y,
        }
    )


@login_required
@require_POST
@_group_action
def add_group_table_row(request, group_id: int, table_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        data_table = get_object_or_404(GameGroupTable, pk=table_id)
        _require_table_owner(request.user, data_table)
        if data_table.rows.count() >= 20:
            raise GroupError("table_row_limit", "Eine Tabelle kann höchstens 20 Zeilen enthalten.")
        max_position = data_table.rows.aggregate(value=Max("position"))["value"]
        row = GameGroupTableRow.objects.create(
            table=data_table,
            position=(max_position + 1) if max_position is not None else 0,
        )
        GameGroupTableCell.objects.bulk_create(
            [
                GameGroupTableCell(row=row, column=column)
                for column in data_table.columns.all()
            ]
        )
    return _table_screen_redirect(group_id, edit_table_id=data_table.id)


@login_required
@require_POST
@_group_action
def add_group_table_column(request, group_id: int, table_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        data_table = get_object_or_404(GameGroupTable, pk=table_id)
        _require_table_owner(request.user, data_table)
        if data_table.columns.count() >= 20:
            raise GroupError("table_column_limit", "Eine Tabelle kann höchstens 20 Spalten enthalten.")
        max_position = data_table.columns.aggregate(value=Max("position"))["value"]
        position = (max_position + 1) if max_position is not None else 0
        column = GameGroupTableColumn.objects.create(
            table=data_table,
            heading=f"Spalte {position + 1}",
            position=position,
        )
        GameGroupTableCell.objects.bulk_create(
            [
                GameGroupTableCell(row=row, column=column)
                for row in data_table.rows.all()
            ]
        )
    return _table_screen_redirect(group_id, edit_table_id=data_table.id)


@login_required
@require_POST
@_group_action
def delete_group_table_row(request, group_id: int, table_id: int, row_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        data_table = get_object_or_404(GameGroupTable, pk=table_id)
        _require_table_owner(request.user, data_table)
        if data_table.rows.count() <= 1:
            raise GroupError("last_table_row", "Eine Tabelle benötigt mindestens eine Zeile.")
        row = get_object_or_404(GameGroupTableRow, pk=row_id, table=data_table)
        row.delete()
    return _table_screen_redirect(group_id, edit_table_id=data_table.id)


@login_required
@require_POST
@_group_action
def delete_group_table_column(request, group_id: int, table_id: int, column_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        data_table = get_object_or_404(GameGroupTable, pk=table_id)
        _require_table_owner(request.user, data_table)
        if data_table.columns.count() <= 1:
            raise GroupError("last_table_column", "Eine Tabelle benötigt mindestens eine Spalte.")
        column = get_object_or_404(GameGroupTableColumn, pk=column_id, table=data_table)
        column.delete()
    return _table_screen_redirect(group_id, edit_table_id=data_table.id)


@login_required
@require_POST
@_group_action
def delete_group_table(request, group_id: int, table_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        data_table = get_object_or_404(GameGroupTable, pk=table_id)
        _require_table_owner(request.user, data_table)
        data_table.delete()
    return _table_screen_redirect(group_id)


@login_required
@require_POST
@_group_action
def show_group_table(request, group_id: int, table_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        data_table = get_object_or_404(GameGroupTable, pk=table_id)
        _require_table_owner(request.user, data_table)
        data_table.is_visible = True
        data_table.is_stacked = False
        data_table.save(update_fields=["is_visible", "is_stacked", "updated_at"])
    return _table_screen_redirect(group_id)


@login_required
@require_POST
@_group_action
def hide_group_table(request, group_id: int, table_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        data_table = get_object_or_404(GameGroupTable, pk=table_id)
        _require_table_owner(request.user, data_table)
        data_table.is_visible = False
        data_table.is_stacked = False
        data_table.save(update_fields=["is_visible", "is_stacked", "updated_at"])
    return _table_screen_redirect(group_id)


@login_required
@require_POST
@_group_action
def show_group_note(request, group_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        group.screen_note_is_visible = True
        group.save(update_fields=["screen_note_is_visible"])
    return _table_screen_redirect(group_id)


@login_required
@require_POST
@_group_action
def hide_group_note(request, group_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        group.screen_note_is_visible = False
        group.save(update_fields=["screen_note_is_visible"])
    return _table_screen_redirect(group_id)


@login_required
@require_GET
def group_inventory_transfer_state(request, group_id: int):
    group = get_object_or_404(GameGroup, pk=group_id)
    require_game_master(request.user, group)
    pending_ids = list(
        ItemTransfer.objects.filter(
            sender_group=group,
            status=ItemTransfer.Status.PENDING,
        )
        .order_by("-created_at")
        .values_list("id", flat=True)
    )
    active_memberships = GameGroupMembership.objects.filter(
        group=group,
        status=GameGroupMembership.Status.ACTIVE,
        character__is_archived=False,
    ).select_related("character").order_by(
        F("screen_position").asc(nulls_last=True),
        "character__name",
        "id",
    )
    character_states = []
    for membership in active_memberships:
        character = membership.character
        runtime_attribute_adjustments = _temporary_attribute_adjustments(request, character.pk)
        engine = character.get_engine(
            refresh=True,
            runtime_attribute_adjustments=runtime_attribute_adjustments,
        )
        character_states.append(
            (
                character.id,
                character.current_stun_damage,
                character.current_lethal_damage,
                character.current_arcane_power,
                character.vampire_intelligent_blood,
                character.vampire_animal_blood,
                engine.load_penalty() + engine.carry_penalty("load"),
                engine.get_grs(),
                int(character.carry_load_enabled),
                ",".join(
                    f"{key}={value}"
                    for key, value in sorted(runtime_attribute_adjustments.items())
                ),
            )
        )
    return JsonResponse(
        {
            "signature": "|".join(
                [
                    ",".join(str(transfer_id) for transfer_id in pending_ids),
                    ";".join(":".join(str(value) for value in row) for row in character_states),
                ]
            )
        }
    )


@login_required
@require_GET
def game_master_character_sheet(request, group_id: int, character_id: int):
    group = get_object_or_404(GameGroup, pk=group_id)
    character = get_object_or_404(Character, pk=character_id)
    require_sl_character_access(request.user, group, character)
    context = _build_sheet_context_for_request(
        request,
        character,
        read_only=True,
        sl_effect_group_id=group.pk,
    )
    context["carry_load"]["update_url"] = reverse(
        "update_game_master_carry_load_state",
        args=[group.pk, character.pk],
    )
    context["temporary_attribute_update_url"] = reverse(
        "update_game_master_temporary_attribute",
        args=[group.pk, character.pk],
    )
    context["read_only_diary_url"] = reverse(
        "game_master_character_diary", args=[group.pk, character.pk]
    )
    return render(request, "charsheet/charsheet.html", context)


@login_required
@require_POST
def update_game_master_carry_load_state(request, group_id: int, character_id: int):
    """Persist carried-weight load state from an authorized SL sheet view."""
    group = get_object_or_404(GameGroup, pk=group_id)
    character = get_object_or_404(Character, pk=character_id)
    require_sl_character_access(request.user, group, character)
    try:
        payload = json.loads(request.body or b"{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        payload = {}
    character.carry_load_enabled = bool(payload.get("enabled", False))
    character.save(update_fields=["carry_load_enabled"])
    return JsonResponse({"ok": True, "enabled": character.carry_load_enabled})


@login_required
@require_POST
def update_game_master_temporary_attribute(request, group_id: int, character_id: int):
    """Adjust one session-only attribute in an authorized SL sheet view."""
    group = get_object_or_404(GameGroup, pk=group_id)
    character = get_object_or_404(Character, pk=character_id)
    require_sl_character_access(request.user, group, character)
    update_url = reverse(
        "update_game_master_temporary_attribute",
        args=[group.pk, character.pk],
    )
    return _temporary_attribute_response(
        request,
        character,
        read_only=True,
        update_url=update_url,
    )


@login_required
@require_GET
def game_master_character_diary(request, group_id: int, character_id: int):
    group = get_object_or_404(GameGroup, pk=group_id)
    character = get_object_or_404(Character, pk=character_id)
    require_sl_character_access(request.user, group, character)
    entries = [
        _serialize_diary_entry(entry)
        for entry in CharacterDiaryEntry.objects.filter(character=character).order_by("order_index", "id")
    ]
    return JsonResponse({"ok": True, "entries": entries, "current_entry_id": entries[-1]["id"] if entries else None})


@login_required
@require_POST
@_group_action
def add_group_inventory_item(request, group_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        raw_items = str(request.POST.get("items_json") or "").strip()
        created_count = 0
        if raw_items:
            try:
                cart_items = json.loads(raw_items)
            except json.JSONDecodeError as exc:
                raise GroupError("invalid_item", "Der Warenkorb ist ungültig.") from exc
            if not isinstance(cart_items, list) or not cart_items:
                raise GroupError("invalid_item", "Bitte mindestens einen Gegenstand in den Warenkorb legen.")
            for entry in cart_items:
                if not isinstance(entry, dict):
                    raise GroupError("invalid_item", "Der Warenkorb ist ungültig.")
                item = get_object_or_404(Item, pk=entry.get("item_id"))
                if item.catalog_group_id not in (None, group.id):
                    raise PermissionDenied
                try:
                    amount = max(1, int(entry.get("amount") or 1))
                except (TypeError, ValueError) as exc:
                    raise GroupError("invalid_item", "Mindestens eine Menge im Warenkorb ist ungültig.") from exc
                if not item.stackable:
                    amount = 1
                quality_id = entry.get("quality") or item.default_quality_id
                quality = get_object_or_404(Quality, pk=quality_id)
                instance = CharacterItem(
                    item=item,
                    owner=None,
                    group_owner=group,
                    original_owner_character=None,
                    original_owner_group=group,
                    amount=amount,
                    quality=quality,
                )
                instance.full_clean()
                instance.save()
                created_count += 1
            messages.success(request, f"{created_count} Gegenstände ins Gruppeninventar gelegt.")
            return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")
        item = get_object_or_404(Item, pk=request.POST.get("item_id"))
        if item.catalog_group_id not in (None, group.id):
            raise PermissionDenied
        amount = max(1, int(request.POST.get("amount") or 1))
        if not item.stackable:
            amount = 1
        quality_id = request.POST.get("quality") or item.default_quality_id
        instance = CharacterItem(
            item=item,
            owner=None,
            group_owner=group,
            original_owner_character=None,
            original_owner_group=group,
            amount=amount,
            quality_id=quality_id,
        )
        instance.full_clean()
        instance.save()
    messages.success(request, "Gegenstand ins Gruppeninventar gelegt.")
    return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")


@login_required
@require_http_methods(["GET", "POST"])
@_group_action
def create_group_catalog_item(request, group_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        if (request.method == "GET" or request.GET.get("preview") == "1"
                or request.POST.get("catalog_workshop") == "1"):
            return catalog_item_editor(request, group=group)
        category = ItemType.objects.filter(
            pk=request.POST.get("item_type"),
        ).first()
        is_magic = bool(request.POST.get("is_magic")) or bool(
            category and (category.is_magic_equipment or category.forces_magic)
        )
        try:
            magic_effects = json.loads(request.POST.get("magic_modifier_payloads") or "[]")
        except json.JSONDecodeError as exc:
            raise GroupError("invalid_item", "Die magischen Effekte sind ungültig.") from exc
        has_armor_stats_payload = request.POST.get("armor_coverage_present") or request.POST.get("armor_rs_total")
        if is_magic and (not isinstance(magic_effects, list) or (not magic_effects and not has_armor_stats_payload)):
            raise GroupError(
                "missing_magic_effect",
                "Ein magischer Gegenstand benötigt mindestens einen definierten Effekt.",
            )
        item = create_custom_shop_item(request.POST, request.FILES, catalog_group=group)
        if not item:
            raise GroupError("invalid_item", "Das Basisitem konnte nicht angelegt werden.")
        instance = CharacterItem(
            item=item,
            group_owner=group,
            original_owner_group=group,
            amount=max(1, int(request.POST.get("amount") or 1)) if item.stackable else 1,
            quality=item.default_quality,
        )
        instance.full_clean()
        instance.save()
    messages.success(request, "Gruppenprivates Basisitem und Instanz angelegt.")
    return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")


@login_required
@require_http_methods(["GET", "POST"])
@_group_action
def edit_group_catalog_item(request, group_id: int, catalog_item_id: int):
    """Edit group-owned master data on Item and its existing detail models."""
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        item = get_object_or_404(
            Item.objects.select_for_update(),
            pk=catalog_item_id,
            catalog_group=group,
        )
        if (request.method == "GET" or request.GET.get("preview") == "1"
                or request.POST.get("catalog_workshop") == "1"):
            return catalog_item_editor(request, item_id=item.pk, group=group)
        item.name = str(request.POST.get("name") or item.name).strip()[:200]
        item.description = str(request.POST.get("description") or "").strip()
        type_slug = str(request.POST.get("item_type")
                        or item.item_type_id).strip()
        category = ItemType.objects.filter(pk=type_slug).first()
        if category is None or (
            not category.is_active and type_slug != item.item_type_id
        ):
            raise GroupError(
                "invalid_item", "Die Gegenstandskategorie ist ungültig.")
        item.item_type = category
        item.stackable = bool(request.POST.get("stackable"))
        if "homebrew_settings" in request.POST:
            item.homebrew = bool(request.POST.get("homebrew"))
        item.is_consumable = category.is_consumable
        item.is_magic = bool(
            request.POST.get("is_magic") or category.is_magic_equipment
            or category.forces_magic
        )
        item.not_buyable = bool(request.POST.get("not_buyable"))
        item.not_sellable = bool(request.POST.get("not_sellable"))
        item.magic_effects_without_equipping = bool(
            request.POST.get("magic_effects_without_equipping")
        )
        item.rune_effects_without_equipping = bool(
            request.POST.get("rune_effects_without_equipping")
        )
        try:
            item.price = max(0, int(request.POST.get("price") or 0))
            item.weight = max(Decimal("0"), Decimal(str(request.POST.get("weight") or "0")))
            invested_cp = max(0, int(request.POST.get("invested_cp") or 0))
        except (ValueError, InvalidOperation) as exc:
            raise GroupError("invalid_item", "Preis oder Gewicht ist ungültig.") from exc
        item.invested_cp_steps = str(request.POST.get("invested_cp_steps") or "").strip()
        if not _cp_matches_steps(invested_cp, item.invested_cp_steps):
            raise GroupError("invalid_item", "Investierte CP passen nicht zu den CP-Schritten.")
        item.invested_cp = invested_cp or None
        item.size_class = str(request.POST.get("size_class") or item.size_class)
        if "size_adjustment_settings" in request.POST:
            item.base_values_are_size_adjusted = bool(
                request.POST.get("base_values_are_size_adjusted")
            )
        item.default_quality = get_object_or_404(
            Quality, pk=request.POST.get("default_quality") or item.default_quality_id
        )
        if item.item_type.forbids_stacking:
            item.stackable = False
        if item.is_magic_effective:
            item.stackable = False
        if not item.stackable:
            item.is_consumable = False
        if request.FILES.get("image"):
            item.image = request.FILES["image"]
        item.full_clean()
        item.save()
        try:
            save_substance_stats(item, request.POST)
        except ValidationError as exc:
            raise GroupError(
                "invalid_substance", " ".join(exc.messages),
            ) from exc
        if request.POST.get("rune_ids_present"):
            item.runes.set(Rune.objects.filter(pk__in=request.POST.getlist("rune_ids")))
        if request.POST.get("remove_catalog_group"):
            if Item.objects.filter(catalog_group__isnull=True, name=item.name).exclude(pk=item.pk).exists():
                raise GroupError(
                    "duplicate_global_item_name",
                    "Die Bibliothekszuordnung kann nicht entfernt werden, weil es bereits ein globales Item mit diesem Namen gibt.",
                )
            item.catalog_group = None
            item.full_clean()
            item.save(update_fields=["catalog_group"])
        detail = (
            getattr(item, "weaponstats", None)
            or getattr(item, "armorstats", None)
            or getattr(item, "shieldstats", None)
        )
        if detail is not None:
            numeric_fields = {
                field.name
                for field in detail._meta.concrete_fields
                if field.name not in {"id", "item"} and field.get_internal_type() in {
                    "IntegerField", "PositiveIntegerField", "PositiveSmallIntegerField"
                }
            }
            for field_name in numeric_fields:
                if field_name in request.POST and str(request.POST[field_name]).strip():
                    setattr(detail, field_name, int(request.POST[field_name]))
            if hasattr(detail, "damage_source_id") and request.POST.get("damage_source"):
                detail.damage_source = get_object_or_404(DamageSource, pk=request.POST["damage_source"])
            for field_name in ("damage_type", "h2_damage_type", "wield_mode", "maneuver_attribute_mode"):
                if hasattr(detail, field_name) and request.POST.get(field_name):
                    setattr(detail, field_name, request.POST[field_name])
            if isinstance(detail, ArmorStats) and request.POST.get("armor_coverage_present"):
                detail.suppress_component_generation = bool(
                    request.POST.get("armor_suppress_components")
                )
                for zone in ArmorStats.ZONE_FIELDS:
                    setattr(
                        detail,
                        f"covers_{zone}",
                        bool(request.POST.get(f"armor_covers_{zone}")),
                    )
            detail.full_clean()
            detail.save()
        magic_stats = getattr(item, "magicitemstats", None)
        if magic_stats is not None and "magic_effect_summary" in request.POST:
            magic_stats.effect_summary = str(request.POST.get("magic_effect_summary") or "").strip()
            magic_stats.full_clean()
            magic_stats.save(update_fields=["effect_summary"])
        if "magic_modifier_payloads" in request.POST:
            magic_modifier_payloads = _read_magic_modifier_payloads(request.POST) if item.is_magic_effective else []
            _save_magic_modifiers(
                source_model=Item,
                source_id=item.id,
                magic_modifier_payloads=magic_modifier_payloads,
            )
    messages.success(request, "Basisitem-Stammdaten gespeichert.")
    return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")


@login_required
@require_POST
@_group_action
def edit_group_inventory_item(request, group_id: int, item_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        instance = get_object_or_404(
            CharacterItem.objects.select_for_update(
                of=("self",)
            ).select_related("item__item_type", "item", "owner"),
            pk=item_id,
        )
        is_group_item = instance.group_owner_id == group.id
        has_gm_edit_access = (
            instance.owner_id is not None
            and GameGroupMembership.objects.select_for_update().filter(
                group=group,
                character_id=instance.owner_id,
                status=GameGroupMembership.Status.ACTIVE,
            ).exists()
            and ItemTransfer.objects.select_for_update().filter(
                item=instance,
                sender_id=instance.owner_id,
                recipient_group=group,
                transfer_kind=ItemTransfer.TransferKind.GM_EDIT,
                status=ItemTransfer.Status.PENDING,
            ).exists()
        )
        if not is_group_item and not has_gm_edit_access:
            raise GroupError("not_authorized", "Dieses Item wurde der Gruppenleitung nicht zur Bearbeitung freigegeben.", status=403)
        if instance.transfers.filter(status=ItemTransfer.Status.PENDING).exclude(
            transfer_kind=ItemTransfer.TransferKind.GM_EDIT,
            recipient_group=group,
        ).exists():
            raise GroupError("pending_transfer", "Eine angebotene Instanz kann nicht verändert werden.", status=409)
        if request.GET.get("preview") == "1":
            from charsheet.item_workshop import (
                build_item_effect_previews, _preview_item_card,
            )

            try:
                previews, payloads = build_item_effect_previews(
                    request.POST, character_item=instance,
                )
                card = _preview_item_card(
                    instance, request.POST, payloads, request.user,
                )
            except (
                ValidationError, InvalidOperation, ValueError, TypeError,
                ItemType.DoesNotExist,
            ):
                return JsonResponse(
                    {"error": "Ungültige Vorschau."}, status=400,
                )
            return JsonResponse({"previews": previews, "item_card_html": card})
        if request.POST.get("shared_workshop") == "1":
            amount = max(1, int(
                request.POST.get("amount") or instance.amount,
            ))
            if not instance.item.stackable and amount != 1:
                raise GroupError(
                    "not_stackable",
                    "Nicht stapelbare Gegenstände haben immer Menge 1.",
                )
            instance.amount = amount
            if not apply_character_item_modifications(
                instance, request.POST, request.FILES,
                charge_character_costs=instance.owner_id is not None,
            ):
                raise GroupError(
                    "invalid_item",
                    "Die Gegenstandsmodifikation ist ungültig "
                    "oder nicht bezahlbar.",
                )
            messages.success(request, "Instanzanpassung gespeichert.")
            return redirect(
                f"{reverse('game_master_screen', args=[group_id])}#sl-inventar"
            )
        amount = max(1, int(request.POST.get("amount") or instance.amount))
        if not instance.item.stackable and amount != 1:
            raise GroupError("not_stackable", "Nicht stapelbare Gegenstände haben immer Menge 1.")
        quality = get_object_or_404(Quality, pk=request.POST.get("quality") or instance.quality_id)
        name = str(request.POST.get("name") or "").strip()
        description = str(request.POST.get("description") or "").strip()
        try:
            magic_modifier_payloads = _read_magic_modifier_payloads(request.POST)
        except (ValidationError, ValueError) as exc:
            raise GroupError("invalid_magic_effect", "Mindestens ein magischer Effekt ist ungültig.") from exc
        instance.amount = amount
        instance.quality = quality
        instance.name_override = "" if not name or name == instance.item.name else name
        instance.description = "" if description == str(instance.item.description or "").strip() else description
        instance.magic_effect_summary = ""
        instance.is_magic = bool(magic_modifier_payloads)
        for field in (
            "magic_effects_without_equipping",
            "rune_effects_without_equipping",
        ):
            if (
                "magic_effect_settings" in request.POST
                or field in request.POST
            ):
                enabled = bool(request.POST.get(field))
                setattr(instance, f"{field}_override", (
                    enabled
                    if enabled != getattr(instance.item, field) else None
                ))
        if request.FILES.get("image_override"):
            instance.image_override = request.FILES["image_override"]
        raw_price = str(request.POST.get("price_override") or "").strip()
        raw_weight = str(request.POST.get("weight_override") or "").strip()
        try:
            instance.price_override = max(0, int(raw_price)) if raw_price else None
            instance.weight_override = max(Decimal("0"), Decimal(raw_weight)) if raw_weight else None
        except (ValueError, InvalidOperation) as exc:
            raise GroupError("invalid_item", "Preis oder Gewicht ist ungültig.") from exc
        raw_invested_cp = str(request.POST.get("invested_cp") or "").strip()
        try:
            invested_cp = max(0, int(raw_invested_cp)) if raw_invested_cp else 0
        except ValueError as exc:
            raise GroupError("invalid_item", "Investierte CP sind ungültig.") from exc
        if not _cp_matches_steps(invested_cp, instance.item.invested_cp_steps):
            raise GroupError("invalid_item", "Investierte CP passen nicht zu den CP-Schritten.")
        if not instance.purchased_with_cp:
            instance.invested_cp = (
                None if not invested_cp
                or invested_cp == int(instance.item.invested_cp or 0)
                else invested_cp
            )
        instance.size_class_override = str(request.POST.get("size_class_override") or "")
        if "homebrew_settings" in request.POST:
            instance.effective_homebrew = bool(request.POST.get("homebrew"))
        if "size_adjustment_settings" in request.POST:
            adjusted = bool(request.POST.get("base_values_are_size_adjusted"))
            instance.base_values_are_size_adjusted_override = (
                adjusted
                if adjusted != instance.item.base_values_are_size_adjusted
                else None
            )

        active_override_fields = ()
        if instance.item.item_type.supports_weapon_stats:
            active_override_fields = (
                "weapon_damage_dice_amount_override",
                "weapon_damage_dice_faces_override",
                "weapon_damage_flat_bonus_override",
                "weapon_min_st_override",
                "weapon_h2_dice_amount_override",
                "weapon_h2_dice_faces_override",
                "weapon_h2_flat_bonus_override",
            )
        if instance.effective_item_type.supports_armor_stats:
            active_override_fields += (
                "armor_rs_total_override",
                "armor_encumbrance_override",
                "armor_min_st_override",
            )
        if instance.item.item_type.supports_shield_stats:
            active_override_fields += (
                "shield_rs_override",
                "shield_encumbrance_override",
                "shield_min_st_override",
            )
        for field_name in active_override_fields:
            raw_value = str(request.POST.get(field_name) or "").strip()
            try:
                setattr(instance, field_name, int(raw_value) if raw_value else None)
            except ValueError as exc:
                raise GroupError("invalid_item", "Ein Instanzwert ist ungültig.") from exc
        if instance.item.item_type.supports_weapon_stats:
            instance.weapon_type_override_id = request.POST.get("weapon_type_override") or None
            instance.weapon_damage_source_override_id = request.POST.get("weapon_damage_source_override") or None
            instance.weapon_damage_type_override = str(request.POST.get("weapon_damage_type_override") or "")
            instance.weapon_maneuver_attribute_override = str(
                request.POST.get("weapon_maneuver_attribute_override") or ""
            )
            instance.weapon_wield_mode_override = str(request.POST.get("weapon_wield_mode_override") or "")
            instance.weapon_damage_flat_operator_override = str(
                request.POST.get("weapon_damage_flat_operator_override") or ""
            )
            instance.weapon_h2_flat_operator_override = str(
                request.POST.get("weapon_h2_flat_operator_override") or ""
            )
            instance.weapon_h2_damage_type_override = str(
                request.POST.get("weapon_h2_damage_type_override") or ""
            )
        from charsheet.own_inventory import apply_inventory_settings

        apply_inventory_settings(instance, request.POST)
        instance.full_clean()
        instance.save(
            update_fields=[
                "amount", "quality", "name_override", "description",
                "magic_effect_summary", "is_magic", "price_override",
                "magic_effects_without_equipping_override",
                "rune_effects_without_equipping_override",
                "base_values_are_size_adjusted_override",
                "homebrew_override",
                "weight_override", "invested_cp", "size_class_override", "image_override",
                "own_inventory_enabled", "own_inventory_capacity_kg",
                "own_inventory_allowed_size_classes",
                "own_inventory_breaks_at", "own_inventory_breaks_at_kg",
                *active_override_fields,
                *(
                    (
                        "weapon_type_override",
                        "weapon_damage_source_override",
                        "weapon_damage_type_override",
                        "weapon_maneuver_attribute_override",
                        "weapon_wield_mode_override",
                        "weapon_damage_flat_operator_override",
                        "weapon_h2_flat_operator_override",
                        "weapon_h2_damage_type_override",
                    )
                    if instance.item.item_type.supports_weapon_stats
                    else ()
                ),
            ]
        )
        instance.runes.set(Rune.objects.filter(pk__in=request.POST.getlist("instance_runes")))
        _save_magic_modifiers(
            source_model=CharacterItem,
            source_id=instance.id,
            magic_modifier_payloads=magic_modifier_payloads,
        )
    messages.success(request, "Instanzanpassung gespeichert.")
    return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")


@login_required
@require_POST
@_group_action
def update_group_item_disclosure(request, group_id: int, character_item_id: int):
    group = GameGroup.objects.get(pk=group_id)
    require_game_master(request.user, group, write=True)
    character_item = _group_character_item_or_404(group, character_item_id)
    updates = []
    for field_key in DISCLOSURE_FIELD_KEYS:
        marker = f"disclosure_present_{field_key}"
        if marker not in request.POST:
            continue
        updates.append(
            {
                "field_key": field_key,
                "revealed": request.POST.get(f"revealed_{field_key}") == "1",
                "alternative_text": request.POST.get(f"alternative_{field_key}", ""),
                "alternative_image": request.FILES.get(f"alternative_image_{field_key}"),
                "clear_alternative_image": request.POST.get(f"clear_alternative_image_{field_key}") == "1",
            }
        )
    if not updates:
        field_key = str(request.POST.get("field_key") or "").strip()
        if field_key:
            updates.append(
                {
                    "field_key": field_key,
                    "revealed": request.POST.get("revealed") == "1",
                    "alternative_image": request.FILES.get("alternative_image"),
                    "clear_alternative_image": request.POST.get("clear_alternative_image") == "1",
                }
            )
            if "alternative_text" in request.POST:
                updates[-1]["alternative_text"] = request.POST.get("alternative_text", "")
    set_item_disclosures(character_item, updates)
    if _request_wants_json(request):
        display = resolve_character_item_display(character_item, request.user, preview_player=True)
        price_display = "" if display.price is None else f"{format_thousands(display.price)} KM"
        partials = _group_character_item_sheet_partials(
            request,
            group,
            character_item,
            SHEET_MAIN_PARTIAL_KEYS,
        )
        return JsonResponse(
            {
                "ok": True,
                "mechanicsChanged": False,
                "partials": partials,
                "display": {
                    "name": display.name,
                    "description": display.description,
                    "image": display.image_url,
                    "item_type": display.item_type,
                    "quality": display.quality_label,
                    "price": price_display,
                    "weight": display.weight,
                    "size_class": display.size_class,
                    "hiddenFields": sorted(display.hidden_field_keys),
                },
            }
        )
    messages.success(request, "Sichtbarkeit gespeichert.")
    return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")


@login_required
@require_POST
@_group_action
def update_group_item_effect_identification(request, group_id: int, character_item_id: int):
    group = GameGroup.objects.get(pk=group_id)
    require_game_master(request.user, group, write=True)
    character_item = _group_character_item_or_404(group, character_item_id)
    initialize_item_identification(character_item)
    updates = []
    raw_rows = request.POST.getlist("effect")
    for raw_row in raw_rows:
        try:
            source, raw_effect_id, raw_identified = str(raw_row).split(":", 2)
        except ValueError:
            continue
        updates.append(
            {
                "source": source,
                "effect_id": raw_effect_id,
                "identified": raw_identified == "1",
                "alternative_text": request.POST.get(f"alternative_{source}_{raw_effect_id}", ""),
            }
        )
    if not updates:
        updates.append(
            {
                "source": request.POST.get("source"),
                "effect_id": request.POST.get("effect_id"),
                "identified": request.POST.get("identified") == "1",
                "alternative_text": request.POST.get("alternative_text", ""),
            }
        )
    mechanics_changed = set_effect_identifications(character_item, updates)
    if _request_wants_json(request):
        partial_keys = (
            ITEM_SEMANTIC_EFFECT_FALLBACK_PARTIAL_KEYS
            if mechanics_changed
            else SHEET_MAIN_PARTIAL_KEYS
        )
        return JsonResponse(
            {
                "ok": True,
                "mechanicsChanged": mechanics_changed,
                "partials": _group_character_item_sheet_partials(
                    request,
                    group,
                    character_item,
                    partial_keys,
                ),
            }
        )
    messages.success(request, "Identifikation gespeichert.")
    return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")


@login_required
@require_POST
@_group_action
def reveal_group_item(request, group_id: int, character_item_id: int):
    group = GameGroup.objects.get(pk=group_id)
    require_game_master(request.user, group, write=True)
    character_item = _group_character_item_or_404(group, character_item_id)
    mechanics_changed = reveal_all_character_item(character_item)
    if _request_wants_json(request):
        return JsonResponse({"ok": True, "mechanicsChanged": mechanics_changed})
    messages.success(request, "Gegenstand vollständig aufgedeckt.")
    return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")


@login_required
@require_POST
@_group_action
def hide_group_item(request, group_id: int, character_item_id: int):
    group = GameGroup.objects.get(pk=group_id)
    require_game_master(request.user, group, write=True)
    character_item = _group_character_item_or_404(group, character_item_id)
    mechanics_changed = hide_all_character_item(character_item)
    if _request_wants_json(request):
        return JsonResponse({"ok": True, "mechanicsChanged": mechanics_changed})
    messages.success(request, "Gegenstand verborgen.")
    return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")


@login_required
@require_POST
@_group_action
def delete_group_inventory_item(request, group_id: int, item_id: int):
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        instance = get_object_or_404(
            CharacterItem.objects.select_for_update().select_related(
                "item__item_type", "item", "quality"),
            pk=item_id,
            group_owner=group,
        )
        if instance.transfers.filter(status=ItemTransfer.Status.PENDING).exists():
            raise GroupError(
                "pending_transfer",
                "Eine angebotene Instanz kann nicht gelöscht werden.",
                status=409,
            )
        ItemOwnershipEvent.objects.create(
            item=instance,
            item_provenance_id=instance.provenance_id,
            event_type=ItemOwnershipEvent.EventType.DESTROYED,
            actor_user=request.user,
            original_owner_group=group,
            from_group=group,
            details={
                "reason": "group_inventory_delete",
                "snapshot": {
                    "name": instance.effective_name,
                    "item_id": instance.item_id,
                    "item_type": instance.item.item_type_id,
                    "quality": str(instance.quality),
                    "amount": instance.amount,
                },
            },
        )
        instance.delete()
    messages.success(request, "Gegenstand aus dem Gruppeninventar gelöscht.")
    return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")


@login_required
@require_POST
@_group_action
def delete_group_inventory_items(request, group_id: int):
    item_ids = []
    for raw_item_id in request.POST.getlist("item_ids"):
        try:
            item_id = int(raw_item_id)
        except (TypeError, ValueError):
            continue
        if item_id not in item_ids:
            item_ids.append(item_id)
    if not item_ids:
        raise GroupError("missing_items", "Bitte mindestens einen Gegenstand auswählen.")
    deleted_count = 0
    with transaction.atomic():
        group = GameGroup.objects.select_for_update().get(pk=group_id)
        require_game_master(request.user, group, write=True)
        instances = list(
            CharacterItem.objects.select_for_update()
            .select_related("item__item_type", "item", "quality")
            .filter(pk__in=item_ids, group_owner=group)
        )
        if len(instances) != len(item_ids):
            raise GroupError("invalid_item", "Mindestens ein Gegenstand gehört nicht diesem Gruppeninventar.", status=403)
        for instance in instances:
            if instance.transfers.filter(status=ItemTransfer.Status.PENDING).exists():
                raise GroupError(
                    "pending_transfer",
                    "Eine angebotene Instanz kann nicht gelöscht werden.",
                    status=409,
                )
            ItemOwnershipEvent.objects.create(
                item=instance,
                item_provenance_id=instance.provenance_id,
                event_type=ItemOwnershipEvent.EventType.DESTROYED,
                actor_user=request.user,
                original_owner_group=group,
                from_group=group,
                details={
                    "reason": "group_inventory_bulk_delete",
                    "snapshot": {
                        "name": instance.effective_name,
                        "item_id": instance.item_id,
                        "item_type": instance.item.item_type_id,
                        "quality": str(instance.quality),
                        "amount": instance.amount,
                    },
                },
            )
            instance.delete()
            deleted_count += 1
    messages.success(request, f"{deleted_count} Gegenstände aus dem Gruppeninventar gelöscht.")
    return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")


@login_required
@require_POST
@_group_action
def send_group_inventory_item(request, group_id: int, item_id: int):
    group = get_object_or_404(GameGroup, pk=group_id)
    recipient = get_object_or_404(Character, pk=request.POST.get("recipient_id"))
    transfer = create_group_transfer(
        item_id=item_id,
        group=group,
        actor=request.user,
        recipient=recipient,
        quantity=max(1, int(request.POST.get("quantity") or 1)),
        message=request.POST.get("message", ""),
        include_outside_group=request.POST.get("include_outside_group") == "1",
    )
    messages.success(request, f"Angebot an {transfer.recipient.name} versendet.")
    return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")


@login_required
@require_POST
@_group_action
def send_group_inventory_items(request, group_id: int):
    group = get_object_or_404(GameGroup, pk=group_id)
    recipient = get_object_or_404(Character, pk=request.POST.get("recipient_id"))
    item_ids = []
    for raw_item_id in request.POST.getlist("item_ids"):
        try:
            item_id = int(raw_item_id)
        except (TypeError, ValueError):
            continue
        if item_id not in item_ids:
            item_ids.append(item_id)
    if not item_ids:
        raise GroupError("missing_items", "Bitte mindestens einen Gegenstand auswählen.")
    transfers = []
    with transaction.atomic():
        for item_id in item_ids:
            item = get_object_or_404(CharacterItem.objects.select_for_update(), pk=item_id)
            transfers.append(
                create_group_transfer(
                    item_id=item.id,
                    group=group,
                    actor=request.user,
                    recipient=recipient,
                    quantity=item.amount,
                    message=request.POST.get("message", ""),
                    include_outside_group=(
                        request.POST.get("include_outside_group") == "1"
                    ),
                )
            )
    transfer_label = "Angebot" if len(transfers) == 1 else "Angebote"
    messages.success(request, f"{len(transfers)} {transfer_label} an {recipient.name} versendet.")
    return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")


@login_required
@require_POST
@_group_action
def complete_group_item_edit(request, group_id: int, transfer_id: int):
    group = get_object_or_404(GameGroup, pk=group_id)
    complete_gm_edit_transfer(transfer_id=transfer_id, group=group, actor=request.user)
    messages.success(request, "Bearbeitung abgeschlossen und Gegenstand zurückgesendet.")
    return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")


@login_required
@require_POST
@_group_action
def recall_group_inventory_transfer(request, group_id: int, transfer_id: int):
    group = get_object_or_404(GameGroup, pk=group_id)
    recall_group_transfer(transfer_id=transfer_id, group=group, actor=request.user)
    messages.success(request, "Angebot zurückgerufen.")
    return redirect(f"{reverse('game_master_screen', args=[group_id])}#sl-inventar")
