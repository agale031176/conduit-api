from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.connectors.api import provider_error_response
from apps.connectors.errors import ProviderError
from apps.connectors.providers import get_device_provider

from .models import Device
from .serializers import DeviceCommandSerializer, DeviceSerializer


class DeviceListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = DeviceSerializer

    def get_queryset(self):
        return Device.objects.filter(provider_link__tenant=self.request.user.tenant)


class DeviceCommandView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        device = get_object_or_404(
            Device.objects.select_related("provider_link", "provider_link__tenant"),
            pk=pk,
            provider_link__tenant=request.user.tenant,
        )
        serializer = DeviceCommandSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            provider = get_device_provider(device.provider_link.provider)
            device = provider.set_switch_state(device, serializer.validated_data["on"])
        except ProviderError as exc:
            return provider_error_response(
                exc, device.provider_link.get_provider_display()
            )
        return Response(DeviceSerializer(device).data, status=status.HTTP_200_OK)
