from django.contrib.auth import authenticate
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken

from .serializers import CurrentUserSerializer, LoginSerializer, LogoutSerializer

INVALID_CREDENTIALS = "Invalid username or password."
INVALID_REFRESH_TOKEN = "Refresh token is invalid or expired."


class LoginView(APIView):
    permission_classes = [AllowAny]
    # Skip JWT authentication so an expired bearer header cannot block login.
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = authenticate(
            request,
            username=serializer.validated_data["username"],
            password=serializer.validated_data["password"],
        )
        if user is None:
            return Response(
                {"detail": INVALID_CREDENTIALS},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        refresh = RefreshToken.for_user(user)
        return Response(
            {"access": str(refresh.access_token), "refresh": str(refresh)},
            status=status.HTTP_200_OK,
        )


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            token = RefreshToken(serializer.validated_data["refresh"])
        except TokenError:
            return Response(
                {"detail": INVALID_REFRESH_TOKEN},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Only the owner of a refresh token may blacklist it.
        user_id = token.get(api_settings.USER_ID_CLAIM)
        if user_id is None or str(user_id) != str(
            getattr(request.user, api_settings.USER_ID_FIELD)
        ):
            return Response(
                {"detail": INVALID_REFRESH_TOKEN},
                status=status.HTTP_400_BAD_REQUEST,
            )

        token.blacklist()
        return Response(status=status.HTTP_204_NO_CONTENT)


class CurrentUserView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(CurrentUserSerializer(request.user).data)
