class ProviderError(Exception):
    pass


class ProviderAuthenticationError(ProviderError):
    pass


class UnsupportedProviderError(ProviderError):
    pass
