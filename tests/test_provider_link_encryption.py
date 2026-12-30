import pytest
from cryptography.fernet import Fernet, InvalidToken
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone

from apps.accounts.models import Tenant
from apps.integrations.crypto import decrypt, encrypt
from apps.integrations.models import ProviderLink

pytestmark = pytest.mark.django_db

ACCESS = "access-plain-token"
REFRESH = "refresh-plain-token"


@pytest.fixture(autouse=True)
def encryption_key(settings):
    settings.CREDENTIAL_ENCRYPTION_KEY = Fernet.generate_key().decode()


@pytest.fixture
def link():
    tenant = Tenant.objects.create(name="Acme")
    link = ProviderLink(
        tenant=tenant,
        provider=ProviderLink.Provider.TUYA,
        external_user_id="uid-1",
        access_token_expires_at=timezone.now(),
    )
    link.set_tokens(
        access_token=ACCESS,
        refresh_token=REFRESH,
        expires_at=timezone.now(),
    )
    link.save()
    return link


def test_tokens_round_trip_through_database(link):
    saved = ProviderLink.objects.get(pk=link.pk)

    assert saved.get_access_token() == ACCESS
    assert saved.get_refresh_token() == REFRESH


def test_stored_columns_do_not_contain_plaintext(link):
    saved = ProviderLink.objects.get(pk=link.pk)

    assert ACCESS not in saved.access_token_encrypted
    assert REFRESH not in saved.refresh_token_encrypted
    assert saved.access_token_encrypted != saved.refresh_token_encrypted


def test_tampered_ciphertext_fails_to_decrypt(link):
    token = link.access_token_encrypted
    midpoint = len(token) // 2
    flipped = "A" if token[midpoint] != "A" else "B"
    tampered = token[:midpoint] + flipped + token[midpoint + 1 :]

    with pytest.raises(InvalidToken):
        decrypt(tampered)


def test_missing_key_raises_improperly_configured(settings):
    settings.CREDENTIAL_ENCRYPTION_KEY = ""

    with pytest.raises(ImproperlyConfigured):
        encrypt(ACCESS)
