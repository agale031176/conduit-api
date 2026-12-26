from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.connectors.api import provider_error_response
from apps.connectors.errors import ProviderError
from apps.connectors.providers import get_device_provider
from apps.connectors.tuya.errors import TokenRefreshError

from .models import Device
from .queries import devices_for_tenant, parse_last_sync
from .serializers import DeviceCommandSerializer, DeviceSerializer


class DeviceListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = DeviceSerializer

    def get_queryset(self):
        raw_last_sync = self.request.query_params.get("last_sync")
        last_sync = None
        if raw_last_sync:
            try:
                last_sync = parse_last_sync(raw_last_sync)
            except ValueError as exc:
                raise ValidationError({"last_sync": str(exc)}) from exc
        return devices_for_tenant(self.request.user.tenant_id, last_sync)


class DeviceCommandView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        device = get_object_or_404(
            Device.objects.select_related("provider_link", "provider_link__tenant"),
            pk=pk,
            provider_link__tenant=request.user.tenant,
            deleted_at__isnull=True,
        )
        serializer = DeviceCommandSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            provider = get_device_provider(device.provider_link.provider)
            device = provider.set_switch_state(device, serializer.validated_data["on"])
        except TokenRefreshError as exc:
            return Response(
                {"detail": "Device connection is busy. Try again shortly."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
                headers={"Retry-After": str(exc.retry_after)},
            )
        except ProviderError as exc:
            return provider_error_response(
                exc, device.provider_link.get_provider_display()
            )
        return Response(DeviceSerializer(device).data, status=status.HTTP_200_OK)
