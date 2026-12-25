from datetime import timedelta

from django.core import signing
from django.core.exceptions import ImproperlyConfigured
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Tenant
from apps.connectors.api import provider_error_response
from apps.connectors.tuya.client import TuyaClient
from apps.connectors.tuya.errors import TuyaError
from apps.connectors.tuya.service import sync_devices

from .models import ProviderLink
from .oauth import build_authorize_url, read_state


class TuyaAuthorizeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            url = build_authorize_url(request.user.tenant_id)
        except ImproperlyConfigured:
            return Response(
                {"detail": "Tuya linking is not configured."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response({"authorize_url": url})


class TuyaCallbackView(APIView):
    # Provider redirects carry no JWT; the signed state identifies the tenant.
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        code = request.query_params.get("code")
        state = request.query_params.get("state")
        if not code or not state:
            return Response(
                {"detail": "Missing code or state."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            tenant_id = read_state(state)
        except signing.BadSignature:
            return Response(
                {"detail": "Invalid or expired state."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tenant = get_object_or_404(Tenant, pk=tenant_id)
        client = TuyaClient()
        try:
            result = client.exchange_code(code)
        except TuyaError as exc:
            return provider_error_response(exc, "Tuya")

        link, _ = ProviderLink.objects.get_or_create(
            tenant=tenant,
            provider=ProviderLink.Provider.TUYA,
            defaults={
                "external_user_id": result["uid"],
                "access_token_expires_at": timezone.now(),
            },
        )
        link.external_user_id = result["uid"]
        link.set_tokens(
            access_token=result["access_token"],
            refresh_token=result["refresh_token"],
            expires_at=timezone.now() + timedelta(seconds=result["expire_time"]),
        )
        link.save()
        return Response(
            {"provider": link.provider, "linked": True}, status=status.HTTP_201_CREATED
        )


class TuyaSyncView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        link = ProviderLink.objects.filter(
            tenant=request.user.tenant,
            provider=ProviderLink.Provider.TUYA,
        ).first()
        if link is None:
            return Response(
                {"detail": "No Tuya account is linked for this tenant."},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            devices = sync_devices(link)
        except TuyaError as exc:
            return provider_error_response(exc, "Tuya")
        return Response({"synced": len(devices)})
