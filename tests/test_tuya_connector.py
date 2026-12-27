import json
import random
import threading
import time
from datetime import timedelta
from urllib.parse import urlsplit

import pytest
import requests
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.cache import caches
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Tenant
from apps.connectors.errors import ProviderAuthenticationError, ProviderError
from apps.connectors.models import DeadLetter
from apps.connectors.providers import DEVICE_PROVIDERS
from apps.connectors.tuya import client as tuya_client
from apps.connectors.tuya import service
from apps.connectors.tuya.errors import (
    TokenLockUnavailable,
    TokenRefreshInProgress,
    TuyaServerError,
)
from apps.devices.models import Device
from apps.devices.services import soft_delete_device
from apps.integrations.models import ProviderLink
from apps.integrations.oauth import build_state

pytestmark = pytest.mark.django_db

CALLBACK_URL = "/api/integrations/tuya/callback/"
SYNC_URL = "/api/integrations/tuya/sync/"
DEVICES_URL = "/api/devices/"


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("no body")
        return self._payload


def ok(result):
    return FakeResponse(200, {"success": True, "result": result})


@pytest.fixture
def tenant():
    return Tenant.objects.create(name="Acme")


@pytest.fixture
def user(django_user_model, tenant):
    return django_user_model.objects.create_user(
        username="alice", password="x", tenant=tenant
    )


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture(autouse=True)
def tuya_settings(settings, monkeypatch):
    settings.CREDENTIAL_ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.TUYA_CLIENT_ID = "client-id"
    settings.TUYA_CLIENT_SECRET = "client-secret"
    settings.TUYA_AUTHORIZE_URL = "https://auth.example.com/authorize"
    settings.TUYA_OAUTH_REDIRECT_URI = "https://app.example.com/callback"
    settings.TUYA_MAX_ATTEMPTS = 3
    monkeypatch.setattr(tuya_client.time, "sleep", lambda _seconds: None)


@pytest.fixture
def tuya_calls(monkeypatch):
    """Route mocked Tuya HTTP calls by (method, path). Tests fill `routes`."""

    class Calls:
        routes = {}
        log = []

        def __call__(self, method, url, **kwargs):
            path = url.split("://", 1)[1].split("/", 1)[1]
            path = "/" + path.split("?", 1)[0]
            self.log.append((method, path, kwargs))
            handler = self.routes[(method, path)]
            if isinstance(handler, list):
                handler = handler.pop(0)
            if isinstance(handler, Exception):
                raise handler
            return handler

    calls = Calls()
    monkeypatch.setattr(tuya_client.requests, "request", calls)
    return calls


@pytest.fixture
def auth_client(api_client, user):
    api_client.force_authenticate(user=user)
    return api_client


@pytest.fixture
def link(tenant):
    link = ProviderLink(
        tenant=tenant,
        provider=ProviderLink.Provider.TUYA,
        external_user_id="uid-1",
        access_token_expires_at=timezone.now() + timedelta(hours=1),
    )
    link.set_tokens(
        access_token="access-1",
        refresh_token="refresh-1",
        expires_at=timezone.now() + timedelta(hours=1),
    )
    link.save()
    return link


@pytest.fixture
def switch_device(link):
    return Device.objects.create(
        provider_link=link,
        external_id="dev-1",
        name="Lamp",
        category="cz",
        switch_code="switch_1",
        is_online=True,
        is_on=False,
    )


def test_callback_stores_tokens_encrypted(tenant, tuya_calls):
    tuya_calls.routes[("GET", "/v1.0/token")] = ok(
        {
            "uid": "uid-1",
            "access_token": "plain-access",
            "refresh_token": "plain-refresh",
            "expire_time": 7200,
        }
    )
    response = APIClient().get(
        CALLBACK_URL, {"code": "abc", "state": build_state(tenant.id)}
    )

    assert response.status_code == 201
    link = ProviderLink.objects.get(tenant=tenant)
    assert "plain-access" not in link.access_token_encrypted
    assert "plain-refresh" not in link.refresh_token_encrypted
    assert link.get_access_token() == "plain-access"
    assert link.get_refresh_token() == "plain-refresh"


def test_callback_rejects_tampered_state(tenant, tuya_calls):
    state = build_state(tenant.id) + "tampered"
    response = APIClient().get(CALLBACK_URL, {"code": "abc", "state": state})

    assert response.status_code == 400
    assert not ProviderLink.objects.exists()
    assert tuya_calls.log == []


def test_callback_rejects_state_signed_with_other_salt(tenant, tuya_calls):
    state = signing.dumps({"tenant_id": tenant.id}, salt="other")
    response = APIClient().get(CALLBACK_URL, {"code": "abc", "state": state})

    assert response.status_code == 400
    assert tuya_calls.log == []


