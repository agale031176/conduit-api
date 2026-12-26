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
    """Return a tenant's devices, optionally only those changed after last_sync."""
    queryset = Device.objects.filter(provider_link__tenant_id=tenant_id)
    if last_sync is not None:
        queryset = queryset.filter(updated_at__gt=last_sync)
    return queryset
