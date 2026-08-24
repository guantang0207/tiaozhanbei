"""Provider-neutral contracts for diagnosis-driven question variants."""

from .errors import (
    ProviderContentRejected,
    ProviderNotConfigured,
    ProviderOutputInvalid,
    ProviderQuotaExceeded,
    ProviderRateLimited,
    ProviderRequestFailed,
    ProviderTimeout,
    VariantAlgorithmError,
)
from .generator import DashScopeStructuredLLM

__all__ = [
    "ProviderContentRejected",
    "ProviderNotConfigured",
    "ProviderOutputInvalid",
    "ProviderQuotaExceeded",
    "ProviderRateLimited",
    "ProviderRequestFailed",
    "ProviderTimeout",
    "DashScopeStructuredLLM",
    "VariantAlgorithmError",
]