def test_sync_discovers_only_switch_devices(auth_client, link, tuya_calls):
    tuya_calls.routes[("GET", "/v1.0/users/uid-1/devices")] = ok(
        [
            {"id": "plug", "name": "Plug", "category": "cz", "online": True},
            {"id": "bulb", "name": "Bulb", "category": "dj", "online": True},
        ]
    )
    tuya_calls.routes[("GET", "/v1.0/devices/plug/status")] = ok(
        [{"code": "switch_1", "value": True}]
    )

    response = auth_client.post(SYNC_URL)

    assert response.status_code == 200
    assert response.json() == {"synced": 1}
    device = Device.objects.get(provider_link=link)
    assert device.external_id == "plug"
    assert device.switch_code == "switch_1"
    assert device.is_on is True


def test_failed_readback_after_accepted_command_is_not_dead_lettered(
    auth_client, switch_device, tuya_calls
):
    tuya_calls.routes[("POST", "/v1.0/devices/dev-1/commands")] = ok(True)
    tuya_calls.routes[("GET", "/v1.0/devices/dev-1/status")] = [
        FakeResponse(503),
        FakeResponse(503),
        FakeResponse(503),
    ]

    response = auth_client.post(
        f"{DEVICES_URL}{switch_device.pk}/command/", {"on": True}, format="json"
    )

    assert response.status_code == 200
    assert response.json()["is_on"] is True
    assert not DeadLetter.objects.exists()


def test_sync_restores_soft_deleted_device_still_listed_by_tuya(
    auth_client, link, switch_device, tuya_calls
):
    soft_delete_device(switch_device)
    tuya_calls.routes[("GET", "/v1.0/users/uid-1/devices")] = ok(
        [{"id": "dev-1", "name": "Lamp", "category": "cz", "online": True}]
    )
    tuya_calls.routes[("GET", "/v1.0/devices/dev-1/status")] = ok(
        [{"code": "switch_1", "value": True}]
    )

    auth_client.post(SYNC_URL)

    switch_device.refresh_from_db()
    assert switch_device.deleted_at is None


def test_command_returns_resulting_state(auth_client, switch_device, tuya_calls):
    tuya_calls.routes[("POST", "/v1.0/devices/dev-1/commands")] = ok(True)
    tuya_calls.routes[("GET", "/v1.0/devices/dev-1/status")] = ok(
        [{"code": "switch_1", "value": True}]
    )

    response = auth_client.post(
        f"{DEVICES_URL}{switch_device.pk}/command/", {"on": True}, format="json"
    )

    assert response.status_code == 200
    assert response.json()["is_on"] is True
    command_call = next(c for c in tuya_calls.log if c[0] == "POST")
    assert b'"value":true' in command_call[2]["data"].encode()


def test_command_dispatches_to_device_provider(
    auth_client, switch_device, tuya_calls, monkeypatch
):
    class OtherProvider:
        def set_switch_state(self, device, on):
            assert device.pk == switch_device.pk
            device.is_on = on
            return device

    switch_device.provider_link.provider = "other"
    switch_device.provider_link.save(update_fields=["provider"])
    monkeypatch.setitem(DEVICE_PROVIDERS, "other", OtherProvider())

    response = auth_client.post(
        f"{DEVICES_URL}{switch_device.pk}/command/", {"on": True}, format="json"
    )

    assert response.status_code == 200
    assert response.json()["is_on"] is True
    assert tuya_calls.log == []


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [(ProviderAuthenticationError("relink"), 409), (ProviderError("failed"), 502)],
)
def test_other_provider_errors_are_handled(
    auth_client, switch_device, monkeypatch, error, expected_status
):
    class OtherProvider:
        def set_switch_state(self, device, on):
            raise error

    switch_device.provider_link.provider = "other"
    switch_device.provider_link.save(update_fields=["provider"])
    monkeypatch.setitem(DEVICE_PROVIDERS, "other", OtherProvider())

    response = auth_client.post(
        f"{DEVICES_URL}{switch_device.pk}/command/", {"on": True}, format="json"
    )

    assert response.status_code == expected_status


def test_unknown_device_provider_is_reported(auth_client, switch_device, caplog):
    switch_device.provider_link.provider = "unknown"
    switch_device.provider_link.save(update_fields=["provider"])

    response = auth_client.post(
        f"{DEVICES_URL}{switch_device.pk}/command/", {"on": True}, format="json"
    )

    assert response.status_code == 502
    assert "No device provider registered for 'unknown'" in caplog.text


