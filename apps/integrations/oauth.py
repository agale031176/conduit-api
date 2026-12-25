from urllib.parse import urlencode

from django.conf import settings
from django.core import signing
from django.core.exceptions import ImproperlyConfigured

OAUTH_STATE_SALT = "integrations.tuya.oauth"
OAUTH_STATE_MAX_AGE_SECONDS = 600


def build_state(tenant_id):
    return signing.dumps({"tenant_id": tenant_id}, salt=OAUTH_STATE_SALT)


def read_state(state):
    """Return the tenant id from a signed state.

    Raises BadSignature or SignatureExpired when the state is invalid.
    """
    data = signing.loads(
        state, salt=OAUTH_STATE_SALT, max_age=OAUTH_STATE_MAX_AGE_SECONDS
    )
    return data["tenant_id"]


def build_authorize_url(tenant_id):
    if not settings.TUYA_AUTHORIZE_URL or not settings.TUYA_OAUTH_REDIRECT_URI:
        raise ImproperlyConfigured(
            "TUYA_AUTHORIZE_URL and TUYA_OAUTH_REDIRECT_URI must be set."
        )
    query = urlencode(
        {
            "client_id": settings.TUYA_CLIENT_ID,
            "redirect_uri": settings.TUYA_OAUTH_REDIRECT_URI,
            "response_type": "code",
            "state": build_state(tenant_id),
        }
    )
    return f"{settings.TUYA_AUTHORIZE_URL}?{query}"
