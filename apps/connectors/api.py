from rest_framework import status
from rest_framework.response import Response

from .errors import ProviderAuthenticationError


def provider_error_response(exc, provider_name):
    if isinstance(exc, ProviderAuthenticationError):
        return Response(
            {
                "detail": (
                    f"{provider_name} credentials are no longer valid. "
                    "Re-link the account."
                )
            },
            status=status.HTTP_409_CONFLICT,
        )
    return Response(
        {"detail": f"{provider_name} is unavailable. Try again later."},
        status=status.HTTP_502_BAD_GATEWAY,
    )
