from collections import defaultdict

from django import template
from django.apps import apps
from django.template.loader import render_to_string

from charsheet.models import SourceReference

register = template.Library()


@register.simple_tag(takes_context=True)
def card_sources(context, model, key, lookup="pk"):
    """Share lookups across repeated triggers and included templates."""
    if not key:
        return ""
    cache = context.render_context.dicts[0].setdefault(card_sources, {})
    if model not in cache:
        rows = SourceReference.objects.filter(
            content_type__app_label="charsheet",
            content_type__model=model.lower(),
        ).select_related("source").order_by("source__name", "page")
        by_id = defaultdict(list)
        for ref in rows:
            by_id[ref.object_id].append(ref)
        cache[model] = by_id

    by_id = cache[model]
    if lookup == "slug" and by_id:
        if (model, lookup) not in cache:
            definitions = apps.get_model("charsheet", model)
            cache[model, lookup] = dict(
                definitions.objects.filter(pk__in=by_id.keys())
                .values_list("slug", "pk")
            )
        key = cache[model, lookup].get(key)
    if isinstance(key, list):
        # A combined tooltip (e.g. languages) may cite the same page twice.
        unique = {
            (ref.source.name, ref.page): ref
            for entry in key
            for ref in by_id.get(str(entry.get(lookup)), ())
        }
        refs = [unique[k] for k in sorted(unique)]
    else:
        refs = by_id.get(str(key))
    if not refs:
        return ""
    return render_to_string(
        "charsheet/partials/_card_sources.html", {"references": refs},
    )
