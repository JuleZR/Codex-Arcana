from django.db import models
from django.db.models import Case, IntegerField, Q, Value, When
from django.utils import timezone


class DashboardAnnouncement(models.Model):
    class Kind(models.TextChoices):
        GENERAL = "general", "Allgemeine Mitteilung"
        INFO = "info", "Information"
        UPDATE = "update", "Update"
        MAINTENANCE = "maintenance", "Wartungsarbeiten"
        WARNING = "warning", "Warnung"
        INCIDENT = "incident", "Störung"
        SECURITY = "security", "Sicherheit"
        ANNOUNCEMENT = "announcement", "Ankündigung"

    class Urgency(models.TextChoices):
        LOW = "low", "Niedrig"
        NORMAL = "normal", "Normal"
        ELEVATED = "elevated", "Erhöht"
        HIGH = "high", "Hoch"
        CRITICAL = "critical", "Kritisch"

    kind = models.CharField(max_length=16, choices=Kind.choices)
    urgency = models.CharField(
        max_length=8, choices=Urgency.choices, default=Urgency.NORMAL
    )
    text = models.TextField(max_length=20000)
    created_at = models.DateTimeField(auto_now_add=True)
    sort_order = models.IntegerField(default=0)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["sort_order", "-created_at", "-pk"]

    @classmethod
    def active(cls):
        return cls.objects.filter(
            Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
        ).order_by(
            Case(
                When(sort_order=-1, then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            ),
            "sort_order",
            Case(
                *(
                    When(urgency=level, then=Value(rank))
                    for rank, level in enumerate(reversed(cls.Urgency.values))
                ),
                default=Value(5),
                output_field=IntegerField(),
            ),
            "-created_at",
            "-pk",
        )
