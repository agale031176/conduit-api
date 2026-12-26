from datetime import timedelta
from urllib.parse import urlencode

import pytest
from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import Tenant
from apps.accounts.ws_auth import JWTAuthMiddleware
from apps.connectors.tuya.service import set_switch_state
from apps.devices.models import Device
from apps.devices.realtime import tenant_group_name
from apps.devices.routing import websocket_urlpatterns
from apps.devices.services import soft_delete_device
from apps.integrations.models import ProviderLink

DEVICES_URL = "/api/devices/"
WS_PATH = "/ws/devices/"
WS_CLOSE_UNAUTHORIZED = 4401
WS_CLOSE_BAD_REQUEST = 4400


class FakeTuyaClient:
    def send_commands(self, access_token, device_id, commands):
        return None

    def get_device_status(self, access_token, device_id):
        return [{"code": "switch_1", "value": True}]


@pytest.fixture(autouse=True)
def encryption_key(settings):
    settings.CREDENTIAL_ENCRYPTION_KEY = Fernet.generate_key().decode()


def create_tenant(name):
    """Return (user, provider_link) for a new tenant."""
    tenant = Tenant.objects.create(name=name)
    user = get_user_model().objects.create_user(
        username=f"{name}-user", password="x", tenant=tenant
    )
    link = ProviderLink(
        tenant=tenant,
        provider=ProviderLink.Provider.TUYA,
        external_user_id=f"{name}-uid",
        access_token_expires_at=timezone.now() + timedelta(hours=1),
    )
    link.set_tokens(
        access_token="access",
        refresh_token="refresh",
        expires_at=timezone.now() + timedelta(hours=1),
    )
    link.save()
    return user, link


def add_device(link, external_id):
    return Device.objects.create(
        provider_link=link,
        external_id=external_id,
        name=f"{external_id} lamp",
        category="cz",
        switch_code="switch_1",
        is_online=True,
        is_on=False,
    )


def create_tenant_with_device(name, external_id):
    user, link = create_tenant(name)
    return user, add_device(link, external_id)


def set_updated_at(device, when):
    # update() bypasses auto_now so tests control the change timestamp.
    Device.objects.filter(pk=device.pk).update(updated_at=when)


def make_communicator(token, query=None):
    query_string = urlencode({"token": token, **(query or {})})
    app = JWTAuthMiddleware(URLRouter(websocket_urlpatterns))
    return WebsocketCommunicator(app, f"{WS_PATH}?{query_string}")


@pytest.mark.django_db
def test_device_list_last_sync_returns_only_devices_changed_since():
    user, link = create_tenant("acme")
    stale = add_device(link, "dev-stale")
    changed = add_device(link, "dev-changed")
    cutoff = timezone.now()
    set_updated_at(stale, cutoff - timedelta(hours=1))
    set_updated_at(changed, cutoff + timedelta(minutes=1))
    api_client = APIClient()
    api_client.force_authenticate(user)

    response = api_client.get(DEVICES_URL, {"last_sync": cutoff.isoformat()})

    assert response.status_code == 200
    assert [d["external_id"] for d in response.json()] == ["dev-changed"]


@pytest.mark.django_db
def test_soft_delete_keeps_row_and_bumps_updated_at():
    _, device = create_tenant_with_device("acme", "dev-1")
    set_updated_at(device, timezone.now() - timedelta(hours=1))
    before = Device.objects.get(pk=device.pk).updated_at

    soft_delete_device(device)

    stored = Device.objects.get(pk=device.pk)
    assert stored.deleted_at is not None
    assert stored.updated_at > before


@pytest.mark.django_db
def test_device_list_excludes_soft_deleted_devices():
    user, link = create_tenant("acme")
    add_device(link, "dev-live")
    soft_delete_device(add_device(link, "dev-gone"))
    api_client = APIClient()
    api_client.force_authenticate(user)

    response = api_client.get(DEVICES_URL)

    assert [d["external_id"] for d in response.json()] == ["dev-live"]


@pytest.mark.django_db
def test_device_list_last_sync_includes_soft_deleted_devices_flagged():
    user, link = create_tenant("acme")
    gone = add_device(link, "dev-gone")
    cutoff = timezone.now()
    soft_delete_device(gone)
    api_client = APIClient()
    api_client.force_authenticate(user)

    response = api_client.get(DEVICES_URL, {"last_sync": cutoff.isoformat()})

    assert [(d["external_id"], d["deleted"]) for d in response.json()] == [
        ("dev-gone", True)
    ]


@pytest.mark.django_db
def test_command_on_soft_deleted_device_returns_not_found():
    user, device = create_tenant_with_device("acme", "dev-1")
    soft_delete_device(device)
    api_client = APIClient()
    api_client.force_authenticate(user)

    response = api_client.post(
        f"{DEVICES_URL}{device.pk}/command/", {"on": True}, format="json"
    )

    assert response.status_code == 404


@pytest.mark.django_db
def test_soft_delete_publishes_deleted_state_to_tenant_group():
    user, device = create_tenant_with_device("acme", "dev-1")
    layer = get_channel_layer()
    channel = async_to_sync(layer.new_channel)()
    async_to_sync(layer.group_add)(tenant_group_name(user.tenant_id), channel)

    soft_delete_device(device)

    message = async_to_sync(layer.receive)(channel)
    assert message["type"] == "device.state"
    assert message["device"]["id"] == device.id
    assert message["device"]["deleted"] is True


