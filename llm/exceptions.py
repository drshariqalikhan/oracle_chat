class LLMError(Exception):
    pass

class ProviderError(LLMError):
    pass

class QuotaExceeded(ProviderError):
    pass

class ValidationError(ProviderError):
    pass
