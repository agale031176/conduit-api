import logging
import time
import uuid
from datetime import timedelta

from django.core.cache import caches
from django.core.cache.backends.redis import RedisCache, RedisSerializer
from django.utils import timezone

from apps.connectors.models import DeadLetter
from apps.connectors.tuya.client import TuyaClient
from apps.connectors.tuya.errors import (
    TokenLockUnavailable,
    TokenRefreshInProgress,
    TuyaError,
)
from apps.devices.models import Device
from apps.devices.realtime import publish_device_state

logger = logging.getLogger(__name__)

SWITCH_CATEGORIES = {"kg", "cz"}
TOKEN_REFRESH_MARGIN = timedelta(seconds=60)
TOKEN_FIELDS = [
    "access_token_encrypted",
    "refresh_token_encrypted",
    "access_token_expires_at",
]
TOKEN_LOCK_TIMEOUT_SECONDS = 30
TOKEN_LOCK_RETRY_AFTER_SECONDS = 5
# Bounded wait for another worker's refresh: about 25 seconds at 0.1s per poll.
TOKEN_WAIT_POLLS = 250
TOKEN_WAIT_INTERVAL_SECONDS = 0.1

# Delete the lock only if it still holds our owner token, atomically.
RELEASE_LOCK_SCRIPT = (
    "if redis.call('GET', KEYS[1]) == ARGV[1] then "
    "return redis.call('DEL', KEYS[1]) else return 0 end"
)


def _lock_key(link):
    return f"tuya:token-refresh:{link.pk}"


def _acquire(key, owner):
    return caches["default"].add(key, owner, timeout=TOKEN_LOCK_TIMEOUT_SECONDS)


def _release(key, owner):
    backend = caches["default"]
    if isinstance(backend, RedisCache):
        raw_key = backend.make_and_validate_key(key)
        # Private Django API: the raw client is needed for an atomic compare-and-delete.
        client = backend._cache.get_client(key, write=True)
        # Django pickles cached values, so the stored owner is the serialized form.
        client.eval(RELEASE_LOCK_SCRIPT, 1, raw_key, RedisSerializer().dumps(owner))
        return
    if backend.get(key) == owner:
        backend.delete(key)


def _acquire_lock(link, key, owner):
    try:
        return _acquire(key, owner)
    except Exception as exc:
        logger.exception("Token refresh lock unavailable for link %s", link.pk)
        raise TokenLockUnavailable(
            "Token refresh coordination is unavailable; retry later.",
            retry_after=TOKEN_LOCK_RETRY_AFTER_SECONDS,
        ) from exc


def _release_lock(link, key, owner):
    # The refresh already succeeded or failed; a release error must not mask it.
    # The lock still expires after TOKEN_LOCK_TIMEOUT_SECONDS.
    try:
        _release(key, owner)
    except Exception:
        logger.exception("Failed to release token refresh lock for link %s", link.pk)


def _record_dead_letter(link, operation, target, payload, exc):
    DeadLetter.objects.create(
        tenant=link.tenant,
        provider=link.provider,
        operation=operation,
        target=target,
        payload=payload,
        error_code=str(exc.code or type(exc).__name__),
        error_message=exc.message,
    )


def _token_is_fresh(link):
    return link.access_token_expires_at - timezone.now() > TOKEN_REFRESH_MARGIN


def _wait_for_refresh(link):
    """Wait for the lock holder to store a fresh token, bounded by poll count."""
    for _ in range(TOKEN_WAIT_POLLS):
        time.sleep(TOKEN_WAIT_INTERVAL_SECONDS)
        link.refresh_from_db(fields=TOKEN_FIELDS)
        if _token_is_fresh(link):
            return link.get_access_token()
    raise TokenRefreshInProgress(
        "Token refresh is already in progress; retry shortly.",
        retry_after=TOKEN_LOCK_RETRY_AFTER_SECONDS,
    )


def valid_access_token(link, client=None):
    if _token_is_fresh(link):
        return link.get_access_token()

    client = client or TuyaClient()
    key = _lock_key(link)
    owner = uuid.uuid4().hex
    if not _acquire_lock(link, key, owner):
        return _wait_for_refresh(link)

    try:
        # Another worker may have refreshed while we waited for the lock.
        link.refresh_from_db(fields=TOKEN_FIELDS)
        if _token_is_fresh(link):
            return link.get_access_token()

        result = client.refresh_token(link.get_refresh_token())
        link.set_tokens(
            access_token=result["access_token"],
            refresh_token=result["refresh_token"],
            expires_at=timezone.now() + timedelta(seconds=result["expire_time"]),
        )
        link.save(update_fields=[*TOKEN_FIELDS, "updated_at"])
        return link.get_access_token()
    finally:
        _release_lock(link, key, owner)


def _switch_code(status_list):
    codes = [item.get("code", "") for item in status_list or []]
    for code in codes:
        if code == "switch" or (code.startswith("switch_") and code[7:].isdigit()):
            return code
    return None


def sync_devices(link, client=None):
    """Discover Tuya switch devices for a link and upsert Device rows."""
    client = client or TuyaClient()
    try:
        access_token = valid_access_token(link, client)
        devices = client.list_user_devices(access_token, link.external_user_id) or []
        synced = []
        for raw in devices:
            if raw.get("category") not in SWITCH_CATEGORIES:
                continue
            status = client.get_device_status(access_token, raw["id"]) or []
            switch_code = _switch_code(status)
            if switch_code is None:
                continue
            is_on = next(
                (s.get("value") for s in status if s.get("code") == switch_code), None
            )
            device, _ = Device.objects.update_or_create(
                provider_link=link,
                external_id=raw["id"],
                defaults={
                    "name": raw.get("name", "")[:255],
                    "category": raw["category"],
                    "switch_code": switch_code,
                    "is_online": bool(raw.get("online", False)),
                    "is_on": bool(is_on) if is_on is not None else None,
                    "last_synced_at": timezone.now(),
                    # A device Tuya still lists is live again.
                    "deleted_at": None,
                },
            )
            publish_device_state(device)
            synced.append(device)
        return synced
    except TuyaError as exc:
        _record_dead_letter(link, "sync_devices", link.external_user_id, {}, exc)
        raise


def set_switch_state(device, on, client=None):
    """Send an on/off command and return the device with its resulting state."""
    client = client or TuyaClient()
    link = device.provider_link
    commands = [{"code": device.switch_code, "value": bool(on)}]
    try:
        access_token = valid_access_token(link, client)
        client.send_commands(access_token, device.external_id, commands)
    except TuyaError as exc:
        _record_dead_letter(
            link,
            "set_switch_state",
            device.external_id,
            {"on": bool(on)},
            exc,
        )
        raise

    # The vendor accepted the command, so a failed readback must not dead-letter it.
    try:
        status = client.get_device_status(access_token, device.external_id) or []
    except TuyaError:
        logger.warning(
            "Status readback failed after accepted command for device %s",
            device.external_id,
            exc_info=True,
        )
        status = []

    state = next(
        (s.get("value") for s in status if s.get("code") == device.switch_code), None
    )
    device.is_on = bool(state) if state is not None else bool(on)
    device.last_synced_at = timezone.now()
    device.save(update_fields=["is_on", "last_synced_at", "updated_at"])
    publish_device_state(device)
    return device
