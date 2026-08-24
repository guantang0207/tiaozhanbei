"""Stable errors exposed by the diagnosis-variant algorithm package."""

from datetime import UTC, datetime


class VariantAlgorithmError(RuntimeError):
    pass


class ProviderNotConfigured(VariantAlgorithmError):
    pass


class ProviderRequestFailed(VariantAlgorithmError):
    pass


class ProviderTimeout(VariantAlgorithmError):
    pass


class ProviderRateLimited(VariantAlgorithmError):
    def __init__(
        self,
        *args: object,
        retry_after_seconds: int | None = None,
        retry_at: datetime | None = None,
    ) -> None:
        super().__init__(*args)
        self.retry_after_seconds = (
            retry_after_seconds
            if type(retry_after_seconds) is int and retry_after_seconds >= 0
            else None
        )
        self.retry_at = (
            retry_at.astimezone(UTC)
            if isinstance(retry_at, datetime)
            and retry_at.tzinfo is not None
            and retry_at.utcoffset() is not None
            else None
        )


class ProviderQuotaExceeded(VariantAlgorithmError):
    pass


class ProviderContentRejected(VariantAlgorithmError):
    pass


class ProviderOutputInvalid(VariantAlgorithmError):
    pass
