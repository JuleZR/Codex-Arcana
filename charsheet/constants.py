# STAT Slugs
INITIATIVE = "initiative"
ARCANE_POWER = "arcane_power"
POTENTIAL = "potential"
CHARACTER_SIZE_CLASS = "size_class"
WOUND_STAGE = "wound_stage"
WOUND_STAGE_TARGET_PREFIX = f"{WOUND_STAGE}:"
WOUND_STAGE_POSITION_METADATA_KEY = "wound_stage_position"
WOUND_STAGE_DEFINITIONS = (
    ("angeschlagen", "Angeschlagen", 0),
    ("verletzt", "Verletzt", -2),
    ("verwundet", "Verwundet", -4),
    ("schwer_verwundet", "Schwer verwundet", -6),
    ("ausser_gefecht", "Ausser Gefecht", 0),
    ("koma", "Koma", 0),
)
WOUND_STAGE_POSITION_CHOICES = (
    ("unverletzt", "Unverletzt"),
    *((key, label) for key, label, _penalty in WOUND_STAGE_DEFINITIONS),
)
WOUND_PENALTY_IGNORE = "wound_penalty_ignore"
CAN_ACT_WHILE_OUT_OF_ACTION = "can_act_while_out_of_action"
COMA_IGNORE = "coma_ignore"
VAMPIRE_REGENERATION = "vampire_regeneration"
VAMPIRE_STRENGTH_OVER_RACE_MAXIMUM = "vampire_strength_over_race_maximum"
VAMPIRE_POWER_MANUAL_ACTIVATION = "vampire_power_manual_activation"
VAMPIRE_POWER_BLOOD_THEFT = "vampire_power_blood_theft"
VAMPIRE_POWER_BLOOD_SACRAMENT = "vampire_power_blood_sacrament"
VAMPIRE_POWER_ATTRIBUTE_BOOST = "vampire_power_attribute_boost"
ALCHEMIST_ALMANAC = "alchemist_almanac"
# Classification only; independent of name display and social status.
HEROIC_LINEAGE = "heroic_lineage"
ALCHEMICAL_BREW_LEARNING_SLOT = "alchemical_brew"
CP_BUDGET = "cp_budget"
WOUND_PENALTY_MOD = "wound_penalty_mod"
ARMOR_PENALTY_IGNORE = "armor_penalty_ignore"
SHIELD_PENALTY_IGNORE = "shield_penalty_ignore"
RULE_FLAG_TARGET_KIND = "rule_flag"
DEFENSE_VW = "vw"
DEFENSE_GW = "gw"
DEFENSE_SR = "sr"
DEFENSE_RS = "rs"
ARMOR_ENCUMBRANCE = "armor_encumbrance"
SHIELD_ENCUMBRANCE = "shield_encumbrance"
MELEE_MANEUVERS = "melee_maneuvers"
RELOAD_TIME = "reload_time"
WEAPON_RELOAD_TIME = "weapon_reload_time"
RELOAD_TIME_CHOICES = (
    (RELOAD_TIME, "Nachladezeit (alle Waffen)"),
    (WEAPON_RELOAD_TIME, "Nachladezeit (nur diese Waffe)"),
)
WEAPON_DAMAGE = "weapon_damage"
WEAPON_DAMAGE_DICE = "weapon_damage_dice"
WEAPON_APPLY_STRENGTH = "weapon_apply_strength"
WEAPON_MANEUVER_DAMAGE = "weapon_maneuver_damage"
WEAPON_MASTERY_BONUS = "weapon_mastery_bonus"
WEAPON_MASTERY_EFFECT_DESCRIPTION = "Waffenmeister-Bonus +1/+1"

STAT_SLUG_CHOICES = [
    (INITIATIVE, "Initiative"),
    (ARCANE_POWER, "Arkane Macht"),
    (POTENTIAL, "Potenzial"),
    (CHARACTER_SIZE_CLASS, "Charakter-Größenklasse"),
    (WOUND_STAGE, "Wundstufe"),
    (WOUND_PENALTY_MOD, "Wundmalus ver\u00e4ndern"),
    (DEFENSE_VW, "VW"),
    (DEFENSE_GW, "GW"),
    (DEFENSE_SR, "SR"),
    (DEFENSE_RS, "RS"),
    (ARMOR_ENCUMBRANCE, "Belastung dieser R\u00FCstung"),
    (SHIELD_ENCUMBRANCE, "Belastung dieses Schilds"),
    (MELEE_MANEUVERS, "Manöver mit dieser Waffe"),
    (WEAPON_DAMAGE, "Schaden mit dieser Waffe"),
    (WEAPON_DAMAGE_DICE, "Zusaetzliche Schadenswuerfel mit dieser Waffe"),
]

