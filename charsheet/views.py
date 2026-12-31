from __future__ import annotations
import base64
import binascii
import hashlib
import json
import random
from copy import deepcopy
from smtplib import SMTPException
from urllib.parse import urlencode
from uuid import uuid4
from datetime import date as date_cls, timedelta
from django.core.files.base import ContentFile
from django.conf import settings
from django.http import Http404, JsonResponse
from django.http import HttpResponse
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import (
    CommonPasswordValidator,
    UserAttributeSimilarityValidator,
)
from django.core.exceptions import ValidationError
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import (
    LoginView,
    LogoutView,
    PasswordResetConfirmView,
    PasswordResetDoneView,
    PasswordResetView,
)
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.debug import (
    sensitive_post_parameters,
    sensitive_variables,
)
from django.db import IntegrityError, transaction
from django.db.models import F, Q, Sum
from django.db.models.deletion import ProtectedError
from django.utils import timezone
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from webauthn import base64url_to_bytes
from webauthn.helpers.exceptions import WebAuthnException
from .engine import CharacterCreationEngine
from .creation_templates import load_archetypes
from .religion_rules import divine_entities_for_school
from .engine.creature_engine import CreatureEngine, sync_character_creatures
from .engine.dice_engine import DiceEngine
from .engine.item_engine import ItemEngine
from .email_verification import (
    email_is_verified,
    request_email_verification,
    verify_email_token,
)
from .auth_security import (
    clear_auth_rate_limit,
    consume_auth_rate_limit,
    record_security_event,
    verify_turnstile,
)
from .account_lifecycle import (
    account_deletion_blockers,
    delete_account_permanently,
)
from .learning_progression import (
    trait_purchases_as_ranks, weapon_mastery_weapon_type_definitions,
)
from .consumables import apply_consumable_effects, consumable_rolls
from .session_management import (
    active_sessions_for_user,
    terminate_user_sessions,
)
from .models import (
    AccountSecurityEvent,
    Character,
    CharacterDiaryEntry,
    CharacterAspect,
    CharacterDruidCult,
    CharacterShamanPatron,
    CharacterItem,
    CharacterItemDisclosure,
    CharacterItemEffectIdentification,
    CharacterItemIdentificationState,
    CharacterItemSemanticEffect,
    CharacterItemRuneSpec,
    CharacterLanguage,
    CharacterSkill,
    CharacterSpell,
    CharacterTechnique,
    CharacterTrait,
    CharacterCreationDraft,
    CharacterCreationTemplate,
    CharacterCreature,
    CharacterCreatureAttack,
    CharacterCreatureAttributeIncrease,
    CharacterCreatureDaemonicPower,
    CharacterCreatureCommand,
    CharacterCreatureCommandPrerequisite,
    CharacterCreatureLanguage,
    CharacterCreatureSkill,
    CharacterCreatureSpecialSkill,
    CharacterCreatureTrait,
    CharacterCreatureTraitChoice,
    Creature,
    CreatureAttack,
    CreatureAttackType,
    DaemonicPower,
    CreatureSourceBinding,
    CreatureType,
    CreatureCommand,
    CreatureSpecialSkill,
    CreatureTraitChoiceDefinition,
    CreatureTraitDefinition,
    Aspect,
    CharacterDivineEntity,
    DivineEntity,
    DruidCult,
    DruidCultAspect,
    Item,
    ItemSemanticEffect,
    Country,
    Language,
    Lesson,
    Organization,
    Rune,
    RuneSemanticEffect,
    School,
    ShamanPatron,
    Skill,
    Technique,
    Trait,
    VampirePower,
    VampireTrait,
    Quality,
    ItemPermissionGrant,
    ItemTransfer,
    PasskeyCredential,
    GameGroup,
    GameGroupInvitation,
    GameGroupMembership,
    GameGroupRole,
)
from .models.creatures import ATTRIBUTE_FIELD_MAP
from .models.user import UserSettings
from .forms import (
    AccountPasswordConfirmationForm,
    AccountSettingsForm,
    AppPasswordResetForm,
    AppSetPasswordForm,
    CharacterCreateForm,
    CharacterUpdateForm,
    CharacterInfoInlineForm,
    CharacterItemRuneSpecForm,
    CharacterSkillSpecificationForm,
    CharacterTechniqueSpecificationForm,
    CharacterTraitSpecificationForm,
    PermanentAccountDeletionForm,
    RegistrationForm,
    TwoFactorCodeForm,
    TwoFactorDisableForm,
    UserSettingsForm
)
from .two_factor import (
    consume_recovery_code,
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_totp_secret,
    provisioning_qr_data_uri,
    provisioning_uri,
    regenerate_recovery_codes,
    unused_recovery_code_count,
    verify_totp,
)
from .passkeys import (
    authentication_options as generate_passkey_authentication_options,
    registration_options as generate_passkey_registration_options,
    verify_authentication as verify_passkey_authentication,
    verify_registration as verify_passkey_registration,
)
from .constants import (
    ADDITIONAL_ARCANE_POWER,
    ARTIFACT_RANK,
    CP_BUDGET,
    ATTRIBUTE_CODE_CHOICES,
    ATTRIBUTE_ORDER,
    ATTR_ST,
    CHARACTER_SIZE_CLASS,
    DAMAGE_TYPE_CHOICES,
    DEFENSE_RS,
    GK_AVERAGE,
    GK_CHOICES,
    GK_MODS,
    RESOURCE_KEY_CHOICES,
    SCHOOL_ARCANE,
    SCHOOL_COMBAT,
    VAMPIRE_STRENGTH_OVER_RACE_MAXIMUM,
    is_allowed_trait_attribute_choice,
)
from .learning import process_learning_submission
from .lesson_rules import (
    LessonRuleError, activate_lesson, format_lesson_costs,
    format_lesson_requirements, lesson_queryset,
)
from .sheet_loading import clear_sheet_inputs, loading_sheet
from .sheet_context import (
    _divine_entity_card_kind_label,
    _school_symbol_image_url,
    _spell_attribute_chart_maps,
    _to_roman,
    build_character_sheet_context,
    build_learning_panel_context,
    build_shop_panel_context,
    build_trade_context,
    build_wallet_context,
    build_creature_card_training_context,
    build_npc_card_context,
    build_fame_partial_context,
    build_inventory_partial_context,
    build_item_semantic_effect_partial_context,
    build_skill_visibility_context,
    build_temporary_attribute_context,
)
from .shop import (
    apply_character_item_modifications,
    buy_shop_cart as buy_shop_cart_payload,
    sell_shop_cart as sell_shop_cart_payload,
    trade_shop_cart as trade_shop_cart_payload,
)
from .shop import create_custom_shop_item
from .view_utils import format_modifier, format_thousands
from .item_transfers import (
    TransferError,
    accept_transfer as accept_item_transfer,
    accept_transfers as accept_item_transfers,
    create_gm_edit_transfer,
    create_transfers as create_item_transfers_service,
    decline_transfer as decline_item_transfer,
    enforce_original_ownership,
    expire_due_transfers,
    has_item_permission,
    item_is_pending,
    record_item_destruction,
    recall_transfer as recall_item_transfer,
    return_to_original_owner,
    set_item_permission,
)


CREATION_SECTION_LABELS = {
    1: "Eigenschaften",
    2: "Fertigkeiten & Sprachen",
    3: "Vorzüge & Schwächen",
    4: "Charakterausbau",
}

SHEET_PARTIAL_TEMPLATES = {
    "attribute_panel": ("sheetAttributePanel", "charsheet/partials/_attribute_panel.html"),
    "skills_panel": ("sheetSkillsPanel", "charsheet/partials/_skills_panel.html"),
    "character_header": ("sheetCharacterHeader", "charsheet/partials/_character_header.html"),
    "size_class_panel": (
        "sheetSizeClassPanel", "charsheet/partials/_size_class_panel.html",
    ),
    "character_religion_field": ("id_religion_entity", "charsheet/partials/_character_religion_field.html"),
    "secondary_page": ("sheetSecondaryPage", "charsheet/partials/_sheet_secondary_page.html"),
    "card_hand": ("sheetCardHand", "charsheet/partials/_card_hand_host.html"),
    "load_panel": ("sheetLoadPanel", "charsheet/partials/_load_panel.html"),
    "movement_panel": ("sheetMovementPanel", "charsheet/partials/_movement_panel.html"),
    "core_stats_panel": ("sheetCoreStatsPanel", "charsheet/partials/_core_stats_panel.html"),
    "damage_panel": ("sheetDamagePanel", "charsheet/partials/_damage_panel.html"),
    "wallet_panel": ("sheetWalletPanel", "charsheet/partials/_wallet_panel.html"),
    "shop_sell_panel": (
        "shop-panel-sell", "charsheet/partials/_shop_sell_panel.html",
    ),
    "experience_panel": ("sheetExperiencePanel", "charsheet/partials/_experience_panel.html"),
    "fame_panel": ("sheetFamePanel", "charsheet/partials/_fame_panel.html"),
    "inventory_panel": ("sheetInventoryPanel", "charsheet/partials/_inventory_panel.html"),
    "armor_panel": ("sheetArmorPanel", "charsheet/partials/_armor_panel.html"),
    "weapon_panel": ("sheetWeaponPanel", "charsheet/partials/_weapon_table.html"),
    "spell_panel": ("sheetSpellPanel", "charsheet/partials/_spell_panel.html"),
    "lesson_panel": ("sheetLessonPanel", "charsheet/partials/_lesson_panel.html"),
    "battle_calculator": ("battleCalculatorWindow", "charsheet/partials/_battle_calculator_window.html"),
    "learning_budget": ("learnBudgetPanel", "charsheet/partials/_learning_budget.html"),
    "left_tools": ("leftToolsStack", "charsheet/partials/_left_tools.html"),
}

TEMPORARY_ATTRIBUTE_SESSION_KEY = "charsheet.temporary_attribute_adjustments"
TEMPORARY_ATTRIBUTE_CODES = {
    *(short_name for short_name, _label in ATTRIBUTE_ORDER),
    "GK",
}
TEMPORARY_ATTRIBUTE_PARTIAL_KEYS = (
    "attribute_panel",
    "skills_panel",
    "load_panel",
    "core_stats_panel",
    "damage_panel",
    "weapon_panel",
)
SHEET_MAIN_PARTIAL_KEYS = (
    "left_tools",
    "character_header",
    "secondary_page",
    "card_hand",
)
SHEET_INVENTORY_PARTIAL_KEYS = SHEET_MAIN_PARTIAL_KEYS
SHEET_LEARNING_PARTIAL_KEYS = SHEET_MAIN_PARTIAL_KEYS + (
    "learning_budget",
)
ITEM_SEMANTIC_EFFECT_FALLBACK_PARTIAL_KEYS = (
    "attribute_panel",
    "skills_panel",
    "load_panel",
    "core_stats_panel",
    "damage_panel",
    "wallet_panel",
    "inventory_panel",
    "armor_panel",
    "weapon_panel",
    "spell_panel",
    "lesson_panel",
    "battle_calculator",
)
ITEM_SEMANTIC_EFFECT_PARTIAL_KEYS_BY_DOMAIN = {
    "attribute": (
        "attribute_panel",
        "skills_panel",
        "load_panel",
        "core_stats_panel",
        "damage_panel",
        "armor_panel",
        "weapon_panel",
        "spell_panel",
        "lesson_panel",
        "battle_calculator",
    ),
    "attribute_cap": (
        "attribute_panel",
        "learning_budget",
    ),
    "skill": (
        "skills_panel",
        "weapon_panel",
        "spell_panel",
        "lesson_panel",
        "battle_calculator",
    ),
    "skill_category": (
        "skills_panel",
        "weapon_panel",
        "spell_panel",
        "lesson_panel",
        "battle_calculator",
    ),
    "skill_rank": ("learning_budget",),
    "skill_rank_cap": ("learning_budget",),
    "language": (
        "skills_panel",
        "lesson_panel",
    ),
    "proficiency_group": (
        "skills_panel",
        "weapon_panel",
        "battle_calculator",
    ),
    "derived_stat": (
        "load_panel",
        "core_stats_panel",
        "damage_panel",
        "armor_panel",
        "weapon_panel",
        "spell_panel",
        "battle_calculator",
    ),
    "resource": (
        "core_stats_panel",
        "spell_panel",
        "lesson_panel",
    ),
    "resistance": (
        "core_stats_panel",
        "damage_panel",
    ),
    "movement": ("movement_panel",),
    "combat": (
        "armor_panel",
        "weapon_panel",
        "battle_calculator",
    ),
    "damage": (
        "weapon_panel",
        "battle_calculator",
    ),
    "weapon_skill": (
        "weapon_panel",
        "battle_calculator",
    ),
    "weapon_type": (
        "weapon_panel",
        "battle_calculator",
    ),
    "weapon_category": (
        "weapon_panel",
        "battle_calculator",
    ),
    "weapon": (
        "weapon_panel",
        "battle_calculator",
    ),
    "perception": (
        "skills_panel",
        "core_stats_panel",
    ),
    "economy": ("wallet_panel",),
    "social": ("fame_panel",),
    "rule_flag": (
        "attribute_panel",
        "skills_panel",
        "load_panel",
        "core_stats_panel",
        "damage_panel",
        "armor_panel",
        "weapon_panel",
        "spell_panel",
        "lesson_panel",
        "battle_calculator",
    ),
    "capability": (
        "skills_panel",
        "spell_panel",
        "lesson_panel",
    ),
    "behavior": (
        "core_stats_panel",
        "damage_panel",
        "armor_panel",
        "weapon_panel",
        "spell_panel",
        "battle_calculator",
    ),
    "metadata": ("inventory_panel",),
    "item": (
        "inventory_panel",
        "load_panel",
    ),
    "item_category": (
        "inventory_panel",
        "load_panel",
        "armor_panel",
        "weapon_panel",
    ),
    "specialization": (
        "skills_panel",
        "lesson_panel",
    ),
    "entity": ("card_hand",),
}


def _append_partial_key(keys: list[str], key: str) -> None:
    if key not in keys:
        keys.append(key)


def _equipment_action_partial_keys(
    character_item: CharacterItem,
    *,
    effects: list[ItemSemanticEffect | CharacterItemSemanticEffect] | None = None,
) -> tuple[str, ...]:
    """Return narrow sheet fragments affected by equipping or unequipping one item."""
    item = character_item.effective_item
    item_type = item.item_type
    keys = ["inventory_panel"]
    if item.creature_source_bindings.filter(active=True).exists():
        _append_partial_key(keys, "card_hand")

    if effects is None:
        effects = [
            *ItemSemanticEffect.objects.filter(item=item),
            *CharacterItemSemanticEffect.objects.filter(character_item=character_item),
        ]
    if effects:
        for key in _item_semantic_effect_toggle_partial_keys(effects):
            _append_partial_key(keys, key)

    rune_effects = RuneSemanticEffect.objects.filter(
        rune_id__in=character_item.item_runes.filter(
            is_active=True,
        ).values("rune_id"),
        active_flag=True,
    )
    for key in _item_semantic_effect_toggle_partial_keys(rune_effects):
        _append_partial_key(keys, key)

    if item_type.is_weapon:
        for key in ("weapon_panel", "battle_calculator"):
            _append_partial_key(keys, key)

    if (
        item_type.is_armor or item_type.is_shield
        or item_type.excludes_equipped_carry_weight
        or getattr(item, "armorstats", None) is not None
    ):
        for key in (
            "load_panel",
            "skills_panel",
            "core_stats_panel",
            "armor_panel",
            "weapon_panel",
            "battle_calculator",
        ):
            _append_partial_key(keys, key)
    elif (
        (item_type.is_clothing or item_type.is_magic_equipment)
        or item.is_magic_effective
    ):
        _append_partial_key(keys, "armor_panel")

    return tuple(keys)


def _equipment_action_partials_response(
    request,
    character: Character,
    partial_keys: tuple[str, ...],
    *,
    include_body_armor: bool = False,
) -> JsonResponse:
    """Render targeted equipment-action partials with the lightweight sheet context."""
    context = _build_item_semantic_effect_partial_context_for_request(request, character, partial_keys)
    payload = {
        "ok": True,
        "partials": _render_sheet_partials(request, context, partial_keys),
        "openItemTransferCount": context.get("open_item_transfer_count", 0),
    }
    if include_body_armor:
        payload["bodyArmor"] = _body_armor_payload(character)
    return JsonResponse(payload)


def _temporary_attribute_adjustments(request, character_id: int) -> dict[str, int]:
    """Return normalized per-viewer runtime attribute adjustments from the session."""
    raw_state = request.session.get(TEMPORARY_ATTRIBUTE_SESSION_KEY, {})
    raw_adjustments = raw_state.get(str(character_id), {}) if isinstance(raw_state, dict) else {}
    if not isinstance(raw_adjustments, dict):
        return {}
    adjustments: dict[str, int] = {}
    for short_name, raw_adjustment in raw_adjustments.items():
        if short_name not in TEMPORARY_ATTRIBUTE_CODES:
            continue
        try:
            adjustment = int(raw_adjustment)
        except (TypeError, ValueError):
            continue
        if adjustment:
            adjustments[short_name] = adjustment
    return adjustments


def _store_temporary_attribute_adjustments(
    request,
    character_id: int,
    adjustments: dict[str, int],
) -> None:
    """Persist normalized runtime adjustments in the current viewer's session only."""
    raw_state = request.session.get(TEMPORARY_ATTRIBUTE_SESSION_KEY, {})
    state = dict(raw_state) if isinstance(raw_state, dict) else {}
    normalized = {
        short_name: int(adjustment)
        for short_name, adjustment in adjustments.items()
        if short_name in TEMPORARY_ATTRIBUTE_CODES and int(adjustment) != 0
    }
    character_key = str(character_id)
    if normalized:
        state[character_key] = normalized
    else:
        state.pop(character_key, None)
    if state:
        request.session[TEMPORARY_ATTRIBUTE_SESSION_KEY] = state
    else:
        request.session.pop(TEMPORARY_ATTRIBUTE_SESSION_KEY, None)
    request.session.modified = True


def _engine_after_unwieldable_weapon_cleanup(
    character: Character,
    runtime_attribute_adjustments: dict[str, int],
):
    """Unequip weapons forbidden by effective GK and return a fresh engine."""
    engine = character.get_engine(
        refresh=True,
        runtime_attribute_adjustments=runtime_attribute_adjustments,
    )
    for _iteration in range(10):
        unwieldable_ids = engine.unwieldable_equipped_weapon_ids()
        if not unwieldable_ids:
            break
        CharacterItem.objects.filter(
            owner=character,
            pk__in=unwieldable_ids,
            equipped=True,
        ).update(equipped=False)
        clear_sheet_inputs()
        engine = character.get_engine(
            refresh=True,
            runtime_attribute_adjustments=runtime_attribute_adjustments,
        )
    return engine


@login_required
@require_POST
def update_account_settings(request):
    user_settings, _ = UserSettings.objects.get_or_create(user=request.user)

    account_form = AccountSettingsForm(request.user, request.POST)
    settings_form = UserSettingsForm(request.POST, instance=user_settings)

    account_valid = account_form.is_valid()
    settings_valid = settings_form.is_valid()

    if not account_valid or not settings_valid:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse(
                {"errors": {**account_form.errors, **settings_form.errors}},
                status=400,
            )
        for field_errors in account_form.errors.values():
            for error in field_errors:
                messages.error(request, error)
        for field_errors in settings_form.errors.values():
            for error in field_errors:
                messages.error(request, error)
        return redirect("dashboard")

    changed, password_changed = account_form.save()
    email_changed = account_form.email_changed
    settings_changed = settings_form.has_changed()
    if password_changed:
        user_settings.password_changed_at = timezone.now()
    settings_form.save()

    if email_changed:
        user_settings.email_verified = False
        user_settings.verified_email = ""
        user_settings.email_verification_address = ""
        user_settings.email_verification_token = None
        user_settings.email_verification_sent_at = None
        user_settings.save(
            update_fields=[
                "email_verified",
                "verified_email",
                "email_verification_address",
                "email_verification_token",
                "email_verification_sent_at",
            ]
        )
        if request.user.email:
            request_email_verification(request, request.user)
            messages.info(
                request,
                "Bitte bestätige deine neue E-Mail-Adresse über den zugesandten Link.",
            )

    if password_changed:
        update_session_auth_hash(request, request.user)
        record_security_event(
            request.user,
            AccountSecurityEvent.EventType.PASSWORD_CHANGED,
            request=request,
        )

    if email_changed:
        record_security_event(
            request.user,
            AccountSecurityEvent.EventType.EMAIL_CHANGED,
            request=request,
        )

    if changed or settings_changed:
        messages.success(request, "Kontoeinstellungen gespeichert.")
    else:
        messages.info(request, "Keine Änderungen erkannt.")

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"redirect": reverse("dashboard")})
    return redirect("dashboard")


@login_required
@require_POST
def logout_other_sessions(request):
    current_session_key = request.session.session_key
    deleted_count = terminate_user_sessions(
        request.user,
        exclude_session_key=current_session_key,
    )
    if deleted_count:
        record_security_event(
            request.user,
            AccountSecurityEvent.EventType.OTHER_SESSIONS_LOGGED_OUT,
            request=request,
            metadata={"session_count": deleted_count},
        )
    messages.success(request, "Andere Sitzungen wurden abgemeldet.")
    return HttpResponseRedirect(
        "%s?account=security#accountSecurity" % reverse("dashboard")
    )


@login_required
@require_POST
def logout_session(request):
    deleted_count = terminate_user_sessions(
        request.user,
        reference=request.POST.get("session", ""),
        exclude_session_key=request.session.session_key,
    )
    if deleted_count:
        record_security_event(
            request.user,
            AccountSecurityEvent.EventType.SESSION_TERMINATED,
            request=request,
        )
        messages.success(request, "Die Sitzung wurde abgemeldet.")
    else:
        messages.info(request, "Die Sitzung ist nicht mehr aktiv.")
    return HttpResponseRedirect(
        "%s?account=security#accountSecurity" % reverse("dashboard")
    )


def _account_data_redirect():
    return HttpResponseRedirect(
        "%s?account=data#accountData" % reverse("dashboard")
    )


@login_required
@require_POST
@sensitive_post_parameters("password")
def deactivate_account(request):
    form = AccountPasswordConfirmationForm(request.user, request.POST)
    if not form.is_valid():
        messages.error(request, form.errors["password"][0])
        return _account_data_redirect()

    request.user.is_active = False
    request.user.save(update_fields=["is_active"])
    auth_logout(request)
    messages.success(
        request,
        "Dein Konto wurde deaktiviert. Eine Reaktivierung ist durch die "
        "Administration möglich.",
    )
    return redirect("login")


@login_required
@require_POST
@sensitive_post_parameters("password")
def delete_account(request):
    form = PermanentAccountDeletionForm(request.user, request.POST)
    if not form.is_valid():
        for field_errors in form.errors.values():
            for error in field_errors:
                messages.error(request, error)
        return _account_data_redirect()

    record_security_event(
        request.user,
        AccountSecurityEvent.EventType.DELETION_REQUESTED,
        request=request,
    )
    try:
        blockers = delete_account_permanently(request.user)
    except ProtectedError:
        messages.error(
            request,
            "Das Konto kann noch nicht gelöscht werden, weil gemeinsam "
            "genutzte oder historische Daten darauf verweisen.",
        )
        return _account_data_redirect()

    if blockers:
        messages.error(
            request,
            "Das Konto kann erst gelöscht werden, wenn diese Beziehungen "
            "geklärt wurden:",
        )
        for blocker in blockers:
            messages.error(request, f"{blocker.label} ({blocker.count})")
        return _account_data_redirect()

    auth_logout(request)
    messages.success(request, "Dein Konto wurde dauerhaft gelöscht.")
    return redirect("login")


TWO_FACTOR_SETUP_SECRET_SESSION_KEY = "two_factor_setup_secret"
TWO_FACTOR_LOGIN_USER_SESSION_KEY = "two_factor_login_user_id"
TWO_FACTOR_LOGIN_BACKEND_SESSION_KEY = "two_factor_login_backend"
TWO_FACTOR_LOGIN_NEXT_SESSION_KEY = "two_factor_login_next"
TWO_FACTOR_LOGIN_STARTED_SESSION_KEY = "two_factor_login_started_at"
PASSKEY_REGISTRATION_SESSION_KEY = "passkey_registration"
PASSKEY_AUTHENTICATION_SESSION_KEY = "passkey_authentication"


def _security_settings_redirect():
    return HttpResponseRedirect(
        "%s?account=security#accountSecurity" % reverse("dashboard")
    )


def _clear_pending_two_factor_login(request):
    request.session.pop(TWO_FACTOR_LOGIN_USER_SESSION_KEY, None)
    request.session.pop(TWO_FACTOR_LOGIN_BACKEND_SESSION_KEY, None)
    request.session.pop(TWO_FACTOR_LOGIN_NEXT_SESSION_KEY, None)
    request.session.pop(TWO_FACTOR_LOGIN_STARTED_SESSION_KEY, None)


def _encoded_passkey_challenge(challenge):
    return base64.urlsafe_b64encode(challenge).rstrip(b"=").decode("ascii")


def _consume_passkey_challenge(request, session_key):
    state = request.session.pop(session_key, None)
    request.session.modified = True
    if not isinstance(state, dict):
        return None, None
    try:
        age = timezone.now().timestamp() - float(state["started_at"])
        challenge = base64url_to_bytes(state["challenge"])
    except (KeyError, TypeError, ValueError):
        return None, None
    if age > settings.WEBAUTHN_CHALLENGE_TIMEOUT_SECONDS:
        return None, None
    return challenge, state


def _passkey_error(message, *, code="passkey_error", status=400):
    return JsonResponse({"error": code, "message": message}, status=status)


@sensitive_post_parameters("password")
@login_required
@require_POST
def passkey_registration_options(request):
    name = (request.POST.get("name") or "").strip()
    password = request.POST.get("password") or ""
    if not name or len(name) > 80:
        return _passkey_error(
            "Bitte gib einen Namen mit höchstens 80 Zeichen ein.",
            code="invalid_name",
        )
    rate_limit = consume_auth_rate_limit(
        request,
        "passkey",
        account_reference=str(request.user.pk),
    )
    if rate_limit.limited:
        return _passkey_error(
            "Zu viele Versuche. Bitte warte und versuche es später erneut.",
            code="rate_limited",
            status=429,
        )
    if not request.user.check_password(password):
        return _passkey_error(
            "Das aktuelle Passwort ist nicht korrekt.",
            code="invalid_password",
        )

    options, payload = generate_passkey_registration_options(
        request.user,
        request.user.passkeys.all(),
    )
    request.session[PASSKEY_REGISTRATION_SESSION_KEY] = {
        "challenge": _encoded_passkey_challenge(options.challenge),
        "started_at": timezone.now().timestamp(),
        "user_id": request.user.pk,
        "name": name,
    }
    return JsonResponse(payload)


@sensitive_variables("credential")
@login_required
@require_POST
def passkey_registration_verify(request):
    challenge, state = _consume_passkey_challenge(
        request,
        PASSKEY_REGISTRATION_SESSION_KEY,
    )
    if challenge is None or state.get("user_id") != request.user.pk:
        return _passkey_error(
            "Die Passkey-Einrichtung ist abgelaufen. Bitte versuche es "
            "erneut.",
            code="expired_challenge",
        )
    try:
        credential = json.loads(request.body.decode("utf-8"))
        verification = verify_passkey_registration(credential, challenge)
    except (UnicodeDecodeError, ValueError, WebAuthnException):
        return _passkey_error(
            "Der Passkey konnte nicht bestätigt werden.",
            code="verification_failed",
        )

    transports = credential.get("response", {}).get("transports", [])
    transports = [
        value for value in transports
        if isinstance(value, str) and len(value) <= 32
    ]
    try:
        with transaction.atomic():
            passkey = PasskeyCredential.objects.create(
                user=request.user,
                name=state["name"],
                credential_id=verification.credential_id,
                public_key=verification.credential_public_key,
                sign_count=verification.sign_count,
                transports=transports,
                device_type=verification.credential_device_type.value,
                backed_up=verification.credential_backed_up,
            )
    except IntegrityError:
        return _passkey_error(
            "Dieser Passkey ist bereits registriert.",
            code="duplicate_credential",
        )

    clear_auth_rate_limit(
        request,
        "passkey",
        account_reference=str(request.user.pk),
    )
    record_security_event(
        request.user,
        AccountSecurityEvent.EventType.PASSKEY_ADDED,
        request=request,
        metadata={"label": passkey.name},
    )
    return JsonResponse(
        {"ok": True, "redirect": _security_settings_redirect().url}
    )


@sensitive_post_parameters("password")
@login_required
@require_POST
def passkey_remove(request, passkey_id):
    passkey = get_object_or_404(
        PasskeyCredential,
        pk=passkey_id,
        user=request.user,
    )
    rate_limit = consume_auth_rate_limit(
        request,
        "passkey",
        account_reference=str(request.user.pk),
    )
    if rate_limit.limited:
        messages.error(
            request,
            "Zu viele Versuche. Bitte warte und versuche es später erneut.",
        )
        return _security_settings_redirect()
    if not request.user.check_password(request.POST.get("password") or ""):
        messages.error(request, "Das aktuelle Passwort ist nicht korrekt.")
        return _security_settings_redirect()
    label = passkey.name
    passkey.delete()
    record_security_event(
        request.user,
        AccountSecurityEvent.EventType.PASSKEY_REMOVED,
        request=request,
        metadata={"label": label},
    )
    clear_auth_rate_limit(
        request,
        "passkey",
        account_reference=str(request.user.pk),
    )
    messages.success(request, "Der Passkey wurde entfernt.")
    return _security_settings_redirect()


@require_POST
def passkey_authentication_options(request):
    if request.user.is_authenticated:
        return JsonResponse({"redirect": reverse("dashboard")})
    rate_limit = consume_auth_rate_limit(request, "passkey")
    if rate_limit.limited:
        return _passkey_error(
            "Zu viele Versuche. Bitte warte und versuche es später erneut.",
            code="rate_limited",
            status=429,
        )
    options, payload = generate_passkey_authentication_options()
    request.session[PASSKEY_AUTHENTICATION_SESSION_KEY] = {
        "challenge": _encoded_passkey_challenge(options.challenge),
        "started_at": timezone.now().timestamp(),
        "next": request.POST.get("next", ""),
    }
    return JsonResponse(payload)


@sensitive_variables("credential")
@require_POST
def passkey_authentication_verify(request):
    if request.user.is_authenticated:
        return JsonResponse({"redirect": reverse("dashboard")})
    challenge, state = _consume_passkey_challenge(
        request,
        PASSKEY_AUTHENTICATION_SESSION_KEY,
    )
    if challenge is None:
        return _passkey_error(
            "Die Passkey-Anmeldung ist abgelaufen. Bitte versuche es erneut.",
            code="expired_challenge",
        )
    try:
        credential = json.loads(request.body.decode("utf-8"))
        credential_id = base64url_to_bytes(credential["id"])
    except (KeyError, TypeError, UnicodeDecodeError, ValueError):
        return _passkey_error(
            "Der Passkey konnte nicht bestätigt werden.",
            code="verification_failed",
        )

    try:
        with transaction.atomic():
            passkey = (
                PasskeyCredential.objects.select_for_update()
                .select_related("user")
                .get(credential_id=credential_id, user__is_active=True)
            )
            verification = verify_passkey_authentication(
                credential,
                challenge,
                passkey,
            )
            if not verification.user_verified:
                raise WebAuthnException("User verification is required")
            if (
                settings.EMAIL_VERIFICATION_REQUIRED_FOR_LOGIN
                and (passkey.user.email or "").strip()
                and not email_is_verified(passkey.user)
            ):
                return _passkey_error(
                    "Bitte bestätige zuerst deine E-Mail-Adresse.",
                    code="email_not_verified",
                )
            passkey.sign_count = verification.new_sign_count
            passkey.last_used_at = timezone.now()
            passkey.device_type = verification.credential_device_type.value
            passkey.backed_up = verification.credential_backed_up
            passkey.save(
                update_fields=[
                    "sign_count",
                    "last_used_at",
                    "device_type",
                    "backed_up",
                ]
            )
    except (PasskeyCredential.DoesNotExist, WebAuthnException):
        return _passkey_error(
            "Der Passkey ist ungültig oder wurde entfernt.",
            code="verification_failed",
        )

    user = passkey.user
    auth_login(
        request,
        user,
        backend="django.contrib.auth.backends.ModelBackend",
    )
    clear_auth_rate_limit(
        request,
        "passkey",
        account_reference=str(user.pk),
    )
    redirect_to = state.get("next") or reverse("dashboard")
    if not url_has_allowed_host_and_scheme(
        redirect_to,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        redirect_to = reverse("dashboard")
    return JsonResponse({"ok": True, "redirect": redirect_to})


@sensitive_variables("secret", "encrypted_secret")
@login_required
@require_POST
def two_factor_setup_start(request):
    user_settings, _ = UserSettings.objects.get_or_create(user=request.user)
    if user_settings.two_factor_enabled:
        return JsonResponse({"error": "already_enabled"}, status=400)

    encrypted_secret = request.session.get(
        TWO_FACTOR_SETUP_SECRET_SESSION_KEY,
        "",
    )
    secret = decrypt_totp_secret(encrypted_secret) if encrypted_secret else ""
    if not secret:
        secret = generate_totp_secret()
        request.session[TWO_FACTOR_SETUP_SECRET_SESSION_KEY] = (
            encrypt_totp_secret(secret)
        )
    return JsonResponse(
        {
            "secret": secret,
            "qr_data_uri": provisioning_qr_data_uri(
                provisioning_uri(secret, request.user)
            ),
        }
    )


@sensitive_post_parameters("code")
@login_required
@require_POST
def two_factor_setup(request):
    user_settings, _ = UserSettings.objects.get_or_create(user=request.user)
    if user_settings.two_factor_enabled:
        messages.info(
            request,
            "Zwei-Faktor-Authentifizierung ist bereits aktiv.",
        )
        return _security_settings_redirect()

    encrypted_secret = request.session.get(
        TWO_FACTOR_SETUP_SECRET_SESSION_KEY,
        "",
    )
    secret = decrypt_totp_secret(encrypted_secret) if encrypted_secret else ""
    if not secret:
        messages.error(
            request,
            "Die Einrichtung ist abgelaufen. Bitte versuche es erneut.",
        )
        return dashboard(
            request,
            open_account_security=True,
            show_two_factor_setup=True,
        )

    form = TwoFactorCodeForm(request.POST)
    if form.is_valid():
        rate_limit = consume_auth_rate_limit(
            request,
            "two_factor",
            account_reference=str(request.user.pk),
        )
        if rate_limit.limited:
            messages.error(
                request,
                "Zu viele Versuche. Bitte warte und versuche es später erneut.",
            )
            response = dashboard(
                request,
                open_account_security=True,
                show_two_factor_setup=True,
            )
            response.status_code = 429
            return response
        if verify_totp(secret, form.cleaned_data["code"]):
            with transaction.atomic():
                locked_settings = UserSettings.objects.select_for_update().get(
                    pk=user_settings.pk
                )
                locked_settings.two_factor_secret = encrypt_totp_secret(secret)
                locked_settings.two_factor_enabled = True
                locked_settings.two_factor_enabled_at = timezone.now()
                locked_settings.save(
                    update_fields=[
                        "two_factor_secret",
                        "two_factor_enabled",
                        "two_factor_enabled_at",
                    ]
                )
                recovery_codes = regenerate_recovery_codes(request.user)
            request.session.pop(TWO_FACTOR_SETUP_SECRET_SESSION_KEY, None)
            clear_auth_rate_limit(
                request,
                "two_factor",
                account_reference=str(request.user.pk),
            )
            record_security_event(
                request.user,
                AccountSecurityEvent.EventType.TWO_FACTOR_ENABLED,
                request=request,
            )
            messages.success(
                request,
                "Zwei-Faktor-Authentifizierung ist jetzt aktiv.",
            )
            return dashboard(
                request,
                recovery_codes=recovery_codes,
                open_account_security=True,
            )
    messages.error(request, "Der Code ist ungültig oder abgelaufen.")
    return dashboard(
        request,
        open_account_security=True,
        show_two_factor_setup=True,
    )


@login_required
@require_POST
def two_factor_setup_cancel(request):
    request.session.pop(TWO_FACTOR_SETUP_SECRET_SESSION_KEY, None)
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return JsonResponse({"cancelled": True})
    messages.info(request, "Die 2FA-Einrichtung wurde abgebrochen.")
    return _security_settings_redirect()


@sensitive_post_parameters("password")
@login_required
@require_POST
def two_factor_recovery_codes(request):
    user_settings, _ = UserSettings.objects.get_or_create(user=request.user)
    if not user_settings.two_factor_enabled:
        messages.error(
            request,
            "Zwei-Faktor-Authentifizierung ist nicht aktiv.",
        )
        return _security_settings_redirect()

    rate_limit = consume_auth_rate_limit(
        request,
        "recovery_code",
        account_reference=str(request.user.pk),
    )
    if rate_limit.limited:
        messages.error(
            request,
            "Zu viele Versuche. Bitte warte und versuche es später erneut.",
        )
        return _security_settings_redirect()

    form = AccountPasswordConfirmationForm(request.user, request.POST)
    if not form.is_valid():
        messages.error(request, "Das aktuelle Passwort ist nicht korrekt.")
        return _security_settings_redirect()

    recovery_codes = regenerate_recovery_codes(request.user)
    clear_auth_rate_limit(
        request,
        "recovery_code",
        account_reference=str(request.user.pk),
    )
    record_security_event(
        request.user,
        AccountSecurityEvent.EventType.RECOVERY_CODES_REGENERATED,
        request=request,
    )
    messages.success(
        request,
        "Neue Wiederherstellungscodes wurden erzeugt.",
    )
    return dashboard(
        request,
        recovery_codes=recovery_codes,
        open_account_security=True,
    )


@sensitive_post_parameters("password", "code")
@login_required
@require_POST
def two_factor_disable(request):
    user_settings, _ = UserSettings.objects.get_or_create(user=request.user)
    if not user_settings.two_factor_enabled:
        messages.info(
            request,
            "Zwei-Faktor-Authentifizierung ist bereits aus.",
        )
        return _security_settings_redirect()

    rate_limit = consume_auth_rate_limit(
        request,
        "two_factor",
        account_reference=str(request.user.pk),
    )
    if rate_limit.limited:
        messages.error(
            request,
            "Zu viele Versuche. Bitte warte und versuche es später erneut.",
        )
        return _security_settings_redirect()

    form = TwoFactorDisableForm(request.user, request.POST)
    if not form.is_valid():
        messages.error(request, "Passwort oder Sicherheitscode ist ungültig.")
        return _security_settings_redirect()

    secret = decrypt_totp_secret(user_settings.two_factor_secret)
    code = form.cleaned_data["code"]
    second_factor_valid = bool(secret and verify_totp(secret, code))
    if not second_factor_valid:
        second_factor_valid = consume_recovery_code(request.user, code)
    if not second_factor_valid:
        messages.error(request, "Passwort oder Sicherheitscode ist ungültig.")
        return _security_settings_redirect()

    with transaction.atomic():
        locked_settings = UserSettings.objects.select_for_update().get(
            pk=user_settings.pk
        )
        locked_settings.two_factor_enabled = False
        locked_settings.two_factor_secret = ""
        locked_settings.two_factor_enabled_at = None
        locked_settings.save(
            update_fields=[
                "two_factor_enabled",
                "two_factor_secret",
                "two_factor_enabled_at",
            ]
        )
        request.user.two_factor_recovery_codes.all().delete()
    clear_auth_rate_limit(
        request,
        "two_factor",
        account_reference=str(request.user.pk),
    )
    record_security_event(
        request.user,
        AccountSecurityEvent.EventType.TWO_FACTOR_DISABLED,
        request=request,
    )
    messages.success(
        request,
        "Zwei-Faktor-Authentifizierung wurde deaktiviert.",
    )
    return _security_settings_redirect()


@login_required
def export_account_data(request):
    payload = {
        "exported_at": timezone.now().isoformat(),
        "user": {
            "username": request.user.get_username(),
            "email": request.user.email or "",
        },
        "characters": [],
    }
    characters = (
        Character.objects.filter(owner=request.user)
        .select_related("race")
        .order_by("name", "id")
    )
    for character in characters:
        payload["characters"].append(
            {
                "id": character.id,
                "name": character.name,
                "race": character.race.name if character.race_id else "",
                "gender": character.gender,
                "is_archived": character.is_archived,
                "money": character.money,
                "is_npc": character.is_npc,
                "npc_tracks_experience": character.npc_tracks_experience,
                "overall_experience": character.overall_experience,
                "current_experience": character.current_experience,
                "used_experience": character.used_experience,
                "current_damage": character.current_damage,
                "created_at": (
                    character.created_at.isoformat()
                    if getattr(character, "created_at", None) else None
                ),
                "items": list(
                    CharacterItem.objects.filter(owner=character)
                    .select_related("item", "quality")
                    .order_by("item__name", "id")
                    .values(
                        "item__name", "amount", "equipped", "quality__name",
                        "description",
                    )
                ),
                "diary_entries": list(
                    CharacterDiaryEntry.objects.filter(character=character)
                    .order_by("created_at", "id")
                    .values("text", "created_at", "updated_at")
                ),
            }
        )
    response = HttpResponse(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        content_type="application/json; charset=utf-8",
    )
    response["Content-Disposition"] = (
        'attachment; filename="codex-arcana-account-export.json"'
    )
    return response


@require_POST
def roll_dice_view(request):
    try:
        data = json.loads(request.body or "{}")
        sides = int(data.get("sides", 10))
        count = int(data.get("count", 2))

        if sides < 2 or count < 1:
            return JsonResponse(
                {"error": "Invalid dice configuration."},
                status=400,
            )

        engine = DiceEngine(dice_sides=sides, dice_rolls=count)
        result = engine.roll()

        return JsonResponse(result)

    except (ValueError, TypeError, json.JSONDecodeError):
        return JsonResponse(
            {"error": "Invalid request body."},
            status=400,
        )


def _legal_context() -> dict:
    """Return legal page context from deployment-specific settings."""
    legal = dict(getattr(settings, "LEGAL_INFO", {}) or {})
    missing_required = not all(
        [
            (legal.get("operator_name") or "").strip(),
            (legal.get("address") or "").strip(),
            (legal.get("email") or "").strip(),
        ]
    )
    legal["missing_required"] = missing_required
    return {"legal": legal}


def _owned_character_or_404(request, character_id: int) -> Character:
    """Return one character that belongs to the current authenticated user."""
    return get_object_or_404(
        Character.objects.select_related("race", "owner"),
        pk=character_id,
        owner=request.user,
    )


def _owned_character_item_or_404(request, pk: int) -> CharacterItem:
    """Return one inventory row whose character belongs to the current user."""
    return get_object_or_404(
        CharacterItem.objects.select_related("item", "owner").prefetch_related("item__runes", "runes", "item_runes__rune"),
        pk=pk,
        owner__owner=request.user,
    )


def _owned_character_creature_or_404(request, pk: int) -> CharacterCreature:
    """Return one creature instance whose character belongs to the current user."""
    return get_object_or_404(
        CharacterCreature.objects.select_related("owner", "owner__owner", "creature", "source_binding", "quality"),
        pk=pk,
        owner__owner=request.user,
    )


def _owned_diary_entry_or_404(request, character_id: int, entry_id: int) -> tuple[Character, CharacterDiaryEntry]:
    """Return one diary entry that belongs to one owned character."""
    character = _owned_character_or_404(request, character_id)
    entry = get_object_or_404(
        CharacterDiaryEntry.objects.select_related("character"),
        pk=entry_id,
        character=character,
    )
    return character, entry


def _owned_character_skill_or_404(request, character_id: int, character_skill_id: int) -> tuple[Character, CharacterSkill]:
    """Return one learned skill row that belongs to one owned character."""
    character = _owned_character_or_404(request, character_id)
    character_skill = get_object_or_404(
        CharacterSkill.objects.select_related("character", "skill"),
        pk=character_skill_id,
        character=character,
    )
    return character, character_skill


def _owned_character_trait_or_404(request, character_id: int, character_trait_id: int) -> tuple[Character, CharacterTrait]:
    """Return one trait row that belongs to one owned character."""
    character = _owned_character_or_404(request, character_id)
    character_trait = get_object_or_404(
        CharacterTrait.objects.select_related("owner", "trait"),
        pk=character_trait_id,
        owner=character,
    )
    return character, character_trait


def _owned_technique_for_character_or_404(
    request,
    character_id: int,
    technique_id: int,
) -> tuple[Character, Technique]:
    """Return one technique that belongs to one owned character's learned schools."""
    character = _owned_character_or_404(request, character_id)
    technique = get_object_or_404(
        Technique.objects.select_related("school", "path"),
        pk=technique_id,
        school_id__in=character.schools.values_list("school_id", flat=True),
    )
    return character, technique


def _parse_iso_date(raw_value) -> date_cls | None:
    """Parse one HTML date input value into a Python date."""
    raw = str(raw_value or "").strip()
    if not raw:
        return None
    try:
        return date_cls.fromisoformat(raw)
    except ValueError:
        return None


def _normalize_diary_entries(character: Character) -> list[CharacterDiaryEntry]:
    """Guarantee stable order and exactly one empty editable tail entry per character."""
    with transaction.atomic():
        entries = list(
            CharacterDiaryEntry.objects
            .select_for_update()
            .filter(character=character)
            .order_by("order_index", "id")
        )
        if not entries:
            CharacterDiaryEntry.objects.create(
                character=character,
                order_index=0,
                text="",
                entry_date=None,
                is_fixed=False,
            )
            return list(
                CharacterDiaryEntry.objects
                .filter(character=character)
                .order_by("order_index", "id")
            )

        trailing_blank_entries: list[CharacterDiaryEntry] = []
        for entry in reversed(entries):
            if entry.is_fixed or (entry.text or "").strip():
                break
            trailing_blank_entries.append(entry)
        trailing_blank_entries.reverse()

        if not trailing_blank_entries:
            entries.append(
                CharacterDiaryEntry.objects.create(
                    character=character,
                    order_index=len(entries),
                    text="",
                    entry_date=None,
                    is_fixed=False,
                )
            )
        elif len(trailing_blank_entries) > 1:
            stale_entries = trailing_blank_entries[:-1]
            CharacterDiaryEntry.objects.filter(pk__in=[entry.pk for entry in stale_entries]).delete()
            entries = entries[:len(entries) - len(trailing_blank_entries)] + [trailing_blank_entries[-1]]

        dirty_entries: list[CharacterDiaryEntry] = []
        for index, entry in enumerate(entries):
            if entry.order_index != index:
                entry.order_index = index
                dirty_entries.append(entry)
        if dirty_entries:
            CharacterDiaryEntry.objects.bulk_update(dirty_entries, ["order_index"])

        return list(
            CharacterDiaryEntry.objects
            .filter(character=character)
            .order_by("order_index", "id")
        )


def _serialize_diary_entry(entry: CharacterDiaryEntry) -> dict[str, object]:
    """Return one diary entry payload for the character-sheet frontend."""
    from charsheet.calendar_views import date_payload
    from charsheet.engine.calendar_engine import CalendarEngine

    calendar_date = None
    if entry.calendar_system_id and entry.calendar_absolute_day is not None:
        calendar_date = date_payload(
            CalendarEngine(), entry.calendar_system,
            entry.calendar_absolute_day,
        )
    return {
        "id": entry.id,
        "order_index": entry.order_index,
        "text": entry.text,
        "entry_date": entry.entry_date.isoformat() if entry.entry_date else "",
        "calendar_date": calendar_date,
        "is_fixed": bool(entry.is_fixed),
        "is_empty": entry.is_empty,
        "created_at": entry.created_at.isoformat(),
        "updated_at": entry.updated_at.isoformat(),
    }


def _diary_payload(character: Character, *, current_entry_id: int | None = None) -> dict[str, object]:
    """Return normalized diary state payload for one character."""
    from charsheet.calendar_views import date_payload, initial_date
    from charsheet.engine.calendar_engine import CalendarEngine
    from charsheet.models import CalendarSystem, CharacterDate

    entries = _normalize_diary_entries(character)
    engine = CalendarEngine()
    systems = {}
    for system in CalendarSystem.objects.select_related("calendar_definition"):
        try:
            engine.system_offset(system)
        except ValidationError:
            continue
        systems[system.pk] = system
    stored = CharacterDate.objects.filter(character=character).first()
    calendar_dates = [
        date_payload(
            engine, system,
            stored.absolute_day if stored else initial_date(
                engine, system, systems,
            ),
        )
        for system in systems.values()
    ]
    if current_entry_id is None and entries:
        current_entry_id = entries[-1].id
    return {
        "ok": True,
        "entries": [_serialize_diary_entry(entry) for entry in entries],
        "current_entry_id": current_entry_id,
        "calendar_dates": calendar_dates,
        "calendar_systems": [
            {
                "id": system.pk,
                "name": system.name,
                "abbreviation": system.abbreviation,
                "months": [
                    {"number": number, "name": month.name}
                    for number, month in enumerate(
                        engine.structure(system.calendar_definition)[0], 1,
                    )
                ],
            }
            for system in systems.values()
        ],
    }


def _update_diary_calendar(entry, payload):
    """Validate an optional calendar snapshot before saving the entry."""
    from charsheet.calendar_views import integer
    from charsheet.engine.calendar_engine import CalendarEngine
    from charsheet.models import CalendarSystem

    if "calendar_date" not in payload:
        return []
    value = payload["calendar_date"]
    if value is None:
        entry.calendar_system = None
        entry.calendar_absolute_day = None
    else:
        if not isinstance(value, dict):
            raise ValueError("Ungültiges Ingame-Datum.")
        system = CalendarSystem.objects.filter(
            pk=integer(value.get("system")),
        ).first()
        if system is None:
            raise ValueError("Unbekannte Zeitrechnung.")
        engine = CalendarEngine()
        if "year" in value:
            absolute = integer(engine.to_absolute(
                system, integer(value.get("year")),
                integer(value.get("month")), integer(value.get("day")),
            ))
        else:
            absolute = integer(value.get("absolute_day"))
            engine.from_absolute(system, absolute)
        entry.calendar_system = system
        entry.calendar_absolute_day = absolute
    return ["calendar_system", "calendar_absolute_day"]


def _read_json_payload(request) -> dict[str, object]:
    """Parse one JSON request body into a dictionary."""
    try:
        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _decode_card_image_data_url(raw_value: str) -> tuple[bytes, str] | None:
    """Decode one cropped card-image Data URL into bytes and an extension."""
    raw_value = str(raw_value or "").strip()
    if not raw_value:
        return None
    if "," not in raw_value:
        return None
    header, encoded = raw_value.split(",", 1)
    if ";base64" not in header:
        return None
    mime_type = header.split(":", 1)[-1].split(";", 1)[0].lower()
    extension_by_mime = {
        "image/jpeg": "jpg",
        "image/png": "png",
        "image/webp": "webp",
    }
    extension = extension_by_mime.get(mime_type)
    if extension is None:
        return None
    try:
        decoded = base64.b64decode(encoded)
    except (ValueError, binascii.Error):
        return None
    if not decoded:
        return None
    return decoded, extension


def _save_cropped_card_image(instance, field_name: str, raw_value: str, name_seed: str) -> bool:
    """Save cropped card-image Data URL to an ImageField."""
    decoded = _decode_card_image_data_url(raw_value)
    if decoded is None:
        return False
    content, extension = decoded
    image_field = getattr(instance, field_name)
    if image_field:
        image_field.delete(save=False)
    safe_name = "".join(ch.lower() if ch.isalnum() else "-" for ch in str(name_seed or "card")).strip("-")
    safe_name = safe_name or "card"
    image_field.save(
        f"{safe_name}-card-{uuid4().hex[:10]}.{extension}",
        ContentFile(content),
        save=False,
    )
    return True


def _is_partial_request(request) -> bool:
    """Return whether the caller expects JSON-wrapped rendered partials."""
    return (
        request.headers.get("x-requested-with") == "XMLHttpRequest"
        or request.META.get("HTTP_X_REQUESTED_WITH") == "XMLHttpRequest"
        or "application/json" in request.headers.get("accept", "")
        or request.POST.get("ajax") == "1"
    )


@loading_sheet()
def _build_sheet_context_for_request(
    request,
    character: Character,
    *,
    close_learn_window_once: bool = False,
    skip_magic_sync: bool = False,
    read_only: bool = False,
    sl_effect_group_id: int | None = None,
    include_learning_catalog: bool = False,
) -> dict[str, object]:
    """Build the full sheet context including request-specific dice settings."""
    if not read_only:
        expire_due_transfers()
    skip_magic_sync = skip_magic_sync or request.session.pop("skip_magic_sync_once", False)
    magic_engine = character.get_magic_engine(refresh=True)
    if not skip_magic_sync and not read_only:
        magic_engine.sync_character_magic()
    magic_engine.normalize_current_arcane_power(persist=not read_only)
    runtime_attribute_adjustments = _temporary_attribute_adjustments(request, character.pk)
    if read_only:
        character.get_engine(
            refresh=True,
            runtime_attribute_adjustments=runtime_attribute_adjustments,
        )
    else:
        _engine_after_unwieldable_weapon_cleanup(
            character,
            runtime_attribute_adjustments,
        )
    context = build_character_sheet_context(
        character,
        npc_adjustments=lambda pk: _temporary_attribute_adjustments(
            request, pk,
        ),
        close_learn_window_once=close_learn_window_once,
        read_only=read_only,
        sl_effect_group_id=sl_effect_group_id,
        include_learning_catalog=include_learning_catalog,
    )
    if read_only:
        user_settings = UserSettings.objects.filter(user=request.user).first() or UserSettings(user=request.user)
    else:
        user_settings, _ = UserSettings.objects.get_or_create(user=request.user)
    context["dddice_enabled"] = user_settings.dddice_enabled
    context["dddice_config"] = {
        "apiKey": user_settings.dddice_api_key,
        "roomId": user_settings.dddice_room_id,
        "roomPassword": user_settings.dddice_room_password,
        "themeId": user_settings.dddice_theme_id,
    }
    context["request"] = request
    context["temporary_attribute_adjustments"] = runtime_attribute_adjustments
    context["temporary_attribute_update_url"] = (
        ""
        if read_only
        else reverse("update_temporary_attribute", args=[character.pk])
    )
    context["open_item_transfer_count"] = (
        0
        if read_only
        else ItemTransfer.objects.filter(
            recipient=character,
            status=ItemTransfer.Status.PENDING,
        ).count()
    )
    return context


def _temporary_attribute_response(
    request,
    character: Character,
    *,
    read_only: bool = False,
    update_url: str = "",
) -> JsonResponse:
    """Apply one runtime adjustment operation and return all affected sheet fragments."""
    payload = _read_json_payload(request)
    short_name = str(payload.get("attribute") or "").strip().upper()
    operation = str(payload.get("operation") or "").strip().lower()
    if short_name not in TEMPORARY_ATTRIBUTE_CODES:
        return JsonResponse({"ok": False, "error": "invalid_attribute"}, status=400)
    if operation not in {"increment", "decrement", "reset"}:
        return JsonResponse({"ok": False, "error": "invalid_operation"}, status=400)
    try:
        amount = int(payload.get("amount", 1))
    except (TypeError, ValueError):
        return JsonResponse({"ok": False, "error": "invalid_amount"}, status=400)
    if amount < 1 or amount > 100:
        return JsonResponse({"ok": False, "error": "invalid_amount"}, status=400)

    adjustments = _temporary_attribute_adjustments(request, character.pk)
    if operation == "increment":
        adjustments[short_name] = int(adjustments.get(short_name, 0)) + amount
    elif operation == "decrement":
        adjustments[short_name] = int(adjustments.get(short_name, 0)) - amount
    else:
        adjustments.pop(short_name, None)
    if adjustments.get(short_name) == 0:
        adjustments.pop(short_name, None)
    if short_name == "GK" and short_name in adjustments:
        size_classes = [value for value, _label in GK_CHOICES]
        base_size_class = getattr(character.race, "size_class", GK_AVERAGE) or GK_AVERAGE
        base_index = size_classes.index(base_size_class) if base_size_class in size_classes else size_classes.index(GK_AVERAGE)
        adjustments_without_size = dict(adjustments)
        adjustments_without_size.pop("GK", None)
        persistent_engine = character.get_engine(
            refresh=True,
            runtime_attribute_adjustments=adjustments_without_size,
        )
        persistent_adjustment = persistent_engine.size_class_adjustment()
        adjustments["GK"] = max(
            -base_index - persistent_adjustment,
            min(
                len(size_classes) - 1 - base_index - persistent_adjustment,
                int(adjustments["GK"]),
            ),
        )
        if adjustments["GK"] == 0:
            adjustments.pop("GK", None)
    _store_temporary_attribute_adjustments(request, character.pk, adjustments)

    if short_name == "GK":
        _engine_after_unwieldable_weapon_cleanup(character, adjustments)
    else:
        character.get_engine(
            refresh=True,
            runtime_attribute_adjustments=adjustments,
        )
    context = build_temporary_attribute_context(character, read_only=read_only)
    partial_keys = TEMPORARY_ATTRIBUTE_PARTIAL_KEYS
    if short_name == "GK":
        context.update(build_inventory_partial_context(character))
        partial_keys = (*partial_keys, "size_class_panel", "inventory_panel")
    context["request"] = request
    context["temporary_attribute_adjustments"] = adjustments
    context["temporary_attribute_update_url"] = (
        update_url
        or reverse("update_temporary_attribute", args=[character.pk])
    )
    partials = [
        {
            "target": SHEET_PARTIAL_TEMPLATES[key][0],
            "html": render_to_string(SHEET_PARTIAL_TEMPLATES[key][1], context, request=request),
        }
        for key in partial_keys
    ]
    return JsonResponse(
        {
            "ok": True,
            "adjustments": context["temporary_attribute_adjustments"],
            "partials": partials,
            "woundThresholdRows": context["wound_threshold_rows"],
            "battleCalculatorPayload": context["battle_calculator_payload"],
        }
    )


def _sheet_partials_response(
    request, character: Character, *partial_keys: str,
    include_learning_catalog: bool = True,
) -> JsonResponse:
    """Render one or more server-truth sheet partials for targeted DOM replacement."""
    if partial_keys == ("wallet_panel",):
        context = build_wallet_context(character)
        context["open_item_transfer_count"] = ItemTransfer.objects.filter(
            recipient=character, status=ItemTransfer.Status.PENDING,
        ).count()
    else:
        context = _build_sheet_context_for_request(
            request, character,
            include_learning_catalog=(
                include_learning_catalog and "learning_budget" in partial_keys
            ),
        )
    partials = _render_sheet_partials(request, context, partial_keys)
    return JsonResponse(
        {
            "ok": True,
            "characterId": character.pk,
            "partials": partials,
            "openItemTransferCount": context.get("open_item_transfer_count", 0),
        }
    )


@loading_sheet()
def _skill_visibility_response(request, character: Character) -> JsonResponse:
    """Refresh only the skill list and visibility manager after a toggle."""
    character.get_engine(
        refresh=True,
        runtime_attribute_adjustments=_temporary_attribute_adjustments(
            request, character.pk,
        ),
    )
    context = build_skill_visibility_context(character)
    context["request"] = request
    return JsonResponse({
        "ok": True,
        "characterId": character.pk,
        "partials": _render_sheet_partials(
            request, context, ("skills_panel", "load_panel"),
        ),
        "openItemTransferCount": ItemTransfer.objects.filter(
            recipient=character, status=ItemTransfer.Status.PENDING,
        ).count(),
    })


def _inventory_panel_response(request, character: Character) -> JsonResponse:
    """Render only the inventory panel after local inventory-list mutations."""
    context = build_inventory_partial_context(character)
    context["request"] = request
    open_item_transfer_count = ItemTransfer.objects.filter(
        recipient=character,
        status=ItemTransfer.Status.PENDING,
    ).count()
    return JsonResponse(
        {
            "ok": True,
            "partials": _render_sheet_partials(request, context, ("inventory_panel",)),
            "openItemTransferCount": open_item_transfer_count,
        }
    )


def _fame_panel_response(request, character: Character) -> JsonResponse:
    """Render the fame panel and Ruf values after local point mutations."""
    context = build_fame_partial_context(character)
    context["request"] = request
    return JsonResponse(
        {
            "ok": True,
            "partials": _render_sheet_partials(request, context, ("fame_panel",)),
            "reputationPoints": {
                "personal": character.reputation_personal_points,
                "group": character.reputation_group_points,
                "artefact": character.artefact_rank,
                "availablePersonalRank": context["effective_personal_fame_rank"],
            },
        }
    )


def _accepted_item_partial_keys(transfers: list[ItemTransfer]) -> tuple[str, ...]:
    keys: list[str] = ["inventory_panel"]
    item_ids = {int(transfer.item_id) for transfer in transfers if transfer.item_id}
    if not item_ids:
        return tuple(keys)
    base_item_ids = CharacterItem.objects.filter(pk__in=item_ids).values("item_id")
    if CreatureSourceBinding.objects.filter(
        active=True, item_trigger_id__in=base_item_ids,
    ).exists():
        _append_partial_key(keys, "card_hand")
    effects = [
        *ItemSemanticEffect.objects.filter(item_id__in=base_item_ids),
        *CharacterItemSemanticEffect.objects.filter(character_item_id__in=item_ids),
    ]
    if effects:
        for key in _item_semantic_effect_toggle_partial_keys(effects):
            _append_partial_key(keys, key)
    return tuple(keys)


def _accepted_transfer_partials_response(
    request,
    character: Character,
    transfers: list[ItemTransfer],
) -> JsonResponse:
    partial_keys = _accepted_item_partial_keys(transfers)
    context = _build_item_semantic_effect_partial_context_for_request(
        request,
        character,
        partial_keys,
    )
    return JsonResponse(
        {
            "ok": True,
            "characterId": character.pk,
            "accepted": [transfer.pk for transfer in transfers],
            "partials": _render_sheet_partials(request, context, partial_keys),
            "openItemTransferCount": context.get("open_item_transfer_count", 0),
        }
    )


def _build_item_semantic_effect_partial_context_for_request(
    request,
    character: Character,
    partial_keys,
) -> dict[str, object]:
    """Build a narrow request-aware context for item semantic-effect refreshes."""
    magic_engine = character.get_magic_engine(refresh=True)
    if "spell_panel" in partial_keys:
        magic_engine.sync_character_magic()
    magic_engine.normalize_current_arcane_power(persist=True)
    runtime_attribute_adjustments = _temporary_attribute_adjustments(request, character.pk)
    _engine_after_unwieldable_weapon_cleanup(
        character,
        runtime_attribute_adjustments,
    )
    context = build_item_semantic_effect_partial_context(character, partial_keys)
    context["request"] = request
    context["temporary_attribute_adjustments"] = runtime_attribute_adjustments
    context["temporary_attribute_update_url"] = reverse("update_temporary_attribute", args=[character.pk])
    context["open_item_transfer_count"] = ItemTransfer.objects.filter(
        recipient=character,
        status=ItemTransfer.Status.PENDING,
    ).count()
    return context


def _item_semantic_effect_toggle_partial_keys(effects) -> tuple[str, ...]:
    """Return the narrow sheet fragments whose displayed values can depend on these effects."""
    selected_keys: list[str] = ["inventory_panel"]
    selected_set = set(selected_keys)

    for effect in effects:
        domain = str(getattr(effect, "target_domain", "") or "")
        target_key = str(getattr(effect, "target_key", "") or "")
        try:
            modifier = effect.to_modifier()
            domain = str(getattr(modifier, "target_domain", domain) or domain)
            target_key = str(getattr(modifier, "target_key", target_key) or target_key)
        except Exception:
            domain = domain or "__fallback__"
        keys = ITEM_SEMANTIC_EFFECT_PARTIAL_KEYS_BY_DOMAIN.get(
            domain,
            ITEM_SEMANTIC_EFFECT_FALLBACK_PARTIAL_KEYS,
        )
        if domain in {"spell_focus", "spell_grant"}:
            keys = ("spell_panel",)
        elif domain == "resource" and target_key == CP_BUDGET:
            keys = ("wallet_panel",)
        elif domain == "resource" and target_key == ARTIFACT_RANK:
            keys = ("fame_panel",)
        elif domain in {"resource", "derived_stat"} and (
            target_key == ADDITIONAL_ARCANE_POWER
        ):
            keys = ("damage_panel",)
        for key in keys:
            if key not in selected_set:
                selected_set.add(key)
                selected_keys.append(key)
        if domain == "derived_stat" and target_key == CHARACTER_SIZE_CLASS:
            for key in ("character_header", "skills_panel"):
                if key not in selected_set:
                    selected_set.add(key)
                    selected_keys.append(key)
    return tuple(selected_keys)


def _effects_affect_body_armor(effects) -> bool:
    """Return whether toggled item effects can change the body-zone map."""
    for effect in effects:
        domain = str(getattr(effect, "target_domain", "") or "")
        target_key = str(getattr(effect, "target_key", "") or "")
        try:
            modifier = effect.to_modifier()
            domain = str(getattr(modifier, "target_domain", domain) or domain)
            target_key = str(
                getattr(modifier, "target_key", target_key)
                or target_key
            )
        except Exception:
            pass
        if domain == "derived_stat" and target_key == DEFENSE_RS:
            return True
    return False


def _body_armor_payload(character: Character) -> dict[str, object]:
    """Return current body-zone armor values for lightweight client updates."""
    engine = character.engine
    return {
        "shield": engine.shield_protection(),
        **engine.armor_zone_protection(),
        "physical_zones": engine.physical_armor_zones(),
        "magical_protection": engine.has_magical_armor_protection(),
    }


def _render_sheet_partials(request, context: dict[str, object], partial_keys) -> list[dict[str, str]]:
    """Render selected sheet fragments once, preserving caller order."""
    partials: list[dict[str, str]] = []
    for key in partial_keys:
        target_id, template_name = SHEET_PARTIAL_TEMPLATES[key]
        partials.append(
            {
                "target": target_id,
                "html": render_to_string(template_name, context, request=request),
            }
        )
    return partials


def _character_external_sheet_signature(character: Character) -> str:
    """Return a cheap signature for externally changed sheet state."""
    item_ids = list(
        CharacterItem.objects.filter(
            Q(owner=character)
            | Q(original_owner_character=character)
        )
        .order_by("id")
        .values_list("id", flat=True)
    )
    disclosure_rows = list(
        CharacterItemDisclosure.objects
        .filter(character_item_id__in=item_ids)
        .order_by("character_item_id", "field_key")
        .values_list(
            "character_item_id",
            "field_key",
            "revealed",
            "alternative_text",
            "alternative_image",
        )
    )
    identification_state_rows = list(
        CharacterItemIdentificationState.objects
        .filter(character_item_id__in=item_ids)
        .order_by("character_item_id")
        .values_list("character_item_id", "initialized")
    )
    identification_rows = list(
        CharacterItemEffectIdentification.objects
        .filter(character_item_id__in=item_ids)
        .order_by("character_item_id", "item_effect_id", "character_item_effect_id")
        .values_list(
            "character_item_id",
            "item_effect_id",
            "character_item_effect_id",
            "identified",
            "alternative_text",
        )
    )
    transfer_rows = list(
        ItemTransfer.objects
        .filter(recipient=character, status=ItemTransfer.Status.PENDING)
        .order_by("id")
        .values_list("id", "sender_id", "item_id", "quantity", "created_at", "expires_at")
    )
    payload = json.dumps(
        {
            "money": character.money,
            "items": item_ids,
            "disclosures": disclosure_rows,
            "identification_state": identification_state_rows,
            "identifications": identification_rows,
            "transfers": transfer_rows,
        },
        default=str,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _character_dashboard_state(character: Character) -> dict[str, str]:
    """Build one compact status payload for dashboard character rows."""
    wound_stage, _penalty = character.engine.current_wound_stage()
    if wound_stage == "-":
        condition = "Unverletzt"
    else:
        condition = f"Wundstufe: {wound_stage}"
    experience = (
        f"{character.used_experience} EP verwendet"
        if character.unlimited_ep
        else f"{character.current_experience} / {character.overall_experience} EP"
    )
    return {
        "experience": experience,
        "condition": condition,
    }


def _divine_card_can_edit(binding: CharacterDivineEntity) -> bool:
    return bool(
        binding.entity_id
        and binding.entity.is_customizable
        and binding.character.schools.filter(
            school_id=binding.school_id,
            level__gt=0,
        ).exists()
    )


def _allowed_divine_card_aspect_ids(binding: CharacterDivineEntity) -> set[int]:
    entity = binding.entity
    if entity.aspect_selection_mode == DivineEntity.AspectSelectionMode.CHOOSE_FROM_ENTITY:
        return set(
            entity.aspects.filter(aspect_id__isnull=False).values_list("aspect_id", flat=True)
        )
    if entity.aspect_selection_mode == DivineEntity.AspectSelectionMode.FREE:
        return set(Aspect.objects.values_list("id", flat=True))
    return set()


def _druid_card_can_edit(binding: CharacterDruidCult) -> bool:
    return bool(binding.cult_id and binding.cult.is_customizable)


def _allowed_druid_card_aspect_ids(binding: CharacterDruidCult) -> set[int]:
    cult = binding.cult
    if cult.aspect_selection_mode == DivineEntity.AspectSelectionMode.CHOOSE_FROM_ENTITY:
        return set(
            cult.aspects.filter(aspect_id__isnull=False).values_list("aspect_id", flat=True)
        )
    if cult.aspect_selection_mode == DivineEntity.AspectSelectionMode.FREE:
        return set(Aspect.objects.values_list("id", flat=True))
    return set()


def _shaman_card_can_edit(binding: CharacterShamanPatron) -> bool:
    return bool(binding.patron_id and binding.patron.is_customizable)


def _allowed_shaman_card_aspect_ids(binding: CharacterShamanPatron) -> set[int]:
    patron = binding.patron
    if patron.aspect_selection_mode == DivineEntity.AspectSelectionMode.CHOOSE_FROM_ENTITY:
        return set(patron.aspects.values_list("id", flat=True))
    if patron.aspect_selection_mode == DivineEntity.AspectSelectionMode.FREE:
        return set(Aspect.objects.values_list("id", flat=True))
    return set()


def _render_shaman_card(request, character: Character) -> str:
    context = _build_sheet_context_for_request(request, character)
    return render_to_string(
        "charsheet/partials/_god_card.html",
        {
            **context,
            "divine_entity": context["selected_shaman_patron"].entity,
            "card_aspects": context["selected_shaman_card_aspects"],
            "selected_divine_card_aspects": context["selected_shaman_card_aspects"],
            "selected_divine_card_image_url": context["selected_shaman_card_image_url"],
            "selected_divine_card_title": context["selected_shaman_card_title"],
            "selected_divine_card_kind_label": context["selected_shaman_card_kind_label"],
            "selected_divine_card_kind_value": context["selected_shaman_card_kind_value"],
            "selected_divine_card_kind_options": context["selected_shaman_card_kind_options"],
            "selected_divine_card_typebar": context["selected_shaman_card_typebar"],
            "selected_divine_card_ability": context["selected_shaman_card_ability"],
            "selected_divine_card_fluff": context["selected_shaman_card_fluff"],
            "selected_divine_card_editable": context["selected_shaman_card_editable"],
            "selected_divine_card_update_url": context["selected_shaman_card_update_url"],
            "selected_divine_card_show_aspect_placeholder": context["selected_shaman_card_show_aspect_placeholder"],
            "selected_divine_card_aspect_placeholders": context["selected_shaman_card_aspect_placeholders"],
            "selected_divine_card_aspect_options": context["selected_shaman_card_aspect_options"],
            "selected_divine_binding": context["selected_shaman_binding"],
            "selected_divine_card_holo": True,
            "selected_divine_card_holo_kind": context["selected_shaman_card_holo_kind"],
        },
        request=request,
    )


@login_required
@require_POST
def update_divine_card(request, character_id: int):
    character = get_object_or_404(Character, pk=character_id, owner=request.user)
    binding = get_object_or_404(
        CharacterDivineEntity.objects.select_related("entity", "entity__school", "character"),
        character=character,
    )
    if not _divine_card_can_edit(binding):
        return JsonResponse({"ok": False, "error": "card_not_editable"}, status=403)

    entity = binding.entity
    if request.POST.get("action") == "choose_aspect":
        if entity.aspect_selection_mode == DivineEntity.AspectSelectionMode.FIXED:
            return JsonResponse({"ok": False, "error": "aspects_not_editable"}, status=403)
        allowed_ids = _allowed_divine_card_aspect_ids(binding)
        selected_aspect_ids: list[int] = []
        for raw_id in request.POST.getlist("core_aspects"):
            try:
                aspect_id = int(raw_id)
            except (TypeError, ValueError):
                continue
            if aspect_id in allowed_ids and aspect_id not in selected_aspect_ids:
                selected_aspect_ids.append(aspect_id)
        selected_aspect_ids = selected_aspect_ids[: int(entity.starting_aspect_count)]
        with transaction.atomic():
            binding.core_aspects.set(selected_aspect_ids)
        context = _build_sheet_context_for_request(request, character)
        card_html = render_to_string(
            "charsheet/partials/_god_card.html",
            {
                **context,
                "divine_entity": context["selected_divine_entity"],
                "card_aspects": context["selected_divine_card_aspects"],
            },
            request=request,
        )
        return JsonResponse({"ok": True, "cardHtml": card_html})

    binding.custom_name = str(request.POST.get("custom_name", ""))[:160].strip()
    binding.tradition_name = str(request.POST.get("tradition_name", ""))[:160].strip()
    binding.custom_g_ability = str(request.POST.get("custom_g_ability", binding.custom_g_ability)).strip()
    binding.custom_fluff = str(request.POST.get("custom_fluff", binding.custom_fluff)).strip()
    binding.custom_description = str(request.POST.get("custom_description", binding.custom_description)).strip()
    cropped_image = request.POST.get("custom_god_image_cropped_data", "")
    if request.POST.get("remove_custom_god_image") == "1":
        if binding.custom_god_image:
            binding.custom_god_image.delete(save=False)
        binding.custom_god_image = None
    elif _save_cropped_card_image(binding, "custom_god_image", cropped_image, binding.custom_name or entity.name):
        pass
    elif request.FILES.get("custom_god_image"):
        binding.custom_god_image = request.FILES["custom_god_image"]

    selected_aspect_ids: list[int] = []
    should_update_aspects = "core_aspects" in request.POST
    if should_update_aspects and entity.aspect_selection_mode != DivineEntity.AspectSelectionMode.FIXED:
        allowed_ids = _allowed_divine_card_aspect_ids(binding)
        for raw_id in request.POST.getlist("core_aspects"):
            try:
                aspect_id = int(raw_id)
            except (TypeError, ValueError):
                continue
            if aspect_id in allowed_ids and aspect_id not in selected_aspect_ids:
                selected_aspect_ids.append(aspect_id)
        selected_aspect_ids = selected_aspect_ids[: int(entity.starting_aspect_count)]

    with transaction.atomic():
        binding.full_clean()
        binding.save()
        if should_update_aspects and entity.aspect_selection_mode != DivineEntity.AspectSelectionMode.FIXED:
            binding.core_aspects.set(selected_aspect_ids)

    context = _build_sheet_context_for_request(request, character)
    card_html = render_to_string(
        "charsheet/partials/_god_card.html",
        {
            **context,
            "divine_entity": context["selected_divine_entity"],
            "card_aspects": context["selected_divine_card_aspects"],
        },
        request=request,
    )
    return JsonResponse({"ok": True, "cardHtml": card_html})


@login_required
@require_POST
def update_druid_card(request, character_id: int):
    character = get_object_or_404(Character, pk=character_id, owner=request.user)
    binding = get_object_or_404(
        CharacterDruidCult.objects.select_related("cult", "cult__school", "character"),
        character=character,
    )
    if not _druid_card_can_edit(binding):
        return JsonResponse({"ok": False, "error": "card_not_editable"}, status=403)

    cult = binding.cult
    if request.POST.get("action") == "choose_aspect":
        if cult.aspect_selection_mode == DivineEntity.AspectSelectionMode.FIXED:
            return JsonResponse({"ok": False, "error": "aspects_not_editable"}, status=403)
        allowed_ids = _allowed_druid_card_aspect_ids(binding)
        selected_aspect_ids: list[int] = []
        for raw_id in request.POST.getlist("core_aspects"):
            try:
                aspect_id = int(raw_id)
            except (TypeError, ValueError):
                continue
            if aspect_id in allowed_ids and aspect_id not in selected_aspect_ids:
                selected_aspect_ids.append(aspect_id)
        selected_aspect_ids = selected_aspect_ids[: int(cult.starting_aspect_count)]
        with transaction.atomic():
            binding.core_aspects.set(selected_aspect_ids)
    else:
        update_fields = []
        if "custom_name" in request.POST:
            binding.custom_name = str(request.POST.get("custom_name", ""))[:160].strip()
            update_fields.append("custom_name")
        if "tradition_name" in request.POST:
            binding.tradition_name = str(request.POST.get("tradition_name", ""))[:160].strip()
            update_fields.append("tradition_name")
        if "custom_g_ability" in request.POST:
            binding.custom_g_ability = str(request.POST.get("custom_g_ability", binding.custom_g_ability)).strip()
            update_fields.append("custom_g_ability")
        if "custom_fluff" in request.POST:
            binding.custom_fluff = str(request.POST.get("custom_fluff", binding.custom_fluff)).strip()
            update_fields.append("custom_fluff")
        if "custom_description" in request.POST:
            binding.custom_description = str(request.POST.get("custom_description", binding.custom_description)).strip()
            update_fields.append("custom_description")
        cropped_image = request.POST.get("custom_god_image_cropped_data", "")
        if request.POST.get("remove_custom_god_image") == "1":
            if binding.custom_god_image:
                binding.custom_god_image.delete(save=False)
            binding.custom_god_image = None
            update_fields.append("custom_god_image")
        elif _save_cropped_card_image(binding, "custom_god_image", cropped_image, binding.custom_name or cult.name):
            update_fields.append("custom_god_image")
        elif request.FILES.get("custom_god_image"):
            binding.custom_god_image = request.FILES["custom_god_image"]
            update_fields.append("custom_god_image")
        binding.full_clean()
        if update_fields:
            binding.save(update_fields=sorted(set(update_fields)))

    context = _build_sheet_context_for_request(request, character)
    card_html = render_to_string(
        "charsheet/partials/_god_card.html",
        {
            **context,
            "divine_entity": context["selected_druid_cult"].entity,
            "card_aspects": context["selected_druid_card_aspects"],
            "selected_divine_card_aspects": context["selected_druid_card_aspects"],
            "selected_divine_card_image_url": context["selected_druid_card_image_url"],
            "selected_divine_card_title": context["selected_druid_card_title"],
            "selected_divine_card_kind_label": context["selected_druid_card_kind_label"],
            "selected_divine_card_typebar": context["selected_druid_card_typebar"],
            "selected_divine_card_ability": context["selected_druid_card_ability"],
            "selected_divine_card_fluff": context["selected_druid_card_fluff"],
            "selected_divine_card_editable": context["selected_druid_card_editable"],
            "selected_divine_card_update_url": context["selected_druid_card_update_url"],
            "selected_divine_card_show_aspect_placeholder": context["selected_druid_card_show_aspect_placeholder"],
            "selected_divine_card_aspect_placeholders": context["selected_druid_card_aspect_placeholders"],
            "selected_divine_card_aspect_options": context["selected_druid_card_aspect_options"],
            "selected_divine_binding": context["selected_druid_binding"],
            "selected_divine_card_holo": True,
            "selected_divine_card_holo_kind": "power-animal",
        },
        request=request,
    )
    return JsonResponse(
        {
            "ok": True,
            "cardHtml": card_html,
            "druidCultDisplayName": context["selected_druid_card_typebar"],
        }
    )


@login_required
@require_POST
def update_shaman_card(request, character_id: int):
    character = get_object_or_404(Character, pk=character_id, owner=request.user)
    binding = get_object_or_404(
        CharacterShamanPatron.objects.select_related("patron", "patron__school", "character"),
        character=character,
    )
    if not _shaman_card_can_edit(binding):
        return JsonResponse({"ok": False, "error": "card_not_editable"}, status=403)

    patron = binding.patron
    if request.POST.get("action") == "choose_aspect":
        if patron.aspect_selection_mode == DivineEntity.AspectSelectionMode.FIXED:
            return JsonResponse({"ok": False, "error": "aspects_not_editable"}, status=403)
        allowed_ids = _allowed_shaman_card_aspect_ids(binding)
        selected_ids = []
        for raw_id in request.POST.getlist("core_aspects"):
            try:
                aspect_id = int(raw_id)
            except (TypeError, ValueError):
                continue
            if aspect_id in allowed_ids and aspect_id not in selected_ids:
                selected_ids.append(aspect_id)
        binding.core_aspects.set(selected_ids[: int(patron.starting_aspect_count)])
    else:
        update_fields = []
        if "patron_kind_override" in request.POST and patron.slug == "ursprung":
            patron_kind = str(request.POST.get("patron_kind_override", "")).strip()
            allowed_kinds = {
                CharacterShamanPatron.PatronKindOverride.TOTEM,
                CharacterShamanPatron.PatronKindOverride.ANCESTOR_SPIRIT,
            }
            if patron_kind not in allowed_kinds:
                return JsonResponse({"ok": False, "error": "invalid_patron_kind"}, status=400)
            binding.patron_kind_override = patron_kind
            update_fields.append("patron_kind_override")
        for field_name, max_length in (("custom_name", 160), ("tradition_name", 160)):
            if field_name in request.POST:
                setattr(binding, field_name, str(request.POST.get(field_name, ""))[:max_length].strip())
                update_fields.append(field_name)
        for field_name in ("custom_description", "custom_g_ability", "custom_fluff"):
            if field_name in request.POST:
                setattr(binding, field_name, str(request.POST.get(field_name, "")).strip())
                update_fields.append(field_name)
        cropped_image = request.POST.get("custom_god_image_cropped_data", "")
        if request.POST.get("remove_custom_god_image") == "1":
            if binding.custom_god_image:
                binding.custom_god_image.delete(save=False)
            binding.custom_god_image = None
            update_fields.append("custom_god_image")
        elif _save_cropped_card_image(binding, "custom_god_image", cropped_image, binding.custom_name or patron.name):
            update_fields.append("custom_god_image")
        elif request.FILES.get("custom_god_image"):
            binding.custom_god_image = request.FILES["custom_god_image"]
            update_fields.append("custom_god_image")
        binding.full_clean()
        if update_fields:
            binding.save(update_fields=sorted(set(update_fields)))

    return JsonResponse({"ok": True, "cardHtml": _render_shaman_card(request, character)})


@login_required
def character_sheet(request, character_id: int):
    """Render the complete character sheet view for one character."""
    character = _owned_character_or_404(request, character_id)
    character.last_opened_at = timezone.now()
    character.save(update_fields=["last_opened_at"])
    context = _build_sheet_context_for_request(
        request, character,
        close_learn_window_once=bool(
            request.session.pop("close_learn_window_once", False)
        ),
    )
    context["defer_sheet_windows"] = True
    context["sheet_external_refresh_signature"] = _character_external_sheet_signature(character)

    return render(request, "charsheet/charsheet.html", context)


@login_required
@require_GET
@never_cache
@loading_sheet()
def character_sheet_window(request, character_id, panel):
    """Render a requested owner window without rebuilding the sheet."""
    character = _owned_character_or_404(request, character_id)
    if panel in {"shop", "shop-sell"}:
        expire_due_transfers()
        context = build_shop_panel_context(character)
        if panel == "shop-sell":
            return render(
                request, "charsheet/partials/_shop_sell_panel.html", context,
            )
    elif panel == "learning":
        character.get_engine(
            runtime_attribute_adjustments=_temporary_attribute_adjustments(
                request, character.pk,
            ),
        )
        context = build_learning_panel_context(character)
    else:
        raise Http404
    return render(request, f"charsheet/partials/_{panel}_panel.html", context)


@login_required
def character_sheet_external_refresh(request, character_id: int):
    """Refresh the player sheet after GM-side item disclosure changes."""
    character = _owned_character_or_404(request, character_id)
    signature = _character_external_sheet_signature(character)
    force_refresh = str(request.GET.get("force") or "") == "1"
    include_learning = str(request.GET.get("learning") or "") == "1"
    refresh_scope = str(request.GET.get("scope") or "")
    if not force_refresh and str(request.GET.get("signature") or "") == signature:
        return JsonResponse({"ok": True, "changed": False, "signature": signature})
    context = _build_sheet_context_for_request(
        request, character, include_learning_catalog=include_learning,
    )
    learning_panel_html = ""
    if include_learning:
        learning_panel_html = render_to_string(
            "charsheet/partials/_learning_panel.html",
            context,
            request=request,
        )
    return JsonResponse(
        {
            "ok": True,
            "changed": True,
            "signature": signature,
            "cultistCorruptionLevel": context["cultist_corruption_level"],
            "learningPanelHtml": learning_panel_html,
            "openItemTransferCount": context.get("open_item_transfer_count", 0),
            "partials": _render_sheet_partials(
                request,
                context,
                ("secondary_page",)
                if refresh_scope in {"magic", "npc-resources"}
                else SHEET_MAIN_PARTIAL_KEYS,
            ),
        }
    )


@login_required
@require_POST
def update_temporary_attribute(request, character_id: int):
    """Adjust one session-only attribute for the character owner."""
    character = _owned_character_or_404(request, character_id)
    return _temporary_attribute_response(request, character)


@login_required
def character_diary_entries_api(request, character_id: int):
    """Return normalized diary-roll entries for one owned character as JSON."""
    if request.method != "GET":
        return JsonResponse({"ok": False, "error": "method_not_allowed"}, status=405)
    character = _owned_character_or_404(request, character_id)
    return JsonResponse(_diary_payload(character))


@login_required
@require_POST
def edit_character_diary_entry(request, character_id: int, entry_id: int):
    """Switch one fixed diary entry into explicit edit mode."""
    character, entry = _owned_diary_entry_or_404(request, character_id, entry_id)
    if entry.is_fixed:
        entry.is_fixed = False
        entry.save(update_fields=["is_fixed", "updated_at"])
    return JsonResponse(_diary_payload(character, current_entry_id=entry.id))


@login_required
@require_POST
def save_character_diary_entry(request, character_id: int, entry_id: int):
    """Persist one editable diary entry without fixing it yet."""
    character, entry = _owned_diary_entry_or_404(request, character_id, entry_id)
    if entry.is_fixed:
        return JsonResponse({"ok": False, "error": "entry_fixed"}, status=409)

    payload = _read_json_payload(request)
    text = str(payload.get("text", entry.text or ""))

    update_fields = ["text", "updated_at"]
    try:
        update_fields.extend(_update_diary_calendar(entry, payload))
    except (ValueError, TypeError, ValidationError) as error:
        return JsonResponse({"ok": False, "error": str(error)}, status=400)
    entry.text = text
    requested_date = _parse_iso_date(payload.get("entry_date"))
    if requested_date is not None and requested_date != entry.entry_date:
        entry.entry_date = requested_date
        update_fields.append("entry_date")
    entry.save(update_fields=update_fields)
    return JsonResponse(_diary_payload(character, current_entry_id=entry.id))


@login_required
@require_POST
def fix_character_diary_entry(request, character_id: int, entry_id: int):
    """Finalize one diary entry, freeze its date, and append a fresh tail draft if needed."""
    character, entry = _owned_diary_entry_or_404(request, character_id, entry_id)
    payload = _read_json_payload(request)
    text = str(payload.get("text", entry.text or ""))
    if not text.strip():
        return JsonResponse({"ok": False, "error": "empty_entry"}, status=400)

    try:
        calendar_fields = _update_diary_calendar(entry, payload)
    except (ValueError, TypeError, ValidationError) as error:
        return JsonResponse({"ok": False, "error": str(error)}, status=400)
    entry.text = text
    entry.is_fixed = True
    requested_date = _parse_iso_date(payload.get("entry_date"))
    if requested_date is not None:
        entry.entry_date = requested_date
    elif entry.entry_date is None:
        entry.entry_date = timezone.localdate()
    entry.save(update_fields=[
        "text", "is_fixed", "entry_date", "updated_at", *calendar_fields,
    ])
    return JsonResponse(_diary_payload(character, current_entry_id=entry.id))


@login_required
@require_POST
def delete_character_diary_entry(request, character_id: int, entry_id: int):
    """Delete one diary entry and keep the remaining roll normalized."""
    character, entry = _owned_diary_entry_or_404(request, character_id, entry_id)
    target_index = int(entry.order_index)
    entry.delete()
    entries = _normalize_diary_entries(character)
    fallback_index = min(target_index, max(0, len(entries) - 1))
    current_entry_id = entries[fallback_index].id if entries else None
    return JsonResponse(_diary_payload(character, current_entry_id=current_entry_id))


@login_required
@require_POST
def import_legacy_character_diary(request, character_id: int):
    """Import one legacy browser-local diary payload into the persistent diary model."""
    character = _owned_character_or_404(request, character_id)
    payload = _read_json_payload(request)
    raw_entries = payload.get("entries")
    if not isinstance(raw_entries, list):
        return JsonResponse({"ok": False, "error": "invalid_payload"}, status=400)

    existing_entries = _normalize_diary_entries(character)
    has_real_server_entries = any(entry.is_fixed or not entry.is_empty for entry in existing_entries)
    if has_real_server_entries:
        return JsonResponse({"ok": False, "error": "server_diary_not_empty"}, status=409)

    import_rows: list[CharacterDiaryEntry] = []
    for index, raw_entry in enumerate(raw_entries):
        if not isinstance(raw_entry, dict):
            continue
        text = str(raw_entry.get("text", ""))
        if not text.strip():
            continue
        entry_date = _parse_iso_date(raw_entry.get("entry_date") or raw_entry.get("createdAt"))
        legacy_saved = raw_entry.get("isSaved")
        legacy_fixed = raw_entry.get("is_fixed")
        if isinstance(legacy_saved, bool):
            is_fixed = legacy_saved
        elif isinstance(legacy_fixed, bool):
            is_fixed = legacy_fixed
        else:
            is_fixed = True
        import_rows.append(
            CharacterDiaryEntry(
                character=character,
                order_index=index,
                text=text,
                entry_date=entry_date,
                is_fixed=is_fixed,
            )
        )

    if not import_rows:
        return JsonResponse({"ok": False, "error": "no_legacy_entries"}, status=400)

    with transaction.atomic():
        CharacterDiaryEntry.objects.filter(character=character).delete()
        CharacterDiaryEntry.objects.bulk_create(import_rows)

    return JsonResponse(_diary_payload(character))


@login_required
@require_POST
def adjust_personal_fame_point(request, character_id: int):
    """Adjust Ruf points or transfer a personal rank to Artefaktrang."""
    character = _owned_character_or_404(request, character_id)
    point_fields = {
        "personal": "reputation_personal_points",
        "group": "reputation_group_points",
    }
    category = request.POST.get("category")
    try:
        delta = int(request.POST.get("delta", "0"))
    except (TypeError, ValueError):
        delta = 0
    if category not in (*point_fields, "artefact") or delta not in (-1, 1):
        return JsonResponse({"ok": False}, status=400)

    with transaction.atomic():
        character = Character.objects.select_for_update().get(pk=character.pk)
        if category == "artefact":
            if delta > 0 and build_fame_partial_context(character)["effective_personal_fame_rank"] < 1:
                return JsonResponse({"ok": False}, status=400)
            character.artefact_rank = max(0, character.artefact_rank + delta)
            character.save(update_fields=["artefact_rank"])
        else:
            field = point_fields[category]
            setattr(character, field, max(0, getattr(character, field) + delta))
            total = sum(getattr(character, name) for name in point_fields.values())
            character.personal_fame_rank, character.personal_fame_point = divmod(total, 10)
            character.save(update_fields=[
                *point_fields.values(), "personal_fame_point", "personal_fame_rank",
            ])
    if _is_partial_request(request):
        return _fame_panel_response(request, character)
    return redirect("character_sheet", character_id=character.id)


def _normalized_country_of_origin(character: Character) -> str:
    return " ".join(str(character.country_of_origin or "").split())


def _is_origin_local_knowledge(character: Character, character_skill: CharacterSkill) -> bool:
    origin = _normalized_country_of_origin(character)
    return (
        bool(origin)
        and character_skill.skill.slug == CharacterCreationEngine.FREE_LOCAL_KNOWLEDGE_SKILL_SLUG
        and " ".join(str(character_skill.specification or "").split()) == origin
    )


def _sync_origin_local_knowledge(character: Character, previous_country_of_origin: str) -> None:
    """Keep the creation-granted local knowledge specification tied to character origin."""
    new_origin = _normalized_country_of_origin(character)
    old_origin = " ".join(str(previous_country_of_origin or "").split())
    if not new_origin or new_origin == old_origin:
        return

    local_knowledge = Skill.objects.filter(slug=CharacterCreationEngine.FREE_LOCAL_KNOWLEDGE_SKILL_SLUG).first()
    if local_knowledge is None:
        return

    origin_row = (
        CharacterSkill.objects.filter(character=character, skill=local_knowledge, specification=old_origin)
        .first()
        if old_origin
        else None
    )
    if origin_row is None:
        origin_row = CharacterSkill.objects.filter(
            character=character,
            skill=local_knowledge,
            specification__in=["", "*"],
        ).first()
    if origin_row is None:
        return

    existing_new_origin = CharacterSkill.objects.filter(
        character=character,
        skill=local_knowledge,
        specification=new_origin,
    ).exclude(pk=origin_row.pk).first()
    if existing_new_origin is not None:
        if int(existing_new_origin.level) < int(origin_row.level):
            existing_new_origin.level = int(origin_row.level)
            existing_new_origin.save(update_fields=["level"])
        origin_row.delete()
        return

    origin_row.specification = new_origin
    origin_row.save(update_fields=["specification"])


def _render_religion_card_payload(request, character: Character) -> dict[str, object]:
    """Render the active religion card without building the complete sheet."""
    binding = (
        CharacterDivineEntity.objects.filter(character=character)
        .select_related("entity", "entity__school")
        .prefetch_related("entity__aspects__aspect", "core_aspects")
        .first()
    )
    if binding is None or not character.schools.filter(
        school_id=binding.school_id,
        level__gt=0,
    ).exists():
        return {
            "ok": True,
            "cardHtml": "",
            "religionName": character.religion or "-",
            "religionEntityId": "",
            "religionCardStorageKey": "",
        }

    entity = binding.entity
    card_aspects = [
        entry.aspect
        for entry in entity.aspects.all()
        if entry.aspect_id and entry.is_starting_aspect
    ]
    aspect_placeholders = []
    if entity.aspect_selection_mode != DivineEntity.AspectSelectionMode.FIXED:
        card_aspects = list(binding.core_aspects.all().order_by("name", "id"))
        aspect_placeholders = list(
            range(max(0, int(entity.starting_aspect_count) - len(card_aspects)))
        )

    card_editable = bool(entity.is_customizable)
    aspect_options = []
    if (
        card_editable
        and entity.aspect_selection_mode
        == DivineEntity.AspectSelectionMode.CHOOSE_FROM_ENTITY
    ):
        aspect_options = [
            entry.aspect for entry in entity.aspects.all() if entry.aspect_id
        ]
    elif (
        card_editable
        and entity.aspect_selection_mode == DivineEntity.AspectSelectionMode.FREE
    ):
        aspect_options = list(Aspect.objects.all().order_by("name", "id"))

    image_url = ""
    if binding.custom_god_image:
        image_url = binding.custom_god_image.url
    elif entity.god_image:
        image_url = entity.god_image.url
    title = binding.custom_name or entity.card_name or entity.name
    context = {
        "divine_entity": entity,
        "card_aspects": card_aspects,
        "selected_divine_card_aspects": card_aspects,
        "selected_divine_card_image_url": image_url,
        "selected_divine_card_title": title,
        "selected_divine_card_kind_label": _divine_entity_card_kind_label(entity),
        "selected_divine_card_typebar": binding.tradition_name or (
            entity.pantheon.name if entity.pantheon_id else ""
        ),
        "selected_divine_card_ability": binding.custom_g_ability or entity.g_ability,
        "selected_divine_card_fluff": binding.custom_fluff or entity.fluff,
        "selected_divine_card_editable": card_editable,
        "selected_divine_card_update_url": reverse(
            "update_divine_card",
            args=[character.pk],
        ),
        "selected_divine_card_show_aspect_placeholder": bool(aspect_placeholders),
        "selected_divine_card_aspect_placeholders": aspect_placeholders,
        "selected_divine_card_aspect_options": aspect_options,
        "selected_divine_binding": binding,
        "selected_divine_card_holo": True,
        "selected_divine_card_holo_kind": "god",
    }
    return {
        "ok": True,
        "cardHtml": render_to_string(
            "charsheet/partials/_god_card.html",
            context,
            request=request,
        ),
        "religionName": character.religion or "-",
        "religionEntityId": str(entity.pk),
        "religionCardStorageKey": f"god.{entity.pk}",
        "religionCardTitle": title,
    }


@login_required
@require_POST
def update_character_info(request, character_id: int):
    """Update character info fields directly from the character-sheet inline form."""
    character = _owned_character_or_404(request, character_id)
    previous_country_of_origin = " ".join(str(character.country_of_origin or "").split())
    previous_binding_id = (
        CharacterDivineEntity.objects.filter(character=character)
        .values_list("entity_id", flat=True)
        .first()
    )
    form = CharacterInfoInlineForm(request.POST, request.FILES, instance=character)
    if form.is_valid():
        name = (form.cleaned_data.get("name") or "").strip()
        if Character.objects.filter(owner=request.user, name=name).exclude(pk=character.pk).exists():
            if _is_partial_request(request):
                return JsonResponse(
                    {
                        "ok": False,
                        "message": "Du hast bereits einen Charakter mit diesem Namen.",
                    },
                    status=400,
                )
            messages.error(request, "Du hast bereits einen Charakter mit diesem Namen.")
        else:
            character = form.save()
            _sync_origin_local_knowledge(character, previous_country_of_origin)
            current_binding_id = (
                CharacterDivineEntity.objects.filter(character=character)
                .values_list("entity_id", flat=True)
                .first()
            )
            binding_changed = previous_binding_id != current_binding_id
            if binding_changed:
                character.get_magic_engine(refresh=True).sync_character_magic()
            if _is_partial_request(request):
                payload = _render_religion_card_payload(request, character)
                payload["requiresMagicRefresh"] = binding_changed
                return JsonResponse(payload)
            messages.success(request, "Charakterinformation aktualisiert.")
    else:
        if _is_partial_request(request):
            return JsonResponse(
                {
                    "ok": False,
                    "message": "Charakterinformation konnte nicht gespeichert werden.",
                    "errors": form.errors.get_json_data(),
                },
                status=400,
            )
        messages.error(request, "Charakterinformation konnte nicht gespeichert werden.")
    return redirect("character_sheet", character_id=character.id)


@login_required
@require_POST
def update_skill_specification(request, character_id: int, character_skill_id: int):
    """Persist the specification text for one learned skill from the character sheet."""
    character, character_skill = _owned_character_skill_or_404(request, character_id, character_skill_id)
    modifiers = character.get_engine(refresh=True).modifier_engine
    exclusion = modifiers.skill_exclusion(
        character_skill.skill.slug,
        specification=character_skill.specification,
    )
    if exclusion["learning"] or exclusion["use"]:
        messages.error(request, "Fertigkeit gesperrt: " + exclusion["reason"])
        return redirect("character_sheet", character_id=character.id)
    if not character_skill.skill.requires_specification:
        messages.error(request, "Diese Fertigkeit besitzt keine Spezifikation.")
        return redirect("character_sheet", character_id=character.id)
    if _is_origin_local_knowledge(character, character_skill):
        messages.error(request, "Diese Ortskunde wird ueber das Herkunftsland in den Charakterinformationen gepflegt.")
        return redirect("character_sheet", character_id=character.id)

    form = CharacterSkillSpecificationForm(request.POST, instance=character_skill)
    if form.is_valid():
        exclusion = modifiers.skill_exclusion(
            character_skill.skill.slug,
            specification=form.cleaned_data["specification"],
        )
        if exclusion["learning"] or exclusion["use"]:
            messages.error(
                request, "Fertigkeit gesperrt: " + exclusion["reason"],
            )
            return redirect("character_sheet", character_id=character.id)
        form.save()
        messages.success(request, f"{character_skill.skill.name} wurde aktualisiert.")
    else:
        messages.error(request, "Die Spezifikation konnte nicht gespeichert werden.")
    return redirect("character_sheet", character_id=character.id)


@login_required
@require_POST
def update_trait_specification(request, character_id: int, character_trait_id: int):
    """Persist the specification text for one character-owned trait."""
    character, character_trait = _owned_character_trait_or_404(request, character_id, character_trait_id)
    if "nobility_titles" in request.POST:
        from .nobility import save_nobility_titles

        try:
            save_nobility_titles(character_trait, request.POST["nobility_titles"])
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, "Adelstitel wurden aktualisiert.")
        return redirect("character_sheet", character_id=character.id)
    if "organization_choice" in request.POST:
        choice = get_object_or_404(
            character_trait.choices, pk=request.POST["organization_choice"],
        )
        rank = request.POST.get("organization_rank", "").strip()
        connector = " ".join(request.POST.get(
            "organization_connector", choice.organization_connector,
        ).split())
        rank_options = choice.organization_rank_options
        is_organization = bool(choice.custom_organization_name) or isinstance(
            choice.selected_entity, Organization,
        )
        if is_organization and len(connector) <= 50 and (
            rank in rank_options or (not rank and not rank_options)
        ):
            choice.selected_organization_rank = rank
            choice.organization_connector = connector
            choice.save(update_fields=[
                "selected_organization_rank", "organization_connector",
            ])
            messages.success(request, "Zugehörigkeit wurde aktualisiert.")
        else:
            messages.error(request, "Bitte einen gültigen Rang auswählen.")
        return redirect("character_sheet", character_id=character.id)
    if not character_trait.trait.has_specification:
        messages.error(request, "Dieser Trait besitzt keine Spezifikation.")
        return redirect("character_sheet", character_id=character.id)

    form = CharacterTraitSpecificationForm(request.POST, instance=character_trait)
    if form.is_valid():
        with transaction.atomic():
            form.save()
            first_title = character_trait.nobility_titles.first()
            if first_title is not None:
                first_title.specification = character_trait.specification
                first_title.save(update_fields=["specification"])
        messages.success(request, f"{character_trait.trait.name} wurde aktualisiert.")
    else:
        messages.error(request, "Die Trait-Spezifikation konnte nicht gespeichert werden.")
    return redirect("character_sheet", character_id=character.id)


@login_required
@require_POST
def add_visible_skill(request, character_id: int, skill_id: int):
    """Persist one unlearned skill so it stays visible in the sheet list."""
    character = _owned_character_or_404(request, character_id)
    skill = get_object_or_404(Skill.objects.select_related("category", "attribute"), pk=skill_id)
    character_skill, created = CharacterSkill.objects.get_or_create(
        character=character,
        skill=skill,
        specification="*",
        defaults={"level": 0},
    )
    if created:
        messages.success(request, f"{skill.name} wurde zur Liste hinzugefügt.")
    else:
        messages.info(request, f"{skill.name} ist bereits in der Liste vorhanden.")
    if _is_partial_request(request):
        return _skill_visibility_response(request, character)
    return redirect("character_sheet", character_id=character.id)


@login_required
@require_POST
def remove_visible_skill(request, character_id: int, skill_id: int):
    """Remove one manually shown unlearned skill from the sheet list."""
    character = _owned_character_or_404(request, character_id)
    skill = get_object_or_404(Skill, pk=skill_id)
    character_skill = CharacterSkill.objects.filter(
        character=character,
        skill=skill,
        specification="*",
    ).first()
    if character_skill is None:
        messages.info(request, f"{skill.name} ist nicht manuell eingeblendet.")
    elif int(character_skill.level) > 0:
        messages.error(request, "Geskillte Fertigkeiten können nicht aus der Liste entfernt werden.")
    else:
        character_skill.delete()
        messages.success(request, f"{skill.name} wurde aus der Liste entfernt.")
    if _is_partial_request(request):
        return _skill_visibility_response(request, character)
    return redirect("character_sheet", character_id=character.id)


@login_required
@require_POST
@transaction.atomic
def update_rune_specification(request, character_item_id: int, rune_id: int):
    """Persist the specialization text for one rune on an owned item."""
    character_item = get_object_or_404(
        CharacterItem.objects.select_related("owner", "item"),
        pk=character_item_id,
        owner__owner=request.user,
    )
    character_item = CharacterItem.objects.select_for_update(of=("self",)).select_related("owner", "item").get(pk=character_item.pk)
    if item_is_pending(character_item):
        messages.error(request, "Unterwegs befindliche Items können nicht verändert werden.")
        return redirect("character_sheet", character_id=character_item.owner_id)
    if character_item.owner_id != character_item.original_owner_character_id:
        messages.error(request, "Nur der Ursprungsbesitzer darf dieses Item modifizieren.")
        return redirect("character_sheet", character_id=character_item.owner_id)
    rune = get_object_or_404(Rune, pk=rune_id, has_specialization=True)
    if (
        not character_item.runes.filter(pk=rune_id).exists()
        and not character_item.item_runes.filter(rune_id=rune_id, is_active=True).exists()
    ):
        messages.error(request, "Diese Rune gehört nicht zu diesem Gegenstand.")
        return redirect("character_sheet", character_id=character_item.owner_id)

    spec, _created = CharacterItemRuneSpec.objects.get_or_create(
        character_item=character_item,
        rune=rune,
    )
    form = CharacterItemRuneSpecForm(request.POST, instance=spec)
    if form.is_valid():
        form.save()
        messages.success(request, f"{rune.name} wurde aktualisiert.")
    else:
        messages.error(request, "Die Spezifikation konnte nicht gespeichert werden.")
    return redirect("character_sheet", character_id=character_item.owner_id)


@login_required
@require_POST
def update_technique_specification(request, character_id: int, technique_id: int):
    """Persist the specification text for one learned technique from the character sheet."""
    character, technique = _owned_technique_for_character_or_404(
        request,
        character_id,
        technique_id,
    )
    if not technique.has_specification:
        messages.error(request, "Diese Technik besitzt keine Spezifikation.")
        return redirect("character_sheet", character_id=character.id)

    character_technique, _created = CharacterTechnique.objects.get_or_create(
        character=character,
        technique=technique,
    )
    form = CharacterTechniqueSpecificationForm(request.POST, instance=character_technique)
    if form.is_valid():
        form.save()
        messages.success(request, f"{technique.name} wurde aktualisiert.")
    else:
        messages.error(request, "Die Technik-Spezifikation konnte nicht gespeichert werden.")
    return redirect("character_sheet", character_id=character.id)


def _reset_druid_cult_slot_progress(character: Character, cult_ids: list[int]) -> int:
    """Remove paid aspect progress learned through a removed or replaced druid circle."""
    aspect_ids = set()
    if cult_ids:
        aspect_ids.update(
            DruidCultAspect.objects.filter(cult_id__in=cult_ids).values_list("aspect_id", flat=True)
        )
    bonus_aspect_ids = set(
        CharacterAspect.objects.filter(character=character, is_bonus_aspect=True).values_list("aspect_id", flat=True)
    )
    aspect_ids.update(bonus_aspect_ids)
    if not aspect_ids:
        return 0
    invalid_spells = CharacterSpell.objects.filter(
        character=character,
        source_kind__in=(
            CharacterSpell.SourceKind.DIVINE_EXTRA,
            CharacterSpell.SourceKind.DIVINE_BONUS,
        ),
        spell__aspect_id__in=list(aspect_ids),
    )
    released_slots = invalid_spells.filter(source_kind=CharacterSpell.SourceKind.DIVINE_BONUS).count()
    deleted_count, _ = invalid_spells.delete()
    CharacterAspect.objects.filter(
        character=character,
        is_bonus_aspect=True,
        aspect_id__in=list(bonus_aspect_ids),
    ).delete()
    if released_slots:
        character.spent_spell_learning_slots = max(
            0,
            int(character.spent_spell_learning_slots or 0) - released_slots,
        )
        character.save(update_fields=["spent_spell_learning_slots"])
    return int(deleted_count)


def _render_druid_cult_card_payload(request, character: Character) -> dict[str, object]:
    """Render only the druid card needed after an asynchronous circle change."""
    binding = (
        CharacterDruidCult.objects.filter(character=character)
        .select_related("cult", "cult__school", "cult__entity")
        .prefetch_related("cult__aspects__aspect", "core_aspects")
        .first()
    )
    if binding is None:
        return {
            "ok": True,
            "cardHtml": "",
            "druidCultDisplayName": "Druidenzirkel wählen",
            "druidCultId": "",
            "druidCardStorageKey": "",
        }

    cult = binding.cult
    card_aspects = [
        entry.aspect
        for entry in cult.aspects.all()
        if entry.aspect_id and entry.is_starting_aspect
    ]
    aspect_placeholders = []
    if cult.aspect_selection_mode != DivineEntity.AspectSelectionMode.FIXED:
        card_aspects = list(binding.core_aspects.all().order_by("name", "id"))
        aspect_placeholders = list(
            range(max(0, int(cult.starting_aspect_count) - len(card_aspects)))
        )

    card_editable = bool(cult.is_customizable)
    aspect_options = []
    if card_editable and cult.aspect_selection_mode == DivineEntity.AspectSelectionMode.CHOOSE_FROM_ENTITY:
        aspect_options = [entry.aspect for entry in cult.aspects.all() if entry.aspect_id]
    elif card_editable and cult.aspect_selection_mode == DivineEntity.AspectSelectionMode.FREE:
        aspect_options = list(Aspect.objects.all().order_by("name", "id"))

    image_url = ""
    if binding.custom_god_image:
        image_url = binding.custom_god_image.url
    elif cult.entity.god_image:
        image_url = cult.entity.god_image.url
    title = binding.custom_name or cult.entity.card_name or cult.entity.name
    display_name = binding.tradition_name or cult.name
    context = {
        "divine_entity": cult.entity,
        "card_aspects": card_aspects,
        "selected_divine_card_aspects": card_aspects,
        "selected_divine_card_image_url": image_url,
        "selected_divine_card_title": title,
        "selected_divine_card_kind_label": "Krafttier",
        "selected_divine_card_typebar": display_name,
        "selected_divine_card_ability": (
            binding.custom_g_ability
            or cult.entity.g_ability or cult.entity.description
        ),
        "selected_divine_card_fluff": (
            binding.custom_fluff or cult.entity.fluff
        ),
        "selected_divine_card_editable": card_editable,
        "selected_divine_card_update_url": reverse("update_druid_card", args=[character.pk]),
        "selected_divine_card_show_aspect_placeholder": bool(aspect_placeholders),
        "selected_divine_card_aspect_placeholders": aspect_placeholders,
        "selected_divine_card_aspect_options": aspect_options,
        "selected_divine_binding": binding,
        "selected_divine_card_holo": True,
        "selected_divine_card_holo_kind": "power-animal",
    }
    return {
        "ok": True,
        "cardHtml": render_to_string(
            "charsheet/partials/_god_card.html",
            context,
            request=request,
        ),
        "druidCultDisplayName": display_name,
        "druidCultId": str(cult.pk),
        "druidCardStorageKey": f"druid.{cult.pk}",
        "druidCardTitle": title,
    }


@login_required
@require_POST
def update_druid_cult(request, character_id: int):
    """Persist the druid circle selected from the learned school panel."""
    character = _owned_character_or_404(request, character_id)
    try:
        school_id = int(request.POST.get("school_id", "0"))
    except (TypeError, ValueError):
        school_id = 0
    if school_id <= 0 or not character.schools.filter(school_id=school_id, level__gt=0).exists():
        if _is_partial_request(request):
            return JsonResponse(
                {"ok": False, "message": "Druidenzirkel konnte nicht gespeichert werden."},
                status=400,
            )
        messages.error(request, "Druidenzirkel konnte nicht gespeichert werden.")
        return redirect("character_sheet", character_id=character.id)

    raw_cult_id = str(request.POST.get("druid_cult", "")).strip()
    current_binding = CharacterDruidCult.objects.filter(character=character).select_related("cult").first()
    if not raw_cult_id:
        if current_binding is not None and int(current_binding.cult.school_id or 0) == school_id:
            _reset_druid_cult_slot_progress(character, [current_binding.cult_id])
            current_binding.delete()
            character.get_magic_engine(refresh=True).sync_character_magic()
            if _is_partial_request(request):
                return JsonResponse(_render_druid_cult_card_payload(request, character))
            messages.success(request, "Druidenzirkel entfernt.")
        else:
            if _is_partial_request(request):
                return JsonResponse(_render_druid_cult_card_payload(request, character))
            messages.info(request, "Keine Aenderung erkannt.")
        return redirect("character_sheet", character_id=character.id)

    cult = DruidCult.objects.filter(pk=raw_cult_id, school_id=school_id).first()
    if cult is None:
        if _is_partial_request(request):
            return JsonResponse(
                {"ok": False, "message": "Druidenzirkel passt nicht zu dieser Schule."},
                status=400,
            )
        messages.error(request, "Druidenzirkel passt nicht zu dieser Schule.")
        return redirect("character_sheet", character_id=character.id)

    cult_changed = current_binding is None or int(current_binding.cult_id) != int(cult.id)
    if current_binding is not None and cult_changed:
        _reset_druid_cult_slot_progress(character, [current_binding.cult_id])
        if current_binding.custom_god_image:
            current_binding.custom_god_image.delete(save=False)
    defaults = {"cult": cult}
    if cult_changed:
        defaults.update(
            {
                "custom_name": "",
                "tradition_name": "",
                "custom_description": "",
                "custom_g_ability": "",
                "custom_fluff": "",
                "custom_god_image": None,
            }
        )
    CharacterDruidCult.objects.update_or_create(character=character, defaults=defaults)
    if cult_changed:
        character.get_magic_engine(refresh=True).sync_character_magic()
    if _is_partial_request(request):
        return JsonResponse(_render_druid_cult_card_payload(request, character))
    messages.success(request, "Druidenzirkel gespeichert.")
    return redirect("character_sheet", character_id=character.id)


@login_required
@require_POST
def update_daemonic_patron(request, character_id: int):
    """Persist the demon lord selected from a learned cult school panel."""
    character = _owned_character_or_404(request, character_id)
    try:
        school_id = int(request.POST.get("school_id", "0"))
        entity_id = int(request.POST.get("daemonic_patron", "0"))
    except (TypeError, ValueError):
        school_id = 0
        entity_id = 0

    if school_id <= 0 or not character.schools.filter(
        school_id=school_id,
        level__gt=0,
    ).exists():
        messages.error(request, "Dämonenfürst konnte nicht gespeichert werden.")
        return redirect("character_sheet", character_id=character.id)

    entity = (
        divine_entities_for_school(school_id).filter(pk=entity_id)
        .first()
    )
    if entity is None or _divine_entity_card_kind_label(entity) != "Dämon":
        messages.error(request, "Dieser Dämonenfürst gehört nicht zu dieser Kultschule.")
        return redirect("character_sheet", character_id=character.id)

    current_binding = (
        CharacterDivineEntity.objects.filter(character=character)
        .select_related("entity")
        .first()
    )
    entity_changed = current_binding is None or current_binding.entity_id != entity.id
    if current_binding is not None and entity_changed and current_binding.custom_god_image:
        current_binding.custom_god_image.delete(save=False)

    defaults = {"entity": entity}
    if entity_changed:
        defaults.update(
            {
                "custom_name": "",
                "tradition_name": "",
                "custom_description": "",
                "custom_g_ability": "",
                "custom_fluff": "",
                "custom_god_image": None,
            }
        )
    binding, _created = CharacterDivineEntity.objects.update_or_create(
        character=character,
        defaults=defaults,
    )
    if entity_changed:
        binding.core_aspects.clear()
    if (character.religion or "") != entity.name:
        character.religion = entity.name
        character.save(update_fields=["religion"])
    character.get_magic_engine(refresh=True).sync_character_magic()
    messages.success(request, "Dämonenfürst gespeichert.")
    return redirect("character_sheet", character_id=character.id)


@login_required
def sheet(request):
    """Render the static character sheet template."""
    return render(request, "charsheet/charsheet.html")


@login_required
def dashboard(
    request,
    recovery_codes=None,
    open_account_security=False,
    show_two_factor_setup=False,
):
    """Render the user-specific dashboard with owned character overview."""
    expire_due_transfers()
    user_settings, _ = UserSettings.objects.get_or_create(user=request.user)
    two_factor_setup = {}
    show_two_factor_setup = (
        show_two_factor_setup
        or request.GET.get("two_factor") == "setup"
    )
    if not user_settings.two_factor_enabled and show_two_factor_setup:
        encrypted_secret = request.session.get(
            TWO_FACTOR_SETUP_SECRET_SESSION_KEY,
            "",
        )
        secret = (
            decrypt_totp_secret(encrypted_secret)
            if encrypted_secret
            else ""
        )
        if not secret:
            secret = generate_totp_secret()
            request.session[TWO_FACTOR_SETUP_SECRET_SESSION_KEY] = (
                encrypt_totp_secret(secret)
            )
        two_factor_setup = {
            "secret": secret,
            "qr_data_uri": provisioning_qr_data_uri(
                provisioning_uri(secret, request.user)
            ),
        }
    characters_qs = Character.objects.filter(
        owner=request.user,
        is_archived=False,
    ).select_related("race")
    characters = list(characters_qs.order_by("name"))
    archived_characters = list(
        Character.objects.filter(owner=request.user, is_archived=True)
        .select_related("race")
        .order_by("name")
    )
    totals = characters_qs.aggregate(
        total_money=Sum("money"),
        total_current_experience=Sum(
            "current_experience",
            filter=Q(is_npc=False) | Q(npc_tracks_experience=True),
        ),
    )
    character_rows = [
        {
            "character": character,
            "status": _character_dashboard_state(character),
        }
        for character in characters
    ]
    pending_group_invitations = list(
        GameGroupInvitation.objects.filter(
            character__owner=request.user,
            status=GameGroupInvitation.Status.PENDING,
        )
        .select_related("group", "character", "character__race", "invited_by")
        .order_by("-created_at")
    )
    group_ids = set(
        GameGroupRole.objects.filter(user=request.user, is_active=True).values_list("group_id", flat=True)
    )
    group_ids.update(
        GameGroupMembership.objects.filter(
            character__owner=request.user,
            status=GameGroupMembership.Status.ACTIVE,
        ).values_list("group_id", flat=True)
    )
    dashboard_groups = list(
        GameGroup.objects.filter(pk__in=group_ids)
        .prefetch_related("role_assignments", "memberships__character__owner")
        .order_by("is_archived", "name")
    )
    active_group_character_ids = set(
        GameGroupMembership.objects.filter(
            character__owner=request.user,
            status=GameGroupMembership.Status.ACTIVE,
        ).values_list("character_id", flat=True)
    )
    gm_group_ids = set(
        GameGroupRole.objects.filter(
            user=request.user,
            is_active=True,
            role__in=[GameGroupRole.Role.LEADER, GameGroupRole.Role.GM],
        ).values_list("group_id", flat=True)
    )
    owned_status_by_id = {
        row["character"].id: row["status"]
        for row in character_rows
    }
    dashboard_group_sections = []
    for group in dashboard_groups:
        member_rows = []
        memberships = (
            GameGroupMembership.objects.filter(
                group=group,
                status=GameGroupMembership.Status.ACTIVE,
                character__is_archived=False,
            )
            .select_related("character", "character__owner", "character__race")
            .order_by("character__name", "character__id")
        )
        for membership in memberships:
            member = membership.character
            is_own = member.owner_id == request.user.id
            member_rows.append(
                {
                    "membership": membership,
                    "character": member,
                    "is_own": is_own,
                    "is_foreign": not is_own,
                    "status": owned_status_by_id.get(member.id) if is_own else None,
                }
            )
        dashboard_group_sections.append(
            {
                "group": group,
                "is_gm": group.id in gm_group_ids,
                "members": member_rows,
            }
        )
    draft_rows = []
    for draft in CharacterCreationDraft.objects.filter(owner=request.user).select_related("race").order_by("-id"):
        meta = draft.state if isinstance(draft.state, dict) else {}
        meta_name = str(meta.get("meta", {}).get("name", "")).strip() if isinstance(meta.get("meta", {}), dict) else ""
        draft_rows.append(
            {
                "id": draft.id,
                "name": meta_name or "(ohne Namen)",
                "race_name": draft.race.name,
                "phase": draft.current_phase,
                "section_label": CREATION_SECTION_LABELS.get(
                    draft.current_phase,
                    CREATION_SECTION_LABELS[1],
                ),
            }
        )
    search_query = (request.GET.get("q") or "").strip()
    search_results = {}
    if search_query:
        search_results = {
            "items": Item.objects.filter(catalog_group__isnull=True, name__icontains=search_query).order_by("name")[:8],
            "skills": Skill.objects.filter(name__icontains=search_query).order_by("name")[:8],
            "schools": School.objects.filter(name__icontains=search_query).order_by("name")[:8],
            "languages": Language.objects.filter(name__icontains=search_query).order_by("name")[:8],
        }

    roll_count_raw = request.GET.get("roll_count")
    roll_sides_raw = request.GET.get("roll_sides")
    roll_data = None
    if roll_count_raw and roll_sides_raw:
        try:
            roll_count = max(1, min(20, int(roll_count_raw)))
            roll_sides = max(2, min(100, int(roll_sides_raw)))
            rolls = [random.randint(1, roll_sides) for _ in range(roll_count)]
            roll_data = {
                "count": roll_count,
                "sides": roll_sides,
                "rolls": rolls,
                "total": sum(rolls),
            }
        except (TypeError, ValueError):
            roll_data = {"error": "Ungültige Würfelwerte."}

    equipped_item_count = CharacterItem.objects.filter(
        owner__owner=request.user,
        equipped=True,
    ).count()

    context = {
        "character_rows": character_rows,
        "archived_characters": archived_characters,
        "character_count": len(characters),
        "character_count_display": format_thousands(len(characters)),
        "total_money": totals.get("total_money") or 0,
        "total_money_display": format_thousands(int(totals.get("total_money") or 0)),
        "equipped_item_count": equipped_item_count,
        "equipped_item_count_display": format_thousands(equipped_item_count),
        "rulebook_preview": {
            "items": Item.objects.filter(catalog_group__isnull=True).order_by("name")[:6],
            "skills": Skill.objects.order_by("name")[:6],
            "schools": School.objects.order_by("name")[:6],
            "languages": Language.objects.order_by("name")[:6],
        },
        "draft_rows": draft_rows,
        "search_query": search_query,
        "search_results": search_results,
        "roll_data": roll_data,
        "open_item_transfer_count": ItemTransfer.objects.filter(
            recipient__owner=request.user, status=ItemTransfer.Status.PENDING
        ).count(),
        "dashboard_groups": dashboard_groups,
        "dashboard_group_sections": dashboard_group_sections,
        "pending_group_invitations": pending_group_invitations,
        "ungrouped_characters": [
            character for character in characters if character.id not in active_group_character_ids
        ],
        "ungrouped_character_rows": [
            row for row in character_rows if row["character"].id not in active_group_character_ids
        ],
        "active_sessions": active_sessions_for_user(
            request.user,
            request.session.session_key,
        ),
        "security_events": request.user.security_events.filter(
            created_at__gte=timezone.now() - timedelta(
                days=settings.ACCOUNT_SECURITY_ACTIVITY_RETENTION_DAYS
            )
        )[:50],
        "unused_recovery_code_count": unused_recovery_code_count(
            request.user
        ),
        "registered_passkeys": request.user.passkeys.all(),
        "account_deletion_blockers": account_deletion_blockers(request.user),
        "two_factor_setup": two_factor_setup,
        "show_two_factor_setup": show_two_factor_setup,
        "two_factor_recovery_codes": recovery_codes or [],
        "open_account_security": open_account_security,
    }
    return render(request, "charsheet/dashboard.html", context)


@login_required
def edit_character(request, character_id: int):
    """Update one owned character from a dashboard action."""
    character = _owned_character_or_404(request, character_id)
    if request.method == "POST":
        form = CharacterUpdateForm(request.POST, instance=character)
        if form.is_valid():
            name = (form.cleaned_data.get("name") or "").strip()
            if Character.objects.filter(owner=request.user, name=name).exclude(pk=character.pk).exists():
                form.add_error("name", "Du hast bereits einen Charakter mit diesem Namen.")
            else:
                form.save()
                messages.success(request, "Charakter aktualisiert.")
                return redirect("dashboard")
    else:
        form = CharacterUpdateForm(instance=character)

    return render(
        request,
        "charsheet/create_character.html",
        {
            "form": form,
            "edit_mode": True,
            "character": character,
        },
    )


@login_required
@require_POST
def archive_character(request, character_id: int):
    """Archive one owned character and hide it from active dashboard list."""
    character = _owned_character_or_404(request, character_id)
    from .game_groups import recall_character_group_offers

    with transaction.atomic():
        character = recall_character_group_offers(character_id=character.id)
        character.is_archived = True
        character.save(update_fields=["is_archived"])
    messages.info(request, f"{character.name} wurde archiviert.")
    return redirect("dashboard")


@login_required
@require_POST
def unarchive_character(request, character_id: int):
    """Restore one archived character back into active dashboard list."""
    character = _owned_character_or_404(request, character_id)
    character.is_archived = False
    character.save(update_fields=["is_archived"])
    messages.info(request, f"{character.name} ist wieder aktiv.")
    return redirect("dashboard")


@login_required
@require_POST
def delete_character(request, character_id: int):
    """Delete one owned character permanently."""
    character = _owned_character_or_404(request, character_id)
    name = character.name
    if (
        character.sent_item_transfers.filter(status=ItemTransfer.Status.PENDING).exists()
        or character.received_item_transfers.filter(status=ItemTransfer.Status.PENDING).exists()
    ):
        messages.error(request, f"{name} kann wegen bestehender Ursprungsrechte oder offener Übergaben nicht gelöscht werden.")
        return redirect("dashboard")
    try:
        with transaction.atomic():
            # CharacterLanguage uses PROTECT on owner; delete dependent entries first.
            CharacterLanguage.objects.filter(owner=character).delete()
            CharacterItem.objects.filter(owner=character).delete()
            character.delete()
    except ProtectedError as exc:
        messages.error(
            request,
            f"{name} konnte nicht gelöscht werden: "
            f"{', '.join(str(obj) for obj in exc.protected_objects)}"
        )
        return redirect("dashboard")
    messages.info(request, f"{name} wurde gelöscht.")
    return redirect("dashboard")


@login_required
@require_POST
def delete_creation_draft(request, draft_id: int):
    """Delete one owned character creation draft."""
    draft = get_object_or_404(CharacterCreationDraft, pk=draft_id, owner=request.user)
    draft_name = ""
    if isinstance(draft.state, dict):
        meta = draft.state.get("meta", {})
        if isinstance(meta, dict):
            draft_name = str(meta.get("name", "")).strip()
    draft.delete()
    if draft_name:
        messages.info(
            request,
            f"Charaktererschaffung für „{draft_name}“ wurde verworfen.",
        )
    else:
        messages.info(request, "Charaktererschaffung wurde verworfen.")
    return redirect("dashboard")


class AppLoginView(LoginView):
    """Keep Django login behavior while sharing the page with registration."""

    template_name = "registration/login.html"
    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        if not verify_turnstile(request, "login"):
            return self.render_to_response(
                self.get_context_data(
                    form=self.get_form(),
                    auth_security_error=(
                        "Die Sicherheitsprüfung ist fehlgeschlagen. Bitte "
                        "versuche es erneut."
                    ),
                ),
                status=400,
            )
        return super().post(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("registration_form", RegistrationForm())
        context.setdefault("active_auth_panel", "login")
        return context

    def form_valid(self, form):
        user = form.get_user()
        if (
            settings.EMAIL_VERIFICATION_REQUIRED_FOR_LOGIN
            and (user.email or "").strip()
            and not email_is_verified(user)
        ):
            form.add_error(
                None,
                "Bitte bestätige zuerst deine E-Mail-Adresse.",
            )
            return self.render_to_response(
                self.get_context_data(
                    form=form,
                    email_verification_blocked=True,
                )
            )
        user_settings, _ = UserSettings.objects.get_or_create(user=user)
        if user_settings.two_factor_enabled:
            self.request.session.cycle_key()
            self.request.session[TWO_FACTOR_LOGIN_USER_SESSION_KEY] = user.pk
            self.request.session[TWO_FACTOR_LOGIN_BACKEND_SESSION_KEY] = (
                getattr(user, "backend", "")
                or "django.contrib.auth.backends.ModelBackend"
            )
            self.request.session[TWO_FACTOR_LOGIN_NEXT_SESSION_KEY] = (
                self.get_success_url()
            )
            self.request.session[TWO_FACTOR_LOGIN_STARTED_SESSION_KEY] = (
                timezone.now().timestamp()
            )
            return redirect("two_factor_challenge")
        return super().form_valid(form)


@sensitive_post_parameters("code")
def two_factor_challenge(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    user_id = request.session.get(TWO_FACTOR_LOGIN_USER_SESSION_KEY)
    backend = request.session.get(TWO_FACTOR_LOGIN_BACKEND_SESSION_KEY, "")
    started_at = request.session.get(TWO_FACTOR_LOGIN_STARTED_SESSION_KEY)
    try:
        challenge_age = timezone.now().timestamp() - float(started_at)
    except (TypeError, ValueError):
        challenge_age = settings.TWO_FACTOR_LOGIN_TIMEOUT_SECONDS + 1
    if (
        not user_id
        or not backend
        or challenge_age > settings.TWO_FACTOR_LOGIN_TIMEOUT_SECONDS
    ):
        _clear_pending_two_factor_login(request)
        return redirect("login")

    User = get_user_model()
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        _clear_pending_two_factor_login(request)
        return redirect("login")
    user_settings = UserSettings.objects.filter(user=user).first()
    if not user_settings or not user_settings.two_factor_enabled:
        _clear_pending_two_factor_login(request)
        return redirect("login")

    form = TwoFactorCodeForm(request.POST or None)
    use_recovery_code = request.POST.get("mode") == "recovery"
    if request.method == "POST" and form.is_valid():
        rate_limit_category = (
            "recovery_code" if use_recovery_code else "two_factor"
        )
        rate_limit = consume_auth_rate_limit(
            request,
            rate_limit_category,
            account_reference=str(user.pk),
        )
        if rate_limit.limited:
            return render(
                request,
                "registration/two_factor_challenge.html",
                {
                    "form": form,
                    "use_recovery_code": use_recovery_code,
                    "auth_security_error": (
                        "Zu viele Versuche. Bitte warte und versuche es "
                        "später erneut."
                    ),
                },
                status=429,
            )

        submitted_code = form.cleaned_data["code"]
        if use_recovery_code:
            valid = consume_recovery_code(user, submitted_code)
        else:
            secret = decrypt_totp_secret(user_settings.two_factor_secret)
            valid = bool(secret and verify_totp(secret, submitted_code))
        if valid:
            redirect_to = request.session.get(
                TWO_FACTOR_LOGIN_NEXT_SESSION_KEY,
                reverse("dashboard"),
            )
            if not url_has_allowed_host_and_scheme(
                redirect_to,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                redirect_to = reverse("dashboard")
            clear_auth_rate_limit(
                request,
                rate_limit_category,
                account_reference=str(user.pk),
            )
            auth_login(request, user, backend=backend)
            _clear_pending_two_factor_login(request)
            return redirect(redirect_to)
        form.add_error("code", "Der Code ist ungültig oder abgelaufen.")

    return render(
        request,
        "registration/two_factor_challenge.html",
        {"form": form, "use_recovery_code": use_recovery_code},
    )


PASSWORD_RESET_USER_SESSION_KEY = "password_reset_policy_user_id"


class AppPasswordResetView(PasswordResetView):
    """Send Django's time-limited reset token with a privacy-safe response."""

    template_name = "registration/codex_password_reset_form.html"
    form_class = AppPasswordResetForm
    email_template_name = "registration/codex_password_reset_email.txt"
    html_email_template_name = "registration/codex_password_reset_email.html"
    subject_template_name = "registration/codex_password_reset_subject.txt"
    success_url = reverse_lazy("forgot_password_done")

    def post(self, request, *args, **kwargs):
        rate_limit = consume_auth_rate_limit(request, "password_reset")
        if rate_limit.limited:
            return self.render_to_response(
                self.get_context_data(
                    request_sent=True,
                    auth_security_error=(
                        "Zu viele Anfragen. Bitte warte, bevor du es erneut "
                        "versuchst."
                    ),
                ),
                status=429,
                headers={"Retry-After": str(rate_limit.retry_after)},
            )
        if not verify_turnstile(request, "password_reset"):
            return self.render_to_response(
                self.get_context_data(
                    form=self.get_form(),
                    auth_security_error=(
                        "Die Sicherheitsprüfung ist fehlgeschlagen. Bitte "
                        "versuche es erneut."
                    ),
                ),
                status=400,
            )
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        self.request.session.pop(PASSWORD_RESET_USER_SESSION_KEY, None)
        self.extra_email_context = {
            **(self.extra_email_context or {}),
            "email_logo_url": self.request.build_absolute_uri(
                static("img/codexarcana.png")
            ),
        }
        try:
            return super().form_valid(form)
        except (OSError, SMTPException):
            return HttpResponseRedirect(self.get_success_url())


class AppPasswordResetDoneView(PasswordResetDoneView):
    """Show the same result for registered and unknown email addresses."""

    template_name = "registration/codex_password_reset_form.html"
    extra_context = {"request_sent": True}


class AppPasswordResetConfirmView(PasswordResetConfirmView):
    """Validate a reset token and apply the shared password policy."""

    template_name = "registration/codex_password_reset_confirm.html"
    form_class = AppSetPasswordForm
    success_url = reverse_lazy("login")

    def post(self, request, *args, **kwargs):
        account_reference = kwargs.get("uidb64", "")
        rate_limit = consume_auth_rate_limit(
            request,
            "password_reset_confirm",
            account_reference=account_reference,
        )
        if rate_limit.limited:
            return self.render_to_response(
                self.get_context_data(
                    form=self.get_form(),
                    auth_security_error=(
                        "Zu viele Versuche. Bitte warte, bevor du es erneut "
                        "versuchst."
                    ),
                ),
                status=429,
                headers={"Retry-After": str(rate_limit.retry_after)},
            )
        if not verify_turnstile(request, "password_reset_confirm"):
            return self.render_to_response(
                self.get_context_data(
                    form=self.get_form(),
                    auth_security_error=(
                        "Die Sicherheitsprüfung ist fehlgeschlagen. Bitte "
                        "versuche es erneut."
                    ),
                ),
                status=400,
            )
        return super().post(request, *args, **kwargs)

    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        if getattr(self, "validlink", False) and self.user is not None:
            request.session[PASSWORD_RESET_USER_SESSION_KEY] = self.user.pk
        return response

    def form_valid(self, form):
        response = super().form_valid(form)
        clear_auth_rate_limit(
            self.request,
            "password_reset_confirm",
            account_reference=self.kwargs.get("uidb64", ""),
        )
        self.request.session.pop(PASSWORD_RESET_USER_SESSION_KEY, None)
        record_security_event(
            self.user,
            AccountSecurityEvent.EventType.PASSWORD_RESET,
            request=self.request,
        )
        messages.success(
            self.request,
            "Dein Passwort wurde geändert. Du kannst dich jetzt anmelden.",
        )
        return response


def register(request):
    """Create a normal user account and request email verification."""
    if request.user.is_authenticated:
        return redirect("dashboard")

    auth_security_error = ""
    response_status = 200
    retry_after = 0
    if request.method == "POST":
        rate_limit = consume_auth_rate_limit(request, "registration")
        if rate_limit.limited:
            auth_security_error = (
                "Zu viele Registrierungsversuche. Bitte warte, bevor du es "
                "erneut versuchst."
            )
            response_status = 429
            retry_after = rate_limit.retry_after
        elif not verify_turnstile(request, "registration"):
            auth_security_error = (
                "Die Sicherheitsprüfung ist fehlgeschlagen. Bitte versuche "
                "es erneut."
            )
            response_status = 400

    registration_form = RegistrationForm(
        request.POST if request.method == "POST" else None
    )
    if (
        request.method == "POST"
        and not auth_security_error
        and registration_form.is_valid()
    ):
        user = registration_form.save()
        request_email_verification(request, user)
        if settings.EMAIL_VERIFICATION_REQUIRED_FOR_LOGIN:
            return redirect("email_verification_requested")
        auth_login(
            request,
            user,
            backend="django.contrib.auth.backends.ModelBackend",
        )
        messages.success(
            request,
            "Dein Konto wurde erstellt. Bitte bestätige deine E-Mail-Adresse.",
        )
        return redirect("dashboard")

    response = render(
        request,
        "registration/login.html",
        {
            "form": AuthenticationForm(request=request),
            "registration_form": registration_form,
            "active_auth_panel": "register",
            "auth_security_error": auth_security_error,
        },
        status=response_status,
    )
    if retry_after:
        response.headers["Retry-After"] = str(retry_after)
    return response


def verify_email(request, token):
    status, user = verify_email_token(token)
    if status == "verified":
        record_security_event(
            user,
            AccountSecurityEvent.EventType.EMAIL_VERIFIED,
            request=request,
        )
        messages.success(request, "Deine E-Mail-Adresse wurde bestätigt.")
    return render(
        request,
        "registration/email_verification_result.html",
        {"verification_status": status, "verified_user": user},
    )


def email_verification_requested(request):
    return render(
        request,
        "registration/email_verification_result.html",
        {"verification_status": "requested"},
    )


@require_POST
def resend_email_verification(request):
    account_reference = ""
    if request.user.is_authenticated:
        account_reference = str(request.user.pk)
    rate_limit = consume_auth_rate_limit(
        request,
        "verification_resend",
        account_reference=account_reference,
    )
    if rate_limit.limited:
        response = render(
            request,
            "registration/email_verification_result.html",
            {
                "verification_status": "requested",
                "auth_security_error": (
                    "Zu viele Anfragen. Bitte warte, bevor du es erneut "
                    "versuchst."
                ),
            },
            status=429,
        )
        response.headers["Retry-After"] = str(rate_limit.retry_after)
        return response
    if not verify_turnstile(request, "verification_resend"):
        return render(
            request,
            "registration/email_verification_result.html",
            {
                "verification_status": "requested",
                "auth_security_error": (
                    "Die Sicherheitsprüfung ist fehlgeschlagen. Bitte "
                    "versuche es erneut."
                ),
            },
            status=400,
        )
    if request.user.is_authenticated:
        user = request.user
    else:
        email = (request.POST.get("email") or "").strip()
        user = get_user_model().objects.filter(email__iexact=email).first()
    if user is not None:
        request_email_verification(request, user)
    return render(
        request,
        "registration/email_verification_result.html",
        {"verification_status": "requested"},
    )


@require_POST
def password_policy_status(request):
    """Return exact server-side status for non-local password checks."""
    password = request.POST.get("password", "")
    email = request.POST.get("email", "").strip()
    candidate_user = None
    if email:
        candidate_user = get_user_model()(email=email)
    else:
        reset_user_id = request.session.get(PASSWORD_RESET_USER_SESSION_KEY)
        if reset_user_id:
            candidate_user = get_user_model().objects.filter(
                pk=reset_user_id
            ).first()
    if candidate_user is None:
        candidate_user = get_user_model()()

    common_password_valid = True
    try:
        CommonPasswordValidator().validate(password, candidate_user)
    except ValidationError:
        common_password_valid = False

    email_similarity_valid = True
    try:
        UserAttributeSimilarityValidator(
            user_attributes=("email",)
        ).validate(password, candidate_user)
    except ValidationError:
        email_similarity_valid = False

    return JsonResponse(
        {
            "common_password": common_password_valid,
            "email_similarity": email_similarity_valid,
        }
    )


class AppLogoutView(LogoutView):
    """Log out current user and redirect to login with a short status message."""

    next_page = reverse_lazy("login")

    def post(self, request, *args, **kwargs):
        auth_logout(request)
        messages.info(request, "Sie wurden abgemeldet.")
        return HttpResponseRedirect(self.get_success_url())


def _creation_trait_keys(trait, values):
    keys = [
        key for key in values
        if key == trait.slug or (
            trait.repeatable and key.startswith(f"{trait.slug}:instance:")
        )
    ]
    if trait.slug not in keys:
        keys.append(trait.slug)
    return keys


def _creation_trait_ranks(trait, values):
    keys = _creation_trait_keys(trait, values)
    if not trait_purchases_as_ranks(trait):
        return keys, {}
    purchases = [key for key in keys if values.get(key)]
    count = len(purchases)
    cost = trait.cost_for_level(1)
    return [trait.slug], {
        "rank_keys": json.dumps(purchases),
        "rank_label": _to_roman(count),
        "value": count,
        "effective_value": count * cost,
        "points_per_level": cost,
        "points_by_level": [],
        "max_level": None,
    }


def _creation_entity_choices(trait, choice_map, instance_key=None):
    instance_key = instance_key or trait.slug
    rows = []
    for definition in trait.choice_definitions.filter(
        target_kind="entity", is_active=True,
    ).order_by("sort_order", "id"):
        values = choice_map.get(instance_key, {}).get(definition.pk, [])
        selected = values[0] if values else ""
        custom_name = ""
        if selected.startswith("custom:{"):
            try:
                custom = json.loads(selected.removeprefix("custom:"))
                selected = f"custom:{custom['size_category']}"
                if (
                    definition.allowed_organization_types.count() > 1
                    and custom.get("organization_type")
                ):
                    selected = (
                        f"custom:{custom['organization_type']}:"
                        f"{custom['size_category']}"
                    )
                custom_name = custom["name"]
            except (ValueError, KeyError, TypeError):
                selected = ""
        rows.append({
            "id": definition.pk,
            "name": definition.name,
            "selected": selected,
            "custom_name": custom_name,
            "organization_choice": bool(
                definition.has_organization_types,
            ),
            "options": definition.entity_choice_options(),
        })
    return rows


def _creation_target_choices(trait, choice_map, instance_key=None):
    instance_key = instance_key or trait.slug
    rows = []
    for definition in trait.choice_definitions.filter(is_active=True).order_by(
        "sort_order", "id",
    ):
        if not definition.uses_target_options:
            continue
        values = choice_map.get(instance_key, {}).get(definition.pk, [])
        options = definition.target_options()
        for index in range(definition.max_choices):
            rows.append({
                "id": f"{definition.pk}_slot_{index}",
                "name": definition.name,
                "selected": values[index] if index < len(values) else "",
                "options": options,
            })
    return rows


def _posted_creation_target_choices(post, prefix, trait, instance_key=None):
    choices = {}
    for definition in trait.choice_definitions.filter(is_active=True):
        if not definition.uses_target_options:
            continue
        field = f"{prefix}_choice_{instance_key or trait.slug}_{definition.pk}"
        values = [
            str(post.get(f"{field}_slot_{index}", "")).strip()
            for index in range(definition.max_choices)
        ]
        # Accept repeated fields from clients using a native multiple select.
        if field in post:
            values.extend(post.getlist(field))
        choices[str(definition.pk)] = [value for value in values if value]
    return choices


@login_required
def create_character(request):
    """Create one character through the phase-based draft engine."""
    character_type = request.POST.get("character_type", "player")
    type_fields = {
        "is_npc": character_type in ("npc", "npc_ep"),
        "npc_tracks_experience": character_type == "npc_ep",
    }
    draft_id = request.GET.get("draft") or request.POST.get("draft_id")
    draft = None
    if draft_id:
        draft = CharacterCreationDraft.objects.filter(pk=draft_id, owner=request.user).first()
    if request.method == "GET" and draft and request.GET.get("cancel_draft") == "1":
        draft.delete()
        messages.info(request, "Charaktererschaffung wurde abgebrochen.")
        return redirect("dashboard")

    action = (request.POST.get("action") or "").strip()
    template_delete_confirmation = None
    if request.method == "POST" and action == "save_template":
        if draft is None:
            raise Http404
        name = (request.POST.get("template_name") or "").strip()
        if not name or len(name) > 100:
            messages.error(
                request,
                "Bitte einen Vorlagennamen mit 1–100 Zeichen angeben.",
            )
            return redirect(
                f"{reverse_lazy('create_character')}?draft={draft.id}",
            )
        if "phase" not in request.POST:
            CharacterCreationTemplate.objects.create(
                owner=request.user, name=name, race=draft.race,
                state=deepcopy(draft.state),
            )
            messages.success(request, "Private Charaktervorlage gespeichert.")
            return redirect(
                f"{reverse_lazy('create_character')}?draft={draft.id}",
            )

    if request.method == "POST" and action in {
        "delete_template", "confirm_delete_template",
    }:
        if not request.POST.get("template_id"):
            messages.error(request, "Bitte zuerst eine eigene Vorlage wählen.")
            if draft:
                return redirect(
                    f"{reverse_lazy('create_character')}?draft={draft.id}"
                    "&edit_basics=1",
                )
            return redirect("create_character")
        template = get_object_or_404(
            CharacterCreationTemplate,
            pk=_parse_positive_int(request.POST.get("template_id")),
            owner=request.user,
        )
        if action == "delete_template":
            template_delete_confirmation = template
        else:
            template.delete()
            messages.success(request, "Private Charaktervorlage gelöscht.")
            if draft:
                return redirect(
                    f"{reverse_lazy('create_character')}?draft={draft.id}"
                    "&edit_basics=1",
                )
            return redirect("create_character")

    if request.method == "POST" and action == "use_template":
        template = get_object_or_404(
            CharacterCreationTemplate,
            pk=_parse_positive_int(request.POST.get("template_id")),
            owner=request.user,
        )
        draft = CharacterCreationDraft.objects.create(
            owner=request.user, race=template.race,
            state=deepcopy(template.state), current_phase=1,
            **type_fields,
        )
        return redirect(f"{reverse_lazy('create_character')}?draft={draft.id}")

    if request.method == "POST" and action in {
        "use_archetype", "confirm_archetype",
    }:
        archetype = next((
            item for item in load_archetypes()
            if item["slug"] == request.POST.get("archetype_slug")
        ), None)
        if archetype is None:
            messages.error(
                request,
                "Der Archetyp ist nicht mehr verfügbar oder ungültig.",
            )
            return redirect("create_character")
        if action == "use_archetype":
            base_name = archetype["state"]["meta"]["name"]
            name = base_name
            suffix = 2
            while Character.objects.filter(
                owner=request.user, name=name,
            ).exists():
                ending = f" ({suffix})"
                name = base_name[:100 - len(ending)] + ending
                suffix += 1
            return render(request, "charsheet/create_character.html", {
                "archetype_confirmation": archetype,
                "archetype_character_name": name,
                **type_fields,
            })
        try:
            state = deepcopy(archetype["state"])
            name = request.POST.get(
                "archetype_character_name", state["meta"]["name"],
            )
            name = name.strip()
            if not name or len(name) > 100:
                raise ValueError(
                    "Bitte einen Namen mit 1–100 Zeichen angeben.",
                )
            if Character.objects.filter(
                owner=request.user, name=name,
            ).exists():
                raise ValueError(
                    "Du hast bereits einen Charakter mit diesem Namen.",
                )
            state["meta"]["name"] = name
            with transaction.atomic():
                archetype_draft = CharacterCreationDraft.objects.create(
                    owner=request.user, race=archetype["race"],
                    state=state,
                    current_phase=4, **type_fields,
                )
                engine = CharacterCreationEngine(archetype_draft)
                invalid_sections = []
                for phase in range(1, 5):
                    try:
                        valid = getattr(engine, f"validate_phase_{phase}")()
                    except (
                        ValueError, TypeError, KeyError, AttributeError,
                        ValidationError,
                    ):
                        valid = False
                    if not valid:
                        invalid_sections.append(CREATION_SECTION_LABELS[phase])
                if invalid_sections:
                    raise ValueError(
                        "Ungültige Bereiche: " + ", ".join(invalid_sections)
                    )
                character = engine.finalize_character()
            return redirect("character_sheet", character_id=character.id)
        except (
            ValueError, TypeError, KeyError, AttributeError,
            ValidationError, IntegrityError,
        ) as exc:
            messages.error(
                request,
                f"Archetyp „{archetype['name']}“ konnte nicht erstellt "
                f"werden: {exc}",
            )
            return redirect("create_character")

    if (
        request.method == "POST"
        and request.POST.get("start_creation") == "1"
        and action != "delete_template"
    ):
        form = CharacterCreateForm(request.POST)
        if form.is_valid():
            name = (form.cleaned_data.get("name") or "").strip()
            if Character.objects.filter(owner=request.user, name=name).exists():
                form.add_error("name", "Du hast bereits einen Charakter mit diesem Namen.")
            else:
                country = form.cleaned_data["country_of_origin"]
                default_language = country.default_native_language
                has_valid_default = False
                if default_language:
                    has_valid_default = country.spoken_languages.filter(
                        pk=default_language.pk
                    ).exists()
                language_data = {}
                if has_valid_default:
                    language_data[default_language.slug] = {
                        "level": min(3, default_language.max_level),
                        "write": False,
                        "mother": True,
                    }
                draft = CharacterCreationDraft.objects.create(
                    owner=request.user,
                    race=form.cleaned_data["race"],
                    **type_fields,
                    current_phase=1,
                    state={
                        "meta": {
                            "name": name,
                            "gender": form.cleaned_data.get("gender") or "",
                            "country_of_origin": country.pk,
                            "country_default_native_language": (
                                default_language.slug if has_valid_default else ""
                            ),
                            "starting_experience": (
                                CharacterCreationEngine.resolve_starting_experience(
                                    request.POST.get("starting_experience")
                                )
                            ),
                        },
                        "phase_2": {"skills": [], "languages": language_data},
                    },
                )
                return redirect(f"{reverse_lazy('create_character')}?draft={draft.id}")
    elif request.method == "POST" and draft and action != "delete_template":
        action = (request.POST.get("action") or "next").strip()
        if action == "back" and draft.current_phase == 1:
            state = dict(draft.state or {})
            limits = draft.race.raceattributelimit_set.select_related(
                "attribute"
            )
            state["phase_1"] = {
                "attributes": {
                    limit.attribute.short_name: max(
                        0,
                        int(
                            request.POST.get(
                                f"attr_{limit.attribute.short_name}",
                                limit.min_value,
                            )
                            or 0
                        ),
                    )
                    for limit in limits
                }
            }
            if "starting_experience" in request.POST:
                meta = dict(state.get("meta", {}) or {})
                meta["starting_experience"] = (
                    CharacterCreationEngine.resolve_starting_experience(
                        request.POST.get("starting_experience")
                    )
                )
                state["meta"] = meta
            draft.state = state
            draft.save(update_fields=["state"])
            return redirect(
                f"{reverse_lazy('create_character')}?draft={draft.id}"
                "&edit_basics=1"
            )
        if action == "save_basics":
            form = CharacterCreateForm(request.POST)
            if form.is_valid():
                name = (form.cleaned_data.get("name") or "").strip()
                if Character.objects.filter(
                    owner=request.user,
                    name=name,
                ).exists():
                    form.add_error(
                        "name",
                        "Du hast bereits einen Charakter mit diesem Namen.",
                    )
                else:
                    country = form.cleaned_data["country_of_origin"]
                    race_changed = draft.race_id != form.cleaned_data["race"].pk
                    default_language = country.default_native_language
                    has_valid_default = bool(
                        default_language
                        and country.spoken_languages.filter(
                            pk=default_language.pk,
                        ).exists()
                    )
                    state = dict(draft.state or {})
                    meta = dict(state.get("meta", {}) or {})
                    meta.update(
                        {
                            "name": name,
                            "gender": form.cleaned_data.get("gender") or "",
                            "country_of_origin": country.pk,
                            "country_default_native_language": (
                                default_language.slug
                                if has_valid_default
                                else ""
                            ),
                            "starting_experience": (
                                CharacterCreationEngine
                                .resolve_starting_experience(
                                    request.POST.get("starting_experience")
                                )
                            ),
                        }
                    )
                    languages = {}
                    if has_valid_default:
                        languages[default_language.slug] = {
                            "level": min(3, default_language.max_level),
                            "write": False,
                            "mother": True,
                        }
                    phase_2 = dict(state.get("phase_2", {}) or {})
                    phase_2["languages"] = languages
                    if race_changed:
                        state.pop("phase_1", None)
                    state["meta"] = meta
                    state["phase_2"] = phase_2
                    draft.race = form.cleaned_data["race"]
                    draft.is_npc = type_fields["is_npc"]
                    draft.npc_tracks_experience = type_fields[
                        "npc_tracks_experience"
                    ]
                    draft.state = state
                    draft.save(update_fields=["race", *type_fields, "state"])
                    return redirect(
                        f"{reverse_lazy('create_character')}?draft={draft.id}"
                    )
            return render(
                request,
                "charsheet/create_character.html",
                {
                    "draft": draft,
                    "edit_creation_basics": True,
                    "archetypes": load_archetypes(),
                    "creation_templates": (
                        CharacterCreationTemplate.objects.filter(
                            owner=request.user,
                        )
                    ),
                    "form": form,
                    "starting_experience_levels": (
                        CharacterCreationEngine.STARTING_EXPERIENCE_LEVELS
                    ),
                    "starting_experience": (
                        CharacterCreationEngine.resolve_starting_experience(
                            request.POST.get("starting_experience")
                        )
                    ),
                    **type_fields,
                    "countries": list(Country.objects.order_by("name")),
                    "country_language_config": {},
                },
            )

        state = dict(draft.state or {})
        phase = int(draft.current_phase)

        if "starting_experience" in request.POST:
            meta = dict(state.get("meta", {}) or {})
            meta["starting_experience"] = (
                CharacterCreationEngine.resolve_starting_experience(
                    request.POST.get("starting_experience")
                )
            )
            state["meta"] = meta

        if phase == 1:
            limits = draft.race.raceattributelimit_set.select_related("attribute")
            attrs: dict[str, int] = {}
            for limit in limits:
                key = limit.attribute.short_name
                posted = request.POST.get(f"attr_{key}", limit.min_value)
                attrs[key] = max(0, int(posted or 0))
            state["phase_1"] = {"attributes": attrs}
        elif phase == 2:
            meta = dict(state.get("meta", {}) or {})
            previous_country_id = _parse_positive_int(
                meta.get("country_of_origin")
            )
            previous_default_slug = str(
                meta.get("country_default_native_language") or ""
            )
            selected_country = Country.objects.filter(
                pk=_parse_positive_int(request.POST.get("country_of_origin"))
            ).first()
            if selected_country is not None:
                meta["country_of_origin"] = selected_country.pk
                state["meta"] = meta

            skills_data: list[dict[str, object]] = []
            for skill in Skill.objects.order_by("name"):
                if skill.requires_specification:
                    indexed_skill_data: dict[int, dict[str, str]] = {}
                    for key in request.POST.keys():
                        prefix = "creation_phase2_skill_"
                        if not str(key).startswith(prefix):
                            continue
                        remainder = str(key)[len(prefix):]
                        parts = remainder.rsplit("_", 1)
                        if len(parts) != 2:
                            continue
                        field_and_slug, raw_index = parts
                        field_parts = field_and_slug.rsplit("_", 1)
                        if len(field_parts) != 2:
                            continue
                        field_slug, field = field_parts
                        if field_slug != skill.slug or field not in {"slug", "spec", "level"}:
                            continue
                        try:
                            index = int(raw_index)
                        except ValueError:
                            continue
                        indexed_skill_data.setdefault(index, {})[field] = str(request.POST.get(key, "")).strip()
                    for _index, data in sorted(indexed_skill_data.items()):
                        posted = int(data.get("level") or 0)
                        specification = " ".join(str(data.get("spec") or "").split())
                        if posted > 0:
                            skills_data.append(
                                {
                                    "slug": skill.slug,
                                    "level": posted,
                                    "specification": specification,
                                }
                            )
                else:
                    posted = int(request.POST.get(f"skill_{skill.slug}", "0") or 0)
                    if posted > 0:
                        skills_data.append(
                            {
                                "slug": skill.slug,
                                "level": posted,
                                "specification": "",
                            }
                        )

            language_data: dict[str, dict] = {}
            for language in Language.objects.order_by("name"):
                level = int(request.POST.get(f"lang_{language.slug}_level", "0") or 0)
                write = bool(request.POST.get(f"lang_{language.slug}_write"))
                mother = bool(request.POST.get(f"lang_{language.slug}_mother"))
                if mother:
                    level = min(3, language.max_level)
                if level > 0 or write or mother:
                    language_data[language.slug] = {
                        "level": level,
                        "write": write,
                        "mother": mother,
                    }
            if selected_country and selected_country.pk != previous_country_id:
                previous_default = language_data.get(previous_default_slug)
                previous_language = Language.objects.filter(
                    slug=previous_default_slug
                ).first()
                if previous_default and previous_language:
                    was_only_automatic_default = all(
                        (
                            previous_default.get("mother"),
                            previous_default.get("level")
                            == min(3, previous_language.max_level),
                            not previous_default.get("write"),
                        )
                    )
                    if was_only_automatic_default:
                        language_data.pop(previous_default_slug, None)
                    elif previous_default.get("mother"):
                        previous_default["mother"] = False

                new_default = selected_country.default_native_language
                if new_default and selected_country.spoken_languages.filter(
                    pk=new_default.pk
                ).exists():
                    language_data[new_default.slug] = {
                        "level": min(3, new_default.max_level),
                        "write": False,
                        "mother": True,
                    }
                    meta["country_default_native_language"] = new_default.slug
                else:
                    meta["country_default_native_language"] = ""
            elif previous_default_slug and not language_data.get(
                previous_default_slug, {}
            ).get("mother"):
                meta["country_default_native_language"] = ""
            state["phase_2"] = {"skills": skills_data, "languages": language_data}
        elif phase == 3:
            disadvantages: dict[str, int] = {}
            trait_choices: dict[str, dict[str, list[str]]] = {}
            trait_specifications: dict[str, dict[str, object]] = {}
            for trait in Trait.objects.filter(trait_type=Trait.TraitType.DIS).order_by("name"):
                posted_keys = [str(key).removeprefix("dis_")
                               for key in request.POST
                               if str(key).startswith("dis_")]
                for instance_key in _creation_trait_keys(trait, posted_keys):
                    raw_level = request.POST.get(f"dis_{instance_key}", "")
                    level = int(raw_level or 0)
                    if level > 0 or (raw_level == "0" and trait.min_level == 0):
                        disadvantages[instance_key] = level
                        option_id = _parse_positive_int(
                            request.POST.get(
                                f"dis_spec_option_{instance_key}", "0",
                            )
                        )
                        text = " ".join(
                            str(
                                request.POST.get(
                                    f"dis_spec_text_{instance_key}", "",
                                )
                                or ""
                            ).split()
                        )
                        if option_id or text:
                            trait_specifications[instance_key] = {
                                "option_id": option_id,
                                "text": text,
                            }
                        choice_payload: dict[str, list[str]] = {}
                        for definition in trait.choice_definitions.filter(
                            target_kind__in=["attribute", "entity"],
                        ).order_by("sort_order", "id"):
                            field_name = (
                                f"dis_choice_{instance_key}_{definition.id}"
                            )
                            selected = str(
                                request.POST.get(field_name) or ""
                            ).strip()
                            if definition.target_kind == "entity":
                                selected = definition.serialize_entity_selection(
                                    selected,
                                    request.POST.get(
                                        f"{field_name}_specification", "",
                                    ),
                                )
                            if selected:
                                choice_payload[str(definition.id)] = [selected]
                        choice_payload.update(
                            _posted_creation_target_choices(
                                request.POST, "dis", trait, instance_key,
                            )
                        )
                        if choice_payload:
                            trait_choices[instance_key] = choice_payload
            state["phase_3"] = {
                "disadvantages": disadvantages,
                "trait_choices": trait_choices,
                "trait_specifications": trait_specifications,
            }
        elif phase == 4:
            advantages: dict[str, int] = {}
            trait_choices: dict[str, dict[str, list[str]]] = {}
            trait_specifications: dict[str, dict[str, object]] = {}
            for trait in Trait.objects.filter(trait_type=Trait.TraitType.ADV).order_by("name"):
                posted_keys = [str(key).removeprefix("adv_")
                               for key in request.POST
                               if str(key).startswith("adv_")]
                for instance_key in _creation_trait_keys(trait, posted_keys):
                    raw_level = request.POST.get(f"adv_{instance_key}", "")
                    level = int(raw_level or 0)
                    if level > 0 or (raw_level == "0" and trait.min_level == 0):
                        advantages[instance_key] = level
                        option_id = _parse_positive_int(
                            request.POST.get(
                                f"adv_spec_option_{instance_key}", "0",
                            )
                        )
                        text = " ".join(
                            str(
                                request.POST.get(
                                    f"adv_spec_text_{instance_key}", "",
                                )
                                or ""
                            ).split()
                        )
                        if option_id or text:
                            trait_specifications[instance_key] = {
                                "option_id": option_id,
                                "text": text,
                            }
                        choice_payload: dict[str, list[str]] = {}
                        for definition in trait.choice_definitions.filter(
                            target_kind__in=["attribute", "entity"],
                        ).order_by("sort_order", "id"):
                            field_name = (
                                f"adv_choice_{instance_key}_{definition.id}"
                            )
                            selected = str(
                                request.POST.get(field_name) or ""
                            ).strip()
                            if definition.target_kind == "entity":
                                selected = definition.serialize_entity_selection(
                                    selected,
                                    request.POST.get(
                                        f"{field_name}_specification", "",
                                    ),
                                )
                            if selected:
                                choice_payload[str(definition.id)] = [selected]
                        for definition in trait.choice_definitions.filter(target_kind="resource").order_by("sort_order", "id"):
                            selected = str(request.POST.get(
                                f"adv_choice_{instance_key}_{definition.id}",
                                "",
                            ) or "").strip()
                            if selected:
                                choice_payload[str(definition.id)] = [selected]
                        choice_payload.update(
                            _posted_creation_target_choices(
                                request.POST, "adv", trait, instance_key,
                            )
                        )
                        if choice_payload:
                            trait_choices[instance_key] = choice_payload

            attribute_adds: dict[str, int] = {}
            for short_name, _label in ATTRIBUTE_ORDER:
                add = int(request.POST.get(f"attr_add_{short_name}", "0") or 0)
                if add > 0:
                    attribute_adds[short_name] = add

            skill_adds: list[dict[str, object]] = []
            for skill in Skill.objects.order_by("name"):
                if skill.requires_specification:
                    indexed_skill_data: dict[int, dict[str, str]] = {}
                    for key in request.POST.keys():
                        prefix = "creation_phase4_skill_"
                        if not str(key).startswith(prefix):
                            continue
                        remainder = str(key)[len(prefix):]
                        parts = remainder.rsplit("_", 1)
                        if len(parts) != 2:
                            continue
                        field_and_slug, raw_index = parts
                        field_parts = field_and_slug.rsplit("_", 1)
                        if len(field_parts) != 2:
                            continue
                        field_slug, field = field_parts
                        if field_slug != skill.slug or field not in {"slug", "spec", "add"}:
                            continue
                        try:
                            index = int(raw_index)
                        except ValueError:
                            continue
                        indexed_skill_data.setdefault(index, {})[field] = str(request.POST.get(key, "")).strip()
                    for _index, data in sorted(indexed_skill_data.items()):
                        add = int(data.get("add") or 0)
                        specification = " ".join(str(data.get("spec") or "").split())
                        if add > 0:
                            skill_adds.append(
                                {
                                    "slug": skill.slug,
                                    "add": add,
                                    "specification": specification,
                                }
                            )
                else:
                    add = int(request.POST.get(f"skill_add_{skill.slug}", "0") or 0)
                    if add > 0:
                        skill_adds.append(
                            {
                                "slug": skill.slug,
                                "add": add,
                                "specification": "",
                            }
                        )

            language_adds: dict[str, int] = {}
            language_write_adds: dict[str, bool] = {}
            for language in Language.objects.order_by("name"):
                add = int(request.POST.get(f"lang_add_{language.slug}", "0") or 0)
                if add > 0:
                    language_adds[language.slug] = add
                write_add = bool(request.POST.get(f"lang_add_{language.slug}_write"))
                if write_add:
                    language_write_adds[language.slug] = True

            schools: dict[str, int] = {}
            for school in School.objects.order_by("name"):
                level = int(request.POST.get(f"school_{school.id}", "0") or 0)
                if level > 0:
                    schools[str(school.id)] = level

            lessons = [
                lesson.id
                for lesson in Lesson.objects.order_by("id")
                if str(request.POST.get(f"lesson_{lesson.id}", "")).strip().lower()
                in {"1", "true", "on", "yes"}
            ]

            weapon_masteries_by_slot: dict[int, dict[str, object]] = {}
            weapon_arcana_by_slot: dict[int, dict[str, object]] = {}
            for key in request.POST.keys():
                if str(key).startswith("wm_mastery_weapon_"):
                    slot = str(key).rsplit("_", 1)[-1]
                    slot_index = int(slot or 0)
                    weapon_type = str(request.POST.get(key, "") or "").strip().lower()
                    first_bonus_kind = str(request.POST.get(f"wm_mastery_first_{slot}", "") or "").strip().lower()
                    if weapon_type or first_bonus_kind:
                        weapon_masteries_by_slot[slot_index] = {
                            "weapon_type": weapon_type,
                            "first_bonus_kind": first_bonus_kind,
                        }
                elif str(key).startswith("wm_arcana_"):
                    slot_index = int(str(key).rsplit("_", 1)[-1] or 0)
                    raw_value = str(request.POST.get(key, "") or "").strip()
                    if not raw_value:
                        continue
                    if raw_value == "bonus_capacity":
                        weapon_arcana_by_slot[slot_index] = {"kind": "bonus_capacity", "rune_id": 0}
                    elif raw_value.startswith("rune:"):
                        weapon_arcana_by_slot[slot_index] = {"kind": "rune", "rune_id": int(raw_value.split(":", 1)[1])}

            weapon_masteries = [weapon_masteries_by_slot[index] for index in sorted(weapon_masteries_by_slot)]
            weapon_arcana = [weapon_arcana_by_slot[index] for index in sorted(weapon_arcana_by_slot)]

            vampire_traits: dict[str, dict[str, object]] = {}
            for vampire_trait in VampireTrait.objects.filter(
                is_active=True,
            ):
                if not request.POST.get(f"vampire_trait_{vampire_trait.id}"):
                    continue
                vampire_traits[vampire_trait.slug] = {}
            vampire_powers: dict[str, dict[str, object]] = {}
            for vampire_power in VampirePower.objects.filter(is_active=True).exclude(weakness="").exclude(weakness__isnull=True):
                if not request.POST.get(f"vampire_power_{vampire_power.id}"):
                    continue
                vampire_powers[vampire_power.slug] = {
                    "without_weakness": bool(
                        request.POST.get(f"vampire_power_without_weakness_{vampire_power.id}")
                    ),
                }
            vampire = {
                "age_cycle": max(1, int(request.POST.get("vampire_age_cycle", "1") or 1)),
                "capacity_bonus": max(0, int(request.POST.get("vampire_capacity_bonus", "0") or 0)),
                "intelligent_blood": max(0, int(request.POST.get("vampire_intelligent_blood", "0") or 0)),
                "animal_blood": max(0, int(request.POST.get("vampire_animal_blood", "0") or 0)),
                "traits": vampire_traits,
                "powers": vampire_powers,
            }

            state["phase_4"] = {
                "advantages": advantages,
                "trait_choices": trait_choices,
                "trait_specifications": trait_specifications,
                "attribute_adds": attribute_adds,
                "skill_adds": skill_adds,
                "language_adds": language_adds,
                "language_write_adds": language_write_adds,
                "schools": schools,
                "kami_id": _parse_positive_int(request.POST.get("kami_id")),
                "lessons": lessons,
                "weapon_masteries": weapon_masteries,
                "weapon_arcana": weapon_arcana,
                "vampire": vampire,
            }

        draft.state = state
        if action == "save_template":
            CharacterCreationTemplate.objects.create(
                owner=request.user, race=draft.race,
                name=request.POST["template_name"].strip(),
                state=deepcopy(state),
            )
            messages.success(request, "Private Charaktervorlage gespeichert.")
        elif action != "lesson_options":
            draft.save(update_fields=["state"])
        engine = CharacterCreationEngine(draft)

        if action == "lesson_options":
            lesson_context = engine.lesson_requirement_context()
            available_lesson_ids = [
                lesson.id
                for lesson in lesson_queryset()
                if lesson.requirements_satisfied_by(
                    None,
                    context=lesson_context,
                )
            ]
            return JsonResponse(
                {
                    "ok": True,
                    "available_lesson_ids": available_lesson_ids,
                }
            )

        phase_validators = {
            1: engine.validate_phase_1,
            2: engine.validate_phase_2,
            3: engine.validate_phase_3,
            4: engine.validate_phase_4,
        }

        if action == "back":
            draft.current_phase = max(1, phase - 1)
            draft.save(update_fields=["current_phase"])
            return redirect(f"{reverse_lazy('create_character')}?draft={draft.id}")

        if action == "next":
            if phase_validators[phase]():
                draft.current_phase = min(4, phase + 1)
                draft.save(update_fields=["current_phase"])
            else:
                section_label = CREATION_SECTION_LABELS.get(
                    phase,
                    CREATION_SECTION_LABELS[1],
                )
                messages.error(
                    request,
                    f"Der Bereich „{section_label}“ ist ungültig. "
                    "Bitte Punktverteilung prüfen.",
                )
            return redirect(f"{reverse_lazy('create_character')}?draft={draft.id}")

        if action == "finalize":
            invalid_sections = [
                CREATION_SECTION_LABELS[section]
                for section, validate in phase_validators.items()
                if not validate()
            ]
            if not invalid_sections:
                try:
                    character = engine.finalize_character()
                    return redirect("character_sheet", character_id=character.id)
                except ValueError as exc:
                    messages.error(request, str(exc))
            else:
                messages.error(
                    request,
                    "Charakter kann nicht finalisiert werden. "
                    f"Ungültige Bereiche: {', '.join(invalid_sections)}.",
                )
                if not engine.phase_4_kami_valid():
                    messages.error(
                        request, "Kannushi: Bitte einen Kami wählen.",
                    )
                if not engine._phase_4_weapon_mastery_choices_are_valid():
                    messages.error(
                        request,
                        "Waffenmeister: Bitte für jede Stufe einen eigenen "
                        "Waffentyp, den ersten Bonus und ein Arkanum wählen. "
                        "Runen dürfen nicht mehrfach gewählt werden. "
                        "Die Auswahl steht unter Schulen und Lektionen.",
                    )
            return redirect(f"{reverse_lazy('create_character')}?draft={draft.id}")

    form = CharacterCreateForm()
    countries = list(
        Country.objects.select_related("default_native_language")
        .prefetch_related("spoken_languages")
        .order_by("name")
    )
    country_language_config = {
        str(country.pk): {
            "spoken_languages": [
                language.slug for language in country.spoken_languages.all()
            ],
            "default_native_language": (
                country.default_native_language.slug
                if country.default_native_language
                else ""
            ),
            "default_native_language_name": (
                country.default_native_language.name
                if country.default_native_language
                else ""
            ),
        }
        for country in countries
    }
    if not draft:
        return render(
            request,
            "charsheet/create_character.html",
            {
                "form": form,
                "archetypes": load_archetypes(),
                "template_delete_confirmation": template_delete_confirmation,
                "creation_templates": CharacterCreationTemplate.objects.filter(
                    owner=request.user,
                ),
                "starting_experience_levels": (
                    CharacterCreationEngine.STARTING_EXPERIENCE_LEVELS
                ),
                "starting_experience": (
                    CharacterCreationEngine.resolve_starting_experience(
                        request.POST.get("starting_experience")
                    )
                ),
                **type_fields,
                "countries": countries,
                "country_language_config": country_language_config,
            },
        )

    engine = CharacterCreationEngine(draft)
    limits = engine.attribute_min_max_limits()
    phase_1_values = engine.phase_1_attributes()
    phase_1_rows = []
    for short_name, label in ATTRIBUTE_ORDER:
        lim = limits.get(short_name, {"min": 0, "max": 0, "original_max": 0})
        value = phase_1_values.get(short_name, lim["min"])
        phase_1_max = lim.get("original_max", lim["max"])
        phase_1_rows.append(
            {
                "short_name": short_name,
                "label": label,
                "min": lim["min"],
                "max": phase_1_max,
                "value": value,
                "cost": engine.calc_attribute_cost(value, phase_1_max) if phase_1_max else 0,
            }
        )

    phase_2_skills = engine.phase_2_skills()
    phase_2_skill_entries_by_slug: dict[str, list[dict[str, object]]] = {}
    for entry in engine.phase_2_skill_entries():
        phase_2_skill_entries_by_slug.setdefault(str(entry["slug"]), []).append(entry)
    phase_2_languages = engine.phase_2_languages()
    phase_2_skill_rows = []
    for skill in Skill.objects.select_related("category").order_by("category__name", "name"):
        if engine.skill_exclusion(skill.slug)["learning"]:
            continue
        value = phase_2_skills.get(skill.slug, 0)
        entries = phase_2_skill_entries_by_slug.get(skill.slug, [])
        description = (skill.description or "").replace("\r\n", "\n").replace("\r", "\n")
        free_base = engine.phase_2_free_skills().get(skill.slug, 0)
        phase_2_skill_rows.append(
            {
                "slug": skill.slug,
                "name": skill.name,
                "category_name": skill.category.name,
                "category_slug": skill.category.slug,
                "description": description,
                "value": value,
                "cost": engine.calc_phase_2_skill_cost(skill.slug, value) if value > 0 else 0,
                "free_base": free_base,
                "min_value": free_base if free_base > 0 else 0,
                "locked": free_base > 0,
                "requires_specification": skill.requires_specification,
                "entries": entries,
            }
        )
    bonus_languages = engine.bonus_languages()
    phase_2_language_rows = []
    for language in Language.objects.order_by("name"):
        entry = phase_2_languages.get(language.slug, {"level": 0, "write": False, "mother": False})
        phase_2_language_rows.append(
            {
                "slug": language.slug,
                "name": language.name,
                "max_level": language.max_level,
                "level": entry.get("level", 0),
                "write": entry.get("write", False),
                "mother": entry.get("mother", False),
                "cost": engine.calc_language_cost(
                    entry.get("level", 0), entry.get("write", False),
                    entry.get("mother", False),
                ) - (3 if language.slug in bonus_languages else 0),
            }
        )

    phase_3_values = engine.phase_3_disadvantages()
    phase_3_trait_choices = engine.phase_3_trait_choices()
    phase_3_trait_specs = engine.phase_3_trait_specifications()
    phase_3_rows = []
    disadvantage_traits = Trait.objects.filter(
        trait_type=Trait.TraitType.DIS
    ).prefetch_related(
        "specification_options", "allowed_races",
    ).order_by("name")
    for trait in disadvantage_traits:
        keys, ranks = _creation_trait_ranks(trait, phase_3_values)
        for instance_key in keys:
            if not trait.is_available_for_gender(engine.gender):
                continue
            if not trait.is_available_for_race(engine.race.pk):
                continue
            description = (trait.description or "").replace("\r\n", "\n").replace("\r", "\n")
            specification_options = sorted(
                trait.specification_options.all(),
                key=lambda option: (option.sort_order, option.name, option.id),
            )
            attribute_choice_definitions = [
                {
                    "id": definition.id,
                    "name": definition.name,
                    "selected": (phase_3_trait_choices.get(
                        instance_key, {}).get(definition.id) or [""])[0],
                    "options": [
                        {"value": short_name, "label": label}
                        for short_name, label in ATTRIBUTE_ORDER
                        if is_allowed_trait_attribute_choice(trait.slug, short_name)
                    ],
                }
                for definition in trait.choice_definitions.filter(
                    target_kind="attribute", additional_target_kinds=[],
                ).order_by("sort_order", "id")
                if not definition.uses_target_options
            ]
            attribute_choice_definitions.extend(
                _creation_entity_choices(
                    trait, phase_3_trait_choices, instance_key,
                )
            )
            attribute_choice_definitions.extend(
                _creation_target_choices(
                    trait, phase_3_trait_choices, instance_key,
                )
            )
            phase_3_rows.append(
                {
                    "slug": instance_key,
                    "definition_slug": trait.slug,
                    "repeatable": trait.repeatable,
                    "name": trait.name,
                    "min_level": trait.min_level,
                    "max_level": trait.effective_max_level,
                    "points_per_level": trait.points_per_level,
                    "points_display": trait.cost_display(),
                    "points_by_level": list(trait.progression_cost_curve()),
                    "description": description,
                    "value": phase_3_values.get(
                        instance_key, "" if trait.min_level == 0 else 0,
                    ),
                    "attribute_choice_definitions": attribute_choice_definitions,
                    "attribute_choice_definitions_json": json.dumps(attribute_choice_definitions),
                    "has_specification": trait.has_specification,
                    "specification_options": specification_options,
                    "specification_options_json": json.dumps(
                        [
                            {"id": option.id, "name": option.name}
                            for option in specification_options
                        ]
                    ),
                    "specification": phase_3_trait_specs.get(instance_key, {}),
                    **ranks,
                }
            )

    phase_4_values = engine.phase_4_advantages()
    phase_4_trait_choices = engine.phase_4_trait_choices()
    phase_4_trait_specs = engine.phase_4_trait_specifications()
    phase_4_attr_adds = engine.phase_4_attribute_adds()
    phase_4_skill_adds = engine.phase_4_skill_adds()
    phase_4_skill_add_entries_by_slug: dict[str, list[dict[str, object]]] = {}
    for entry in engine.phase_4_skill_add_entries():
        phase_4_skill_add_entries_by_slug.setdefault(str(entry["slug"]), []).append(entry)
    phase_4_lang_adds = engine.phase_4_language_adds()
    phase_4_lang_write_adds = engine.phase_4_language_write_adds()
    phase_4_schools = engine.phase_4_schools()
    phase_4_lessons = engine.phase_4_lessons()
    phase_4_vampire = engine.phase_4_vampire()
    phase_1_attr_values = engine.phase_1_attributes()
    phase_1_limits = engine.attribute_min_max_limits()
    phase_2_skill_values = engine.phase_2_skills()
    phase_2_language_values = engine.phase_2_languages()

    phase_4_adv_rows = []
    advantage_traits = Trait.objects.filter(
        trait_type=Trait.TraitType.ADV
    ).prefetch_related(
        "specification_options", "allowed_races",
    ).order_by("name")
    for trait in advantage_traits:
        keys, ranks = _creation_trait_ranks(trait, phase_4_values)
        for instance_key in keys:
            if not trait.is_available_for_gender(engine.gender):
                continue
            if not trait.is_available_for_race(engine.race.pk):
                continue
            description = (trait.description or "").replace("\r\n", "\n").replace("\r", "\n")
            selected_level = phase_4_values.get(
                instance_key, "" if trait.min_level == 0 else 0,
            )
            specification_options = sorted(
                trait.specification_options.all(),
                key=lambda option: (option.sort_order, option.name, option.id),
            )
            attribute_choice_definitions = [
                {
                    "id": definition.id,
                    "name": definition.name,
                    "selected": (phase_4_trait_choices.get(
                        instance_key, {}).get(definition.id) or [""])[0],
                    "options": [
                        {"value": short_name, "label": label}
                        for short_name, label in ATTRIBUTE_ORDER
                        if is_allowed_trait_attribute_choice(trait.slug, short_name)
                    ],
                }
                for definition in trait.choice_definitions.filter(
                    target_kind="attribute", additional_target_kinds=[],
                ).order_by("sort_order", "id")
                if not definition.uses_target_options
            ]
            attribute_choice_definitions.extend(
                _creation_entity_choices(
                    trait, phase_4_trait_choices, instance_key,
                )
            )
            attribute_choice_definitions.extend(
                _creation_target_choices(
                    trait, phase_4_trait_choices, instance_key,
                )
            )
            resource_choice_definitions = [
                {
                    "id": definition.id,
                    "name": definition.name,
                    "selected": (phase_4_trait_choices.get(
                        instance_key, {}).get(definition.id) or [""])[0],
                    "options": (
                        [
                            {
                                "value": definition.allowed_resource,
                                "label": dict(RESOURCE_KEY_CHOICES).get(definition.allowed_resource, definition.allowed_resource),
                            }
                        ]
                        if definition.allowed_resource
                        else [{"value": value, "label": label} for value, label in RESOURCE_KEY_CHOICES]
                    ),
                }
                for definition in trait.choice_definitions.filter(
                    target_kind="resource", additional_target_kinds=[],
                ).order_by("sort_order", "id")
                if not definition.uses_target_options
            ]
            phase_4_adv_rows.append(
                {
                    "slug": instance_key,
                    "definition_slug": trait.slug,
                    "repeatable": trait.repeatable,
                    "name": trait.name,
                    "min_level": trait.min_level,
                    "max_level": trait.effective_max_level,
                    "points_per_level": trait.points_per_level,
                    "points_display": trait.cost_display(),
                    "points_by_level": list(trait.progression_cost_curve()),
                    "attribute_choice_definitions": attribute_choice_definitions,
                    "attribute_choice_definitions_json": json.dumps(attribute_choice_definitions),
                    "resource_choice_definitions": resource_choice_definitions,
                    "resource_choice_definitions_json": json.dumps(resource_choice_definitions),
                    "has_specification": trait.has_specification,
                    "specification_options": specification_options,
                    "specification_options_json": json.dumps(
                        [
                            {"id": option.id, "name": option.name}
                            for option in specification_options
                        ]
                    ),
                    "specification": phase_4_trait_specs.get(instance_key, {}),
                    "description": description,
                    "value": selected_level,
                    "effective_value": (
                        engine.calc_advantage_cost(
                            instance_key, selected_level,
                        )
                        if selected_level != ""
                        else 0
                    ),
                    **ranks,
                }
            )

    phase_4_attr_rows = []
    for short_name, label in ATTRIBUTE_ORDER:
        limits = phase_1_limits.get(short_name, {"min": 0, "max": 0, "original_max": 0})
        base_value = phase_1_attr_values.get(short_name, limits["min"])
        add_value = phase_4_attr_adds.get(short_name, 0)
        phase_4_attr_rows.append(
            {
                "short_name": short_name,
                "label": label,
                "base_value": base_value,
                "max_value": limits["max"],
                "original_max": limits["original_max"],
                "premium_threshold": (
                    limits["original_max"] - 2
                    if short_name == ATTR_ST
                    and engine.vampire_semantic_flag(VAMPIRE_STRENGTH_OVER_RACE_MAXIMUM)
                    else limits["max"] - 2
                ),
                "value": add_value,
            }
        )
    phase_4_skill_rows = []
    for skill in Skill.objects.order_by("name"):
        if engine.skill_exclusion(skill.slug)["learning"]:
            continue
        description = (skill.description or "").replace("\r\n", "\n").replace("\r", "\n")
        base_entries = phase_2_skill_entries_by_slug.get(skill.slug, [])
        add_entries = phase_4_skill_add_entries_by_slug.get(skill.slug, [])
        if skill.requires_specification:
            row_entries = []
            seen_specs = set()
            for entry in base_entries:
                specification = str(entry.get("specification") or "")
                add_entry = next(
                    (
                        candidate
                        for candidate in add_entries
                        if str(candidate.get("specification") or "") == specification
                    ),
                    {},
                )
                row_entries.append(
                    {
                        "base_level": int(entry.get("level") or 0),
                        "value": int(add_entry.get("add") or 0),
                        "specification": specification,
                    }
                )
                seen_specs.add(specification)
            for entry in add_entries:
                specification = str(entry.get("specification") or "")
                if specification in seen_specs:
                    continue
                row_entries.append(
                    {
                        "base_level": 0,
                        "value": int(entry.get("add") or 0),
                        "specification": specification,
                    }
                )
        else:
            row_entries = [
                {
                    "base_level": phase_2_skill_values.get(skill.slug, 0),
                    "value": phase_4_skill_adds.get(skill.slug, 0),
                    "specification": "",
                }
            ]
        phase_4_skill_rows.append(
            {
                "slug": skill.slug,
                "name": skill.name,
                "base_level": phase_2_skill_values.get(skill.slug, 0),
                "description": description,
                "value": phase_4_skill_adds.get(skill.slug, 0),
                "requires_specification": skill.requires_specification,
                "entries": row_entries,
            }
        )
    phase_4_language_rows = []
    for language in Language.objects.order_by("name"):
        base_payload = phase_2_language_values.get(language.slug, {"level": 0, "write": False, "mother": False})
        base_level = int(base_payload.get("level", 0) or 0)
        added_level = phase_4_lang_adds.get(language.slug, 0)
        phase_4_language_rows.append(
            {
                "slug": language.slug,
                "name": language.name,
                "max_level": language.max_level,
                "base_level": base_level,
                "base_write": bool(base_payload.get("write", False)),
                "base_mother": bool(base_payload.get("mother", False)),
                "write_add": bool(phase_4_lang_write_adds.get(language.slug, False)),
                "value": added_level,
                "current_level": min(
                    language.max_level,
                    base_level + added_level,
                ),
            }
        )
    phase_4_school_rows = []
    vampire_disallowed_school_ids = engine.vampire_disallowed_school_ids()
    schools = School.objects.select_related("type").order_by("name")
    school_charts = {}
    kami_choices = {}
    selected_kami = None
    if draft.current_phase == 4:
        schools = schools.prefetch_related(
            "allowed_divine_entity_types", "druid_cults__aspects",
            "shaman_patrons__aspects",
        )
        selected_kami = engine.phase_4_kami()
        kami_choices = engine.kami_choices
        school_charts, _, kami_charts = _spell_attribute_chart_maps(
            catalog_schools=schools,
            entities=(e for choices in kami_choices.values() for e in choices),
        )
    for school in schools:
        level = phase_4_schools.get(str(school.id), 0)
        if school.id in vampire_disallowed_school_ids and level <= 0:
            continue
        description = (school.description or "").replace("\r\n", "\n")
        chart = school_charts.get(school.pk, "")
        options = []
        for kami in kami_choices.get(school.pk, ()):
            selected = level > 0 and kami == selected_kami
            if selected:
                chart = kami_charts[kami.pk]
            options.append({
                "id": kami.pk,
                "name": kami.name,
                "selected": selected,
                "chart": kami_charts[kami.pk],
                "aspects": ", ".join(sorted(
                    link.aspect.name for link in kami.aspects.all()
                    if link.aspect_id
                )),
            })
        phase_4_school_rows.append(
            {
                "id": school.id,
                "name": school.name,
                "description": description.replace("\r", "\n"),
                "symbol_image_url": _school_symbol_image_url(school),
                "spell_attribute_chart": chart,
                "kami_choices": options,
                "school_chart": school_charts.get(school.pk, ""),
                "value": level,
                "counts_for_vampire_capacity": school.type.slug in {
                    SCHOOL_ARCANE, SCHOOL_COMBAT,
                },
            }
        )
    phase_4_lesson_rows = []
    lessons_queryset = lesson_queryset()
    lesson_context = engine.lesson_requirement_context()
    phase_4_vampire_trait_rows = []
    for trait in VampireTrait.objects.filter(
        is_active=True,
    ).order_by("trait_type", "sort_order", "name"):
        selected = phase_4_vampire["traits"].get(trait.slug, {})
        phase_4_vampire_trait_rows.append(
            {
                "id": trait.id,
                "slug": trait.slug,
                "name": trait.name,
                "trait_type": trait.trait_type,
                "description": trait.description,
                "point_value": 5,
                "selected": bool(selected),
                "grants_strength_extension": trait.semantic_effects.filter(
                    active_flag=True,
                    application_scope__in=("character", "both"),
                    target_domain="rule_flag",
                    target_key=VAMPIRE_STRENGTH_OVER_RACE_MAXIMUM,
                    operator="set_flag",
                ).exists(),
            }
        )
    phase_4_vampire_power_rows = []
    for power in VampirePower.objects.filter(
        is_active=True,
    ).exclude(weakness="").exclude(weakness__isnull=True).order_by("sort_order", "name"):
        selected = phase_4_vampire["powers"].get(power.slug, {})
        phase_4_vampire_power_rows.append(
            {
                "id": power.id,
                "slug": power.slug,
                "name": power.name,
                "description": power.description,
                "weakness": power.weakness,
                "grants_strength_extension": power.semantic_effects.filter(
                    active_flag=True,
                    application_scope__in=("character", "both"),
                    target_domain="rule_flag",
                    target_key=VAMPIRE_STRENGTH_OVER_RACE_MAXIMUM,
                    operator="set_flag",
                ).exists(),
                "selected": bool(selected),
                "without_weakness": bool(selected.get("without_weakness")),
                "cost_with_weakness": 15,
                "cost_without_weakness": 20,
            }
        )
    for lesson in lessons_queryset:
        available = lesson.requirements_satisfied_by(
            None,
            context=lesson_context,
        )
        try:
            costs_display = format_lesson_costs(lesson)
        except LessonRuleError as exc:
            costs_display = f"Ungültige Kosten: {exc}"
        phase_4_lesson_rows.append(
            {
                "id": lesson.id,
                "name": lesson.name,
                "purchase_cost": int(lesson.purchase_cost),
                "description": lesson.description,
                "costs_display": costs_display,
                "requirements_display": format_lesson_requirements(lesson),
                "selected": lesson.id in phase_4_lessons,
                "available": available,
            }
        )
    weapon_master_school = School.objects.filter(name__iexact="Waffenmeister").first()
    phase_4_weapon_mastery_rows = []
    if weapon_master_school is not None:
        required_wm_count = min(
            phase_4_schools.get(str(weapon_master_school.id), 0), 10,
        )
        draft_weapon_masteries = engine.phase_4_weapon_masteries()
        draft_weapon_arcana = engine.phase_4_weapon_mastery_arcana()
        weapon_options = weapon_mastery_weapon_type_definitions()
        rune_options = list(Rune.objects.order_by("name").values("id", "name"))
        for slot_index in range(10):
            mastery_payload = draft_weapon_masteries[slot_index] if slot_index < len(draft_weapon_masteries) else {}
            arcana_payload = draft_weapon_arcana[slot_index] if slot_index < len(draft_weapon_arcana) else {}
            selected_arcana_value = (
                "bonus_capacity"
                if arcana_payload.get("kind") == "bonus_capacity"
                else (
                    f"rune:{arcana_payload.get('rune_id')}"
                    if arcana_payload.get("kind") == "rune" and arcana_payload.get("rune_id")
                    else ""
                )
            )
            phase_4_weapon_mastery_rows.append(
                {
                    "slot": slot_index + 1,
                    "active": slot_index < required_wm_count,
                    "weapon_name": f"wm_mastery_weapon_{slot_index + 1}",
                    "first_name": f"wm_mastery_first_{slot_index + 1}",
                    "selected_weapon_id": mastery_payload.get("weapon_type", ""),
                    "selected_first_bonus_kind": mastery_payload.get("first_bonus_kind", ""),
                    "weapon_options": weapon_options,
                    "arcana_name": f"wm_arcana_{slot_index + 1}",
                    "selected_value": selected_arcana_value,
                    "rune_options": [
                        {
                            **rune,
                            "selected": selected_arcana_value == f"rune:{rune['id']}",
                        }
                        for rune in rune_options
                    ],
                }
            )

    meta = draft.state.get("meta", {})
    edit_creation_basics = (
        request.GET.get("edit_basics") == "1"
        or template_delete_confirmation is not None
    )
    basics_form = CharacterCreateForm(
        initial={
            "name": meta.get("name", ""),
            "race": draft.race_id,
            "gender": meta.get("gender", ""),
            "country_of_origin": meta.get("country_of_origin"),
        }
    )
    country_id = _parse_positive_int(meta.get("country_of_origin"))
    current_country = next(
        (country for country in countries if country.pk == country_id),
        None,
    )
    mother_languages = [
        row["name"] for row in phase_2_language_rows if row["mother"]
    ]
    native_language_display = ", ".join(mother_languages)
    if not native_language_display and current_country:
        native_language = current_country.default_native_language
        native_language_display = native_language.name if native_language else ""

    return render(
        request,
        "charsheet/create_character.html",
        {
            "draft": draft,
            "edit_creation_basics": edit_creation_basics,
            "template_delete_confirmation": template_delete_confirmation,
            "archetypes": load_archetypes() if edit_creation_basics else [],
            "creation_templates": (
                CharacterCreationTemplate.objects.filter(owner=request.user)
                if edit_creation_basics else []
            ),
            "form": basics_form,
            "is_npc": draft.is_npc,
            "npc_tracks_experience": draft.npc_tracks_experience,
            "draft_phase": draft.current_phase,
            "meta": meta,
            "creation_section_label": CREATION_SECTION_LABELS.get(
                draft.current_phase,
                CREATION_SECTION_LABELS[1],
            ),
            "character_type_label": (
                "NPC mit EP"
                if draft.npc_tracks_experience
                else "NPC" if draft.is_npc else "Spielercharakter"
            ),
            "gender_label": dict(Character.Gender.choices).get(
                meta.get("gender"),
                "—",
            ),
            "country_name": current_country.name if current_country else "—",
            "native_language_display": native_language_display or "—",
            "starting_experience_levels": (
                CharacterCreationEngine.STARTING_EXPERIENCE_LEVELS
            ),
            "starting_experience": engine.starting_experience(),
            "phase_1_rows": phase_1_rows,
            "phase_1_spent": engine.sum_phase_1_attribute_costs(),
            "phase_2_skill_rows": phase_2_skill_rows,
            "phase_2_language_rows": phase_2_language_rows,
            "int_languages_enabled": engine.int_languages_enabled,
            "int_language_slots": engine.int_language_slots(),
            "int_languages_used": len(bonus_languages),
            "countries": countries,
            "country_language_config": country_language_config,
            "phase_2_skill_spent": engine.sum_phase_2_skill_cost(),
            "phase_2_language_spent": engine.sum_phase_2_language_cost(),
            "phase_3_rows": phase_3_rows,
            "phase_3_spent": engine.sum_phase_3_disadvantage_cost(),
            "phase_4_adv_rows": phase_4_adv_rows,
            "phase_4_attr_rows": phase_4_attr_rows,
            "phase_4_skill_rows": phase_4_skill_rows,
            "phase_4_language_rows": phase_4_language_rows,
            "phase_4_school_rows": phase_4_school_rows,
            "phase_4_lesson_rows": phase_4_lesson_rows,
            "phase_4_vampire": phase_4_vampire,
            "phase_4_vampire_trait_rows": phase_4_vampire_trait_rows,
            "phase_4_vampire_power_rows": phase_4_vampire_power_rows,
            "phase_4_vampire_entry_count": len(phase_4_vampire_trait_rows) + len(phase_4_vampire_power_rows),
            "phase_4_vampire_cost": engine.vampire_creation_cost(),
            "phase_4_weapon_mastery_rows": phase_4_weapon_mastery_rows,
            "phase_4_weapon_mastery_school": weapon_master_school,
            "phase_4_spent": engine.sum_phase_4_total_cost(),
            "phase_4_budget": engine.calculate_phase_4_budget(),
            "phase_4_base_budget": draft.race.phase_4_points,
            "phase_4_adv_spent": engine.sum_phase_4_advantages_cost(),
            "phase_4_rest_spent": engine.sum_phase_4_rest_cost(),
            "phase_4_rest_budget": engine.calculate_phase_4_rest_budget(),
            "attribute_order": ATTRIBUTE_ORDER,
            "resource_key_choices": RESOURCE_KEY_CHOICES,
            "phase_validity": {
                1: engine.validate_phase_1(),
                2: engine.validate_phase_2(),
                3: engine.validate_phase_3(),
                4: engine.validate_phase_4(),
            },
            "race": draft.race,
        },
    )


def _transfer_response_error(request, error: TransferError, *, character_id=None):
    if _is_partial_request(request):
        return JsonResponse({"ok": False, "error": error.code, "message": error.message}, status=error.status)
    messages.error(request, error.message)
    if character_id:
        return redirect("character_sheet", character_id=character_id)
    return _item_transfer_center_redirect(request)


def _item_transfer_center_redirect(request):
    params = {}
    character_id = request.POST.get("context_character_id")
    if str(character_id or "").isdigit() and Character.objects.filter(
        pk=int(character_id), owner=request.user
    ).exists():
        params["character"] = int(character_id)
    if request.POST.get("embedded") == "1":
        params["embedded"] = "1"
    url = reverse("item_transfer_center")
    return redirect(f"{url}?{urlencode(params)}" if params else url)


@login_required
def character_recipient_search(request):
    query = (request.GET.get("q") or "").strip()
    if len(query) < 2:
        return JsonResponse({"results": []})
    exclude_id = request.GET.get("exclude")
    characters = Character.objects.filter(is_archived=False, name__istartswith=query).select_related("race", "owner")
    if str(exclude_id or "").isdigit():
        characters = characters.exclude(pk=int(exclude_id))
    results = [
        {"id": row.pk, "type": "character", "name": row.name, "race": row.race.name, "username": row.owner.get_username()}
        for row in characters.order_by("name", "owner__username", "id")[:20]
    ]
    sender = None
    if str(exclude_id or "").isdigit():
        sender = Character.objects.filter(pk=int(exclude_id), owner=request.user).first()
    if sender is not None:
        group_query = GameGroup.objects.filter(
            memberships__character=sender,
            memberships__status=GameGroupMembership.Status.ACTIVE,
            is_archived=False,
        ).distinct()
        if not query.casefold().startswith("sl"):
            group_query = group_query.filter(name__icontains=query)
        for group in group_query.order_by("name")[:10]:
            results.append(
                {
                    # Negative ids keep older transfer-dialog JavaScript from
                    # confusing a group with a Character that has the same pk.
                    "id": -group.pk,
                    "type": "gm_group",
                    "name": f"SL @ {group.name}",
                    "race": "Spielleitung",
                    "username": group.name,
                }
            )
    return JsonResponse({"results": results})


@login_required
@require_POST
def create_item_transfer(request, pk=None):
    item = (
        _owned_character_item_or_404(request, pk) if pk is not None else None
    )
    try:
        sender = _owned_character_or_404(
            request,
            int(
                request.POST.get("sender_id") or (item.owner_id if item else 0)
            ),
        )
        selected_item_ids = []
        raw_item_ids = request.POST.getlist("item_ids")
        if request.POST.get("multi_transfer") != "1" and not raw_item_ids:
            raw_item_ids = [item.pk] if item else []
        for raw_item_id in raw_item_ids:
            selected_item_id = int(raw_item_id)
            if selected_item_id not in selected_item_ids:
                selected_item_ids.append(selected_item_id)
        selected_items = [
            {
                "item_id": selected_item_id,
                "quantity": int(
                    request.POST.get(f"quantity_{selected_item_id}")
                    or request.POST.get("quantity")
                    or 1
                ),
            }
            for selected_item_id in selected_item_ids
        ]
        recipient_type = str(request.POST.get("recipient_type") or "character")
        recipient_id = int(request.POST.get("recipient_id") or 0)
        recipient = None
        group = None
        if recipient_type == "gm_group" or recipient_id < 0:
            group = GameGroup.objects.filter(pk=abs(recipient_id)).first()
        else:
            recipient = Character.objects.select_related("owner", "race").filter(pk=recipient_id).first()
            # Compatibility for a transfer dialog loaded from an older browser
            # cache, which knows the selected group id but not recipient_type.
            if recipient is None:
                group = GameGroup.objects.filter(
                    pk=recipient_id,
                    is_archived=False,
                    memberships__character=sender,
                    memberships__status=GameGroupMembership.Status.ACTIVE,
                ).first()
        if group is not None:
            if int(request.POST.get("money") or 0):
                raise TransferError(
                    "gm_edit_money",
                    "Geld kann nicht zur SL-Bearbeitung gesendet werden.",
                )
            if len(selected_items) != 1:
                raise TransferError(
                    "gm_edit_single_item",
                    "Zur SL-Bearbeitung kann nur ein Gegenstand gleichzeitig "
                    "gesendet werden.",
                )
            create_gm_edit_transfer(
                item_id=selected_items[0]["item_id"],
                sender=sender,
                group=group,
                message=request.POST.get("message", ""),
            )
            if _is_partial_request(request):
                return _sheet_partials_response(
                    request, sender, *SHEET_INVENTORY_PARTIAL_KEYS,
                    include_learning_catalog=False,
                )
            messages.success(request, f"Zur Bearbeitung an SL @ {group.name} gesendet.")
            return redirect("character_sheet", character_id=sender.pk)
        if recipient is None:
            raise TransferError("invalid_recipient", "Der ausgewählte Empfänger ist nicht verfügbar.")
        requested_permissions = {
            permission: False
            for permission in ItemPermissionGrant.Permission.values
            if str(request.POST.get(f"permission_{permission}", "")).lower()
            in {"1", "true", "on", "yes"}
        }
        create_item_transfers_service(
            items=selected_items,
            sender=sender,
            recipient=recipient,
            message=request.POST.get("message", ""),
            money=int(request.POST.get("money") or 0),
            permissions=requested_permissions,
            transfer_original_ownership=str(
                request.POST.get("transfer_original_ownership", "")
            ).lower() in {"1", "true", "on", "yes"},
        )
    except (TypeError, ValueError):
        return _transfer_response_error(
            request,
            TransferError("invalid_payload", "Ungültige Übergabedaten."),
            character_id=item.owner_id if item else None,
        )
    except TransferError as error:
        return _transfer_response_error(
            request, error, character_id=item.owner_id if item else None,
        )
    if _is_partial_request(request):
        return _sheet_partials_response(
            request, sender, *SHEET_INVENTORY_PARTIAL_KEYS,
            include_learning_catalog=False,
        )
    messages.success(request, "Übergabe wurde erstellt.")
    return redirect("character_sheet", character_id=sender.pk)


def _owned_transfer_recipient(request, transfer_id):
    transfer = get_object_or_404(ItemTransfer.objects.select_related("recipient"), pk=transfer_id, recipient__owner=request.user)
    return transfer.recipient


def _parse_transfer_ids(request) -> list[int]:
    raw_ids = request.POST.getlist("transfer_ids")
    if not raw_ids:
        payload = _read_json_payload(request)
        payload_ids = payload.get("transfer_ids", [])
        raw_ids = payload_ids if isinstance(payload_ids, list) else []
    transfer_ids: list[int] = []
    seen: set[int] = set()
    for raw_id in raw_ids:
        try:
            transfer_id = int(raw_id)
        except (TypeError, ValueError):
            raise TransferError("invalid_payload", "Ungueltige Uebergabedaten.", status=400)
        if transfer_id <= 0 or transfer_id in seen:
            continue
        seen.add(transfer_id)
        transfer_ids.append(transfer_id)
    if not transfer_ids:
        raise TransferError("empty_selection", "Bitte waehle mindestens eine Uebergabe aus.", status=400)
    return transfer_ids


def _owned_bulk_transfer_recipient(request, transfer_ids: list[int]) -> Character:
    owned_rows = list(
        ItemTransfer.objects.filter(pk__in=transfer_ids, recipient__owner=request.user)
        .values_list("pk", "recipient_id")
    )
    if len(owned_rows) != len(transfer_ids):
        raise TransferError("not_recipient", "Nur der Empfaenger kann diese Uebergabe annehmen.", status=403)
    recipient_ids = {recipient_id for _transfer_id, recipient_id in owned_rows}
    if len(recipient_ids) != 1:
        raise TransferError(
            "mixed_recipients",
            "Bitte nimm nur Uebergaben fuer denselben Charakter zusammen an.",
            status=400,
        )
    return get_object_or_404(
        Character.objects.select_related("owner"),
        pk=next(iter(recipient_ids)),
        owner=request.user,
    )


@login_required
@require_POST
def accept_item_transfer_view(request, transfer_id):
    recipient = _owned_transfer_recipient(request, transfer_id)
    try:
        transfers = [accept_item_transfer(transfer_id=transfer_id, recipient=recipient)]
    except TransferError as error:
        return _transfer_response_error(request, error)
    if _is_partial_request(request):
        return _accepted_transfer_partials_response(request, recipient, transfers)
    messages.success(request, "Gegenstand angenommen.")
    return _item_transfer_center_redirect(request)


@login_required
@require_POST
def accept_item_transfers_view(request):
    try:
        transfer_ids = _parse_transfer_ids(request)
        recipient = _owned_bulk_transfer_recipient(request, transfer_ids)
        transfers = accept_item_transfers(transfer_ids=transfer_ids, recipient=recipient)
    except TransferError as error:
        return _transfer_response_error(request, error)
    if _is_partial_request(request):
        return _accepted_transfer_partials_response(request, recipient, transfers)
    messages.success(request, f"{len(transfers)} Gegenstaende angenommen.")
    return _item_transfer_center_redirect(request)


@login_required
@require_POST
def decline_item_transfer_view(request, transfer_id):
    recipient = _owned_transfer_recipient(request, transfer_id)
    try:
        decline_item_transfer(transfer_id=transfer_id, recipient=recipient)
    except TransferError as error:
        return _transfer_response_error(request, error)
    if _is_partial_request(request):
        return _sheet_partials_response(
            request, recipient, "left_tools", include_learning_catalog=False,
        )
    messages.info(request, "Übergabe abgelehnt.")
    return _item_transfer_center_redirect(request)


@login_required
@require_POST
def recall_item_transfer_view(request, transfer_id):
    transfer = get_object_or_404(
        ItemTransfer.objects.select_related("sender"),
        pk=transfer_id,
        sender__owner=request.user,
    )
    return_to_character = str(request.POST.get("return_character_id") or "") == str(transfer.sender_id)
    try:
        recall_item_transfer(transfer_id=transfer_id, sender=transfer.sender)
    except TransferError as error:
        return _transfer_response_error(
            request,
            error,
            character_id=transfer.sender_id if return_to_character else None,
        )
    if _is_partial_request(request) and return_to_character:
        return _sheet_partials_response(
            request, transfer.sender, *SHEET_INVENTORY_PARTIAL_KEYS,
            include_learning_catalog=False,
        )
    messages.success(request, "Übergabe zurückgezogen.")
    if return_to_character:
        return redirect("character_sheet", character_id=transfer.sender_id)
    return _item_transfer_center_redirect(request)


@login_required
@require_POST
def return_item_to_original_owner(request, pk):
    item = _owned_character_item_or_404(request, pk)
    holder = item.owner
    try:
        return_to_original_owner(item_id=pk, holder=holder)
    except TransferError as error:
        return _transfer_response_error(request, error, character_id=holder.pk)
    messages.success(request, "Gegenstand wurde direkt zurückgegeben.")
    return redirect("character_sheet", character_id=holder.pk)


@login_required
@require_POST
def enforce_item_ownership(request, pk):
    original_owner = get_object_or_404(Character, pk=int(request.POST.get("original_owner_id") or 0), owner=request.user)
    return_to_character = str(request.POST.get("return_character_id") or "") == str(original_owner.pk)
    try:
        enforce_original_ownership(item_id=pk, original_owner=original_owner)
    except TransferError as error:
        return _transfer_response_error(request, error, character_id=original_owner.pk if return_to_character else None)
    messages.success(request, "Zwangsvollstreckung durchgeführt.")
    if return_to_character:
        return redirect("character_sheet", character_id=original_owner.pk)
    return _item_transfer_center_redirect(request)


@login_required
@require_POST
def update_item_permission(request, pk):
    original_owner = get_object_or_404(Character, pk=int(request.POST.get("original_owner_id") or 0), owner=request.user)
    return_to_character = str(request.POST.get("return_character_id") or "") == str(original_owner.pk)
    try:
        set_item_permission(
            item_id=pk,
            original_owner=original_owner,
            permission=request.POST.get("permission", ""),
            enabled=str(request.POST.get("enabled", "0")).lower() in {"1", "true", "on", "yes"},
            irrevocable=str(request.POST.get("irrevocable", "0")).lower() in {"1", "true", "on", "yes"},
        )
    except TransferError as error:
        return _transfer_response_error(request, error, character_id=original_owner.pk if return_to_character else None)
    if _is_partial_request(request):
        return JsonResponse({
            "ok": True,
            "enabled": str(request.POST.get("enabled", "0")).lower() in {"1", "true", "on", "yes"},
        })
    if _is_partial_request(request):
        return JsonResponse({
            "ok": True,
            "enabled": str(request.POST.get("enabled", "0")).lower() in {"1", "true", "on", "yes"},
        })
    messages.success(request, "Itemrecht aktualisiert.")
    if return_to_character:
        return redirect("character_sheet", character_id=original_owner.pk)
    return _item_transfer_center_redirect(request)


@login_required
def item_transfer_center(request):
    expire_due_transfers()
    selected_character = None
    character_id = request.GET.get("character")
    if character_id not in (None, ""):
        selected_character = get_object_or_404(
            Character.objects.select_related("owner"),
            pk=character_id,
            owner=request.user,
        )
    incoming_query = ItemTransfer.objects.filter(
        recipient__owner=request.user, status=ItemTransfer.Status.PENDING
    )
    if selected_character is not None:
        incoming_query = incoming_query.filter(recipient=selected_character)
    incoming = list(
        incoming_query
        .select_related("item__item", "sender__owner", "recipient")
        .order_by("expires_at")
    )
    characters = list(
        Character.objects.filter(owner=request.user, is_archived=False)
        .select_related("owner").order_by("name", "pk")
    )
    sender_id = request.GET.get("sender")
    sender = selected_character or (characters[0] if characters else None)
    if sender_id:
        sender = get_object_or_404(
            Character, pk=sender_id, owner=request.user, is_archived=False,
        )
    outgoing = ItemTransfer.objects.filter(sender__owner=request.user)
    if selected_character is not None:
        outgoing = outgoing.filter(sender=selected_character)
    context = build_inventory_partial_context(sender) if sender else {}
    context.update({
        "incoming": incoming,
        "outgoing": outgoing.select_related("recipient", "recipient_group")
        .order_by("-created_at", "-pk"),
        "selected_character": selected_character,
        "sender_character": sender,
        "sender_characters": characters,
        "embedded": request.GET.get("embedded") == "1",
    })
    return render(
        request,
        "charsheet/item_transfer_center.html",
        context,
    )


ITEM_SEMANTIC_EFFECT_COPY_FIELDS = (
    "sort_order",
    "target_domain",
    "target_key",
    "operator",
    "mode",
    "value",
    "scale_source",
    "scale_divisor",
    "value_min",
    "value_max",
    "formula",
    "scaling",
    "stack_behavior",
    "condition_set",
    "active_flag",
    "toggleable",
    "toggle_state_inverted",
    "round_up",
    "round_down",
    "counter_enabled",
    "counter_value",
    "counter_min",
    "counter_max",
    "display_group",
    "display_group_append",
    "priority",
    "notes",
    "rules_text",
    "visibility",
    "hidden",
    "sheet_relevant",
)


def _ensure_character_item_effect_copies(
    character_item: CharacterItem,
    *,
    base_effect_ids: set[int] | None = None,
) -> dict[int, CharacterItemSemanticEffect]:
    """Create requested per-instance copies for base item effects so toggles never mutate master data."""
    existing_by_base_id: dict[int, CharacterItemSemanticEffect] = {}
    existing_query = CharacterItemSemanticEffect.objects.select_for_update().filter(character_item=character_item)
    if base_effect_ids is not None:
        existing_query = existing_query.filter(metadata__base_item_effect_id__in=list(base_effect_ids))
    for effect in existing_query:
        base_id = dict(effect.metadata or {}).get("base_item_effect_id")
        try:
            base_id = int(base_id)
        except (TypeError, ValueError):
            continue
        if base_effect_ids is not None and base_id not in base_effect_ids:
            continue
        existing_by_base_id[base_id] = effect

    base_effect_query = ItemSemanticEffect.objects.filter(item=character_item.item)
    if base_effect_ids is not None:
        base_effect_query = base_effect_query.filter(id__in=list(base_effect_ids))
    for base_effect in base_effect_query.order_by("sort_order", "id"):
        if int(base_effect.id) in existing_by_base_id:
            continue
        values = {field_name: getattr(base_effect, field_name) for field_name in ITEM_SEMANTIC_EFFECT_COPY_FIELDS}
        metadata = dict(base_effect.metadata or {})
        metadata["base_item_effect_id"] = int(base_effect.id)
        effect = CharacterItemSemanticEffect(character_item=character_item, **values, metadata=metadata)
        effect.full_clean()
        effect.save()
        effect.condition_races.set(base_effect.condition_races.all())
        effect.condition_schools.set(base_effect.condition_schools.all())
        effect.target_schools.set(base_effect.target_schools.all())
        effect.target_aspects.set(base_effect.target_aspects.all())
        existing_by_base_id[int(base_effect.id)] = effect
    return existing_by_base_id


def _character_item_effects_for_request(
    character_item: CharacterItem,
    *,
    source_type: str,
    effect_ids: list[int],
    create_item_copies: bool = False,
    lock_effects: bool = False,
) -> list[CharacterItemSemanticEffect | ItemSemanticEffect]:
    """Return the concrete effects addressed by an item-card effect request."""
    if source_type == "item":
        requested_base_effect_ids = set(effect_ids)
        if create_item_copies:
            copies_by_base_id = _ensure_character_item_effect_copies(
                character_item,
                base_effect_ids=requested_base_effect_ids,
            )
            return [
                effect
                for base_id, effect in copies_by_base_id.items()
                if base_id in requested_base_effect_ids and effect.toggleable
            ]
        instance_query = CharacterItemSemanticEffect.objects
        if lock_effects:
            instance_query = instance_query.select_for_update()
        instance_effects = list(
            instance_query
            .filter(
                character_item=character_item,
                metadata__base_item_effect_id__in=list(requested_base_effect_ids),
                toggleable=True,
            )
            .order_by("sort_order", "id")
        )
        found_base_ids = {
            int(dict(effect.metadata or {}).get("base_item_effect_id"))
            for effect in instance_effects
            if str(dict(effect.metadata or {}).get("base_item_effect_id") or "").isdigit()
        }
        missing_base_ids = requested_base_effect_ids - found_base_ids
        if not missing_base_ids:
            return instance_effects
        base_effects = list(
            ItemSemanticEffect.objects
            .filter(item=character_item.item, id__in=list(missing_base_ids), toggleable=True)
            .order_by("sort_order", "id")
        )
        return [*instance_effects, *base_effects]
    effect_query = CharacterItemSemanticEffect.objects
    if lock_effects:
        effect_query = effect_query.select_for_update()
    return list(
        effect_query
        .filter(character_item=character_item, id__in=effect_ids, toggleable=True)
        .order_by("sort_order", "id")
    )


@login_required
@require_POST
@transaction.atomic
def adjust_character_item_effect_counter(request, pk):
    """Adjust a per-item reminder counter without changing its modifier."""
    ci = _owned_character_item_or_404(request, pk)
    ci = CharacterItem.objects.select_for_update().get(pk=ci.pk)
    source = str(request.POST.get("source_type") or "")
    raw_ids = str(request.POST.get("effect_ids") or "").split(",")
    if (source not in {"item", "character_item"}
            or not all(value.isdigit() for value in raw_ids)
            or request.POST.get("delta") not in {"-1", "1"}):
        return JsonResponse(
            {"ok": False, "error": "invalid_counter"}, status=400,
        )
    ids = {int(value) for value in raw_ids}
    if source == "item":
        valid_ids = set(ItemSemanticEffect.objects.filter(
            item_id=ci.item_id, pk__in=ids, counter_enabled=True,
        ).values_list("pk", flat=True))
        if valid_ids != ids:
            return JsonResponse({"ok": False}, status=404)
        copies = _ensure_character_item_effect_copies(ci, base_effect_ids=ids)
        effects = [copies[effect_id] for effect_id in sorted(ids)]
    else:
        effects = list(CharacterItemSemanticEffect.objects.select_for_update()
                       .filter(character_item=ci, pk__in=ids))
        if len(effects) != len(ids):
            return JsonResponse({"ok": False}, status=404)
    if not all(effect.counter_enabled for effect in effects):
        return JsonResponse({"ok": False}, status=404)
    delta = int(request.POST["delta"])
    for effect in effects:
        effect.counter_value = effect.bounded_counter_value(
            effect.bounded_counter_value() + delta,
        )
        effect.save(update_fields=["counter_value"])
    return JsonResponse({
        "ok": True,
        "value": effects[0].counter_value,
    })


@login_required
@require_POST
@transaction.atomic
def toggle_character_item_semantic_effects(request, pk):
    """Toggle one or more toggleable semantic effects on a concrete owned item."""
    ci = _owned_character_item_or_404(request, pk)
    ci = (
        CharacterItem.objects.select_for_update(of=("self",))
        .select_related("item", "owner", "original_owner_character")
        .get(pk=ci.pk)
    )
    source_type = str(request.POST.get("source_type") or "").strip()
    raw_ids = str(request.POST.get("effect_ids") or "")
    effect_ids = [
        int(value)
        for value in raw_ids.split(",")
        if value.strip().isdigit()
    ]
    active = str(request.POST.get("active") or "").lower() in {"1", "true", "on", "yes"}
    if source_type not in {"item", "character_item"} or not effect_ids:
        return JsonResponse({"ok": False, "error": "invalid_effect"}, status=400)

    effects = _character_item_effects_for_request(
        ci,
        source_type=source_type,
        effect_ids=effect_ids,
        create_item_copies=source_type == "item",
        lock_effects=True,
    )
    if not effects:
        return JsonResponse({"ok": False, "error": "effect_not_toggleable"}, status=404)

    for effect in effects:
        effect.active_flag = active
        effect.save(update_fields=["active_flag"])

    if _is_partial_request(request):
        partial_keys = _item_semantic_effect_toggle_partial_keys(effects)
        context = _build_item_semantic_effect_partial_context_for_request(request, ci.owner, partial_keys)
        payload = {
            "ok": True,
            "partials": _render_sheet_partials(request, context, partial_keys),
            "openItemTransferCount": context.get("open_item_transfer_count", 0),
            "semanticEffectToggles": [
                {
                    "id": int(effect.id),
                    "sourceType": "character_item",
                    "baseItemEffectId": dict(effect.metadata or {}).get("base_item_effect_id"),
                    "active": bool(effect.active_flag),
                    "displayActive": (
                        not bool(effect.active_flag)
                        if bool(effect.toggle_state_inverted)
                        else bool(effect.active_flag)
                    ),
                }
                for effect in effects
            ],
        }
        if _effects_affect_body_armor(effects):
            payload["bodyArmor"] = _body_armor_payload(ci.owner)
        return JsonResponse(payload)
    return redirect("character_sheet", character_id=ci.owner_id)


@login_required
@require_POST
def character_item_semantic_effect_partials(request, pk):
    """Render the sheet fragments affected by one or more item-card semantic effects."""
    ci = _owned_character_item_or_404(request, pk)
    ci = (
        CharacterItem.objects
        .select_related("item", "owner", "original_owner_character")
        .get(pk=ci.pk)
    )
    source_type = str(request.POST.get("source_type") or "").strip()
    raw_ids = str(request.POST.get("effect_ids") or "")
    effect_ids = [
        int(value)
        for value in raw_ids.split(",")
        if value.strip().isdigit()
    ]
    if source_type not in {"item", "character_item"} or not effect_ids:
        return JsonResponse({"ok": False, "error": "invalid_effect"}, status=400)

    effects = _character_item_effects_for_request(
        ci,
        source_type=source_type,
        effect_ids=effect_ids,
    )
    if not effects:
        return JsonResponse({"ok": False, "error": "effect_not_toggleable"}, status=404)

    partial_keys = _item_semantic_effect_toggle_partial_keys(effects)
    context = _build_item_semantic_effect_partial_context_for_request(request, ci.owner, partial_keys)
    payload = {
        "ok": True,
        "partials": _render_sheet_partials(request, context, partial_keys),
        "openItemTransferCount": context.get("open_item_transfer_count", 0),
    }
    if _effects_affect_body_armor(effects):
        payload["bodyArmor"] = _body_armor_payload(ci.owner)
    return JsonResponse(payload)


@login_required
@require_POST
@transaction.atomic
def toggle_equip(request, pk):
    """Toggle equipped state for one equippable inventory entry."""
    ci = _owned_character_item_or_404(request, pk)
    ci = CharacterItem.objects.select_for_update(of=("self",)).select_related("item", "owner", "original_owner_character").get(pk=ci.pk)
    if item_is_pending(ci):
        return _transfer_response_error(request, TransferError(
            "item_pending", "Unterwegs befindliche Items können nicht ausgerüstet werden.",
            status=409
            ), character_id=ci.owner_id)

    if not ci.effective_item_type.is_equippable and not ci.equipped:
        return redirect("character_sheet", character_id=ci.owner_id)

    if ItemEngine(ci).get_structure_status() == "destroyed":
        return JsonResponse(
            {"ok": False, "error": "Der Gegenstand ist zerstört."},
            status=409,
        )

    if ci.equip_locked:
        if not ci.equipped:
            ci.equipped = True
            ci.stored = False
            ci.save(update_fields=["equipped", "stored"])
    else:
        ci.equipped = not ci.equipped
        update_fields = ["equipped"]
        if ci.equipped and ci.stored:
            ci.stored = False
            update_fields.append("stored")
        ci.save(update_fields=update_fields)
    if _is_partial_request(request):
        return _equipment_action_partials_response(
            request,
            ci.owner,
            _equipment_action_partial_keys(ci),
            include_body_armor=(
                ci.effective_item_type.is_armor
                or ci.effective_item_type.is_shield
                or getattr(ci.item, "armorstats", None) is not None
            ),
        )

    return redirect("character_sheet", character_id=ci.owner_id)


@login_required
@require_POST
@transaction.atomic
def change_item_structure_damage(request, pk):
    """Record resolved structure damage or repair on a single owned item."""
    ci = _owned_character_item_or_404(request, pk)
    ci = get_object_or_404(
        CharacterItem.objects.select_for_update(of=("self",)).select_related(
            "item", "owner", "quality", "item__default_quality",
        ),
        pk=ci.pk, owner__owner=request.user,
    )
    if item_is_pending(ci):
        return JsonResponse(
            {"ok": False, "error": "Der Gegenstand ist unterwegs."},
            status=409,
        )
    item_engine = ItemEngine(ci)
    if not item_engine.can_manage_structure_damage():
        return JsonResponse(
            {"ok": False, "error": "Kein einzelner Gegenstand mit Struktur."},
            status=400,
        )
    action = request.POST.get("action")
    raw_amount = str(request.POST.get("amount", ""))
    if (
        action not in {"damage", "repair"} or len(raw_amount) > 10
        or not raw_amount.isascii() or not raw_amount.isdigit()
    ):
        return JsonResponse(
            {"ok": False,
             "error": "Bitte eine positive ganze Zahl eingeben."},
            status=400,
        )
    amount = int(raw_amount)
    maximum = item_engine.get_structure_points()
    current_damage = min(ci.structure_damage, maximum)
    damage = (
        min(current_damage + amount, maximum) if action == "damage"
        else max(current_damage - amount, 0)
    )
    if not 1 <= amount <= 2147483647:
        return JsonResponse(
            {"ok": False, "error": "Ungültiger Schadenswert."}, status=400,
        )
    ci.structure_damage = damage
    ci.save(update_fields=["structure_damage"])
    if _is_partial_request(request):
        return _equipment_action_partials_response(
            request, ci.owner, _equipment_action_partial_keys(ci),
            include_body_armor=True,
        )
    return redirect("character_sheet", character_id=ci.owner_id)


@login_required
@require_POST
@transaction.atomic
def set_item_storage(request, pk):
    """Persist whether one inventory item is carried or stored."""
    ci = _owned_character_item_or_404(request, pk)
    ci = CharacterItem.objects.select_for_update(of=("self",)).select_related("item", "owner", "original_owner_character").get(pk=ci.pk)
    if item_is_pending(ci):
        return _transfer_response_error(request, TransferError(
            "item_pending", "Unterwegs befindliche Items können nicht bewegt werden.",
            status=409
            ), character_id=ci.owner_id)
    if ci.equipped or ci.equip_locked:
        return redirect("character_sheet", character_id=ci.owner_id)

    if request.POST.get("inventory_container"):
        from charsheet.own_inventory import move_to_inventory

        try:
            move_to_inventory(ci, int(request.POST["inventory_container"]))
        except (ValueError, ValidationError) as error:
            return JsonResponse({"ok": False, "error": str(error)}, status=400)
        if _is_partial_request(request):
            return _inventory_panel_response(request, ci.owner)
        return redirect("character_sheet", character_id=ci.owner_id)

    ci.inventory_container = None
    ci.stored = str(request.POST.get("stored", "0")).lower() in {"1", "true", "on", "yes"}
    ci.save(update_fields=["stored", "inventory_container"])
    if _is_partial_request(request):
        return _inventory_panel_response(request, ci.owner)

    return redirect("character_sheet", character_id=ci.owner_id)


@login_required
@require_POST
@transaction.atomic
@login_required
@require_POST
@transaction.atomic
def consume_item(request, pk):
    """Consume one inventory item and apply immediate effects."""
    ci = _owned_character_item_or_404(request, pk)

    ci = (
        CharacterItem.objects
        .select_for_update(of=("self",))
        .select_related(
            "item",
            "owner",
            "original_owner_character",
        )
        .get(pk=ci.pk)
    )

    owner_id = ci.owner_id

    if item_is_pending(ci):
        return _transfer_response_error(
            request,
            TransferError(
                "item_pending",
                "Unterwegs befindliche Items können nicht verbraucht werden.",
                status=409,
            ),
            character_id=owner_id,
        )

    if (
        not ci.item.stackable
        or not ci.effective_item_type.is_consumable
    ):
        return redirect(
            "character_sheet",
            character_id=owner_id,
        )

    is_final_unit = ci.amount <= 1

    # Important: validate permission BEFORE applying the effect.
    if (
        is_final_unit
        and not has_item_permission(
            ci,
            ItemPermissionGrant.Permission.CONSUME_FINAL,
        )
    ):
        return _transfer_response_error(
            request,
            TransferError(
                "consume_permission_required",
                (
                    "Für die letzte Einheit fehlt die "
                    "Freigabe des Ursprungsbesitzers."
                ),
                status=403,
            ),
            character_id=owner_id,
        )

    rolls = consumable_rolls(ci.item)
    if request.POST.get("prepare") == "1" or (
        rolls and not any(roll["key"] in request.POST for roll in rolls)
    ):
        return JsonResponse({
            "ok": True,
            "resolutionRequired": bool(rolls),
            "rolls": rolls,
            "itemName": ci.item.name,
        })

    character = Character.objects.select_for_update().get(
        pk=owner_id
    )

    try:
        result = apply_consumable_effects(
            character, ci.item, request.POST,
        )
    except ValidationError as exc:
        return JsonResponse(
            {"ok": False, "error": " ".join(exc.messages)},
            status=400,
        )

    if is_final_unit:
        record_item_destruction(
            ci,
            ci.owner,
            "consume_final",
        )
        ci.delete()
    else:
        ci.amount -= 1
        ci.save(update_fields=["amount"])

    if _is_partial_request(request):
        partial_keys = ["inventory_panel"]

        if (
            result["healed_lp"]
            or result["restored_kp"]
        ):
            partial_keys.append("damage_panel")

        if partial_keys == ["inventory_panel"]:
            return _inventory_panel_response(request, character)

        context = _build_item_semantic_effect_partial_context_for_request(
            request,
            character,
            partial_keys,
        )
        return JsonResponse(
            {
                "ok": True,
                "partials": _render_sheet_partials(request, context, partial_keys),
                "openItemTransferCount": context.get("open_item_transfer_count", 0),
            }
        )

    return redirect(
        "character_sheet",
        character_id=owner_id,
    )


@login_required
@require_POST
@transaction.atomic
def remove_item(request, pk):
    """Remove one unit or full stack from inventory, then redirect back to sheet."""
    ci = _owned_character_item_or_404(request, pk)
    ci = CharacterItem.objects.select_for_update(of=("self",)).select_related("item", "owner", "original_owner_character").get(pk=ci.pk)

    owner_id = ci.owner_id
    was_equipped = bool(ci.equipped)
    partial_keys = _equipment_action_partial_keys(ci)
    if not was_equipped:
        partial_keys = tuple(
            key for key in partial_keys if key in {"inventory_panel", "fame_panel"}
        )
    if item_is_pending(ci):
        return _transfer_response_error(request, TransferError(
            "item_pending", "Unterwegs befindliche Items können nicht entfernt werden.", status=409
            ), character_id=owner_id)
    if not has_item_permission(ci, ItemPermissionGrant.Permission.DESTROY):
        return _transfer_response_error(request, TransferError(
            "destroy_permission_required", "Für diese Aktion fehlt die Zerstörungsfreigabe des Ursprungsbesitzers.", status=403
            ), character_id=owner_id)
    remove_all = str(request.POST.get("all", "0")).lower() in {"1", "true", "on", "yes"}
    if remove_all:
        record_item_destruction(ci, ci.owner, "remove")
        ci.delete()
    elif ci.item.stackable and ci.amount > 1:
        ci.amount -= 1
        ci.save(update_fields=["amount"])
    else:
        record_item_destruction(ci, ci.owner, "remove")
        ci.delete()
    if _is_partial_request(request):
        character = _owned_character_or_404(request, owner_id)
        if not was_equipped and "fame_panel" not in partial_keys:
            return _inventory_panel_response(request, character)
        return _equipment_action_partials_response(
            request,
            character,
            partial_keys,
        )

    return redirect("character_sheet", character_id=owner_id)


@login_required
@require_POST
def adjust_current_damage(request, character_id: int):
    """Adjust stun or lethal damage and return the updated combined wound state."""
    character = _owned_character_or_404(request, character_id)
    action = request.POST.get("action")
    damage_type = request.POST.get("damage_type")
    try:
        amount = max(1, int(request.POST.get("amount", "1")))
    except (TypeError, ValueError):
        amount = 1

    engine = character.engine
    thresholds = engine.wound_thresholds()
    damage_max = max(1, max(thresholds.keys(), default=0))
    if damage_type in {"B", "G", "T", "S"} and action in {"damage", "heal"}:
        character.adjust_damage(
            damage_type="T" if damage_type == "S" else damage_type,
            action=action,
            amount=amount,
            stun_max=damage_max,
            aggravated=damage_type == "S" or request.POST.get("aggravated") == "1",
        )
        character.save(update_fields=["current_stun_damage", "current_lethal_damage", "current_aggravated_damage"])
        from .engine.vampire_engine import VampireRules

        if VampireRules(character).is_vampire():
            VampireRules(character).evaluate_life_state()

    if _is_partial_request(request):
        engine = character.get_engine(refresh=True)
        current_stage, _raw_penalty = engine.current_wound_stage()
        is_penalty_ignored = engine.is_wound_penalty_ignored()
        can_act_while_out_of_action = engine.can_act_while_out_of_action()
        effective_penalty = engine.current_wound_penalty()
        partials = []
        if request.POST.get("partials") != "0":
            context = _build_sheet_context_for_request(request, character)
            partials = _render_sheet_partials(request, context, SHEET_MAIN_PARTIAL_KEYS)
        return JsonResponse(
            {
                "ok": True,
                "current_stun_damage": character.current_stun_damage,
                "current_lethal_damage": character.current_lethal_damage,
                "current_aggravated_damage": character.current_aggravated_damage,
                "current_damage": character.current_damage,
                "current_damage_max": damage_max,
                "current_wound_stage": current_stage,
                "current_wound_penalty": format_modifier(effective_penalty),
                "is_wound_penalty_ignored": is_penalty_ignored,
                "can_act_while_out_of_action": can_act_while_out_of_action,
                "partials": partials,
            }
        )

    return redirect("character_sheet", character_id=character_id)


@login_required
@require_POST
def update_carry_load_state(request, character_id: int):
    """Persist whether carried weight currently affects this character."""
    character = _owned_character_or_404(request, character_id)
    try:
        payload = json.loads(request.body or b"{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        payload = {}
    character.carry_load_enabled = bool(payload.get("enabled", False))
    character.save(update_fields=["carry_load_enabled"])
    return JsonResponse({"ok": True, "enabled": character.carry_load_enabled})


@transaction.atomic
def _adjust_npc_card_resource(request, card, action, amount):
    """Apply card deltas to the linked character, never to the card copy."""
    from .engine.vampire_engine import VampireRules

    npc = get_object_or_404(
        Character.objects.select_for_update(),
        pk=card.npc_id, owner=request.user, is_npc=True,
        npc_cards__pk=card.pk, npc_cards__active=True,
    )
    engine = npc.get_engine(
        runtime_attribute_adjustments=_temporary_attribute_adjustments(
            request, npc.pk,
        ),
    )
    vampire = VampireRules(npc)
    if action in {"kp_spend", "kp_restore"}:
        maximum = max(0, engine.calculate_arcane_power())
        if vampire.is_vampire() or maximum == float("inf"):
            return JsonResponse({"ok": False}, status=400)
        current = npc.current_arcane_power
        current = maximum if current is None else min(maximum, max(0, current))
        delta = amount if action == "kp_restore" else -amount
        npc.current_arcane_power = min(maximum, max(0, current + delta))
        npc.save(update_fields=["current_arcane_power"])
    elif action in {"damage", "heal"}:
        if action == "heal":
            npc.heal_life_points(amount)
        else:
            npc.adjust_damage(
                damage_type="B", action=action, amount=amount,
                stun_max=max(1, max(engine.wound_thresholds(), default=0)),
            )
        npc.save(update_fields=[
            "current_stun_damage", "current_lethal_damage",
        ])
        if vampire.is_vampire():
            vampire.evaluate_life_state()
    else:
        return JsonResponse({"ok": False}, status=400)

    if not _is_partial_request(request):
        return redirect("character_sheet", character_id=card.owner_id)
    return JsonResponse({
        "ok": True, "npcId": npc.pk,
        "current_damage": npc.current_damage,
        "current_kp": npc.current_arcane_power,
    })


@login_required
@require_POST
def adjust_creature_damage(request, pk: int):
    """Adjust damage or current KP on one owned creature instance."""
    character_creature = _owned_character_creature_or_404(request, pk)
    action = request.POST.get("action")
    try:
        amount = max(1, int(request.POST.get("amount", "1")))
    except (TypeError, ValueError):
        amount = 1

    if character_creature.npc_id:
        return _adjust_npc_card_resource(
            request, character_creature, action, amount,
        )

    if action in {"kp_spend", "kp_restore"}:
        engine = CreatureEngine(character_creature)
        from .engine.vampire_engine import VampireRules

        if (
            not engine.creature.has_kp
            or VampireRules(character_creature).is_vampire()
        ):
            return JsonResponse({"ok": False}, status=400)
        maximum = max(0, int(engine.kp() or 0))
        current = character_creature.current_kp
        current = (
            maximum if current is None else max(0, min(maximum, current))
        )
        delta = -amount if action == "kp_spend" else amount
        character_creature.current_kp = max(0, min(maximum, current + delta))
        character_creature.save(update_fields=["current_kp"])
        if _is_partial_request(request):
            payload = _render_creature_training_payload(
                request, character_creature, include_training=False,
            )
            payload["current_kp"] = character_creature.current_kp
            return JsonResponse(payload)
        return redirect(
            "character_sheet", character_id=character_creature.owner_id,
        )

    aggravated = request.POST.get("aggravated") == "1"
    if action == "damage":
        character_creature.current_damage += amount
        if aggravated:
            character_creature.current_aggravated_damage += amount
    elif action == "heal":
        if aggravated:
            healed = min(amount, int(character_creature.current_aggravated_damage or 0))
            character_creature.current_aggravated_damage -= healed
        else:
            healed = min(
                amount,
                max(
                    0,
                    int(character_creature.current_damage or 0)
                    - int(character_creature.current_aggravated_damage or 0),
                ),
            )
        character_creature.current_damage = max(0, character_creature.current_damage - healed)

    character_creature.save(update_fields=["current_damage", "current_aggravated_damage"])
    from .engine.vampire_engine import VampireRules

    if VampireRules(character_creature).is_vampire():
        VampireRules(character_creature).evaluate_life_state()

    if _is_partial_request(request):
        payload = _render_creature_training_payload(
            request, character_creature, include_training=False,
        )
        payload["current_damage"] = character_creature.current_damage
        payload["current_aggravated_damage"] = character_creature.current_aggravated_damage
        return JsonResponse(payload)

    next_url = str(request.POST.get("next") or "").strip()
    if next_url.startswith("/"):
        return redirect(next_url)
    return redirect(f"/debug/card/?instance={character_creature.pk}")


@login_required
@require_POST
def choose_technique_creature(request, character_id: int, binding_id: int):
    """Materialize the one character-owned creature chosen by a creature source binding."""
    character = _owned_character_or_404(request, character_id)
    binding = get_object_or_404(
        CreatureSourceBinding.objects.select_related(
            "item_trigger", "technique_trigger", "trait_trigger",
            "creature", "quality",
        ),
        pk=binding_id,
        active=True,
        selection_mode=CreatureSourceBinding.SelectionMode.CHARACTER_CHOICE,
    )
    source_item = None
    source_technique = None
    source_quality = binding.quality
    if binding.trigger_type == CreatureSourceBinding.TriggerType.ITEM:
        source_item = get_object_or_404(
            CharacterItem.objects.select_related("quality"),
            pk=request.POST.get("source_character_item_id"),
            owner=character,
            item_id=binding.item_trigger_id,
            amount__gt=0,
            stored=False,
        )
        source_quality = source_item.quality
    if binding.trigger_type == CreatureSourceBinding.TriggerType.TRAIT:
        engine = character.get_engine(refresh=True)
        if (
            not binding.trait_trigger_id
            or engine.effective_trait_level(binding.trait_trigger) <= 0
        ):
            messages.error(request, "Diese Kreaturenwahl ist nicht verfügbar.")
            return redirect("character_sheet", character_id=character.pk)
    if binding.trigger_type == CreatureSourceBinding.TriggerType.TECHNIQUE:
        technique_state = character.get_engine(refresh=True).technique_state(
            binding.technique_trigger
        )
        if not technique_state["learned"] or not technique_state["available"]:
            messages.error(request, "Diese Kreaturenwahl ist für den Charakter derzeit nicht verfügbar.")
            return redirect("character_sheet", character_id=character.pk)
        source_technique = CharacterTechnique.objects.filter(
            character=character,
            technique_id=binding.technique_trigger_id,
        ).first()
    mode = str(request.POST.get("mode") or "template")
    is_kraftbestie = str(request.POST.get("is_kraftbestie") or "").lower() in {
        "1",
        "true",
        "on",
        "yes",
    }
    selected_creature = None
    custom_name = str(request.POST.get("custom_name") or "").strip()[:100]
    if mode == "template":
        selected_creature = get_object_or_404(Creature, pk=request.POST.get("creature_id"))
        if not binding.allows_creature_template(selected_creature):
            messages.error(request, "Diese Kreatur passt nicht zum Filter dieser Kreaturenwahl.")
            return redirect("character_sheet", character_id=character.pk)
        if is_kraftbestie and getattr(getattr(selected_creature, "creature_type", None), "slug", "") != "tier":
            messages.error(request, "Kraftbestien benoetigen eine Tier-Vorlage.")
            return redirect("character_sheet", character_id=character.pk)
    elif mode == "free":
        if is_kraftbestie:
            messages.error(request, "Kraftbestien benoetigen eine vorhandene Tier-Vorlage.")
            return redirect("character_sheet", character_id=character.pk)
        custom_name = str(request.POST.get("custom_name") or "").strip()[:100]
        if not custom_name:
            messages.error(request, "Bitte gib deiner freien Tierform einen Namen.")
            return redirect("character_sheet", character_id=character.pk)
        selected_creature = None
    else:
        messages.error(request, "Unbekannte Art der Kreaturenwahl.")
        return redirect("character_sheet", character_id=character.pk)

    budgets = CharacterCreature.training_budget_defaults(source_quality)
    card, _created = CharacterCreature.objects.update_or_create(
        owner=character,
        source_binding=binding,
        source_character_item=source_item,
        source_character_technique=source_technique,
        semantic_effect_key="",
        defaults={
            "creature": selected_creature,
            "npc": None,
            "quality": source_quality,
            "name_override": custom_name,
            "is_kraftbestie": is_kraftbestie,
            "active": True,
            "source_selection_completed": True,
            **budgets,
        },
    )
    messages.success(request, f"Tierform „{card.display_name}“ wurde angelegt.")
    if _is_partial_request(request):
        return JsonResponse(_render_creature_training_payload(request, card))
    return redirect("character_sheet", character_id=character.pk)


@login_required
@require_POST
def choose_semantic_effect_creature(request, pk: int):
    """Fill a pending card from an active source or semantic effect."""
    card = _owned_character_creature_or_404(request, pk)
    active = sync_character_creatures(card.owner)
    if request.POST.get("mode") == "npc":
        card = next((entry for entry in active if entry.pk == pk), None)
        if not card or card.source_selection_completed or not (
            card.semantic_effect_is_choice or (
                card.source_binding_id and card.source_binding.selection_mode
                == CreatureSourceBinding.SelectionMode.CHARACTER_CHOICE
            )
        ):
            raise Http404
        npc_id = request.POST.get("npc_id", "")
        if not npc_id.isdecimal():
            raise Http404
        card.npc = get_object_or_404(
            CharacterCreature.npc_choices(card.owner, card.source_binding),
            pk=npc_id,
        )
        linked = CharacterCreature.objects.filter(
            pk=card.pk, active=True, source_selection_completed=False,
        ).update(npc=card.npc, source_selection_completed=True)
        if not linked:
            raise Http404
        card.source_selection_completed = True
        if _is_partial_request(request):
            return JsonResponse(
                _render_creature_training_payload(request, card),
            )
        return redirect("character_sheet", character_id=card.owner_id)
    card.refresh_from_db()
    if not card.active or not card.semantic_effect_key or not card.semantic_effect_is_choice:
        messages.error(request, "Diese Kreaturenwahl ist derzeit nicht verfügbar.")
        return redirect("character_sheet", character_id=card.owner_id)

    mode = str(request.POST.get("mode") or "template")
    selected_creature = None
    custom_name = str(request.POST.get("custom_name") or "").strip()[:100]
    if mode == "template":
        selected_creature = get_object_or_404(Creature, pk=request.POST.get("creature_id"))
        if card.source_binding_id and not card.source_binding.allows_creature_template(selected_creature):
            messages.error(request, "Diese Kreatur passt nicht zum Filter dieser Kreaturenwahl.")
            return redirect("character_sheet", character_id=card.owner_id)
    elif mode == "free":
        custom_name = str(request.POST.get("custom_name") or "").strip()[:100]
        if not custom_name:
            messages.error(request, "Bitte gib deiner freien Kreatur einen Namen.")
            return redirect("character_sheet", character_id=card.owner_id)
    else:
        messages.error(request, "Unbekannte Art der Kreaturenwahl.")
        return redirect("character_sheet", character_id=card.owner_id)

    card.creature = selected_creature
    card.npc = None
    card.name_override = custom_name
    card.source_selection_completed = True
    if selected_creature is not None and not card.source_binding_id:
        card.quality = selected_creature.quality
    card.save(update_fields=[
        "creature", "npc", "name_override", "source_selection_completed",
        "quality",
    ])
    messages.success(request, f"Kreatur „{card.display_name}“ wurde angelegt.")
    if _is_partial_request(request):
        return JsonResponse(_render_creature_training_payload(request, card))
    return redirect("character_sheet", character_id=card.owner_id)


@login_required
@require_POST
def adjust_creature_card_damage(request, pk: int):
    """Backward-compatible route: creature cards are now character creatures."""
    return adjust_creature_damage(request, pk)


def _parse_positive_int(raw_value, fallback=0):
    try:
        return max(0, int(raw_value))
    except (TypeError, ValueError):
        return fallback


def _parse_int(raw_value, fallback=0):
    try:
        return int(raw_value)
    except (TypeError, ValueError):
        return fallback


def _parse_nonnegative_float(raw_value, fallback=0):
    try:
        return max(0, float(str(raw_value).strip().replace(",", ".")))
    except (TypeError, ValueError):
        return fallback


def _parse_optional_int(raw_value, *, minimum: int | None = None):
    raw_text = str(raw_value if raw_value is not None else "").strip()
    if raw_text == "":
        return None
    try:
        value = int(raw_text)
    except (TypeError, ValueError):
        return None
    if minimum is not None:
        return max(minimum, value)
    return value


def _parse_optional_nonnegative_float(raw_value):
    raw_text = str(raw_value if raw_value is not None else "").strip()
    if raw_text == "":
        return None
    try:
        return max(0, float(raw_text.replace(",", ".")))
    except (TypeError, ValueError):
        return None


def _fit_model_char_field(value, model, field_name: str) -> str:
    text = str(value or "")
    max_length = model._meta.get_field(field_name).max_length
    return text[:max_length] if max_length else text


def _value_without_card_adjustment(card: CharacterCreature, field_name: str, getter):
    current_value = getattr(card, field_name)
    setattr(card, field_name, None)
    try:
        value = getter(CreatureEngine(card))
    finally:
        setattr(card, field_name, current_value)
    return value


def _numeric_adjustment_for_desired_value(card: CharacterCreature, field_name: str, desired_value, getter):
    if desired_value is None:
        return None
    base_value = _value_without_card_adjustment(card, field_name, getter)
    if base_value is None:
        base_value = 0
    return desired_value - base_value


def _clamped_trait_level(request, trait: CreatureTraitDefinition, prefix: str) -> int:
    level = _parse_positive_int(request.POST.get(f"{prefix}_{trait.pk}"), int(trait.min_level or 1))
    return min(max(level, int(trait.min_level or 1)), int(trait.max_level or 1))


def _skill_allowed_for_creature_choice_definition(skill: Skill, definition: CreatureTraitChoiceDefinition) -> bool:
    allowed_skill_ids = set(definition.allowed_skills.values_list("id", flat=True)) if definition.pk else set()
    if allowed_skill_ids and skill.pk not in allowed_skill_ids:
        return False
    allowed_category_ids = set(definition.allowed_skill_categories.values_list("id", flat=True)) if definition.pk else set()
    if allowed_category_ids and skill.category_id not in allowed_category_ids:
        return False
    if definition.allowed_skill_category_id and skill.category_id != definition.allowed_skill_category_id:
        return False
    if (
        definition.allowed_skill_family
        and not skill.belongs_to_family(definition.allowed_skill_family)
    ):
        return False
    return True


def _commands_with_met_prerequisites(command_ids: set[int]) -> list[CreatureCommand]:
    commands_by_id = {
        command.pk: command
        for command in CreatureCommand.objects.filter(pk__in=command_ids)
        .prefetch_related("prerequisite_links__prerequisite")
    }
    eligible_ids = set(commands_by_id)
    changed = True
    while changed:
        changed = False
        for command_id, command in list(commands_by_id.items()):
            if command_id not in eligible_ids:
                continue
            if any(
                group
                and not any(prerequisite.pk in eligible_ids for prerequisite in group)
                for group in command.prerequisite_groups
            ):
                eligible_ids.remove(command_id)
                changed = True
    return sorted(
        [command for command_id, command in commands_by_id.items() if command_id in eligible_ids],
        key=lambda command: command.name.lower(),
    )


def _render_creature_training_payload(
    request, card: CharacterCreature, *, include_training=True,
) -> dict:
    if card.npc_id:
        if card.npc.owner_id != request.user.pk or not card.npc.is_npc:
            raise Http404
        card_context = build_npc_card_context(
            card, adjustments=_temporary_attribute_adjustments(
                request, card.npc_id,
            ),
        )
    else:
        card_context = CreatureEngine(card).card_context()
    inventory_item_name = ""
    source_item_id = None if card.npc_id else card.source_character_item_id
    if source_item_id:
        source_item = CharacterItem.objects.select_related("item").get(pk=card.source_character_item_id)
        inventory_item_name = ItemEngine(source_item).get_name()
    if not card.npc_id:
        for key, route in (
            ("adjust_damage_url", "adjust_creature_damage"),
            ("training_update_url", "update_character_creature_training"),
            ("swarm_update_url", "update_character_creature_swarm"),
        ):
            card_context[key] = reverse_lazy(route, kwargs={"pk": card.pk})
    if (
        card.source_selection_completed
        and (
            card.semantic_effect_is_choice
            or (
                card.source_binding_id
                and card.source_binding.selection_mode == CreatureSourceBinding.SelectionMode.CHARACTER_CHOICE
            )
        )
    ):
        card_context["reset_choice_url"] = reverse_lazy(
            "reset_technique_creature_choice",
            kwargs={"pk": card.pk},
        )
    mini_context = {**card_context, "adjust_damage_url": "", "damage_controls_disabled": True}
    mini_context.pop("training_update_url", None)
    mini_context.pop("reset_choice_url", None)
    mini_context.pop("swarm_update_url", None)
    payload = {
        "ok": True,
        "cardKey": f"creature-{card.pk}",
        "cardTitle": card_context["name"],
        "sourceCharacterItemId": source_item_id or "",
        "inventoryItemName": inventory_item_name,
        "inventoryItemQuality": (
            card_context["quality"] if source_item_id else ""
        ),
        "inventoryItemQualityLabel": (
            card_context["quality_label"] if source_item_id else ""
        ),
        "inventoryItemQualityColor": (
            card_context["quality_color"] if source_item_id else ""
        ),
        "cardHtml": render_to_string(
            "charsheet/partials/_creature_card.html",
            {"creature_card": card_context},
            request=request,
        ),
        "miniCardHtml": render_to_string(
            "charsheet/partials/_creature_card.html",
            {"creature_card": mini_context},
            request=request,
        ),
    }
    if card.npc_id:
        payload["drawerHtml"] = ""
    elif (
        include_training
        or str(card_context.get("wound_penalty", 0))
        != request.POST.get("wound_penalty")
    ):
        payload["drawerHtml"] = render_to_string(
            "charsheet/partials/_creature_training_drawer.html",
            {"training": build_creature_card_training_context(card)},
            request=request,
        )
    return payload


def _render_pending_creature_choice_payload(
    request,
    card: CharacterCreature,
    *,
    replace_card_key: str = "",
) -> dict:
    choice_label = (
        (card.source_binding.choice_label or "Tiergestalt").strip()
        if card.source_binding_id else "Kreatur"
    )
    template_queryset = (
        card.source_binding.creature_template_queryset()
        if card.source_binding_id else Creature.objects.order_by("name", "id")
    ).only("id", "name", "creature_type_id")
    tier_type_id = None
    if not card.semantic_effect_is_choice:
        tier_type = CreatureType.objects.filter(slug="tier").only("id").first()
        tier_type_id = tier_type.pk if tier_type else None
    card_context = {
        "id": card.pk,
        "name": card.display_name,
        "is_creation_placeholder": True,
        "creation_title": choice_label,
        "holo": bool(card.quality.holographic_style),
        "holo_kind": card.quality.holographic_style,
        "creation_choice": {
            "label": choice_label,
            "create_url": (
                reverse("choose_semantic_effect_creature", kwargs={"pk": card.pk})
                if card.semantic_effect_is_choice
                else reverse(
                    "choose_technique_creature",
                    kwargs={
                        "character_id": card.owner_id,
                        "binding_id": card.source_binding_id,
                    },
                )
            ),
            "source_character_item_id": card.source_character_item_id,
            "templates": list(template_queryset),
            "npcs": CharacterCreature.npc_choices(
                card.owner, card.source_binding,
            ),
            "supports_kraftbestie": bool(
                not card.semantic_effect_is_choice
                and card.source_binding_id
            ),
            "tier_type_id": tier_type_id,
        },
    }
    mini_context = {**card_context}
    mini_context.pop("creation_choice", None)
    return {
        "ok": True,
        "cardKey": f"creature-{card.pk}",
        "replaceCardKey": replace_card_key,
        "cardTitle": card_context["creation_title"],
        "cardHtml": render_to_string(
            "charsheet/partials/_creature_card.html",
            {"creature_card": card_context},
            request=request,
        ),
        "miniCardHtml": render_to_string(
            "charsheet/partials/_creature_card.html",
            {"creature_card": mini_context},
            request=request,
        ),
        "drawerHtml": "",
    }


@login_required
@require_POST
def reset_technique_creature_choice(request, pk: int):
    """Discard one selected creature so its technique returns to the choice state."""
    card = _owned_character_creature_or_404(request, pk)
    if (
        not card.source_selection_completed
        or not (
            card.semantic_effect_is_choice
            or (
                card.source_binding_id
                and card.source_binding.selection_mode == CreatureSourceBinding.SelectionMode.CHARACTER_CHOICE
            )
        )
    ):
        return JsonResponse(
            {"ok": False, "message": "Diese Kreatur stammt nicht aus einer zurücksetzbaren Auswahl."},
            status=400,
        )

    character = card.owner
    character_id = card.owner_id
    replace_card_key = f"creature-{card.pk}"
    image_files = [
        (image.storage, image.name)
        for image in (card.image_override, card.swarm_image_override)
        if image and image.name
    ]

    def schedule_image_deletions():
        for image_storage, image_name in image_files:
            def delete_image(storage=image_storage, name=image_name):
                storage.delete(name)

            transaction.on_commit(delete_image)

    if _is_partial_request(request):
        semantic_effect_key = card.semantic_effect_key
        source_binding_id = card.source_binding_id
        source_character_item_id = card.source_character_item_id
        source_character_technique_id = card.source_character_technique_id

        def matches_source(candidate):
            if semantic_effect_key:
                return candidate.semantic_effect_key == semantic_effect_key
            return (
                candidate.source_binding_id == source_binding_id
                and candidate.source_character_item_id
                == source_character_item_id
                and candidate.source_character_technique_id
                == source_character_technique_id
            )

        with transaction.atomic():
            card.delete()
            recreated_cards = sync_character_creatures(character)
            card = next(
                (
                    candidate
                    for candidate in recreated_cards
                    if matches_source(candidate)
                ),
                None,
            )
            if card is None:
                raise Http404("Die Kreaturenwahl ist nicht mehr verfuegbar.")
            schedule_image_deletions()
        return JsonResponse(
            _render_pending_creature_choice_payload(
                request,
                card,
                replace_card_key=replace_card_key,
            )
        )

    with transaction.atomic():
        card.delete()
        schedule_image_deletions()

    redirect_url = reverse("character_sheet", kwargs={"character_id": character_id})
    return redirect(redirect_url)


@login_required
@require_POST
def update_character_creature_swarm(request, pk: int):
    card = _owned_character_creature_or_404(request, pk)
    profile = CreatureEngine(card).swarm_profile
    if profile is None:
        return JsonResponse({"ok": False, "message": "Diese Kreatur besitzt kein Schwarmprofil."}, status=400)

    mode = str(request.POST.get("mode", card.swarm_mode or profile.default_display_mode)).strip()
    available = {
        profile.DisplayMode.INDIVIDUAL: profile.individual_mode_available,
        profile.DisplayMode.SWARM: profile.swarm_mode_available,
    }
    if mode not in available or not available[mode]:
        return JsonResponse({"ok": False, "message": "Diese Schwarmdarstellung ist nicht verfuegbar."}, status=400)

    update_fields = []
    if card.swarm_mode != mode:
        card.swarm_mode = mode
        update_fields.append("swarm_mode")
    if "current_swarm_count" in request.POST:
        raw_count = str(request.POST.get("current_swarm_count") or "").strip()
        try:
            count = None if not raw_count else int(raw_count)
        except ValueError:
            return JsonResponse({"ok": False, "message": "Die Schwarmgroesse muss eine ganze Zahl sein."}, status=400)
        if count is not None and count < 1:
            return JsonResponse({"ok": False, "message": "Die Schwarmgroesse muss positiv sein."}, status=400)
        if card.current_swarm_count != count:
            card.current_swarm_count = count
            update_fields.append("current_swarm_count")
    if update_fields:
        card.save(update_fields=update_fields)
    return JsonResponse(_render_creature_training_payload(request, card))


def _update_card_appearance(request, card, base_creature, engine=None):
    card_update_fields = []
    if not card.npc_id and "custom_name" in request.POST:
        default_name = card.original_card_name
        custom_name = str(request.POST.get("custom_name", ""))[:100].strip()
        card.name_override = custom_name if custom_name and custom_name != default_name else ""
        card_update_fields.append("name_override")
    cropped_image = request.POST.get("custom_creature_image_cropped_data", "")
    requested_image_mode = str(request.POST.get("custom_creature_image_mode", "") or "").strip()
    image_field = (
        "swarm_image_override"
        if requested_image_mode == "swarm" and engine is not None
        and engine.swarm_profile is not None
        else "image_override"
    )
    if request.POST.get("remove_custom_creature_image") == "1":
        current_image = getattr(card, image_field)
        if current_image:
            current_image.delete(save=False)
        setattr(card, image_field, None)
        card_update_fields.append(image_field)
    elif _save_cropped_card_image(
        card, image_field, cropped_image,
        base_creature.name if card.npc_id
        else card.name_override or base_creature.name,
    ):
        card_update_fields.append(image_field)
    elif request.FILES.get("custom_creature_image"):
        setattr(card, image_field, request.FILES["custom_creature_image"])
        card_update_fields.append(image_field)
    if not card.npc_id and "quality" in request.POST:
        selected_quality = Quality.objects.filter(
            code=str(request.POST.get("quality") or "")
        ).first()
        if selected_quality is not None:
            card.quality = selected_quality
            card_update_fields.append("quality")
            card.max_base_advantage_points = int(
                selected_quality.creature_training_advantage_points or 0
            )
            card.max_base_disadvantage_points = int(
                selected_quality.creature_training_disadvantage_points or 0
            )
            card_update_fields.extend(
                [
                    "max_base_advantage_points",
                    "max_base_disadvantage_points",
                ]
            )
    return card_update_fields


@login_required
@require_GET
@never_cache
def refresh_npc_card(request, pk: int):
    card = _owned_character_creature_or_404(request, pk)
    if not card.active or not card.npc_id:
        raise Http404
    return JsonResponse(_render_creature_training_payload(request, card))


@login_required
@require_POST
def update_npc_card_appearance(request, pk: int):
    card = _owned_character_creature_or_404(request, pk)
    if (not card.npc_id or not card.npc.is_npc
            or card.npc.owner_id != request.user.pk):
        raise Http404
    fields = _update_card_appearance(request, card, card.npc)
    if fields:
        card.save(update_fields=fields)
    return JsonResponse(_render_creature_training_payload(request, card))


@login_required
@require_POST
def update_creature_card_training(request, pk: int):
    card = _owned_character_creature_or_404(request, pk)
    if card.npc_id:
        return JsonResponse({
            "ok": False,
            "message": "Die Ausbildung ist für verknüpfte NPCs gesperrt.",
        }, status=403)
    engine = CreatureEngine(card)
    base_creature = engine.creature
    card_update_fields = _update_card_appearance(
        request, card, base_creature, engine,
    )
    if "size_class" in request.POST:
        selected_size_class = str(request.POST.get("size_class") or "").strip()
        if selected_size_class in GK_MODS:
            card.size_class_override = "" if selected_size_class == base_creature.size_class else selected_size_class
            card.size_modifier_override = None
            card_update_fields.extend(["size_class_override", "size_modifier_override"])
    movement_float_fields = (
        ("combat_speed", "combat_speed_override", "combat"),
        ("march_speed", "march_speed_override", "march"),
        ("sprint_speed", "sprint_speed_override", "sprint"),
    )
    for post_name, field_name, movement_key in movement_float_fields:
        if post_name in request.POST:
            desired_value = _parse_optional_nonnegative_float(request.POST.get(post_name))
            adjustment = _numeric_adjustment_for_desired_value(
                card,
                field_name,
                desired_value,
                lambda engine, key=movement_key: engine.movement().get(key),
            )
            setattr(card, field_name, adjustment)
            card_update_fields.append(field_name)
    if "swimming_speed" in request.POST:
        desired_value = _parse_optional_nonnegative_float(request.POST.get("swimming_speed"))
        card.swimming_speed_override = _numeric_adjustment_for_desired_value(
            card,
            "swimming_speed_override",
            desired_value,
            lambda engine: engine.movement().get("swim"),
        )
        card_update_fields.append("swimming_speed_override")
    swim_movement_fields = (
        ("combat_swimming_speed", "combat_swimming_speed_override", "swim_combat"),
        ("march_swimming_speed", "march_swimming_speed_override", "swim_march"),
        ("sprint_swimming_speed", "sprint_swimming_speed_override", "swim_sprint"),
    )
    can_swim = request.POST.get("can_swim") == "1" or any(
        post_name in request.POST for post_name,
        _field_name, _movement_key in swim_movement_fields)
    for post_name, field_name, movement_key in swim_movement_fields:
        if can_swim:
            desired_value = _parse_optional_nonnegative_float(request.POST.get(post_name))
            if desired_value is None:
                desired_value = 0
            adjustment = _numeric_adjustment_for_desired_value(
                card,
                field_name,
                desired_value,
                lambda engine, key=movement_key: engine.movement().get(key),
            )
            setattr(card, field_name, adjustment)
        else:
            setattr(card, field_name, None)
        card_update_fields.append(field_name)
    can_fly = request.POST.get("can_fly") == "1"
    for post_name, field_name, movement_key in (
        ("combat_fly_speed", "combat_fly_speed_override", "fly_combat"),
        ("march_fly_speed", "march_fly_speed_override", "fly_march"),
        ("sprint_fly_speed", "sprint_fly_speed_override", "fly_sprint"),
    ):
        if can_fly:
            desired_value = _parse_optional_nonnegative_float(request.POST.get(post_name))
            if desired_value is None:
                desired_value = 0
            adjustment = _numeric_adjustment_for_desired_value(
                card,
                field_name,
                desired_value,
                lambda engine, key=movement_key: engine.movement().get(key),
            )
            setattr(card, field_name, adjustment)
        else:
            setattr(card, field_name, None)
        card_update_fields.append(field_name)
    if "can_mana" in request.POST or "movement_mana_cost" in request.POST or "movement_note" in request.POST:
        can_mana = request.POST.get("can_mana") == "1" or (
            "can_mana" not in request.POST and "movement_mana_cost" in request.POST
        )
        desired_value = _parse_optional_int(request.POST.get("movement_mana_cost"), minimum=0) if can_mana else None
        card.movement_mana_cost_override = _numeric_adjustment_for_desired_value(
            card,
            "movement_mana_cost_override",
            desired_value,
            lambda engine: engine.card_context().get("movement_mana_cost"),
        )
        card_update_fields.append("movement_mana_cost_override")
        card.movement_note_override = str(request.POST.get("movement_note") or "")[:200].strip() if can_mana else ""
        card_update_fields.append("movement_note_override")
    core_value_fields = (
        (
            "initiative",
            "initiative_override",
            None,
            lambda engine: engine.initiative(),
        ),
        ("vw", "vw_override", None, lambda engine: engine.vw()),
        ("sr", "sr_override", None, lambda engine: engine.sr()),
        ("gw", "gw_override", None, lambda engine: engine.gw()),
        (
            "natural_rs",
            "natural_rs_override",
            0,
            lambda engine: engine.armor_totals().natural_rs,
        ),
        (
            "wound_step",
            "wound_step_override",
            1,
            lambda engine: engine.wound_step(),
        ),
    )
    update_core_values = "core_values_present" in request.POST
    for post_name, field_name, minimum, getter in core_value_fields:
        if update_core_values or post_name in request.POST:
            if request.POST.get(f"lock_{post_name}") != "1":
                setattr(card, field_name, None)
                card_update_fields.append(field_name)
                continue
            desired_value = _parse_optional_int(
                request.POST.get(post_name),
                minimum=minimum,
            )
            setattr(
                card,
                field_name,
                _numeric_adjustment_for_desired_value(
                    card,
                    field_name,
                    desired_value,
                    getter,
                ),
            )
            card_update_fields.append(field_name)
    if update_core_values or "wound_thresholds" in request.POST:
        if request.POST.get("lock_wound_thresholds") == "1":
            card.wound_thresholds_override = str(
                request.POST.get("wound_thresholds") or ""
            )[:100].strip()
        else:
            card.wound_thresholds_override = ""
        card_update_fields.append("wound_thresholds_override")
    selected_command_ids = {_parse_positive_int(raw_id) for raw_id in request.POST.getlist("commands") if _parse_positive_int(raw_id)}
    selected_advantage_ids = {_parse_positive_int(raw_id) for raw_id in request.POST.getlist("advantages") if _parse_positive_int(raw_id)}
    selected_disadvantage_ids = {
        _parse_positive_int(raw_id) for raw_id in request.POST.getlist("disadvantages") if _parse_positive_int(raw_id)}
    update_daemonic_powers = "daemonic_powers_present" in request.POST
    selected_daemonic_power_ids = {
        _parse_positive_int(raw_id)
        for raw_id in request.POST.getlist("daemonic_powers")
        if _parse_positive_int(raw_id)
    }
    base_daemonic_power_ids = set(
        base_creature.daemonic_powers.values_list("id", flat=True)
    )
    selected_daemonic_power_ids -= base_daemonic_power_ids
    valid_daemonic_power_ids = set(
        DaemonicPower.objects.filter(
            pk__in=selected_daemonic_power_ids
        ).values_list("id", flat=True)
    )
    base_trait_rows = list(base_creature.traits.select_related("trait").all())
    base_traits_by_trait_id = {
        row.trait_id: row
        for row in base_trait_rows
        if row.trait_id and isinstance(getattr(row, "pk", None), int)
    }
    base_trait_levels = {row.trait_id: int(row.trait_level or 0) for row in base_trait_rows if row.trait_id}
    training_trait_types = {
        CharacterCreatureTrait.TrainingTraitType.ADVANTAGE,
        CharacterCreatureTrait.TrainingTraitType.DISADVANTAGE,
    }
    posted_choice_trait_ids = set()
    for field_name in request.POST:
        if not field_name.startswith("creature_trait_choice_"):
            continue
        parts = field_name.rsplit("_", 2)
        if len(parts) != 3:
            continue
        trait_id = _parse_positive_int(parts[1], 0)
        if trait_id:
            posted_choice_trait_ids.add(trait_id)
    commands = _commands_with_met_prerequisites(selected_command_ids)
    traits_by_id = {
        trait.pk: trait
        for trait in CreatureTraitDefinition.objects.filter(
            pk__in=selected_advantage_ids | selected_disadvantage_ids
        )
    }
    blocked_new_training_trait_ids = {
        trait_id
        for trait_id, trait in traits_by_id.items()
        if trait.hide_from_creature_training and trait_id not in base_traits_by_trait_id
    }
    selected_advantage_ids -= blocked_new_training_trait_ids
    selected_disadvantage_ids -= blocked_new_training_trait_ids
    selected_training_trait_ids = selected_advantage_ids | selected_disadvantage_ids
    choice_carrier_trait_ids = posted_choice_trait_ids & set(base_traits_by_trait_id)
    selected_trait_specs = []
    spent_advantage_points = 0
    spent_disadvantage_points = 0
    order = 1000
    for trait_id in selected_advantage_ids:
        trait = traits_by_id.get(trait_id)
        if trait is None or trait.trait_type != CreatureTraitDefinition.TraitType.ADV:
            continue
        total_level = _clamped_trait_level(request, trait, "advantage_level")
        base_level = int(base_trait_levels.get(trait_id, 0) or 0)
        level = max(base_level, total_level)
        added_level = max(0, level - base_level)
        spent_advantage_points += trait.cost_for_level(added_level)
        selected_trait_specs.append(
            {
                "trait": trait,
                "level": level,
                "training_trait_type": (
                    CharacterCreatureTrait.TrainingTraitType.ADVANTAGE
                    if added_level
                    else CharacterCreatureTrait.TrainingTraitType.NONE
                ),
                "base_trait": base_traits_by_trait_id.get(trait_id),
                "point_cost_override": trait.cost_for_level(added_level) if added_level else None,
                "order": order,
            }
        )
        order += 1
    for trait_id in selected_disadvantage_ids:
        trait = traits_by_id.get(trait_id)
        if trait is None or trait.trait_type != CreatureTraitDefinition.TraitType.DIS:
            continue
        total_level = _clamped_trait_level(request, trait, "disadvantage_level")
        base_level = int(base_trait_levels.get(trait_id, 0) or 0)
        level = max(base_level, total_level)
        added_level = max(0, level - base_level)
        spent_disadvantage_points += trait.cost_for_level(added_level)
        selected_trait_specs.append(
            {
                "trait": trait,
                "level": level,
                "training_trait_type": (
                    CharacterCreatureTrait.TrainingTraitType.DISADVANTAGE
                    if added_level
                    else CharacterCreatureTrait.TrainingTraitType.NONE
                ),
                "base_trait": base_traits_by_trait_id.get(trait_id),
                "point_cost_override": trait.cost_for_level(added_level) if added_level else None,
                "order": order,
            }
        )
        order += 1
    for trait_id in sorted(choice_carrier_trait_ids - selected_training_trait_ids):
        trait = traits_by_id.get(trait_id) or base_traits_by_trait_id[trait_id].trait
        base_level = int(base_trait_levels.get(trait_id, 0) or 0)
        selected_trait_specs.append(
            {
                "trait": trait,
                "level": min(int(trait.max_level), max(int(trait.min_level), base_level)),
                "training_trait_type": CharacterCreatureTrait.TrainingTraitType.NONE,
                "base_trait": base_traits_by_trait_id.get(trait_id),
                "point_cost_override": None,
                "order": order,
            }
        )
        order += 1

    engine = CreatureEngine(card)
    card_attribute_values = {
        "ST": engine.attribute_base_mod("ST"),
        "KON": engine.attribute_base_mod("KON"),
        "GE": engine.attribute_base_mod("GE"),
        "INT": engine.attribute_base_mod("INT"),
        "WA": engine.attribute_base_mod("WA"),
        "WILL": engine.attribute_base_mod("WILL"),
        "CHA": engine.attribute_base_mod("CHA"),
    }
    attribute_rows = []
    for code, _label in ATTRIBUTE_CODE_CHOICES:
        field_name = f"attribute_{code}"
        if field_name not in request.POST:
            continue
        override_field_name = f"{ATTRIBUTE_FIELD_MAP.get(code, '')}_override"
        if override_field_name == "_override":
            continue
        raw_target_value = str(request.POST.get(field_name) or "").strip()
        if raw_target_value == "":
            if not card.creature_id or card_attribute_values.get(code) is None:
                setattr(card, override_field_name, None)
                card_update_fields.append(override_field_name)
            continue
        target_value = _parse_positive_int(raw_target_value, 0)
        if not card.creature_id:
            setattr(card, override_field_name, target_value)
            card_update_fields.append(override_field_name)
            continue
        base_modifier = card_attribute_values.get(code)
        if base_modifier is None:
            setattr(card, override_field_name, target_value)
            card_update_fields.append(override_field_name)
            continue
        base_attribute_value = int(base_modifier) + 5
        amount = max(0, target_value - base_attribute_value)
        if amount:
            attribute_rows.append(
                CharacterCreatureAttributeIncrease(
                    creature=card,
                    attribute=code,
                    amount=amount,
                )
            )

    remove_normal_skill_ids = set()
    remove_special_skill_ids = set()
    for raw_id in request.POST.getlist("remove_skill_ids"):
        raw_id = str(raw_id or "")
        if raw_id.startswith("special:"):
            skill_id = _parse_positive_int(raw_id.split(":", 1)[1], 0)
            if skill_id:
                remove_special_skill_ids.add(skill_id)
        else:
            skill_id = _parse_positive_int(raw_id.split(":", 1)[-1], 0)
            if skill_id:
                remove_normal_skill_ids.add(skill_id)

    update_note_visibility = "note_visibility_present" in request.POST
    hidden_skill_note_rows = []
    if update_note_visibility:
        visible_note_skill_ids = {
            _parse_positive_int(raw_id, 0)
            for raw_id in request.POST.getlist("visible_note_skill_ids")
        }
        hidden_skill_note_rows = [
            row
            for row in base_creature.skills.filter(skill__isnull=True)
            if row.pk not in visible_note_skill_ids
        ]

    base_skill_values = {
        row.skill_id: row.value
        for row in base_creature.skills.filter(skill__isnull=False)
    }
    base_special_skill_values = {
        row.skill_id: row.value
        for row in base_creature.special_skills.all()
    }
    existing_skill_overrides = {
        row.skill_id: row
        for row in card.skill_overrides.select_related("skill").all()
    }
    existing_special_skill_overrides = {
        row.skill_id: row
        for row in card.special_skill_overrides.select_related("skill").all()
    }
    skill_updates = []
    special_skill_updates = []
    new_existing_skill_rows = []
    new_existing_special_skill_rows = []
    posted_normal_skill_ids = []
    posted_special_skill_ids = []
    for field_name in request.POST:
        if field_name.startswith("skill_value_normal_"):
            skill_id = _parse_positive_int(field_name.rsplit("_", 1)[-1], 0)
            if skill_id and skill_id not in remove_normal_skill_ids:
                posted_normal_skill_ids.append(skill_id)
        elif field_name.startswith("skill_value_special_"):
            skill_id = _parse_positive_int(field_name.rsplit("_", 1)[-1], 0)
            if skill_id and skill_id not in remove_special_skill_ids:
                posted_special_skill_ids.append(skill_id)
    posted_normal_skills = {
        skill.pk: skill
        for skill in Skill.objects.filter(pk__in=posted_normal_skill_ids)
    }
    normal_skill_notes = {
        row.skill_id: _fit_model_char_field(
            row.notes or row.skill.description,
            CharacterCreatureSkill,
            "notes",
        )
        for row in base_creature.skills.select_related("skill").filter(skill_id__in=posted_normal_skill_ids)
    }
    special_skill_notes = {
        row.skill_id: _fit_model_char_field(
            row.notes or row.skill.description,
            CharacterCreatureSpecialSkill,
            "notes",
        )
        for row in base_creature.special_skills.select_related("skill").filter(skill_id__in=posted_special_skill_ids)
    }
    for skill_id in posted_normal_skill_ids:
        value = _parse_int(request.POST.get(f"skill_value_normal_{skill_id}"), base_skill_values.get(skill_id, 0))
        skill = posted_normal_skills.get(skill_id)
        specification = ""
        if skill and skill.requires_specification:
            raw_specification = request.POST.get(
                f"skill_specification_normal_{skill_id}"
            )
            specification = _fit_model_char_field(
                " ".join(str(raw_specification or "").split()),
                CharacterCreatureSkill,
                "specification",
            )
        override = existing_skill_overrides.get(skill_id)
        if override:
            override.level_override = value
            override.specification = specification
            skill_updates.append(override)
        elif value != base_skill_values.get(skill_id) or specification:
            new_existing_skill_rows.append(
                CharacterCreatureSkill(
                    creature=card,
                    skill_id=skill_id,
                    specification=specification,
                    level_override=value,
                    notes=normal_skill_notes.get(skill_id, ""),
                )
            )
    for skill_id in posted_special_skill_ids:
        value = _parse_int(
            request.POST.get(f"skill_value_special_{skill_id}"),
            base_special_skill_values.get(skill_id, 0),
        )
        override = existing_special_skill_overrides.get(skill_id)
        if override:
            override.value_override = value
            special_skill_updates.append(override)
        elif value != base_special_skill_values.get(skill_id):
            new_existing_special_skill_rows.append(
                CharacterCreatureSpecialSkill(
                    creature=card,
                    skill_id=skill_id,
                    value_override=value,
                    notes=special_skill_notes.get(skill_id, ""),
                )
            )
    new_skill_rows = []
    existing_skill_refs = {
        ("skill", skill_id)
        for skill_id in base_creature.skills.filter(
            skill__isnull=False,
        ).values_list("skill_id", flat=True)
    } | {
        ("special", skill_id)
        for skill_id in base_creature.special_skills.values_list(
            "skill_id", flat=True,
        )
    } | {
        ("skill", skill_id)
        for skill_id in card.skill_overrides.exclude(
            skill_id__in=remove_normal_skill_ids,
        ).values_list("skill_id", flat=True)
    } | {
        ("special", skill_id)
        for skill_id in card.special_skill_overrides.exclude(
            skill_id__in=remove_special_skill_ids,
        ).values_list("skill_id", flat=True)
    }
    new_skill_ids = request.POST.getlist("new_skill_id")
    new_skill_specifications = request.POST.getlist("new_skill_specification")
    new_skill_values = request.POST.getlist("new_skill_value")
    normal_skill_ids = [
        _parse_positive_int(str(raw_id).split(":", 1)[1], 0)
        for raw_id in new_skill_ids
        if str(raw_id).startswith("skill:")
    ]
    special_skill_ids = [
        _parse_positive_int(str(raw_id).split(":", 1)[1], 0)
        for raw_id in new_skill_ids
        if str(raw_id).startswith("special:")
    ]
    selected_normal_skills = {
        skill.pk: skill
        for skill in Skill.objects.filter(pk__in=normal_skill_ids)
    }
    selected_special_skills = {
        skill.pk: skill
        for skill in CreatureSpecialSkill.objects.filter(pk__in=special_skill_ids)
    }
    for index, raw_skill_ref in enumerate(new_skill_ids):
        raw_skill_ref = str(raw_skill_ref or "")
        if raw_skill_ref.startswith("special:"):
            skill_id = _parse_positive_int(raw_skill_ref.split(":", 1)[1], 0)
            selected_skill = selected_special_skills.get(skill_id)
        else:
            skill_id = _parse_positive_int(raw_skill_ref.split(":", 1)[-1], 0)
            selected_skill = selected_normal_skills.get(skill_id)
        kind = "special" if raw_skill_ref.startswith("special:") else "skill"
        reference = (kind, skill_id)
        if selected_skill is None or reference in existing_skill_refs:
            continue
        existing_skill_refs.add(reference)
        value = _parse_int(new_skill_values[index] if index < len(new_skill_values) else 0, 0)
        if raw_skill_ref.startswith("special:"):
            new_skill_rows.append(
                CharacterCreatureSpecialSkill(
                    creature=card,
                    skill=selected_skill,
                    value_override=value,
                    notes=_fit_model_char_field(
                        getattr(selected_skill, "description", ""),
                        CharacterCreatureSpecialSkill,
                        "notes",
                    ),
                )
            )
        else:
            specification = ""
            if selected_skill.requires_specification:
                raw_specification = (
                    new_skill_specifications[index]
                    if index < len(new_skill_specifications)
                    else ""
                )
                specification = _fit_model_char_field(
                    " ".join(str(raw_specification or "").split()),
                    CharacterCreatureSkill,
                    "specification",
                )
            new_skill_rows.append(
                CharacterCreatureSkill(
                    creature=card,
                    skill=selected_skill,
                    specification=specification,
                    level_override=value,
                    notes=_fit_model_char_field(
                        getattr(selected_skill, "description", ""),
                        CharacterCreatureSkill,
                        "notes",
                    ),
                )
            )

    update_attacks = "attacks_present" in request.POST
    valid_damage_operators = {
        value
        for value, _label in CreatureAttack.DamageOperator.choices
    }
    valid_damage_types = {value for value, _label in DAMAGE_TYPE_CHOICES} | {""}
    valid_attack_type_ids = {
        attack_type.pk
        for attack_type in CreatureAttackType.objects.all()
    }
    removed_base_attack_ids = set()
    removed_custom_attack_ids = set()
    for raw_id in request.POST.getlist("remove_attack_ids"):
        raw_id = str(raw_id or "")
        if raw_id.startswith("base:"):
            attack_id = _parse_positive_int(raw_id.split(":", 1)[1], 0)
            if attack_id:
                removed_base_attack_ids.add(attack_id)
        elif raw_id.startswith("custom:"):
            attack_id = _parse_positive_int(raw_id.split(":", 1)[1], 0)
            if attack_id:
                removed_custom_attack_ids.add(attack_id)
    restored_base_attack_ids = set()
    for raw_id in request.POST.getlist("restore_attack_ids"):
        raw_id = str(raw_id or "")
        if raw_id.startswith("base:"):
            attack_id = _parse_positive_int(raw_id.split(":", 1)[1], 0)
            if attack_id:
                restored_base_attack_ids.add(attack_id)
    removed_base_attack_ids -= restored_base_attack_ids
    posted_base_attack_ids = []
    posted_custom_attack_ids = []
    for field_name in request.POST:
        if field_name.startswith("attack_name_base_"):
            attack_id = _parse_positive_int(field_name.rsplit("_", 1)[-1], 0)
            if attack_id and attack_id not in removed_base_attack_ids:
                posted_base_attack_ids.append(attack_id)
        elif field_name.startswith("attack_name_custom_"):
            attack_id = _parse_positive_int(field_name.rsplit("_", 1)[-1], 0)
            if attack_id and attack_id not in removed_custom_attack_ids:
                posted_custom_attack_ids.append(attack_id)
    base_attacks_by_id = {
        attack.pk: attack
        for attack in base_creature.attacks.filter(pk__in=posted_base_attack_ids)
    }
    existing_attack_overrides_by_id = {
        attack.pk: attack
        for attack in card.attack_overrides.all()
    }
    existing_attack_overrides_by_base_id = {
        attack.base_attack_id: attack
        for attack in existing_attack_overrides_by_id.values()
        if attack.base_attack_id
    }
    attack_rows_to_save = []

    def attack_payload(row_id: str, fallback_name: str = "") -> dict:
        attack_type_id = _parse_positive_int(
            request.POST.get(f"attack_type_{row_id}"),
            0,
        )
        damage_operator = str(
            request.POST.get(f"attack_flat_operator_{row_id}") or ""
        )
        damage_type = str(request.POST.get(f"attack_damage_type_{row_id}") or "")
        return {
            "name": _fit_model_char_field(
                request.POST.get(f"attack_name_{row_id}") or fallback_name,
                CharacterCreatureAttack,
                "name",
            ).strip(),
            "attack_type_id": (
                attack_type_id if attack_type_id in valid_attack_type_ids else None
            ),
            "attack_value": _parse_int(
                request.POST.get(f"attack_value_{row_id}"),
                0,
            ),
            "damage_dice_amount": _parse_positive_int(
                request.POST.get(f"attack_dice_amount_{row_id}"),
                0,
            ),
            "damage_dice_faces": _parse_positive_int(
                request.POST.get(f"attack_dice_faces_{row_id}"),
                0,
            ),
            "damage_flat_operator": (
                damage_operator if damage_operator in valid_damage_operators else ""
            ),
            "damage_flat_bonus": _parse_int(
                request.POST.get(f"attack_flat_bonus_{row_id}"),
                0,
            ),
            "damage_type": damage_type if damage_type in valid_damage_types else "",
            "notes": _fit_model_char_field(
                request.POST.get(f"attack_notes_{row_id}") or "",
                CharacterCreatureAttack,
                "notes",
            ).strip(),
            "show_notes_as_damage": (
                request.POST.get(f"attack_show_notes_{row_id}") == "1"
            ),
            "append_notes_to_damage": (
                request.POST.get(f"attack_append_notes_{row_id}") == "1"
            ),
            "active": True,
        }

    def attack_update_fields(defaults: dict) -> list[str]:
        return [
            "attack_type" if field_name == "attack_type_id" else field_name
            for field_name in defaults
        ]

    for base_attack_id in posted_base_attack_ids:
        base_attack = base_attacks_by_id.get(base_attack_id)
        if base_attack is None:
            continue
        row = existing_attack_overrides_by_base_id.get(base_attack_id)
        defaults = attack_payload(
            f"base_{base_attack_id}",
            fallback_name=base_attack.name,
        )
        attack_rows_to_save.append((base_attack, row, defaults))

    custom_attack_updates = []
    for attack_id in posted_custom_attack_ids:
        row = existing_attack_overrides_by_id.get(attack_id)
        if row is None or row.base_attack_id:
            continue
        defaults = attack_payload(
            f"custom_{attack_id}",
            fallback_name=row.name,
        )
        if defaults["name"]:
            custom_attack_updates.append((row, defaults))

    new_attack_rows = []
    new_attack_names = request.POST.getlist("new_attack_name")
    new_attack_keys = request.POST.getlist("new_attack_key")
    raw_new_attack_values = request.POST.getlist("new_attack_value")
    raw_new_attack_dice_amounts = request.POST.getlist("new_attack_dice_amount")
    raw_new_attack_dice_faces = request.POST.getlist("new_attack_dice_faces")
    raw_new_attack_flat_bonuses = request.POST.getlist("new_attack_flat_bonus")
    raw_new_attack_notes = request.POST.getlist("new_attack_notes")
    raw_new_attack_type_ids = request.POST.getlist("new_attack_type")
    raw_new_attack_operators = request.POST.getlist("new_attack_flat_operator")
    raw_new_attack_damage_types = request.POST.getlist("new_attack_damage_type")
    for index, raw_name in enumerate(new_attack_names):
        name = str(raw_name or "").strip()
        if not name:
            continue
        row_key = str(
            new_attack_keys[index]
            if index < len(new_attack_keys)
            else index
        )
        defaults = {
            "name": _fit_model_char_field(
                name,
                CharacterCreatureAttack,
                "name",
            ).strip(),
            "attack_type_id": None,
            "attack_value": _parse_int(
                raw_new_attack_values[index]
                if index < len(raw_new_attack_values)
                else 0,
                0,
            ),
            "damage_dice_amount": _parse_positive_int(
                raw_new_attack_dice_amounts[index]
                if index < len(raw_new_attack_dice_amounts)
                else 0,
                0,
            ),
            "damage_dice_faces": _parse_positive_int(
                raw_new_attack_dice_faces[index]
                if index < len(raw_new_attack_dice_faces)
                else 0,
                0,
            ),
            "damage_flat_operator": "",
            "damage_flat_bonus": _parse_int(
                raw_new_attack_flat_bonuses[index]
                if index < len(raw_new_attack_flat_bonuses)
                else 0,
                0,
            ),
            "damage_type": "",
            "notes": _fit_model_char_field(
                raw_new_attack_notes[index]
                if index < len(raw_new_attack_notes)
                else "",
                CharacterCreatureAttack,
                "notes",
            ).strip(),
            "show_notes_as_damage": False,
            "append_notes_to_damage": False,
            "active": True,
        }
        attack_type_id = _parse_positive_int(
            raw_new_attack_type_ids[index]
            if index < len(raw_new_attack_type_ids)
            else 0,
            0,
        )
        if attack_type_id in valid_attack_type_ids:
            defaults["attack_type_id"] = attack_type_id
        damage_operator = str(
            raw_new_attack_operators[index]
            if index < len(raw_new_attack_operators)
            else ""
        )
        if damage_operator in valid_damage_operators:
            defaults["damage_flat_operator"] = damage_operator
        damage_type = str(
            raw_new_attack_damage_types[index]
            if index < len(raw_new_attack_damage_types)
            else ""
        )
        if damage_type in valid_damage_types:
            defaults["damage_type"] = damage_type
        show_notes_keys = set(request.POST.getlist("new_attack_show_notes"))
        append_notes_keys = set(request.POST.getlist("new_attack_append_notes"))
        defaults["show_notes_as_damage"] = row_key in show_notes_keys
        defaults["append_notes_to_damage"] = row_key in append_notes_keys
        new_attack_rows.append(CharacterCreatureAttack(creature=card, **defaults))

    update_languages = "languages_present" in request.POST
    language_write_ids = {
        _parse_positive_int(raw_id, 0)
        for raw_id in request.POST.getlist("language_write_ids")
    }
    remove_language_ids = {
        _parse_positive_int(raw_id, 0)
        for raw_id in request.POST.getlist("remove_language_ids")
    }
    new_language_ids = request.POST.getlist("new_language_id")
    new_language_keys = request.POST.getlist("new_language_key")
    new_language_write_keys = {
        str(raw_key)
        for raw_key in request.POST.getlist("new_language_write_keys")
    }
    requested_new_languages = []
    for index, raw_language_id in enumerate(new_language_ids):
        language_id = _parse_positive_int(raw_language_id, 0)
        if not language_id:
            continue
        row_key = str(new_language_keys[index] if index < len(new_language_keys) else index)
        requested_new_languages.append(
            (language_id, row_key in new_language_write_keys)
        )
    selected_new_languages = {
        language.pk: language
        for language in Language.objects.filter(
            pk__in={language_id for language_id, _can_write in requested_new_languages}
        )
    }

    with transaction.atomic():
        if card_update_fields:
            card.save(update_fields=sorted(set(card_update_fields)))
        source_item_updates = {}
        if "custom_name" in request.POST:
            source_item_updates["name_override"] = card.name_override
        if "quality" in card_update_fields:
            source_item_updates["quality_id"] = card.quality_id
        if source_item_updates and card.source_character_item_id:
            CharacterItem.objects.filter(
                pk=card.source_character_item_id,
                owner=card.owner,
            ).update(**source_item_updates)
        if remove_normal_skill_ids:
            card.skill_overrides.filter(skill_id__in=remove_normal_skill_ids).delete()
        if remove_special_skill_ids:
            card.special_skill_overrides.filter(skill_id__in=remove_special_skill_ids).delete()
        if skill_updates:
            CharacterCreatureSkill.objects.bulk_update(
                skill_updates,
                ["level_override", "specification"],
            )
        if special_skill_updates:
            CharacterCreatureSpecialSkill.objects.bulk_update(special_skill_updates, ["value_override"])
        if new_existing_skill_rows:
            CharacterCreatureSkill.objects.bulk_create(new_existing_skill_rows, ignore_conflicts=True)
        if new_existing_special_skill_rows:
            CharacterCreatureSpecialSkill.objects.bulk_create(new_existing_special_skill_rows, ignore_conflicts=True)
        if new_skill_rows:
            CharacterCreatureSkill.objects.bulk_create(
                [row for row in new_skill_rows if isinstance(row, CharacterCreatureSkill)],
                ignore_conflicts=True,
            )
            CharacterCreatureSpecialSkill.objects.bulk_create(
                [row for row in new_skill_rows if isinstance(row, CharacterCreatureSpecialSkill)],
                ignore_conflicts=True,
            )
        if update_attacks:
            if restored_base_attack_ids:
                card.attack_overrides.filter(
                    base_attack_id__in=restored_base_attack_ids,
                ).delete()
            if removed_custom_attack_ids:
                card.attack_overrides.filter(
                    pk__in=removed_custom_attack_ids,
                    base_attack__isnull=True,
                ).delete()
            for base_attack_id in removed_base_attack_ids:
                base_attack = base_creature.attacks.filter(
                    pk=base_attack_id,
                ).first()
                if base_attack is None:
                    continue
                CharacterCreatureAttack.objects.update_or_create(
                    creature=card,
                    base_attack=base_attack,
                    defaults={
                        "name": base_attack.name,
                        "attack_type": base_attack.attack_type,
                        "attack_value": base_attack.attack_value,
                        "damage_dice_amount": base_attack.damage_dice_amount,
                        "damage_dice_faces": base_attack.damage_dice_faces,
                        "damage_flat_operator": base_attack.damage_flat_operator,
                        "damage_flat_bonus": base_attack.damage_flat_bonus,
                        "damage_type": base_attack.damage_type,
                        "notes": base_attack.notes,
                        "show_notes_as_damage": base_attack.show_notes_as_damage,
                        "append_notes_to_damage": base_attack.append_notes_to_damage,
                        "active": False,
                        "order": base_attack.order,
                    },
                )
            for base_attack, row, defaults in attack_rows_to_save:
                defaults["order"] = base_attack.order
                if row is None:
                    CharacterCreatureAttack.objects.create(
                        creature=card,
                        base_attack=base_attack,
                        **defaults,
                    )
                else:
                    for field_name, value in defaults.items():
                        setattr(row, field_name, value)
                    row.base_attack = base_attack
                    row.save(
                        update_fields=[
                            *attack_update_fields(defaults),
                            "base_attack",
                        ]
                    )
            for row, defaults in custom_attack_updates:
                for field_name, value in defaults.items():
                    setattr(row, field_name, value)
                row.save(update_fields=attack_update_fields(defaults))
            if new_attack_rows:
                CharacterCreatureAttack.objects.bulk_create(new_attack_rows)
        if update_note_visibility:
            card.hidden_skill_notes.set(hidden_skill_note_rows)
        if update_languages:
            base_language_write = {
                row.language_id: bool(row.can_write)
                for row in base_creature.languages.all()
            }
            existing_language_overrides = {
                row.language_id: row
                for row in card.language_overrides.all()
            }
            for language_id, base_can_write in base_language_write.items():
                desired_can_write = language_id in language_write_ids
                if desired_can_write == base_can_write:
                    card.language_overrides.filter(language_id=language_id).delete()
                else:
                    CharacterCreatureLanguage.objects.update_or_create(
                        creature=card,
                        language_id=language_id,
                        defaults={"can_write": desired_can_write},
                    )
            for language_id, override in existing_language_overrides.items():
                if language_id in base_language_write:
                    continue
                if language_id in remove_language_ids:
                    override.delete()
                    continue
                override.can_write = language_id in language_write_ids
                override.save(update_fields=["can_write"])
            known_language_ids = set(base_language_write) | {
                language_id
                for language_id in existing_language_overrides
                if language_id not in remove_language_ids
            }
            for language_id, can_write in requested_new_languages:
                if language_id in known_language_ids or language_id not in selected_new_languages:
                    continue
                CharacterCreatureLanguage.objects.create(
                    creature=card,
                    language=selected_new_languages[language_id],
                    can_write=can_write,
                )
                known_language_ids.add(language_id)
        if update_daemonic_powers:
            card.daemonic_power_additions.exclude(
                power_id__in=valid_daemonic_power_ids
            ).delete()
            existing_daemonic_power_ids = set(
                card.daemonic_power_additions.values_list("power_id", flat=True)
            )
            CharacterCreatureDaemonicPower.objects.bulk_create(
                [
                    CharacterCreatureDaemonicPower(
                        creature=card,
                        power_id=power_id,
                    )
                    for power_id in sorted(
                        valid_daemonic_power_ids - existing_daemonic_power_ids
                    )
                ],
                ignore_conflicts=True,
            )
        card.commands.all().delete()
        created_commands = list(
            CharacterCreatureCommand.objects.bulk_create(
                CharacterCreatureCommand(
                    creature=card,
                    command=command,
                    order=index,
                )
                for index, command in enumerate(commands)
            )
        )
        command_by_slug = {command.slug: command for command in created_commands}
        CharacterCreatureCommandPrerequisite.objects.bulk_create(
            CharacterCreatureCommandPrerequisite(
                command=command_by_slug[command.slug],
                prerequisite=command_by_slug[link.prerequisite.slug],
                alternative_group=link.alternative_group,
                order=link.order,
            )
            for command in commands
            for link in command.prerequisite_links.all()
            if command.slug in command_by_slug and link.prerequisite.slug in command_by_slug
        )
        card.trait_overrides.filter(training_trait_type__in=training_trait_types).exclude(
            trait_id__in=selected_training_trait_ids
        ).delete()
        card.trait_overrides.exclude(point_source="").delete()
        saved_trait_rows = {}
        for spec in selected_trait_specs:
            row, _created = CharacterCreatureTrait.objects.update_or_create(
                creature=card,
                trait=spec["trait"],
                defaults={
                    "base_trait": spec["base_trait"],
                    "trait_level": spec["level"],
                    "training_trait_type": spec["training_trait_type"],
                    "point_source": "",
                    "point_cost_override": spec["point_cost_override"],
                    "order": spec["order"],
                    "active": True,
                },
            )
            saved_trait_rows[row.trait_id] = row
        if saved_trait_rows:
            definitions = list(
                CreatureTraitChoiceDefinition.objects.filter(
                    trait_id__in=saved_trait_rows,
                    is_active=True,
                    target_kind=CreatureTraitChoiceDefinition.TargetKind.SKILL,
                )
                .prefetch_related("allowed_skills", "allowed_skill_categories")
            )
            posted_skill_ids = {
                _parse_positive_int(request.POST.get(f"creature_trait_choice_{definition.trait_id}_{definition.pk}"), 0)
                for definition in definitions
                if f"creature_trait_choice_{definition.trait_id}_{definition.pk}" in request.POST
            }
            skills_by_id = {
                skill.pk: skill
                for skill in Skill.objects.select_related("category").filter(pk__in={skill_id for skill_id in posted_skill_ids if skill_id})
            }
            for definition in definitions:
                trait_row = saved_trait_rows.get(definition.trait_id)
                if trait_row is None:
                    continue
                field_name = f"creature_trait_choice_{definition.trait_id}_{definition.pk}"
                if field_name not in request.POST:
                    continue
                if int(definition.max_choices or 0) * max(1, int(trait_row.trait_level or 1)) > 1:
                    # Multi-slot choices are managed by the dedicated choice dialog.
                    # A single training-form field must never collapse or clear them.
                    continue
                selected_skill_id = _parse_positive_int(request.POST.get(field_name), 0)
                existing_choices = CharacterCreatureTraitChoice.objects.filter(
                    character_creature_trait=trait_row,
                    definition=definition,
                )
                selected_skill = skills_by_id.get(selected_skill_id)
                if selected_skill is None or not _skill_allowed_for_creature_choice_definition(selected_skill, definition):
                    existing_choices.delete()
                    continue
                existing_choices.exclude(selected_skill=selected_skill).delete()
                CharacterCreatureTraitChoice.objects.get_or_create(
                    character_creature_trait=trait_row,
                    definition=definition,
                    selected_skill=selected_skill,
                )
        card.attribute_increases.all().delete()
        CharacterCreatureAttributeIncrease.objects.bulk_create(attribute_rows)

    card = CharacterCreature.objects.select_related("owner", "owner__owner", "creature", "source_binding", "quality").prefetch_related(
        "skill_overrides__skill",
        "attack_overrides__attack_type",
        "attack_overrides__base_attack",
        "trait_overrides__trait",
        "commands__command",
        "commands__prerequisite_links__prerequisite__command",
        "attribute_increases",
        "hidden_skill_notes",
    ).get(pk=card.pk)
    return JsonResponse(_render_creature_training_payload(request, card))


@login_required
@require_POST
def adjust_current_arcane_power(request, character_id: int):
    """Increase or decrease current arcane power without a full sheet reload."""
    character = _owned_character_or_404(request, character_id)
    action = request.POST.get("action")
    try:
        amount = max(1, int(request.POST.get("amount", "1")))
    except (TypeError, ValueError):
        amount = 1

    pool_key = request.POST.get("pool_key")
    if pool_key is not None:
        with transaction.atomic():
            character = Character.objects.select_for_update().get(
                pk=character.pk,
            )
            pool = next((
                entry for entry in character.additional_arcane_pools
                if entry["key"] == pool_key
            ), None)
            if pool is None or action not in {"spend", "restore"}:
                return JsonResponse({"ok": False}, status=400)
            delta = amount if action == "restore" else -amount
            pool["current"] = max(
                0, min(pool["capacity"], pool["current"] + delta),
            )
            pool["percent"] = (
                f"{pool['current'] / pool['capacity'] * 100:.2f}"
            )
            character.additional_arcane_power_current = {
                **(character.additional_arcane_power_current or {}),
                pool_key: pool["current"],
            }
            character.save(update_fields=["additional_arcane_power_current"])
        if _is_partial_request(request):
            return JsonResponse({"ok": True, "pool": pool})
        return redirect("character_sheet", character_id=character_id)

    from .engine.vampire_engine import VampireRules

    vampire_rules = VampireRules(character)
    if vampire_rules.is_vampire():
        resource = vampire_rules.resource_state()
        calculated_arcane_power = resource.maximum
        current_arcane_power = resource.intelligent
        resource_field = "vampire_intelligent_blood"
    else:
        calculated_arcane_power = max(
            0, character.engine.calculate_arcane_power(),
        )
        if calculated_arcane_power == float("inf"):
            if _is_partial_request(request):
                return JsonResponse({
                    "ok": True,
                    "current_arcane_power": "∞",
                    "current_arcane_power_max": "∞",
                    "resource_type": "arcane_power",
                })
            return redirect("character_sheet", character_id=character_id)
        current_arcane_power = character.current_arcane_power
        resource_field = "current_arcane_power"
    if current_arcane_power is None:
        current_arcane_power = calculated_arcane_power
    current_arcane_power = max(0, int(current_arcane_power))
    arcane_power_max = max(calculated_arcane_power, current_arcane_power)

    requested_current_arcane_power = request.POST.get("current_arcane_power")
    if requested_current_arcane_power is not None:
        try:
            current_arcane_power = max(0, min(arcane_power_max, int(requested_current_arcane_power)))
        except (TypeError, ValueError):
            pass
    elif action == "spend":
        current_arcane_power = max(0, current_arcane_power - amount)
    elif action == "restore":
        current_arcane_power = min(arcane_power_max, current_arcane_power + amount)

    setattr(character, resource_field, current_arcane_power)
    character.save(update_fields=[resource_field])

    if _is_partial_request(request):
        return JsonResponse(
            {
                "ok": True,
                "current_arcane_power": current_arcane_power,
                "current_arcane_power_max": arcane_power_max,
                "resource_type": "blood" if vampire_rules.is_vampire() else "arcane_power",
            }
        )

    return redirect("character_sheet", character_id=character_id)


@login_required
@require_POST
def cast_spell(request, character_id: int, spell_id: int):
    """Cast a known spell and atomically spend the selected KP or EP cost."""
    character = _owned_character_or_404(request, character_id)
    known_spell = get_object_or_404(
        CharacterSpell.objects.select_related("spell"),
        character=character,
        spell_id=spell_id,
    )
    result = character.get_magic_engine(refresh=True).cast_spell(
        known_spell.spell_id, cost_type=request.POST.get("cost_type", "kp"),
    )
    if not result.get("ok"):
        invalid_request_errors = {
            "unknown_spell", "not_enough_kp", "not_enough_ep",
            "not_enough_personal_fame_rank", "spell_not_found",
            "invalid_cost_selection",
        }
        status_code = (
            400 if result.get("error") in invalid_request_errors else 409
        )
        if _is_partial_request(request):
            return JsonResponse(result, status=status_code)
        messages.error(request, str(result.get("message") or "Zauber konnte nicht gewirkt werden."))
        return redirect("character_sheet", character_id=character_id)

    if _is_partial_request(request):
        character.refresh_from_db()
        context = _build_sheet_context_for_request(request, character)
        partials = []
        partial_keys = ["damage_panel", "spell_panel", "experience_panel"]
        if result.get("spent_personal_fame_rank"):
            partial_keys.append("fame_panel")
        for key in partial_keys:
            target_id, template_name = SHEET_PARTIAL_TEMPLATES[key]
            partials.append(
                {
                    "target": target_id,
                    "html": render_to_string(template_name, context, request=request),
                }
            )
        payload = {**result, "partials": partials}
        if result.get("spent_personal_fame_rank"):
            payload["reputationPoints"] = {
                "personal": character.reputation_personal_points,
                "group": character.reputation_group_points,
                "artefact": character.artefact_rank,
                "availablePersonalRank": context["effective_personal_fame_rank"],
            }
        return JsonResponse(payload)

    cost_label = (
        f"{result['spent_personal_fame_rank']} Persönlicher Ruhmrang"
        if result.get("spent_personal_fame_rank")
        else f"{result['spent_ep']} EP" if result.get("spent_ep")
        else f"{result['spent_kp']} KP"
    )
    messages.success(
        request, f"{result['spell_name']} gewirkt ({cost_label}).",
    )
    return redirect("character_sheet", character_id=character_id)


@login_required
@require_POST
def vampire_character_action(request, character_id: int, action: str):
    """Execute one explicit, actor-local vampire rules action."""
    from .engine.vampire_engine import VampireRuleError, VampireRules

    def number(name: str, default: int = 0) -> int:
        try:
            return int(request.POST.get(name, default))
        except (TypeError, ValueError):
            return int(default)

    try:
        action_result = None
        with transaction.atomic():
            character = get_object_or_404(
                Character.objects.select_for_update(),
                pk=character_id,
                owner=request.user,
            )
            rules = VampireRules(character)
            if action == "gain-blood":
                rules.gain_blood(
                    number("amount", 1),
                    intelligent=request.POST.get("blood_type") != "animal",
                )
            elif action == "adjust-animal-blood":
                action_result = rules.adjust_animal_blood(number("delta"))
            elif action == "spend-blood":
                rules.spend_intelligent_blood(
                    number("amount", 1),
                    enforce_potential=request.POST.get("enforce_potential", "1") != "0",
                )
            elif action == "sunrise":
                rules.sunrise(
                    animal_blood=number("animal_blood"),
                    intelligent_blood=number("intelligent_blood"),
                )
            elif action == "record-kill":
                rules.record_qualifying_kill()
            elif action == "activate-power":
                action_result = rules.activate_power(
                    number("power_id") or number("trait_id"),
                    blood_amount=number("blood_amount"),
                )
            elif action == "regenerate":
                aggravated = request.POST.get("hard_to_heal") == "1"
                action_result = rules.invest_regeneration(
                    None,
                    hard_to_heal=aggravated,
                    wound_grade=number("wound_grade", 1),
                    damage_type="total",
                    aggravated=aggravated,
                )
            elif action == "resolve-starvation":
                rules.resolve_starvation(
                    damage_type=request.POST.get("damage_type", ""),
                    wound_grade=number("wound_grade", 1),
                )
            elif action in {"sunlight", "holy-symbol", "aggravated-damage"}:
                rules.apply_damage(number("amount", 1), aggravated=True)
            elif action == "stake":
                rules.stake(
                    net_damage=number("net_damage"),
                    constitution=number("constitution"),
                )
            elif action == "behead":
                rules.behead(confirmed=request.POST.get("confirmed") == "1")
            elif action == "blood-baptism":
                rules.blood_baptism(
                    success=request.POST.get("success") == "1",
                    extra_blood=number("extra_blood"),
                )
            elif action == "blood-sacrament":
                rules.blood_sacrament(
                    number("blood_amount", 1),
                    duration_rounds=(number("duration_rounds") or None),
                )
            elif action == "advance-round":
                rules.advance_round()
            elif action == "blood-ritual":
                rules.blood_ritual(
                    request.POST.getlist("candidate_power_ids"),
                    victim_destroyed=request.POST.get("victim_destroyed") == "1",
                )
            elif action == "learn-power":
                rules.learn_power(
                    number("power_id"),
                    without_weakness=request.POST.get("without_weakness") == "1",
                )
            elif action == "buyoff-weakness":
                rules.buy_off_associated_weakness(number("power_id"))
            elif action == "purchase-age":
                rules.purchase_age_cycle()
            elif action == "purchase-capacity":
                rules.purchase_capacity(number("amount", 1))
            else:
                raise VampireRuleError("Unbekannte Vampiraktion.")
        if action == "adjust-animal-blood" and _is_partial_request(request):
            return JsonResponse(
                {
                    "ok": True,
                    "intelligent_blood": action_result.intelligent,
                    "animal_blood": action_result.animal,
                    "total_blood": action_result.total,
                    "capacity": action_result.maximum,
                }
            )
        if action == "regenerate" and _is_partial_request(request):
            return JsonResponse(
                {
                    "ok": True,
                    "healed": action_result["healed"],
                    "current_stun_damage": character.current_stun_damage,
                    "current_lethal_damage": character.current_lethal_damage,
                    "current_aggravated_damage": character.current_aggravated_damage,
                    "intelligent_blood": action_result["resource"].intelligent,
                    "animal_blood": action_result["resource"].animal,
                    "total_blood": action_result["resource"].total,
                    "capacity": action_result["resource"].maximum,
                }
            )
        if action == "activate-power" and _is_partial_request(request):
            character.refresh_from_db()
            context = _build_sheet_context_for_request(request, character)
            target_id, template_name = SHEET_PARTIAL_TEMPLATES["damage_panel"]
            return JsonResponse(
                {
                    "ok": True,
                    "power_name": action_result["power"].name,
                    "spent_blood": action_result["spent_blood"],
                    "intelligent_blood": action_result["resource"].intelligent,
                    "partials": [
                        {
                            "target": target_id,
                            "html": render_to_string(template_name, context, request=request),
                        }
                    ],
                }
            )
        messages.success(request, "Vampiraktion wurde angewendet.")
    except VampireRuleError as exc:
        if _is_partial_request(request):
            message = " ".join(exc.messages)
            return JsonResponse({"ok": False, "error": message, "message": message}, status=400)
        messages.error(request, " ".join(exc.messages))
    return redirect("character_sheet", character_id=character_id)


@login_required
@require_POST
def vampire_character_creature_action(request, pk: int, action: str):
    """Execute an actor-local vampire action for a concrete character creature."""
    from .engine.vampire_engine import VampireRuleError, VampireRules

    def number(name: str, default: int = 0) -> int:
        try:
            return int(request.POST.get(name, default))
        except (TypeError, ValueError):
            return int(default)

    try:
        with transaction.atomic():
            creature = get_object_or_404(
                CharacterCreature.objects.select_for_update().select_related("owner", "creature"),
                pk=pk,
                owner__owner=request.user,
            )
            rules = VampireRules(creature)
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
                    damage_type="T",
                    aggravated=request.POST.get("aggravated") == "1",
                )
            elif action == "resolve-starvation":
                rules.resolve_starvation(damage_type="T", wound_grade=number("wound_grade", 1))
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
            else:
                raise VampireRuleError("Unbekannte Vampiraktion.")
        messages.success(request, "Vampiraktion wurde angewendet.")
    except VampireRuleError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("character_sheet", character_id=creature.owner_id if 'creature' in locals() else request.POST.get("character_id"))


@login_required
@require_POST
def activate_character_lesson(request, character_id: int, lesson_id: int):
    """Activate an owned lesson and apply all technically supported costs atomically."""
    character = _owned_character_or_404(request, character_id)
    selected_cost_group = None
    raw_cost_group = request.POST.get("cost_group")
    if raw_cost_group not in {None, ""}:
        try:
            selected_cost_group = int(raw_cost_group)
        except (TypeError, ValueError):
            return JsonResponse(
                {
                    "ok": False,
                    "error": "invalid_cost_selection",
                    "message": "Ungültige Kostengruppe.",
                },
                status=400,
            )

    manual_costs_confirmed = str(request.POST.get("confirm_manual_costs", "")).lower() in {
        "1",
        "true",
        "on",
        "yes",
    }
    result = activate_lesson(
        character,
        lesson_id,
        selected_cost_group,
        manual_costs_confirmed=manual_costs_confirmed,
    )
    if not result.get("ok"):
        status_code = 400 if result.get("error") in {
            "unknown_lesson",
            "requirements_not_met",
            "invalid_cost_selection",
            "manual_confirmation_required",
            "not_enough_kp",
            "potential_exceeded",
        } else 409
        if _is_partial_request(request):
            return JsonResponse(result, status=status_code)
        messages.error(request, str(result.get("message") or "Lektion konnte nicht aktiviert werden."))
        return redirect("character_sheet", character_id=character_id)

    if _is_partial_request(request):
        character.refresh_from_db()
        context = _build_sheet_context_for_request(
            request, character, include_learning_catalog=True,
        )
        partials = []
        for key in (
            "damage_panel", "lesson_panel", "experience_panel",
            "fame_panel", "learning_budget",
        ):
            target_id, template_name = SHEET_PARTIAL_TEMPLATES[key]
            partials.append(
                {
                    "target": target_id,
                    "html": render_to_string(template_name, context, request=request),
                }
            )
        return JsonResponse({
            **result,
            "partials": partials,
            "reputationPoints": {
                "personal": character.reputation_personal_points,
                "group": character.reputation_group_points,
                "artefact": character.artefact_rank,
                "availablePersonalRank": context["effective_personal_fame_rank"],
            },
        })

    manual = result.get("manual_costs") or []
    suffix = f" Manuell zu behandeln: {', '.join(manual)}." if manual else ""
    messages.success(
        request,
        f"{result['lesson_name']} aktiviert ({result['spent_kp']} KP).{suffix}",
    )
    return redirect("character_sheet", character_id=character_id)


@login_required
@require_POST
def adjust_money(request, character_id: int):
    """Apply a signed money delta while keeping balance non-negative."""
    character = _owned_character_or_404(request, character_id)
    try:
        delta = int(request.POST.get("delta", "0"))
    except (TypeError, ValueError):
        delta = 0

    if delta:
        character.money = max(0, character.money + delta)
        character.save(update_fields=["money"])

    if _is_partial_request(request):
        return _sheet_partials_response(request, character, "wallet_panel")
    return redirect("character_sheet", character_id=character_id)


@login_required
@require_POST
@transaction.atomic
def adjust_experience(request, character_id: int):
    """Apply an experience delta, optionally only to current experience."""
    character = get_object_or_404(
        Character.objects.select_for_update().select_related("race"),
        pk=character_id, owner=request.user,
    )
    if character.unlimited_ep:
        if _is_partial_request(request):
            return _experience_partials_response(request, character)
        messages.info(request, "Dieser NPC hat keinen EP-Vorrat.")
        return redirect("character_sheet", character_id=character_id)
    raw_delta = str(request.POST.get("delta", "0") or "0").strip()
    current_only = raw_delta.startswith("*") or raw_delta.endswith("*")
    if current_only:
        if raw_delta.startswith("*"):
            raw_delta = raw_delta[1:]
        if raw_delta.endswith("*"):
            raw_delta = raw_delta[:-1]
        raw_delta = raw_delta.strip()
    try:
        delta = int(raw_delta)
    except (TypeError, ValueError):
        delta = 0
    if current_only:
        delta = -delta

    if delta:
        update_fields = ["current_experience"]
        if delta > 0 and not current_only:
            delta = character.engine.modifier_engine.resolve_experience_gain(
                delta, character.experience_effect_uses,
            )
            update_fields.append("experience_effect_uses")
        character.current_experience = max(
            0, character.current_experience + delta,
        )
        if not current_only:
            character.overall_experience = max(
                0, character.overall_experience + delta,
            )
            update_fields.append("overall_experience")
        character.save(update_fields=update_fields)

    if _is_partial_request(request):
        return _experience_partials_response(request, character)
    return redirect("character_sheet", character_id=character_id)


def _experience_partials_response(
    request, character: Character,
) -> JsonResponse:
    """Refresh EP displays without rebuilding unrelated sheet data."""
    character.get_engine(
        refresh=True,
        runtime_attribute_adjustments=_temporary_attribute_adjustments(
            request, character.pk,
        ),
    )
    context = {
        "character": character,
        "learn_magic_slot_summary": (
            character.get_magic_engine().get_spell_learning_slot_summary()
        ),
        "learn_free_language_remaining": 0,
    }
    return JsonResponse({
        "ok": True,
        "characterId": character.pk,
        "experienceEffectUses": character.experience_effect_uses,
        "partials": _render_sheet_partials(
            request, context, ("experience_panel", "learning_budget"),
        ),
        "openItemTransferCount": ItemTransfer.objects.filter(
            recipient=character, status=ItemTransfer.Status.PENDING,
        ).count(),
    })


@login_required
@require_POST
def apply_learning(request, character_id: int):
    """Apply learn-menu upgrades by spending current experience points."""
    character = _owned_character_or_404(request, character_id)

    level, message = process_learning_submission(character, request.POST)
    if _is_partial_request(request):
        character.refresh_from_db()
        return JsonResponse(
            {
                "ok": True,
                "level": level,
                "message": message,
                "learningFeedback": {"level": level, "message": message},
                "currentExperience": int(character.current_experience),
                "usedExperience": int(character.used_experience),
                "deferredPartialsUrl": (
                    f"{reverse('character_sheet_external_refresh', args=[character.id])}?force=1&learning=1"
                    if level != "error"
                    else ""
                ),
                "learningPanelHtml": "",
                "partials": [],
            }
        )
    request.session["skip_magic_sync_once"] = True
    if level == "error":
        messages.error(request, message)
    elif level == "info":
        messages.info(request, message)
    else:
        messages.success(request, message)
    return redirect("character_sheet", character_id=character.id)


@login_required
@require_POST
def create_shop_item(request, character_id: int):
    """Create a custom shop item and optional armor or weapon detail records."""
    character = _owned_character_or_404(request, character_id)
    create_custom_shop_item(request.POST, request.FILES)
    return redirect("character_sheet", character_id=character.id)


@login_required
@require_POST
@transaction.atomic
def update_character_item_runes(request, pk: int):
    """Persist one owned-item modification dialog for a supported inventory entry."""
    character_item = _owned_character_item_or_404(request, pk)
    character_item = CharacterItem.objects.select_for_update(
        of=("self",)).select_related("item", "owner", "original_owner_character").get(pk=character_item.pk)
    if item_is_pending(character_item):
        return JsonResponse({"ok": False, "error": "item_pending"}, status=409) \
            if _is_partial_request(request) else redirect("character_sheet", character_id=character_item.owner_id)
    if character_item.owner_id != character_item.original_owner_character_id:
        if _is_partial_request(request):
            return JsonResponse(
                {"ok": False, "error": "original_owner_required", "message": "Nur der Ursprungsbesitzer darf dieses Item modifizieren."},
                status=403,
            )
        messages.error(request, "Nur der Ursprungsbesitzer darf dieses Item modifizieren.")
        return redirect("character_sheet", character_id=character_item.owner_id)
    if not apply_character_item_modifications(character_item, request.POST, request.FILES):
        if _is_partial_request(request):
            return JsonResponse({"ok": False, "error": "modification_failed"}, status=400)
        return redirect("character_sheet", character_id=character_item.owner_id)

    if _is_partial_request(request):
        return _sheet_partials_response(
            request,
            character_item.owner,
            *SHEET_LEARNING_PARTIAL_KEYS,
        )
    return redirect("character_sheet", character_id=character_item.owner_id)


def _shop_cart_partial_keys(character, payload, buy_key, sell_key):
    """Select inventory, wallet and the dependencies of traded items."""
    def entry_ids(key, field):
        entries = payload.get(key) or []
        if not isinstance(entries, list):
            return []
        return [
            int(entry[field]) for entry in entries
            if isinstance(entry, dict) and str(entry.get(field, "")).isdigit()
        ]

    bought_items = list(Item.objects.filter(
        pk__in=entry_ids(buy_key, "id"),
    ).select_related("item_type"))
    sold_items = list(CharacterItem.objects.filter(
        owner=character,
        pk__in=entry_ids(sell_key, "character_item_id"),
    ).select_related("item", "item__item_type"))
    keys = ["inventory_panel", "wallet_panel", "shop_sell_panel"]
    items = [*bought_items, *(owned.item for owned in sold_items)]
    if CreatureSourceBinding.objects.filter(
        active=True, item_trigger_id__in=[item.pk for item in items],
    ).exists():
        _append_partial_key(keys, "card_hand")
    if any(item.weight for item in items) or sold_items:
        _append_partial_key(keys, "load_panel")
        if character.carry_load_enabled:
            for key in ("skills_panel", "core_stats_panel", "movement_panel",
                        "armor_panel", "weapon_panel", "battle_calculator"):
                _append_partial_key(keys, key)
    for item in items:
        if item.item_type.is_weapon:
            _append_partial_key(keys, "weapon_panel")
        if item.item_type.is_armor or item.item_type.is_shield:
            _append_partial_key(keys, "armor_panel")
    for owned in sold_items:
        if (
            owned.equipped or owned.magic_effects_without_equipping
            or owned.rune_effects_without_equipping
        ):
            for key in _equipment_action_partial_keys(owned):
                _append_partial_key(keys, key)
    effects = [
        *ItemSemanticEffect.objects.filter(
            item_id__in=[item.pk for item in items],
        ),
        *CharacterItemSemanticEffect.objects.filter(
            character_item__in=sold_items,
        ),
    ]
    for key in _item_semantic_effect_toggle_partial_keys(effects):
        _append_partial_key(keys, key)
    return tuple(keys)


@loading_sheet()
def _add_shop_cart_partials(
    request, character, response_payload, partial_keys,
):
    if set(partial_keys) <= {
        "inventory_panel", "wallet_panel", "shop_sell_panel", "load_panel",
    }:
        expire_due_transfers()
        _engine_after_unwieldable_weapon_cleanup(
            character, _temporary_attribute_adjustments(request, character.pk),
        )
        context = build_trade_context(
            character, include_load="load_panel" in partial_keys,
        )
    else:
        context = _build_sheet_context_for_request(
            request, character,
            include_learning_catalog="learning_budget" in partial_keys,
        )
    response_payload["partials"] = _render_sheet_partials(
        request, context, partial_keys,
    )
    response_payload["signature"] = (
        _character_external_sheet_signature(character)
    )
    if "armor_panel" in partial_keys:
        response_payload["bodyArmor"] = _body_armor_payload(character)


@login_required
@require_POST
def buy_shop_cart(request, character_id: int):
    """Buy the cart atomically and refresh affected sheet fragments."""
    character = _owned_character_or_404(request, character_id)
    payload = _read_json_payload(request)
    if not payload:
        return JsonResponse(
            {"ok": False, "error": "invalid_payload"}, status=400,
        )
    partial_keys = _shop_cart_partial_keys(
        character, payload, "items", "sell_items",
    )
    response_payload, status_code = buy_shop_cart_payload(character, payload)
    if response_payload.get("ok"):
        _add_shop_cart_partials(
            request, character, response_payload, partial_keys,
        )
    return JsonResponse(response_payload, status=status_code)


@login_required
@require_POST
def sell_shop_cart(request, character_id: int):
    """Sell the cart atomically and refresh affected sheet fragments."""
    character = _owned_character_or_404(request, character_id)
    payload = _read_json_payload(request)
    if not payload:
        return JsonResponse(
            {"ok": False, "error": "invalid_payload"}, status=400,
        )
    partial_keys = _shop_cart_partial_keys(
        character, payload, "buy_items", "items",
    )
    response_payload, status_code = sell_shop_cart_payload(character, payload)
    if response_payload.get("ok"):
        _add_shop_cart_partials(
            request, character, response_payload, partial_keys,
        )
    return JsonResponse(response_payload, status=status_code)


@login_required
@require_POST
def trade_shop_cart(request, character_id: int):
    """Process one mixed shop cart with buys and sells atomically."""
    character = _owned_character_or_404(request, character_id)
    payload = _read_json_payload(request)
    if not payload:
        return JsonResponse(
            {"ok": False, "error": "invalid_payload"}, status=400,
        )
    partial_keys = _shop_cart_partial_keys(
        character, payload, "buy_items", "sell_items",
    )
    response_payload, status_code = trade_shop_cart_payload(character, payload)
    if response_payload.get("ok"):
        _add_shop_cart_partials(
            request, character, response_payload, partial_keys,
        )
    return JsonResponse(response_payload, status=status_code)


def impressum(request):
    """Render imprint page using configurable operator metadata."""
    return render(request, "legal/impressum.html", _legal_context())


def datenschutz(request):
    """Render privacy page with minimal data-processing information."""
    return render(request, "legal/datenschutz.html", _legal_context())


DEBUG_CARD_TYPES = {
    "creature": "Kreaturen",
    "divine": "Gottheiten",
    "druid": "Druiden",
    "shaman": "Schamanen",
}


def _debug_card_label(source, card_type: str) -> str:
    if card_type in {"druid", "shaman"}:
        entity = source.entity
        label = entity.card_name or entity.name
        return f"{entity.entity_type}: {label}" if card_type == "shaman" else label
    return getattr(source, "card_name", "") or source.name


def _debug_card_option(source, card_type: str) -> dict[str, str]:
    label = _debug_card_label(source, card_type)
    metadata = (
        source.entity if card_type in {"druid", "shaman"} else source
    )
    creature_type = getattr(source, "creature_type", None) if card_type == "creature" else None
    return {
        "id": str(source.pk),
        "slug": getattr(source, "slug", ""),
        "label": label,
        "group_key": f"creature-type-{creature_type.pk}" if creature_type else "creature-type-none",
        "group_label": creature_type.name if creature_type else "Ohne Kreaturentyp",
        "search": " ".join(
            str(value or "")
            for value in (
                label,
                getattr(source, "name", ""),
                getattr(source, "slug", ""),
                getattr(metadata, "pantheon", ""),
                getattr(getattr(source, "school", None), "name", ""),
                getattr(getattr(source, "creature_type", None), "name", ""),
                getattr(metadata, "description", ""),
            )
        ).lower(),
    }


def _debug_card_sources(card_type: str, *, for_render: bool = False):
    if card_type == "divine":
        sources = DivineEntity.objects.select_related(
            "school", "pantheon", "entity_type",
        )
        if for_render:
            sources = sources.prefetch_related("aspects__aspect")
        return sources.order_by("pantheon__name", "name", "id")
    if card_type == "druid":
        sources = DruidCult.objects.select_related("school", "entity")
        if for_render:
            sources = sources.prefetch_related("aspects__aspect")
        return sources.order_by("name", "id")
    if card_type == "shaman":
        sources = ShamanPatron.objects.select_related(
            "school", "entity", "entity__entity_type",
        )
        if for_render:
            sources = sources.prefetch_related("aspects")
        return sources.order_by("entity__entity_type__name", "name", "id")
    return Creature.objects.select_related("quality", "creature_type").order_by(
        F("creature_type__sort_order").asc(nulls_last=True),
        F("creature_type__name").asc(nulls_last=True),
        "name",
        "id",
    )


def _debug_find_card_source(sources, requested_ref: str):
    if requested_ref:
        for source in sources:
            if str(source.pk) == requested_ref or getattr(source, "slug", "") == requested_ref:
                return source
    return sources[0] if sources else None


def _debug_get_card_source(card_type: str, requested_ref: str):
    """Fetch only the card requested by the lazy gallery endpoint."""
    if not requested_ref:
        return None
    sources = _debug_card_sources(card_type, for_render=True)
    source = sources.filter(pk=int(requested_ref)).first() if requested_ref.isdecimal() else None
    return source or sources.filter(slug=requested_ref).first()


def _debug_god_card_context(source, card_type: str) -> dict[str, object]:
    entity = source if card_type == "divine" else source.entity
    if card_type == "divine":
        kind_label = _divine_entity_card_kind_label(source)
        typebar = entity.pantheon.name if entity.pantheon_id else ""
        ability = entity.g_ability
        aspects = [entry.aspect for entry in source.aspects.all() if entry.aspect_id and entry.is_starting_aspect]
        holo_kind = "god"
    elif card_type == "druid":
        kind_label = "Krafttier"
        typebar = source.name
        ability = entity.g_ability or entity.description
        aspects = [entry.aspect for entry in source.aspects.all() if entry.aspect_id and entry.is_starting_aspect]
        holo_kind = "power-animal"
    else:
        kind_label = (
            "Totem" if entity.entity_type.slug == "power-animal"
            else entity.entity_type.name
        )
        typebar = (
            source.school.name if source.school_id else entity.entity_type.name
        )
        ability = entity.g_ability or entity.description
        aspects = list(source.aspects.all().order_by("name", "id"))
        holo_kind = (
            "ancestor-spirit"
            if entity.entity_type.slug == "ancestor-spirit" else "power-animal"
        )

    image_url = entity.god_image.url if entity.god_image else ""
    return {
        "divine_entity": entity,
        "card_aspects": aspects,
        "selected_divine_card_image_url": image_url,
        "selected_divine_card_title": entity.card_name or entity.name,
        "selected_divine_card_kind_label": kind_label,
        "selected_divine_card_kind_value": "",
        "selected_divine_card_kind_options": [],
        "selected_divine_card_typebar": typebar,
        "selected_divine_card_ability": ability,
        "selected_divine_card_fluff": entity.fluff,
        "selected_divine_card_aspects": aspects,
        "selected_divine_card_show_aspect_placeholder": False,
        "selected_divine_card_aspect_placeholders": [],
        "selected_divine_card_aspect_options": [],
        "selected_divine_card_editable": False,
        "selected_divine_card_update_url": "",
        "selected_divine_binding": None,
        "selected_divine_card_holo": True,
        "selected_divine_card_holo_kind": holo_kind,
    }


def _debug_render_card_html(request, source, card_type: str) -> str:
    if source is None:
        return ""
    if card_type == "creature":
        return render_to_string(
            "charsheet/partials/_creature_card.html",
            {"creature_card": CreatureEngine(source).card_context(), "request": request},
            request=request,
        )
    return render_to_string(
        "charsheet/partials/_god_card.html",
        {**_debug_god_card_context(source, card_type), "request": request},
        request=request,
    )


def debug_creature_card(request):
    """Render a searchable gallery for the existing card templates."""
    requested_type = str(request.GET.get("type") or "").strip().lower()
    card_type = requested_type if requested_type in DEBUG_CARD_TYPES else "creature"
    legacy_ref = str(request.GET.get("creature") or request.GET.get("slug") or "").strip()
    requested_ref = str(request.GET.get("card") or legacy_ref).strip()
    search_query = str(request.GET.get("q") or "").strip()

    if request.GET.get("fragment") == "1":
        source = _debug_get_card_source(card_type, requested_ref)
        if source is None:
            return JsonResponse({"ok": False, "error": "card_not_found"}, status=404)
        return JsonResponse(
            {
                "ok": True,
                "html": _debug_render_card_html(request, source, card_type),
                "label": _debug_card_label(source, card_type),
            }
        )

    sources = list(_debug_card_sources(card_type))
    options = [_debug_card_option(source, card_type) for source in sources]
    query_terms = search_query.lower().split()
    selected_source = _debug_find_card_source(sources, requested_ref) if requested_ref else None
    cards = []
    for source, option in zip(sources, options):
        option["url_ref"] = option["slug"] or option["id"]
        option["matches_query"] = all(term in option["search"] for term in query_terms)
        option["html"] = (
            _debug_render_card_html(request, source, card_type)
            if selected_source is not None and source.pk == selected_source.pk
            else ""
        )
        option["is_loaded"] = bool(option["html"])
        cards.append(option)

    groups = []
    groups_by_key = {}
    for card in cards:
        group_key = card["group_key"] if card_type == "creature" else "all"
        if group_key not in groups_by_key:
            group = {
                "key": group_key,
                "label": card["group_label"] if card_type == "creature" else "",
                "cards": [],
            }
            groups_by_key[group_key] = group
            groups.append(group)
        groups_by_key[group_key]["cards"].append(card)

    card_tabs = [
        {
            "type": option_type,
            "label": label,
            "is_active": option_type == card_type,
        }
        for option_type, label in DEBUG_CARD_TYPES.items()
    ]
    return render(
        request,
        "charsheet/debug_creature_card.html",
        {
            "debug_card_type": card_type,
            "debug_card_type_label": DEBUG_CARD_TYPES[card_type],
            "debug_card_tabs": card_tabs,
            "debug_cards": cards,
            "debug_card_groups": groups,
            "debug_card_query": search_query,
            "debug_card_selected": selected_source,
            "debug_card_selected_ref": getattr(selected_source, "slug", "") or getattr(selected_source, "pk", ""),
            "debug_card_count": len(options),
            "debug_filtered_count": sum(1 for option in options if option["matches_query"]),
        },
    )


def encyclopedia(request):
    divine_entities = list(
        DivineEntity.objects.select_related(
            "school", "pantheon", "entity_type",
        )
        .prefetch_related("aspects__aspect")
        .order_by("name")
    )
    selected_entity_id = request.GET.get("entity")
    divine_entity = None
    if selected_entity_id:
        divine_entity = next(
            (
                entity
                for entity in divine_entities
                if str(entity.pk) == str(selected_entity_id)
            ),
            None,
        )
    if divine_entity is None and divine_entities:
        divine_entity = divine_entities[0]

    card_aspects = []
    if divine_entity is not None:
        card_aspects = [
            entry.aspect
            for entry in divine_entity.aspects.all()
            if entry.aspect_id and entry.is_starting_aspect
        ]

    return render(
        request,
        "charsheet/encyclopedia.html",
        {
            "divine_entity": divine_entity,
            "divine_entities": divine_entities,
            "card_aspects": card_aspects,
            "encyclopedia_sections": [
                {
                    "key": "divine_entities",
                    "label": "Gottheiten",
                    "url": request.path,
                    "is_active": True,
                },
            ],
        },
    )
