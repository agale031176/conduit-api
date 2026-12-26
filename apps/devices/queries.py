from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import Device


def parse_last_sync(value):
    """Parse an ISO 8601 ``last_sync`` value into an aware datetime.

    Raises ``ValueError`` when the value is not a valid datetime.
    """
    parsed = parse_datetime(value)
    if parsed is None:
        raise ValueError(f"Invalid last_sync value: {value!r}")
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_default_timezone())
    return parsed


def devices_for_tenant(tenant_id, last_sync=None):
    """Return a tenant's devices.

    Without last_sync, only live devices are returned. With last_sync, the
    devices changed after it are returned, including soft-deleted ones so
    clients can remove them.
    """
    queryset = Device.objects.filter(provider_link__tenant_id=tenant_id)
    if last_sync is not None:
        return queryset.filter(updated_at__gt=last_sync)
    return queryset.filter(deleted_at__isnull=True)