RULE_FLAG_CHOICES = [
    (HEROIC_LINEAGE, "Heldensohn / heroische Abstammung (Klassifikation)"),
    (WOUND_PENALTY_IGNORE, "Wundmalus ignorieren"),
    (CAN_ACT_WHILE_OUT_OF_ACTION, "Bei 'Außer Gefecht' weiter handeln"),
    (COMA_IGNORE, "Koma ignorieren"),
    (VAMPIRE_STRENGTH_OVER_RACE_MAXIMUM, "Stärke über Rassenmaximum steigern"),
    (VAMPIRE_POWER_MANUAL_ACTIVATION, "Vampirkraft: manuelle Aktivierung"),
    (VAMPIRE_POWER_BLOOD_THEFT, "Vampirkraft: Blutraub"),
    (VAMPIRE_POWER_BLOOD_SACRAMENT, "Vampirkraft: Blutsakrament"),
    (VAMPIRE_POWER_ATTRIBUTE_BOOST, "Vampirkraft: Attributssteigerung"),
    (VAMPIRE_REGENERATION, "Vampirische Regeneration"),
    (ALCHEMIST_ALMANAC, "Alchemistenalmanach"),
    (ARMOR_PENALTY_IGNORE, "Belastung ignorieren"),
    (SHIELD_PENALTY_IGNORE, "Schildmalus ignorieren"),
    (WEAPON_APPLY_STRENGTH, "Stärkemodifikator auf Waffenschaden anwenden"),
]

VALID_STAT_SLUGS = {
    INITIATIVE,
    ARCANE_POWER,
    POTENTIAL,
    CHARACTER_SIZE_CLASS,
    WOUND_STAGE,
    WOUND_PENALTY_IGNORE,
    CAN_ACT_WHILE_OUT_OF_ACTION,
    COMA_IGNORE,
    VAMPIRE_STRENGTH_OVER_RACE_MAXIMUM,
    VAMPIRE_POWER_MANUAL_ACTIVATION,
    VAMPIRE_POWER_BLOOD_THEFT,
    VAMPIRE_POWER_BLOOD_SACRAMENT,
    VAMPIRE_POWER_ATTRIBUTE_BOOST,
    VAMPIRE_REGENERATION,
    ALCHEMIST_ALMANAC,
    WOUND_PENALTY_MOD,
    ARMOR_PENALTY_IGNORE,
    SHIELD_PENALTY_IGNORE,
    DEFENSE_VW,
    DEFENSE_GW,
    DEFENSE_SR,
    DEFENSE_RS,
    ARMOR_ENCUMBRANCE,
    SHIELD_ENCUMBRANCE,
    MELEE_MANEUVERS,
    WEAPON_DAMAGE,
    WEAPON_DAMAGE_DICE,
}

SOURCE_ITEM_RUNE = "item_rune"
RUNE_CRAFTER_LEVEL = "rune_crafter_level"
VAMPIRE_ANCHOR_TRAIT_SLUG = "adv_vampire"
VAMPIRE_ANCHOR_TRAIT_SLUG = "adv_vampire"

# Vampirism runtime state.  These choices live with the other cross-domain
# constants so Character, Creature and GM-card models do not depend on each
# other's modules.
VAMPIRE_STATE_ACTIVE = "active"
VAMPIRE_STATE_TORPOR = "torpor"
VAMPIRE_STATE_DESTROYED = "destroyed"
VAMPIRE_STATE_CHOICES = (
    (VAMPIRE_STATE_ACTIVE, "Active"),
    (VAMPIRE_STATE_TORPOR, "Torpor"),
    (VAMPIRE_STATE_DESTROYED, "Destroyed"),
)
VAMPIRE_STATE_UI_LABELS = {
    VAMPIRE_STATE_ACTIVE: "Aktiv",
    VAMPIRE_STATE_TORPOR: "Starre",
    VAMPIRE_STATE_DESTROYED: "Vernichtet",
}

