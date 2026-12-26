from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from django.contrib.auth.models import AnonymousUser
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.exceptions import InvalidToken

from .authentication import JWTAuthentication


class JWTAuthMiddleware:
    """Authenticate WebSocket connections from a ``token`` query parameter.

    Browsers cannot set an Authorization header on a WebSocket handshake, so
    the access token is passed as ``?token=<access>``.
    """

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        scope["user"] = await self._user_for_scope(scope)
        return await self.inner(scope, receive, send)

    async def _user_for_scope(self, scope):
        query = parse_qs(scope.get("query_string", b"").decode())
        token = query.get("token", [""])[0]
        if not token:
            return AnonymousUser()
        return await database_sync_to_async(self._user_for_token)(token)

    @staticmethod
    def _user_for_token(raw_token):
        auth = JWTAuthentication()
        try:
            validated = auth.get_validated_token(raw_token.encode())
            return auth.get_user(validated)
        except (InvalidToken, AuthenticationFailed):
            return AnonymousUser()
