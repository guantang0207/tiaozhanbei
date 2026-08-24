"""DashScope's OpenAI-compatible structured-output provider."""

import json
import math
import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from diagnosis_variant.errors import (
    ProviderContentRejected,
    ProviderNotConfigured,
    ProviderOutputInvalid,
    ProviderQuotaExceeded,
    ProviderRateLimited,
    ProviderRequestFailed,
    ProviderTimeout,
)

try:  # The package stays usable for non-provider and offline test workflows.
    import openai as _openai
except ImportError:  # pragma: no cover - exercised in SDK-free installations.
    _openai = None

try:  # OpenAI transports use httpx, but it remains optional for offline imports.
    import httpx as _httpx
except ImportError:  # pragma: no cover - exercised in minimal installations.
    _httpx = None


DASHSCOPE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
OUTPUT_FUNCTION_NAME = "submit_structured_output"
_MAX_RELATIVE_RETRY_AFTER_SECONDS = 86_400
_PLACEHOLDER_KEYS = frozenset(
    {
        "your-api-key",
        "your_api_key",
        "your dashscope api key",
        "sk-your-dashscope-key",
        "placeholder",
        "changeme",
        "none",
        "null",
    }
)
_QUOTA_CODES = frozenset(
    {
        "insufficient_quota",
        "quota_exceeded",
        "quota_exhausted",
        "resource_exhausted",
        "account_arrears",
    }
)
_CONTENT_CODES = frozenset(
    {
        "content_filter",
        "content_rejected",
        "content_policy_violation",
        "content_moderation_rejected",
        "data_inspection_failed",
        "inappropriate_content",
    }
)
T = TypeVar("T", bound=BaseModel)


def _is_placeholder_key(value: str) -> bool:
    normalized = value.casefold()
    if normalized in _PLACEHOLDER_KEYS or normalized.startswith(("your_", "your-")):
        return True
    if normalized.startswith("<") and normalized.endswith(">") and "api" in normalized:
        return True
    if normalized.startswith("sk-") and len(normalized) > 3:
        return set(normalized[3:]) <= {"x", "*", "-", "_"}
    return False


def _get(value: object, name: str, default: object = None) -> object:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _matches_exception(error: Exception, *names: str) -> bool:
    """Match real SDK bases when present, otherwise deterministic fake-class MROs."""
    for module in (_openai, _httpx):
        if module is None:
            continue
        for name in names:
            base = getattr(module, name, None)
            if isinstance(base, type) and isinstance(error, base):
                return True
    return bool({base.__name__ for base in type(error).__mro__}.intersection(names))


def _status_code(error: BaseException) -> int | None:
    status = _get(error, "status_code")
    if status is None:
        status = _get(_get(error, "response"), "status_code")
    return status if isinstance(status, int) and not isinstance(status, bool) else None