VAMPIRE_MODE_INHERIT = "inherit"
VAMPIRE_MODE_ENABLE = "enable"
VAMPIRE_MODE_DISABLE = "disable"
VAMPIRE_MODE_CHOICES = (
    (VAMPIRE_MODE_INHERIT, "Inherit from template"),
    (VAMPIRE_MODE_ENABLE, "Enable vampirism"),
    (VAMPIRE_MODE_DISABLE, "Disable vampirism"),
)

# School Slugs
SCHOOL_ARCANE = "arcane"
SCHOOL_DIVINE = "divine"
SCHOOL_COMBAT = "combat"

# Backward-compatible aliases used throughout the existing codebase and tests.
SCHOOL_MAGIC = SCHOOL_ARCANE

SCHOOL_TYPE_CHOICES = [
    (SCHOOL_ARCANE, "Magieschule"),
    (SCHOOL_DIVINE, "Klerikale Schule"),
    (SCHOOL_COMBAT, "Kampfschule"),
]

VALID_SCHOOL_TYPE_SLUGS = {
    SCHOOL_ARCANE,
    SCHOOL_DIVINE,
    SCHOOL_COMBAT,
}

# Attribute Codes
ATTR_GE = "GE"
ATTR_WA = "WA"
ATTR_INT = "INT"
ATTR_WILL = "WILL"
ATTR_ST = "ST"
ATTR_KON = "KON"
ATTR_CHA = "CHA"
ATTR_SPEC = "spz."
LEGENDARY_ATTRIBUTE_TRAIT_SLUG = "adv_legendary_attribute"

ATTRIBUTE_CODE_CHOICES = [
    (ATTR_GE, "Geschicklichkeit"),
    (ATTR_WA, "Wahrnehmung"),
    (ATTR_INT, "Intelligenz"),
    (ATTR_WILL, "Willenskraft"),
    (ATTR_ST, "Stärke"),
    (ATTR_KON, "Konstitution"),
    (ATTR_CHA, "Charisma"),
    (ATTR_SPEC, "Spezial")
]

WEAPON_MANEUVER_ATTRIBUTE_ST = "st"
WEAPON_MANEUVER_ATTRIBUTE_GE = "ge"
WEAPON_MANEUVER_ATTRIBUTE_BOTH = "both"
WEAPON_MANEUVER_ATTRIBUTE_NONE = "none"
WEAPON_MANEUVER_ATTRIBUTE_CHOICES = [
    (WEAPON_MANEUVER_ATTRIBUTE_NONE, "---"),
    (WEAPON_MANEUVER_ATTRIBUTE_ST, "Stärke"),
    (WEAPON_MANEUVER_ATTRIBUTE_GE, "Geschicklichkeit"),
    (WEAPON_MANEUVER_ATTRIBUTE_BOTH, "Stärke oder Geschicklichkeit"),
]

# Skill Category Slugs
SKILL_FINE_MOTOR = "skill_fine_motor"
SKILL_GROSS_MOTOR = "skill_gross_motor"
SKILL_CRAFT = "skill_craft"
SKILL_SOCIAL = "skill_social"
SKILL_COMBAT = "skill_combat"
SKILL_KNOWLEDGE = "skill_knowledge"

SKILL_CATEGORY_CHOICES = [
    (SKILL_FINE_MOTOR, "Feinmotorische Fertigkeiten"),
    (SKILL_GROSS_MOTOR, "Grobmotorische Fertigkeiten"),
    (SKILL_CRAFT, "Handwerk"),
    (SKILL_SOCIAL, "Soziale Fertigkeiten"),
    (SKILL_COMBAT, "Waffenfertigkeiten"),
    (SKILL_KNOWLEDGE, "Wissensfertigkeiten"),
]

PROFICIENCY_GROUP_FOREIGN_LANGUAGES = "foreign_languages"
LANGUAGE_LITERACY_MIN_LEVEL = 3
RESOURCE_KEY_CHOICES = [
    (CP_BUDGET, "CP"),
    ("personal_fame_point", "Persönliche Ruhmpunkte"),
    ("personal_fame_rank", "Persönlicher Rang"),
    ("artefact_rank", "Artefaktrang"),
    ("sacrifice_rank", "Opferrang"),
]