@pytest.mark.django_db
def test_device_list_rejects_invalid_last_sync():
    user, _ = create_tenant_with_device("acme", "dev-1")
    api_client = APIClient()
    api_client.force_authenticate(user)

    response = api_client.get(DEVICES_URL, {"last_sync": "yesterday"})

    assert response.status_code == 400
    assert "last_sync" in response.json()


@pytest.mark.django_db
def test_device_state_change_publishes_to_tenant_group():
    user, device = create_tenant_with_device("acme", "dev-1")
    layer = get_channel_layer()
    channel = async_to_sync(layer.new_channel)()
    async_to_sync(layer.group_add)(tenant_group_name(user.tenant_id), channel)

    set_switch_state(device, True, client=FakeTuyaClient())

    message = async_to_sync(layer.receive)(channel)
    assert message["type"] == "device.state"
    assert message["device"]["id"] == device.id
    assert message["device"]["is_on"] is True


@pytest.mark.django_db(transaction=True)
def test_websocket_pushes_state_changes_only_to_own_tenant():
    async def scenario():
        user, device = await database_sync_to_async(create_tenant_with_device)(
            "acme", "dev-1"
        )
        _, other_device = await database_sync_to_async(create_tenant_with_device)(
            "globex", "dev-2"
        )
        communicator = make_communicator(str(AccessToken.for_user(user)))
        connected, _ = await communicator.connect()
        assert connected

        await database_sync_to_async(set_switch_state)(
            other_device, True, client=FakeTuyaClient()
        )
        await communicator.receive_nothing()

        await database_sync_to_async(set_switch_state)(
            device, True, client=FakeTuyaClient()
        )
        message = await communicator.receive_json_from()
        assert message["type"] == "device.state"
        assert message["device"]["id"] == device.id
        assert message["device"]["is_on"] is True
        await communicator.disconnect()

    async_to_sync(scenario)()


@pytest.mark.django_db(transaction=True)
def test_websocket_last_sync_catch_up_sends_devices_changed_since():
    async def scenario():
        user, link = await database_sync_to_async(create_tenant)("acme")
        stale = await database_sync_to_async(add_device)(link, "dev-stale")
        changed = await database_sync_to_async(add_device)(link, "dev-changed")
        cutoff = timezone.now()
        await database_sync_to_async(set_updated_at)(stale, cutoff - timedelta(hours=1))
        await database_sync_to_async(set_updated_at)(
            changed, cutoff + timedelta(minutes=1)
        )

        communicator = make_communicator(
            str(AccessToken.for_user(user)),
            {"last_sync": cutoff.isoformat()},
        )
        connected, _ = await communicator.connect()
        assert connected

        snapshot = await communicator.receive_json_from()
        assert snapshot["type"] == "devices.snapshot"
        assert [d["external_id"] for d in snapshot["devices"]] == ["dev-changed"]
        assert snapshot["server_time"]
        await communicator.disconnect()

    async_to_sync(scenario)()


async def reconnect_with_last_sync(user, last_sync):
    """Connect with last_sync, read the snapshot, then disconnect."""
    communicator = make_communicator(
        str(AccessToken.for_user(user)), {"last_sync": last_sync}
    )
    connected, _ = await communicator.connect()
    assert connected
    snapshot = await communicator.receive_json_from()
    await communicator.disconnect()
    assert snapshot["type"] == "devices.snapshot"
    return snapshot


@pytest.mark.django_db(transaction=True)
def test_reconnect_returns_changes_made_while_disconnected():
    async def scenario():
        user, device = await database_sync_to_async(create_tenant_with_device)(
            "acme", "dev-1"
        )
        first = await reconnect_with_last_sync(
            user, (timezone.now() - timedelta(hours=1)).isoformat()
        )
        assert [d["external_id"] for d in first["devices"]] == ["dev-1"]

        # The client is disconnected here, so the live push is not received.
        await database_sync_to_async(set_switch_state)(
            device, True, client=FakeTuyaClient()
        )

        second = await reconnect_with_last_sync(user, first["server_time"])
        assert [d["external_id"] for d in second["devices"]] == ["dev-1"]
        assert second["devices"][0]["is_on"] is True

    async_to_sync(scenario)()


@pytest.mark.django_db(transaction=True)
def test_reconnect_with_latest_server_time_returns_no_devices():
    async def scenario():
        user, _ = await database_sync_to_async(create_tenant_with_device)(
            "acme", "dev-1"
        )
        first = await reconnect_with_last_sync(
            user, (timezone.now() - timedelta(hours=1)).isoformat()
        )

        second = await reconnect_with_last_sync(user, first["server_time"])
        assert second["devices"] == []
        assert second["server_time"]

    async_to_sync(scenario)()


@pytest.mark.django_db(transaction=True)
def test_websocket_rejects_missing_token_and_invalid_last_sync():
    async def scenario():
        user, _ = await database_sync_to_async(create_tenant_with_device)(
            "acme", "dev-1"
        )
        app = JWTAuthMiddleware(URLRouter(websocket_urlpatterns))

        anonymous = WebsocketCommunicator(app, WS_PATH)
        connected, code = await anonymous.connect()
        assert connected is False
        assert code == WS_CLOSE_UNAUTHORIZED

        bad_cutoff = make_communicator(
            str(AccessToken.for_user(user)), {"last_sync": "yesterday"}
        )
        connected, code = await bad_cutoff.connect()
        assert connected is False
        assert code == WS_CLOSE_BAD_REQUEST

    async_to_sync(scenario)()