def _normalise_code(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


_NORMALIZED_QUOTA_CODES = frozenset(_normalise_code(code) for code in _QUOTA_CODES)
_NORMALIZED_CONTENT_CODES = frozenset(_normalise_code(code) for code in _CONTENT_CODES)


def _nested_codes(value: object) -> list[str]:
    """Read explicit code/type fields only; provider prose is deliberately ignored."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    if isinstance(value, Mapping):
        values = [
            item
            for name, item in value.items()
            if str(name).casefold() in {"code", "type"} and isinstance(item, str)
        ]
        for name, item in value.items():
            if str(name).casefold() in {"error", "errors"}:
                if isinstance(item, Sequence) and not isinstance(item, (str, bytes, bytearray)):
                    for child in item:
                        values.extend(_nested_codes(child))
                else:
                    values.extend(_nested_codes(item))
        return values
    return []


def _structured_codes(error: Exception) -> list[str]:
    values: list[str] = []
    for carrier in (error, _get(error, "response")):
        for name in ("code", "type"):
            value = _get(carrier, name)
            if isinstance(value, str):
                values.append(value)
        values.extend(_nested_codes(_get(carrier, "body")))
        values.extend(_nested_codes(_get(carrier, "error")))
    return [_normalise_code(value) for value in values]


def _classify_status(error: Exception) -> type[Exception] | None:
    codes = _structured_codes(error)
    if any(code in _NORMALIZED_QUOTA_CODES for code in codes):
        return ProviderQuotaExceeded
    if any(code in _NORMALIZED_CONTENT_CODES for code in codes):
        return ProviderContentRejected
    return None


def _header_value(headers: object, name: str) -> object:
    if isinstance(headers, Mapping):
        for key, value in headers.items():
            if str(key).casefold() == name.casefold():
                return value
        return None
    items = getattr(headers, "items", None)
    if callable(items):
        for key, value in items():
            if str(key).casefold() == name.casefold():
                return value
    getter = getattr(headers, "get", None)
    if callable(getter):
        return getter(name, getter(name.casefold(), None))
    return None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _retry_after(error: Exception) -> tuple[int | None, datetime | None]:
    response = _get(error, "response")
    headers = _get(response, "headers")
    if headers is None:
        headers = _get(error, "headers")
    if headers is None:
        return None, None
    raw = _header_value(headers, "retry-after")
    if not isinstance(raw, str):
        return None, None
    value = raw.strip()
    if value.isascii() and value.isdecimal():
        try:
            retry_after_seconds = int(value)
        except (ValueError, OverflowError):
            return None, None
        if retry_after_seconds > _MAX_RELATIVE_RETRY_AFTER_SECONDS:
            return None, None
        return retry_after_seconds, None
    try:
        retry_at = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None, None
    if retry_at.tzinfo is None:
        return None, None
    retry_at = retry_at.astimezone(timezone.utc)
    return max(0, math.ceil((retry_at - _utc_now()).total_seconds())), retry_at


def _map_sdk_error(error: Exception) -> Exception | None:
    is_status = _matches_exception(error, "APIStatusError", "HTTPStatusError")
    is_connection = _matches_exception(error, "APIConnectionError", "APIError", "RequestError")
    is_rate = _matches_exception(error, "RateLimitError")
    is_timeout = _matches_exception(error, "APITimeoutError", "TimeoutException", "ReadTimeout")
    if not (is_status or is_connection or is_rate or is_timeout):
        return None

    classification = _classify_status(error)
    if classification is ProviderQuotaExceeded:
        return ProviderQuotaExceeded("DashScope quota exceeded")
    if classification is ProviderContentRejected:
        return ProviderContentRejected("DashScope content rejected")
    if is_rate or _status_code(error) == 429:
        retry_after_seconds, retry_at = _retry_after(error)
        return ProviderRateLimited(
            "DashScope request rate limited",
            retry_after_seconds=retry_after_seconds,
            retry_at=retry_at,
        )
    if is_timeout or _status_code(error) in {408, 504}:
        return ProviderTimeout("DashScope request timed out")
    if is_status or is_connection:
        return ProviderRequestFailed("DashScope request failed")
    return None


def _tool_schema(output_schema: type[BaseModel]) -> dict[str, object]:
    return {
        "type": "function",
        "function": {
            "name": OUTPUT_FUNCTION_NAME,
            "description": "Return the requested structured response.",
            "parameters": output_schema.model_json_schema(),
        },
    }


def _extract_payload(response: object) -> dict[str, Any]:
    choices = _get(response, "choices")
    if not isinstance(choices, Sequence) or isinstance(choices, (str, bytes)) or not choices:
        raise ValueError("response has no choices")
    message = _get(choices[0], "message")
    tool_calls = _get(message, "tool_calls")
    if not isinstance(tool_calls, Sequence) or isinstance(tool_calls, (str, bytes)) or len(tool_calls) != 1:
        raise ValueError("response must contain exactly one tool call")
    function = _get(tool_calls[0], "function")
    if _get(function, "name") != OUTPUT_FUNCTION_NAME:
        raise ValueError("response used an unexpected function")
    arguments = _get(function, "arguments")
    if not isinstance(arguments, str):
        raise ValueError("tool arguments must be JSON text")
    payload = json.loads(arguments)
    if not isinstance(payload, dict):
        raise ValueError("tool arguments must be a JSON object")
    return payload


class DashScopeStructuredLLM:
    """A strict tool-call adapter for DashScope's OpenAI-compatible endpoint."""

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = DASHSCOPE_BASE_URL,
        model: str = "qwen-plus",
        timeout_seconds: float = 90,
        client: object | None = None,
    ) -> None:
        normalized_key = api_key.strip() if isinstance(api_key, str) else ""
        if not normalized_key or _is_placeholder_key(normalized_key):
            raise ProviderNotConfigured("DASHSCOPE_API_KEY is not configured")
        if not isinstance(base_url, str) or not base_url.strip():
            raise ProviderNotConfigured("DashScope base_url is not configured")
        if not isinstance(model, str) or not model.strip():
            raise ProviderNotConfigured("DashScope model is not configured")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ProviderNotConfigured("DashScope timeout must be positive")

        if client is None:
            if _openai is None:
                raise ProviderNotConfigured("OpenAI SDK is not installed")
            client = _openai.OpenAI(
                api_key=normalized_key, base_url=base_url.strip(), timeout=timeout_seconds
            )
        self._client = client
        self._base_url = base_url.strip()
        self._model = model.strip()
        self._timeout_seconds = timeout_seconds

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(base_url={self._base_url!r}, model={self._model!r}, "
            f"timeout_seconds={self._timeout_seconds!r})"
        )

    def structured_call(
        self,
        *,
        system_prompt: str,
        user_message: str,
        output_schema: type[T],
        temperature: float = 0.0,
    ) -> T:
        try:
            response = self._client.chat.completions.create(
                model=self._model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_message},
                ],
                tools=[_tool_schema(output_schema)],
                tool_choice={"type": "function", "function": {"name": OUTPUT_FUNCTION_NAME}},
                temperature=temperature,
            )
        except Exception as error:
            mapped = _map_sdk_error(error)
            if mapped is None:
                raise
            raise mapped from error

        try:
            payload = _extract_payload(response)
        except (json.JSONDecodeError, ValueError) as error:
            raise ProviderOutputInvalid("DashScope structured output is invalid") from error
        try:
            return output_schema.model_validate(payload)
        except ValidationError as error:
            raise ProviderOutputInvalid("DashScope structured output is invalid") from error