def test_server_errors_retry_then_dead_letter(auth_client, switch_device, tuya_calls):
    tuya_calls.routes[("POST", "/v1.0/devices/dev-1/commands")] = [
        FakeResponse(503),
        FakeResponse(500),
        FakeResponse(502),
    ]

    response = auth_client.post(
        f"{DEVICES_URL}{switch_device.pk}/command/", {"on": True}, format="json"
    )

    assert response.status_code == 502
    assert len([c for c in tuya_calls.log if c[0] == "POST"]) == 3
    dead_letter = DeadLetter.objects.get()
    assert dead_letter.operation == "set_switch_state"
    assert dead_letter.target == "dev-1"
    assert dead_letter.payload == {"on": True}


def test_timeout_is_retried_then_succeeds(auth_client, switch_device, tuya_calls):
    tuya_calls.routes[("POST", "/v1.0/devices/dev-1/commands")] = [
        requests.Timeout("slow"),
        ok(True),
    ]
    tuya_calls.routes[("GET", "/v1.0/devices/dev-1/status")] = ok(
        [{"code": "switch_1", "value": False}]
    )

    response = auth_client.post(
        f"{DEVICES_URL}{switch_device.pk}/command/", {"on": False}, format="json"
    )

    assert response.status_code == 200
    assert response.json()["is_on"] is False
    assert len([c for c in tuya_calls.log if c[0] == "POST"]) == 2


def test_auth_failure_is_not_retried_and_returns_409(
    auth_client, switch_device, tuya_calls
):
    tuya_calls.routes[("POST", "/v1.0/devices/dev-1/commands")] = FakeResponse(401)

    response = auth_client.post(
        f"{DEVICES_URL}{switch_device.pk}/command/", {"on": True}, format="json"
    )

    assert response.status_code == 409
    assert len([c for c in tuya_calls.log if c[0] == "POST"]) == 1
    assert DeadLetter.objects.filter(operation="set_switch_state").exists()


def test_expired_access_token_is_refreshed(
    auth_client, link, switch_device, tuya_calls
):
    link.access_token_expires_at = timezone.now() - timedelta(minutes=1)
    link.save(update_fields=["access_token_expires_at"])
    tuya_calls.routes[("GET", "/v1.0/token/refresh-1")] = ok(
        {"access_token": "access-2", "refresh_token": "refresh-2", "expire_time": 7200}
    )
    tuya_calls.routes[("POST", "/v1.0/devices/dev-1/commands")] = ok(True)
    tuya_calls.routes[("GET", "/v1.0/devices/dev-1/status")] = ok(
        [{"code": "switch_1", "value": True}]
    )

    response = auth_client.post(
        f"{DEVICES_URL}{switch_device.pk}/command/", {"on": True}, format="json"
    )

    assert response.status_code == 200
    link.refresh_from_db()
    assert link.get_access_token() == "access-2"
    assert link.get_refresh_token() == "refresh-2"


def test_other_tenant_cannot_command_device(api_client, switch_device, tuya_calls):
    intruder = get_user_model().objects.create_user(
        username="mallory", password="x", tenant=Tenant.objects.create(name="Other")
    )
    api_client.force_authenticate(user=intruder)

    response = api_client.post(
        f"{DEVICES_URL}{switch_device.pk}/command/", {"on": True}, format="json"
    )

    assert response.status_code == 404
    assert tuya_calls.log == []


class FlakyVendor:
    """Fake Tuya HTTP endpoint that fails about half of all calls.

    Failures are a mix of timeouts and 5xx responses drawn from a seeded RNG,
    so every run is repeatable and needs no vendor credentials.
    """

    def __init__(self, seed, failure_rate=0.5):
        self.rng = random.Random(seed)
        self.failure_rate = failure_rate
        self.switch_on = False
        self.calls = 0
        self.failures = 0

    def __call__(self, method, url, **kwargs):
        self.calls += 1
        if self.rng.random() < self.failure_rate:
            self.failures += 1
            if self.rng.random() < 0.5:
                raise requests.Timeout("simulated timeout")
            return FakeResponse(self.rng.choice([500, 502, 503]))

        path = urlsplit(url).path
        if (method, path) == ("POST", "/v1.0/devices/dev-1/commands"):
            command = json.loads(kwargs["data"])["commands"][0]
            self.switch_on = command["value"]
            return ok(True)
        if (method, path) == ("GET", "/v1.0/devices/dev-1/status"):
            return ok([{"code": "switch_1", "value": self.switch_on}])
        raise AssertionError(f"unexpected Tuya call {method} {path}")


