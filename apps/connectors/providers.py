import logging
from typing import Protocol

from apps.connectors.errors import UnsupportedProviderError
from apps.connectors.tuya.provider import TuyaDeviceProvider
from apps.devices.models import Device
from apps.integrations.models import ProviderLink

logger = logging.getLogger(__name__)


class DeviceProvider(Protocol):
    def set_switch_state(self, device: Device, on: bool) -> Device: ...


DEVICE_PROVIDERS: dict[str, DeviceProvider] = {
    ProviderLink.Provider.TUYA: TuyaDeviceProvider(),
}


def get_device_provider(provider: str) -> DeviceProvider:
    try:
        return DEVICE_PROVIDERS[provider]
    except KeyError as exc:
        logger.error("No device provider registered for %r", provider)
        raise UnsupportedProviderError(
            f"Unsupported device provider: {provider}"
        ) from exc