ARTIFACT_RANK = "artefact_rank"
ADDITIONAL_ARCANE_POWER = "additional_arcane_power"

PROFICIENCY_GROUP_CHOICES = [
    (SKILL_FINE_MOTOR, "Feinmotorische Fertigkeiten"),
    (SKILL_GROSS_MOTOR, "Grobmotorische Fertigkeiten"),
    (SKILL_SOCIAL, "Soziale Fertigkeiten"),
    (SKILL_KNOWLEDGE, "Wissensfertigkeiten"),
    (SKILL_COMBAT, "Waffenfertigkeiten"),
    (PROFICIENCY_GROUP_FOREIGN_LANGUAGES, "Sprachen (außer Muttersprache)"),
]

# SIZE CLASSES
GK_VERYFINE = "S"
GK_FINE = "F"
GK_TINY = "W"
GK_SMALL = "K"
GK_AVERAGE = "M"
GK_LARGE = "G"
GK_HUGE = "R"
GK_GIANT = "Gi"
GK_COLOSSAL = "Kol"

GK_CHOICES = [
    (GK_VERYFINE, GK_VERYFINE),
    (GK_FINE, GK_FINE),
    (GK_TINY, GK_TINY),
    (GK_SMALL, GK_SMALL),
    (GK_AVERAGE, GK_AVERAGE),
    (GK_LARGE, GK_LARGE),
    (GK_HUGE, GK_HUGE),
    (GK_GIANT, GK_GIANT),
    (GK_COLOSSAL, GK_COLOSSAL),
]

GK_MODS = {
    GK_VERYFINE: 8,
    GK_FINE: 4,
    GK_TINY: 2,
    GK_SMALL: 1,
    GK_AVERAGE: 0,
    GK_LARGE: -1,
    GK_HUGE: -2,
    GK_GIANT: -4,
    GK_COLOSSAL: -8,
}

# ITEM QUALITES
QUALITY_WRETCHED = "wretched"
QUALITY_VERY_POOR = "very_poor"
QUALITY_POOR = "poor"
QUALITY_COMMON = "common"
QUALITY_FINE = "fine"
QUALITY_EXCELLENT = "excellent"
QUALITY_LEGENDARY = "legendary"
QUALITY_UNIQUE = "unique"

QUALITY_CHOICES = [
    (QUALITY_WRETCHED, "Extrem schlechte Qualität"),
    (QUALITY_VERY_POOR, "Sehr schlechte Qualität"),
    (QUALITY_POOR, "Schlechte Qualität"),
    (QUALITY_COMMON, "Normale Qualität"),
    (QUALITY_FINE, "Gute Qualität"),
    (QUALITY_EXCELLENT, "Exzellente Qualität"),
    (QUALITY_LEGENDARY, "Legendäre Qualität"),
    (QUALITY_UNIQUE, "Einzigartige Qualität"),
]

QUALITY_PRICE_MODS = {
    QUALITY_WRETCHED: 0.25,
    QUALITY_VERY_POOR: 0.5,
    QUALITY_POOR: 0.75,
    QUALITY_COMMON: 1,
    QUALITY_FINE: 2,
    QUALITY_EXCELLENT: 5,
    QUALITY_LEGENDARY: 20,
    QUALITY_UNIQUE: 100,
}

QUALITY_STEPS_FROM_COMMON = {
    QUALITY_WRETCHED: -3,
    QUALITY_VERY_POOR: -2,
    QUALITY_POOR: -1,
    QUALITY_COMMON: 0,
    QUALITY_FINE: 1,
    QUALITY_EXCELLENT: 2,
    QUALITY_LEGENDARY: 3,
    QUALITY_UNIQUE: 4,
}

QUALITY_BEL_MODS = {
    QUALITY_WRETCHED: 3,
    QUALITY_VERY_POOR: 2,
    QUALITY_POOR: 1,
    QUALITY_COMMON: 0,
    QUALITY_FINE: 0,
    QUALITY_EXCELLENT: -1,
    QUALITY_LEGENDARY: -2,
    QUALITY_UNIQUE: 0,
}

