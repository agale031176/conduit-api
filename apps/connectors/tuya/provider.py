from apps.connectors.tuya.service import set_switch_state
from apps.devices.models import Device


class TuyaDeviceProvider:
    def set_switch_state(self, device: Device, on: bool) -> Device:
        return set_switch_state(device, on)
