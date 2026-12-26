import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from .serializers import DeviceSerializer

logger = logging.getLogger(__name__)


def tenant_group_name(tenant_id):
    return f"devices.tenant.{tenant_id}"


def publish_device_state(device):
    """Send the device's current state to its tenant's WebSocket group.

    Failures are logged instead of raised: the state is already saved, and
    clients recover missed changes by reconnecting with ``last_sync``.
    """
    message = {
        "type": "device.state",
        "device": dict(DeviceSerializer(device).data),
    }
    group = tenant_group_name(device.provider_link.tenant_id)
    try:
        async_to_sync(get_channel_layer().group_send)(group, message)
    except Exception:
        logger.exception("Failed to publish state for device %s", device.pk)
