import pytest
from django.core.cache import cache
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import Tenant

LOGIN_URL = "/api/auth/login/"
REFRESH_URL = "/api/auth/token/refresh/"
LOGOUT_URL = "/api/auth/logout/"
ME_URL = "/api/auth/me/"
PASSWORD = "correct-horse-battery"


@pytest.fixture(autouse=True)
def clear_throttle_cache():
    cache.clear()


@pytest.fixture
def tenant():
    return Tenant.objects.create(name="Acme")


@pytest.fixture
def user(django_user_model, tenant):
    return django_user_model.objects.create_user(
        username="alice", email="alice@example.com", password=PASSWORD, tenant=tenant
    )


@pytest.fixture
def api_client():
    return APIClient()


def login(api_client, username="alice", password=PASSWORD):
    return api_client.post(LOGIN_URL, {"username": username, "password": password})


def test_login_returns_access_and_refresh_tokens(api_client, user):
    response = login(api_client)

    assert response.status_code == 200
    assert response.data["access"]
    assert response.data["refresh"]


def test_wrong_password_and_unknown_user_return_same_generic_401(api_client, user):
    wrong_password = login(api_client, password="wrong-password")
    unknown_user = login(api_client, username="nobody")

    assert wrong_password.status_code == 401
    assert unknown_user.status_code == 401
    assert wrong_password.data == unknown_user.data


def test_login_preserves_password_whitespace(api_client, django_user_model, tenant):
    django_user_model.objects.create_user(
        username="alice", password=" secret ", tenant=tenant
    )

    assert login(api_client, password=" secret ").status_code == 200
    assert login(api_client, password="secret").status_code == 401


@pytest.mark.parametrize("data", [{}, {"username": "alice"}, {"password": PASSWORD}])
def test_login_rejects_missing_credentials(api_client, data):
    assert api_client.post(LOGIN_URL, data).status_code == 400


def test_refresh_returns_new_access_token_and_rotates_refresh_token(api_client, user):
    refresh = login(api_client).data["refresh"]

    response = api_client.post(REFRESH_URL, {"refresh": refresh})

    assert response.status_code == 200
    assert response.data["access"]
    assert response.data["refresh"] != refresh
    # The rotated-out token is blacklisted and can no longer be used.
    assert api_client.post(REFRESH_URL, {"refresh": refresh}).status_code == 401


def test_refresh_rejects_invalid_token(api_client):
    assert api_client.post(REFRESH_URL, {"refresh": "invalid"}).status_code == 401


def test_logout_blacklists_refresh_token(api_client, user):
    tokens = login(api_client).data
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

    response = api_client.post(LOGOUT_URL, {"refresh": tokens["refresh"]})

    assert response.status_code == 204
    assert (
        api_client.post(REFRESH_URL, {"refresh": tokens["refresh"]}).status_code == 401
    )
    assert (
        api_client.post(LOGOUT_URL, {"refresh": tokens["refresh"]}).status_code == 400
    )


def test_logout_requires_authentication(api_client):
    assert api_client.post(LOGOUT_URL, {"refresh": "invalid"}).status_code == 401


def test_logout_rejects_missing_or_invalid_refresh(api_client, user):
    access = login(api_client).data["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    assert api_client.post(LOGOUT_URL, {}).status_code == 400
    assert api_client.post(LOGOUT_URL, {"refresh": "invalid"}).status_code == 400
    assert (
        api_client.post(LOGOUT_URL, {"refresh": str(RefreshToken())}).status_code == 400
    )


def test_logout_rejects_refresh_token_owned_by_another_user(
    api_client, user, django_user_model, tenant
):
    django_user_model.objects.create_user(
        username="bob", password=PASSWORD, tenant=tenant
    )
    bobs_refresh = login(api_client, username="bob").data["refresh"]
    alices_tokens = login(api_client).data
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {alices_tokens['access']}")

    response = api_client.post(LOGOUT_URL, {"refresh": bobs_refresh})

    assert response.status_code == 400
    assert api_client.post(REFRESH_URL, {"refresh": bobs_refresh}).status_code == 200


def test_current_user_with_valid_bearer_token(api_client, user):
    access = login(api_client).data["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    response = api_client.get(ME_URL)

    assert response.status_code == 200
    assert response.data == {"id": user.id, "username": "alice", "email": user.email}


@pytest.mark.parametrize("authorization", [None, "Bearer not-a-token"])
def test_current_user_without_valid_token_returns_401(api_client, user, authorization):
    if authorization:
        api_client.credentials(HTTP_AUTHORIZATION=authorization)

    assert api_client.get(ME_URL).status_code == 401


def test_login_is_throttled_after_five_attempts(api_client, user):
    for _ in range(5):
        assert login(api_client, password="wrong-password").status_code == 401

    assert login(api_client, password="wrong-password").status_code == 429