QUALITY_COLOR_MAP = {
    QUALITY_WRETCHED: "#DD2828",
    QUALITY_VERY_POOR: "#7A7A7A",
    QUALITY_POOR: "#000000",
    QUALITY_COMMON: "#33CC33",
    QUALITY_FINE: "#0000FF",
    QUALITY_EXCELLENT: "#CC00CC",
    QUALITY_LEGENDARY: "#FF9933",
    QUALITY_UNIQUE: "#FFD700",
}

# Wield Modes
ONE_HANDED = "1h"
TWO_HANDED = "2h"
VERSATILE = "vh"

WIELD_MODES = (
    (ONE_HANDED, "Einhändig"),
    (TWO_HANDED, "Zweihändig"),
    (VERSATILE, "Ein- und Zweihändig"),
)

# Weapon Damage Types
NUMB = "B"
DEADLY = "T"

DAMAGE_TYPE_CHOICES = (
    (NUMB, "B"),
    (DEADLY, "T"),
)


def infer_weapon_type(name: str) -> str:
    """Infer a weapon type from a weapon name for legacy or incomplete data."""
    normalized = (name or "").strip().lower()
    if not normalized:
        return ""
    if (
        "zweihander" in normalized
        or "zweihandschwert" in normalized
        or "zweihandkhopesh" in normalized
        or "zweihandkrummschwert" in normalized
        or "claymore" in normalized
    ):
        return "two_handed_sword"
    if "kurzschwert" in normalized:
        return "shortsword"
    if (
        "khopesh" in normalized or "krummschwert" in normalized
        or "sabel" in normalized or "sidarr sing" in normalized
    ):
        return "curved_sword"
    if (
        "langschwert" in normalized or "breitschwert" in normalized
        or "bastardschwert" in normalized
    ):
        return "longsword"
    if "schwert" in normalized or "sing" in normalized:
        return "longsword"
    if (
        "rapier" in normalized or "degen" in normalized
        or "florett" in normalized
    ):
        return "rapier"
    if any(token in normalized for token in (
        "dolch", "messer", "stilett", "main gauche", "khatar",
    )):
        return "dagger"
    if "zweihandstreitaxt" in normalized or "trollzweihandaxt" in normalized:
        return "two_handed_axe"
    if "axt" in normalized or "beil" in normalized:
        return "axe"
    if (
        "zweihandkriegshammer" in normalized
        or "zweihandtrollkriegshammer" in normalized
    ):
        return "two_handed_hammer"
    if "kriegshammer" in normalized or "hammer" in normalized:
        return "hammer"
    if "zweihandflegel" in normalized or "geissel" in normalized:
        return "flail"
    if any(token in normalized for token in (
        "streitkolben", "keule", "knuppel", "totschlager", "morgenstern",
    )):
        return "mace"
    if "turnierlanze" in normalized or "lanze" in normalized:
        return "lance"
    if (
        "dreizack" in normalized or "speer" in normalized
        or "wurfspiess" in normalized or "wurfspie" in normalized
    ):
        return "spear"
    if any(
        token in normalized for token
        in (
            "hellebarde",
            "glefe",
            "pike",
            "berdyche",
            "kriegsgabel",
            "gaffel",
            "haken",
            "stangenaxt",
            "sense"
            )):
        return "polearm"
    if "sichel" in normalized:
        return "curved_sword"
    if "kampfstab" in normalized:
        return "staff"
    if "kette" in normalized or "mornabat" in normalized:
        return "chain"
    if "peitsche" in normalized or "lasso" in normalized:
        return "whip"
    if any(token in normalized for token in (
        "faust", "tritt", "cestus", "handschuh", "panzerschuh",
    )):
        return "fist"
    if "armbrust" in normalized:
        return "crossbow"
    if "bogen" in normalized:
        return "bow"
    if "blasrohr" in normalized:
        return "blowgun"
    if any(token in normalized for token in (
        "netz", "fussangeln", "fangeisen", "spikes",
    )):
        return "trap"
    return "special"


