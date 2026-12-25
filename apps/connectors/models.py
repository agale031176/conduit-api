from django.db import models

from apps.accounts.models import Tenant


class DeadLetter(models.Model):
    """A provider operation that failed permanently or exhausted its retries."""

    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.CASCADE,
        related_name="dead_letters",
    )
    provider = models.CharField(max_length=32)
    operation = models.CharField(max_length=64)
    target = models.CharField(max_length=255, blank=True)
    payload = models.JSONField(default=dict)
    error_code = models.CharField(max_length=64, blank=True)
    error_message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.provider}:{self.operation} ({self.error_code or 'error'})"
