from django.utils import timezone

from .realtime import publish_device_state


def soft_delete_device(device):
    """Mark a device as deleted without removing its row, and notify clients."""
    device.deleted_at = timezone.now()
    device.save(update_fields=["deleted_at", "updated_at"])
    publish_device_state(device)
    return device