# Weapon Symbols
MOUNTED_TWO_HANDED = "mounted_two_handed"
MOUNTED_TWO_HANDED_PENALTY = "mounted_two_handed_penalty"
FIRST_ROUND_INIT = "first_round_init"
CHAIN_FUMBLE = "chain_fumble"
REQUIRES_DEX = "requires_dex"
CAN_ENTANGLE = "can_entangle"
DRAG_TARGET = "drag_target"
CALTROP_EFFECT = "caltrop_effect"
EXPLODE_ON_FUMBLE = "explode_on_fumble"
SET_AGAINST_CHARGE = "set_against_charge"
PARRY_BONUS = "parry_bonus"
UNARMED_DAMAGE = "unarmed_damage"

WEAPON_SYMBOL_CHOICES = (
    (MOUNTED_TWO_HANDED, "--"),
    (MOUNTED_TWO_HANDED_PENALTY, "(ZH)"),
    (FIRST_ROUND_INIT, "I"),
    (CHAIN_FUMBLE, "$"),
    (REQUIRES_DEX, "(Ge)"),
    (CAN_ENTANGLE, "^"),
    (DRAG_TARGET, "^^"),
    (CALTROP_EFFECT, "+"),
    (EXPLODE_ON_FUMBLE, "#"),
    (SET_AGAINST_CHARGE, "→"),
    (PARRY_BONUS, "P"),
    (UNARMED_DAMAGE, "*"),
)

WEAPON_SYMBOL_DESCRIPTIONS = {
    MOUNTED_TWO_HANDED: (
        "Obwohl sie zweihändig geführt wird, kann diese Waffe selbst vom "
        "galoppierenden Reittier aus eingesetzt werden."
    ),
    MOUNTED_TWO_HANDED_PENALTY: (
        "Zweihändig geführte Waffe, die daher nicht für den Gebrauch vom "
        "Reittier aus gedacht ist. Malus von -5, wenn sie dennoch zweihändig "
        "vom Pferd aus geführt wird."
    ),
    FIRST_ROUND_INIT: (
        "In der ersten Runde eines Kampfes verleiht diese Waffe dem Anwender "
        "einen Initiativebonus von +6."
    ),
    CHAIN_FUMBLE: (
        "Mit Kettenwaffen verlaufen Kritische Fehlschläge besonders "
        "unangenehm: Der Charakter erhält den vollen Schaden selbst und bei "
        "ausreichender "
        "Länge der Kette wickelt diese sich um ihn. Es dauert zwei Aktionen, "
        "sich zu befreien."
    ),
    REQUIRES_DEX: (
        "Zur erfolgreichen Anwendung dieser Waffe wird der angegebene Wert "
        "in Geschick benötigt."
    ),
    CAN_ENTANGLE: (
        "Mit dieser Waffe kann man versuchen, den Gegner zu umschlingen. "
        "Dieser kann bei Erfolg nur versuchen, sich mit einer Probe auf "
        "Entfesseln gegen den Wurf des Angreifers als MW zu befreien oder "
        "sich mit Kraftakt loszureißen."
    ),
    DRAG_TARGET: (
        "Bewegt sich der Angreifer schneller als der Gefangene, oder holt er "
        "das Lasso ein, so bekommt der Gefangene den Schaden, bis er sich "
        "befreit oder stirbt. Der Gefangene kann sich dagegen mit einer "
        "entgegengesetzten Kraftaktprobe als Aktion wehren. Gewinnt er, "
        "so hat er den Angreifer zu Boden gerissen."
    ),
    CALTROP_EFFECT: (
        "Erleidet der Gegner Schaden durch Fußangeln, so wird seine "
        "Bewegungsweite für den Rest der Szene halbiert."
    ),
    EXPLODE_ON_FUMBLE: (
        "Ein Kritischer Fehlschlag mit dieser Waffe lässt sie dem Schützen "
        "in der Hand explodieren. Er erhält 2w10 T Schaden."
    ),
    SET_AGAINST_CHARGE: (
        "Waffen mit diesem Zeichen verursachen doppelten Schaden, wenn sie "
        "gegen den Sturmangriff eines Reiters aufgesetzt werden."
    ),
    PARRY_BONUS: "Bonus von +2 auf Parade.",
    UNARMED_DAMAGE: (
        "Der Grundschaden von 1w10/2 B gilt bei Faustangriffen und Tritten "
        "ohne Klauen, Aufsätze oder Ähnliches für alle Spielerrassen. "
        "Die Größe variiert mit der Rasse."
    ),
}

