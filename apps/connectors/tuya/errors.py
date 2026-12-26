from apps.connectors.errors import ProviderAuthenticationError, ProviderError


class TuyaError(ProviderError):
    transient = False

    def __init__(self, message, *, code=None, status_code=None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class TuyaAuthError(TuyaError, ProviderAuthenticationError):
    """Credentials or tokens were rejected; the user must re-link the account."""


class TuyaClientError(TuyaError):
    """The request was invalid for Tuya; retrying will not help."""


class TuyaTransientError(TuyaError):
    transient = True


class TuyaTimeoutError(TuyaTransientError):
    pass


class TuyaNetworkError(TuyaTransientError):
    pass


class TuyaServerError(TuyaTransientError):
    pass


class TokenRefreshError(ProviderError):
    """A token refresh could not run now; the caller should retry later.

    Not a TuyaError, so it is never recorded as a dead letter.
    """

    transient = True

    def __init__(self, message, *, retry_after):
        super().__init__(message)
        self.message = message
        self.code = "token_refresh_unavailable"
        self.retry_after = retry_after


class TokenRefreshInProgress(TokenRefreshError):
    """Another worker is refreshing this link's token and did not finish in time."""


class TokenLockUnavailable(TokenRefreshError):
    """The token refresh lock store is unreachable, so refreshing is unsafe."""
