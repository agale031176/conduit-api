from django.db import models

from apps.accounts.models import Tenant

from .crypto import decrypt, encrypt


class ProviderLink(models.Model):
    class Provider(models.TextChoices):
        TUYA = "tuya", "Tuya"

    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.CASCADE,
        related_name="provider_links",
    )
    provider = models.CharField(max_length=32, choices=Provider.choices)
    external_user_id = models.CharField(max_length=255)
    access_token_encrypted = models.TextField()
    refresh_token_encrypted = models.TextField()
    access_token_expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "provider"],
                name="unique_provider_link_per_tenant_provider",
            ),
        ]

    def __str__(self):
        return f"{self.provider} link for {self.tenant}"

    def set_tokens(self, *, access_token, refresh_token, expires_at):
        self.access_token_encrypted = encrypt(access_token)
        self.refresh_token_encrypted = encrypt(refresh_token)
        self.access_token_expires_at = expires_at

    def get_access_token(self) -> str:
        return decrypt(self.access_token_encrypted)

    def get_refresh_token(self) -> str:
        return decrypt(self.refresh_token_encrypted)