@pytest.mark.parametrize("seed", range(10))
def test_commands_end_terminal_under_vendor_failures(
    auth_client, switch_device, monkeypatch, seed
):
    command_count = 100
    vendor = FlakyVendor(seed=seed)
    monkeypatch.setattr(tuya_client.requests, "request", vendor)
    last_successful_on = False
    statuses = []

    for index in range(command_count):
        on = index % 2 == 0
        response = auth_client.post(
            f"{DEVICES_URL}{switch_device.pk}/command/", {"on": on}, format="json"
        )
        statuses.append(response.status_code)
        if response.status_code == 200:
            last_successful_on = on

    switch_device.refresh_from_db()
    dead_letters = DeadLetter.objects.filter(operation="set_switch_state")

    assert set(statuses) <= {200, 502}
    assert dead_letters.count() == statuses.count(502)
    assert 0 < dead_letters.count() < command_count
    assert vendor.failures > 0
    assert vendor.calls > command_count
    assert switch_device.is_on == last_successful_on
    assert vendor.switch_on == last_successful_on


REAL_SLEEP = time.sleep


class FakeRefreshClient:
    """Counts token refresh calls. Optionally sleeps to widen the race window."""

    def __init__(self, delay=0.0):
        self.delay = delay
        self.calls = 0
        self._count_lock = threading.Lock()

    def refresh_token(self, refresh_token):
        with self._count_lock:
            self.calls += 1
        if self.delay:
            REAL_SLEEP(self.delay)
        return {
            "access_token": "access-2",
            "refresh_token": "refresh-2",
            "expire_time": 7200,
        }


def expire_link(link):
    link.access_token_expires_at = timezone.now() - timedelta(minutes=1)
    link.save(update_fields=["access_token_expires_at"])


@pytest.mark.django_db(transaction=True)
def test_concurrent_expired_refresh_calls_vendor_once(link, monkeypatch):
    monkeypatch.setattr(service.time, "sleep", REAL_SLEEP)
    expire_link(link)
    client = FakeRefreshClient(delay=0.2)
    results, errors = [], []

    def worker():
        try:
            fresh = ProviderLink.objects.get(pk=link.pk)
            results.append(service.valid_access_token(fresh, client))
        except Exception as exc:
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert client.calls == 1
    assert results == ["access-2"] * 5


def test_lock_holder_reuses_token_refreshed_by_another_worker(link):
    stale = ProviderLink.objects.get(pk=link.pk)
    expire_link(stale)
    fresh = ProviderLink.objects.get(pk=link.pk)
    fresh.set_tokens(
        access_token="access-from-peer",
        refresh_token="refresh-from-peer",
        expires_at=timezone.now() + timedelta(hours=1),
    )
    fresh.save()
    client = FakeRefreshClient()

    token = service.valid_access_token(stale, client)

    assert token == "access-from-peer"
    assert client.calls == 0


def test_lock_is_released_after_refresh_error(link):
    expire_link(link)
    key = service._lock_key(link)

    class FailingClient:
        def refresh_token(self, refresh_token):
            raise TuyaServerError("boom", status_code=500)

    with pytest.raises(TuyaServerError):
        service.valid_access_token(link, FailingClient())
    assert caches["default"].get(key) is None

    client = FakeRefreshClient()
    assert service.valid_access_token(link, client) == "access-2"
    assert client.calls == 1


def test_release_does_not_delete_lock_owned_by_another_token(link):
    key = service._lock_key(link)
    caches["default"].add(key, "other-owner", timeout=30)

    service._release(key, "my-owner")

    assert caches["default"].get(key) == "other-owner"
    caches["default"].delete(key)


def test_lock_store_failure_raises_without_vendor_call(link, monkeypatch):
    expire_link(link)

    def unavailable(key, owner):
        raise ConnectionError("redis down")

    monkeypatch.setattr(service, "_acquire", unavailable)
    client = FakeRefreshClient()

    with pytest.raises(TokenLockUnavailable):
        service.valid_access_token(link, client)
    assert client.calls == 0


def test_waiter_timeout_raises_retryable_error(link):
    expire_link(link)
    key = service._lock_key(link)
    caches["default"].add(key, "stuck-owner", timeout=30)
    client = FakeRefreshClient()

    try:
        with pytest.raises(TokenRefreshInProgress) as excinfo:
            service.valid_access_token(link, client)
    finally:
        caches["default"].delete(key)

    assert excinfo.value.retry_after > 0
    assert client.calls == 0


def test_busy_token_refresh_returns_503_without_dead_letter(
    auth_client, switch_device, monkeypatch
):
    def busy(link, client=None):
        raise TokenRefreshInProgress("busy", retry_after=5)

    monkeypatch.setattr(service, "valid_access_token", busy)

    response = auth_client.post(
        f"{DEVICES_URL}{switch_device.pk}/command/", {"on": True}, format="json"
    )

    assert response.status_code == 503
    assert response["Retry-After"] == "5"
    assert not DeadLetter.objects.exists()
