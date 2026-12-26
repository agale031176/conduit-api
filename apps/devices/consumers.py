from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.utils import timezone

from .queries import devices_for_tenant, parse_last_sync
from .realtime import tenant_group_name
from .serializers import DeviceSerializer

WS_CLOSE_UNAUTHORIZED = 4401
WS_CLOSE_BAD_REQUEST = 4400


class DeviceStateConsumer(AsyncJsonWebsocketConsumer):
    """Push device state changes for the authenticated user's tenant.

    With ``?last_sync=<ISO 8601>`` the server first sends the devices changed
    since that time as a ``devices.snapshot`` message, including the
    ``server_time`` to use as the next ``last_sync``. Soft-deleted devices
    in that snapshot have ``deleted`` set to true.
    """

    async def connect(self):
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            await self.close(code=WS_CLOSE_UNAUTHORIZED)
            return

        raw_last_sync = parse_qs(self.scope["query_string"].decode()).get(
            "last_sync", [None]
        )[0]
        try:
            last_sync = parse_last_sync(raw_last_sync) if raw_last_sync else None
        except ValueError:
            await self.close(code=WS_CLOSE_BAD_REQUEST)
            return

        self.tenant_id = user.tenant_id
        # Join the group before reading the backlog so no change is missed;
        # a change seen twice is harmless because each message is a snapshot.
        await self.channel_layer.group_add(
            tenant_group_name(self.tenant_id), self.channel_name
        )
        await self.accept()

        if last_sync is not None:
            server_time = timezone.now()
            devices = await self._changed_devices(self.tenant_id, last_sync)
            await self.send_json(
                {
                    "type": "devices.snapshot",
                    "devices": devices,
                    "server_time": server_time.isoformat(),
                }
            )

    async def disconnect(self, code):
        if hasattr(self, "tenant_id"):
            await self.channel_layer.group_discard(
                tenant_group_name(self.tenant_id), self.channel_name
            )

    async def device_state(self, event):
        await self.send_json({"type": "device.state", "device": event["device"]})

    @database_sync_to_async
    def _changed_devices(self, tenant_id, last_sync):
        queryset = devices_for_tenant(tenant_id, last_sync)
        return [dict(item) for item in DeviceSerializer(queryset, many=True).data]
