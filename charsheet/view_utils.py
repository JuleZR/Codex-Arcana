"""Small formatting helpers shared by view-related modules."""

from __future__ import annotations

from decimal import Decimal
import math

from charsheet.constants import QUALITY_CHOICES, QUALITY_COLOR_MAP
from charsheet.engine import ItemEngine
from charsheet.models import Quality
from charsheet.sheet_loading import sheet_input


QUALITY_LABELS = dict(QUALITY_CHOICES)


def format_infinite_number(value):
    """Keep finite numeric payloads numeric and render infinity as text."""
    return "∞" if math.isinf(value) else value


@sheet_input()
def _display_quality(code):
    return Quality.resolve(code, use_default=True)


def format_modifier(value: int) -> str:
    """Format signed modifier values for UI display."""
    if math.isinf(value):
        return "∞"
    if value > 0:
        return f"+{value}"
    return str(value)


def format_thousands(value: int) -> str:
    """Format integers with dot-separated thousands."""
    return f"{value:,}".replace(",", ".")


def format_compact_number(value) -> str:
    """Format whole-looking numbers without trailing decimal zeros."""
    if value is None:
        return "-"
    if isinstance(value, (int, float, Decimal)) and math.isinf(value):
        return "∞"
    if isinstance(value, Decimal):
        normalized = value.normalize()
        return format(normalized, "f").rstrip("0").rstrip(".") if normalized.as_tuple().exponent < 0 else format(normalized, "f")
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def quality_payload(quality: str | None) -> dict[str, str]:
    """Return normalized quality metadata for templates and JSON responses."""
    if not hasattr(quality, "name"):
        quality = _display_quality(quality)
    resolved_quality = ItemEngine.normalize_quality(quality)
    color = getattr(quality, "hex_color", None)
    if color is None:
        color = QUALITY_COLOR_MAP.get(
            resolved_quality,
            QUALITY_COLOR_MAP[ItemEngine.normalize_quality(None)],
        )
    return {
        "value": resolved_quality,
        "label": getattr(quality, "name", None)
        or QUALITY_LABELS.get(resolved_quality, QUALITY_LABELS[ItemEngine.normalize_quality(None)]),
        "color": color,
    }
