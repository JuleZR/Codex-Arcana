from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.validators import FileExtensionValidator, RegexValidator
from django.db import models

from .items import validate_item_type_icon


class Source(models.Model):
    name = models.CharField("Name", max_length=255, unique=True)
    icon = models.FileField(
        "SVG-Symbol", upload_to="source_icons/", blank=True,
        validators=[FileExtensionValidator(["svg"]), validate_item_type_icon],
    )
    hex_color = models.CharField(
        "Farbe", max_length=7, default="#000000",
        validators=[RegexValidator(
            r"\A#[0-9a-fA-F]{6}\Z", "Bitte #RRGGBB verwenden.",
        )],
    )
    homebrew = models.BooleanField("Homebrew", default=False)

    class Meta:
        ordering = ("name",)
        verbose_name = "Quelle"
        verbose_name_plural = "Quellen"

    def __str__(self):
        return self.name


class SourceReference(models.Model):
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.CharField(max_length=255)
    content_object = GenericForeignKey()
    source = models.ForeignKey(
        Source, verbose_name="Quelle", on_delete=models.PROTECT,
    )
    page = models.PositiveIntegerField("Seite")

    class Meta:
        verbose_name = "Quellenangabe"
        verbose_name_plural = "Quellenangaben"
        constraints = [
            models.UniqueConstraint(
                fields=("content_type", "object_id", "source", "page"),
                name="unique_source_page_per_object",
            ),
        ]

    def __str__(self):
        return f"{self.source}, S. {self.page}"
