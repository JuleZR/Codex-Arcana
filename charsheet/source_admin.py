import re

from django import forms
from django.contrib import admin
from django.contrib.contenttypes.admin import GenericTabularInline
from django.contrib.contenttypes.forms import BaseGenericInlineFormSet
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils.html import format_html

from .models import Source, SourceReference


class HexColorInput(forms.TextInput):
    def render(self, name, value, attrs=None, renderer=None):
        return format_html(
            '{} <input type="color" id="source-picker" value="{}" '
            'aria-label="Farbe auswählen">',
            super().render(name, value, attrs, renderer),
            value or "#000000",
        )


class SourceForm(forms.ModelForm):
    def clean_icon(self):
        icon = self.cleaned_data["icon"]
        if not icon or icon != self.files.get(self.add_prefix("icon")):
            return icon
        if icon.size > 1024 * 1024:
            return icon  # The model validator reports oversized files.
        data = icon.read()
        icon.seek(0)
        # Convert a single static color declaration before SVG validation.
        normalized = re.sub(
            rb"""(\s)style\s*=\s*(["'])\s*(color|fill|stroke)\s*:\s*"""
            rb"""(#[0-9a-fA-F]{3,8}|[a-zA-Z]+|rgba?\([0-9.,%\s]+\))"""
            rb"""\s*;?\s*\2""",
            rb'\1\3="\4"', data,
        )
        if normalized == data:
            return icon
        return SimpleUploadedFile(icon.name, normalized, "image/svg+xml")

    class Meta:
        model = Source
        fields = "__all__"
        widgets = {
            "hex_color": HexColorInput(attrs={
                "placeholder": "#RRGGBB", "size": 9,
                "pattern": "#[0-9a-fA-F]{6}", "title": "#RRGGBB",
            }),
        }
        labels = {"hex_color": "Farbe (#RRGGBB)"}


@admin.register(Source)
class SourceAdmin(admin.ModelAdmin):
    form = SourceForm
    list_display = ("name", "hex_color", "homebrew")
    search_fields = ("name",)
    list_filter = ("homebrew",)
    readonly_fields = ("preview",)

    @admin.display(description="Vorschau")
    def preview(self, obj):
        return format_html(
            '<span id="source-preview" data-icon="{}"></span>',
            obj.icon.url if obj and obj.icon else "",
        )

    class Media:
        js = ("charsheet/js/source_admin.js",)


class SourceReferenceForm(forms.ModelForm):
    class Meta:
        model = SourceReference
        fields = ("source", "page")

    def clean(self):
        data = super().clean()
        if "source" in data and "page" in data:
            duplicates = SourceReference.objects.filter(
                content_type_id=self.instance.content_type_id,
                object_id=self.instance.object_id,
                source=data["source"], page=data["page"],
            ).exclude(pk=self.instance.pk)
            if duplicates.exists():
                self.add_error("page", "Diese Quellenangabe ist doppelt.")
        return data


@admin.register(SourceReference)
class SourceReferenceAdmin(admin.ModelAdmin):
    form = SourceReferenceForm
    list_display = ("source", "page", "target_type", "target")
    list_filter = (
        "source", ("content_type", admin.RelatedOnlyFieldListFilter),
    )
    search_fields = ("source__name", "content_type__model", "=object_id")
    readonly_fields = ("target_type", "target")
    ordering = ("source__name", "page", "pk")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            "source", "content_type",
        ).prefetch_related("content_object")

    @admin.display(description="Klasse", ordering="content_type__model")
    def target_type(self, obj):
        return obj.content_type.model_class().__name__

    @admin.display(description="Regeldefinition")
    def target(self, obj):
        return obj.content_object or obj.object_id

    def has_add_permission(self, request):
        # New references belong on the underlying rule definition.
        return False


class SourceFormSet(BaseGenericInlineFormSet):
    @classmethod
    def get_default_prefix(cls):
        return "source_references"

    def clean(self):
        super().clean()
        seen = set()
        for form in self.forms:
            data = form.cleaned_data
            if data.get("DELETE") or not data.get("source"):
                continue
            key = (data["source"], data.get("page"))
            if key in seen:
                form.add_error("page", "Diese Quellenangabe ist doppelt.")
            seen.add(key)


class SourceReferenceInline(GenericTabularInline):
    model = SourceReference
    formset = SourceFormSet
    fields = ("source", "page")
    extra = 0


class SourceAdminMixin:
    def get_inlines(self, request, obj):
        inlines = super().get_inlines(request, obj)
        # Older admin submissions have no management form for this inline.
        if request.method == "POST" and not any(
            key.startswith("source_references-") for key in request.POST
        ):
            return inlines
        return (*inlines, SourceReferenceInline)
