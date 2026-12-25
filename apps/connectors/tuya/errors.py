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
