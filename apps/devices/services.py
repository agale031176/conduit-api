from django.utils import timezone


def soft_delete_device(device):
    """Mark a device as deleted without removing its row."""
    device.deleted_at = timezone.now()
    device.save(update_fields=["deleted_at", "updated_at"])
    return device