# Canonical attribute display order shared across context builders and views
ATTRIBUTE_ORDER = [
    ("ST", "Stärke (St)"),
    ("KON", "Konstitution (Kon)"),
    ("GE", "Geschick (Ge)"),
    ("WA", "Wahrnehmung (Wa)"),
    ("INT", "Intelligenz (Int)"),
    ("WILL", "Willenskraft (Will)"),
    ("CHA", "Charisma (Cha)"),
]


def is_allowed_trait_attribute_choice(
    trait_slug: str | None, attribute_slug: str | None,
) -> bool:
    """Return whether an attribute can be selected for a trait choice."""
    if (
        str(trait_slug or "") == LEGENDARY_ATTRIBUTE_TRAIT_SLUG
        and str(attribute_slug or "") == ATTR_SPEC
    ):
        return False
    return True


# Modifier system constants used by TraitSemanticEffect and the modifier engine

TARGET_DOMAIN_CHOICES = (
    ("spell_grant", "Zauber gewähren"),
    ("spell_focus", "Fokus"),
    ("school_level", "Schulstufe (Bonus)"),
    ("skill", "skill"),
    ("skill_category", "skill_category"),
    ("skill_rank", "skill_rank"),
    ("skill_rank_cap", "skill_rank_cap"),
    ("language", "language"),
    ("proficiency_group", "proficiency_group"),
    ("trait", "trait"),
    ("attribute", "attribute"),
    ("attribute_cap", "attribute_cap"),
    ("derived_stat", "derived_stat"),
    ("resource", "resource"),
    ("resistance", "resistance"),
    ("movement", "movement"),
    ("creature_movement", "creature_movement"),
    ("combat", "combat"),
    ("damage", "damage"),
    ("weapon_range", "weapon_range"),
    ("weapon_skill", "weapon_skill"),
    ("weapon_type", "weapon_type"),
    ("weapon_category", "weapon_category"),
    ("weapon", "weapon"),
    ("perception", "perception"),
    ("economy", "economy"),
    ("social", "social"),
    ("rule_flag", "rule_flag"),
    ("learning_slot", "learning_slot"),
    ("capability", "capability"),
    ("behavior", "behavior"),
    ("tag", "tag"),
    ("metadata", "metadata"),
    ("item", "item"),
    ("item_category", "item_category"),
    ("specialization", "specialization"),
    ("entity", "entity"),
    ("creature_card", "creature_card"),
)

MODIFIER_OPERATOR_CHOICES = (
    ("flat_add", "flat_add"),
    ("flat_sub", "flat_sub"),
    ("multiply", "multiply"),
    ("divide", "divide"),
    ("floor_divide", "floor_divide"),
    ("ceil_divide", "ceil_divide"),
    ("override", "override"),
    ("min_value", "min_value"),
    ("max_value", "max_value"),
    ("set_flag", "set_flag"),
    ("unset_flag", "unset_flag"),
    ("add_tag", "add_tag"),
    ("remove_tag", "remove_tag"),
    ("grant_capability", "grant_capability"),
    ("remove_capability", "remove_capability"),
    ("grant_immunity", "grant_immunity"),
    ("grant_vulnerability", "grant_vulnerability"),
    ("change_resource_cap", "change_resource_cap"),
    ("change_starting_funds", "change_starting_funds"),
    ("change_appearance_class", "change_appearance_class"),
    ("change_social_status", "change_social_status"),
    ("reroll_grant", "reroll_grant"),
    ("reroll_forbid", "reroll_forbid"),
    ("repeat_action_allowed", "repeat_action_allowed"),
    ("action_cost_change", "action_cost_change"),
    ("conditional_bonus", "conditional_bonus"),
    ("conditional_penalty", "conditional_penalty"),
)

STACK_BEHAVIOR_CHOICES = (
    ("stack", "stack"),
    ("highest", "highest"),
    ("lowest", "lowest"),
    ("override", "override"),
    ("unique_by_source", "unique_by_source"),
)

MODIFIER_VISIBILITY_CHOICES = (
    ("public", "public"),
    ("internal", "internal"),
    ("story", "story"),
)
