from django.db import models

from apps.integrations.models import ProviderLink


class Device(models.Model):
    provider_link = models.ForeignKey(
        ProviderLink,
        on_delete=models.CASCADE,
        related_name="devices",
    )
    external_id = models.CharField(max_length=255)
    name = models.CharField(max_length=255)
    category = models.CharField(max_length=32)
    switch_code = models.CharField(max_length=64)
    is_online = models.BooleanField(default=False)
    is_on = models.BooleanField(default=False)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    # Soft delete: the row stays so reconnecting clients learn about the removal.
    deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # Changes are detected by this timestamp, so writers that use
    # save(update_fields=...) must include "updated_at".
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["provider_link", "external_id"],
                name="unique_device_per_provider_link",
            ),
        ]

    def __str__(self):
        return self.name
