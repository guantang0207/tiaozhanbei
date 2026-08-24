import json
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import BaseModel

from diagnosis_variant.errors import (
    ProviderContentRejected,
    ProviderNotConfigured,
    ProviderOutputInvalid,
    ProviderQuotaExceeded,
    ProviderRateLimited,
    ProviderRequestFailed,
    ProviderTimeout,
)
from diagnosis_variant.generator.dashscope import DashScopeStructuredLLM, OUTPUT_FUNCTION_NAME
from diagnosis_variant.generator import dashscope


class Result(BaseModel):
    answer: str


def fake_error(name: str, **attributes):
    return type(name, (Exception,), {"__module__": "openai", **attributes})


class FakeCompletions:
    def __init__(self) -> None:
        self.response = make_response('{"answer": "ok"}')
        self.error: BaseException | None = None
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.response


class FakeClient:
    def __init__(self) -> None:
        self.completions = FakeCompletions()
        self.chat = type("Chat", (), {"completions": self.completions})()


def make_response(arguments: str, *, name: str = OUTPUT_FUNCTION_NAME, calls: int = 1):
    tool_calls = [
        type(
            "ToolCall",
            (),
            {"function": type("Function", (), {"name": name, "arguments": arguments})()},
        )()
        for _ in range(calls)
    ]
    message = type("Message", (), {"tool_calls": tool_calls, "content": None})()
    return type("Response", (), {"choices": [type("Choice", (), {"message": message})()]})()


def make_client() -> tuple[DashScopeStructuredLLM, FakeClient]:
    fake = FakeClient()
    return DashScopeStructuredLLM(api_key="test-key", client=fake), fake


@pytest.mark.parametrize(
    "api_key",
    [
        None,
        "",
        "  ",
        "YOUR_API_KEY",
        "YOUR_DASHSCOPE_API_KEY",
        "<api_key>",
        "sk-your-dashscope-key",
        "sk-xxxxxxxxxxxx",
    ],
)
def test_client_rejects_missing_or_placeholder_api_key(api_key) -> None:
    with pytest.raises(ProviderNotConfigured):
        DashScopeStructuredLLM(api_key=api_key, client=FakeClient())


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"base_url": ""}, "base_url"),
        ({"base_url": "  "}, "base_url"),
        ({"model": ""}, "model"),
        ({"model": "  "}, "model"),
        ({"timeout_seconds": True}, "timeout"),
        ({"timeout_seconds": 0}, "timeout"),
        ({"timeout_seconds": -1}, "timeout"),
    ],
)
def test_client_rejects_invalid_configuration(kwargs, match) -> None:
    with pytest.raises(ProviderNotConfigured, match=match):
        DashScopeStructuredLLM(api_key="test-key", client=FakeClient(), **kwargs)


def test_client_sends_forced_pydantic_tool_request() -> None:
    client, fake = make_client()

    result = client.structured_call(
        system_prompt="system", user_message="user", output_schema=Result, temperature=0.3
    )

    assert result == Result(answer="ok")
    assert fake.completions.calls == [
        {
            "model": "qwen-plus",
            "messages": [
                {"role": "system", "content": "system"},
                {"role": "user", "content": "user"},
            ],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": OUTPUT_FUNCTION_NAME,
                        "description": "Return the requested structured response.",
                        "parameters": Result.model_json_schema(),
                    },
                }
            ],
            "tool_choice": {"type": "function", "function": {"name": OUTPUT_FUNCTION_NAME}},
            "temperature": 0.3,
        }
    ]


@pytest.mark.parametrize(
    "response",
    [
        type("Response", (), {"choices": []})(),
        make_response('{"answer": "ok"}', calls=0),
        make_response('{"answer": "ok"}', calls=2),
        make_response('{"answer": "ok"}', name="wrong_function"),
        make_response("not json"),
        make_response("[]"),
        make_response('{"other": "value"}'),
    ],
)
def test_client_rejects_invalid_tool_output(response) -> None:
    client, fake = make_client()
    fake.completions.response = response

    with pytest.raises(ProviderOutputInvalid):
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)


def test_client_rejects_content_fallback() -> None:
    client, fake = make_client()
    message = type("Message", (), {"tool_calls": None, "content": '{"answer":"ok"}'})()
    fake.completions.response = type(
        "Response", (), {"choices": [type("Choice", (), {"message": message})()]}
    )()

    with pytest.raises(ProviderOutputInvalid):
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (fake_error("APITimeoutError")(), ProviderTimeout),
        (fake_error("RateLimitError", status_code=429)(), ProviderRateLimited),
        (fake_error("APIStatusError", status_code=429, code="insufficient_quota")(), ProviderQuotaExceeded),
        (fake_error("APIStatusError", status_code=400, code="content_filter")(), ProviderContentRejected),
        (fake_error("APIStatusError", status_code=500)(), ProviderRequestFailed),
        (fake_error("APIConnectionError")(), ProviderRequestFailed),
    ],
)
def test_client_maps_sdk_errors_and_preserves_cause(error, expected) -> None:
    client, fake = make_client()
    fake.completions.error = error

    with pytest.raises(expected) as caught:
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)

    assert caught.value.__cause__ is error


def test_rate_limit_retry_after_is_instance_specific() -> None:
    client, fake = make_client()
    response = type("Response", (), {"headers": {"retry-after": "17"}})()
    fake.completions.error = fake_error("RateLimitError", status_code=429, response=response)()

    with pytest.raises(ProviderRateLimited) as caught:
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)

    assert caught.value.retry_after_seconds == 17
    assert ProviderRateLimited("another request").retry_after_seconds is None
    assert ProviderRateLimited("another request").retry_at is None


def test_structured_quota_and_content_fields_outrank_message_text() -> None:
    client, fake = make_client()
    fake.completions.error = fake_error(
        "APIStatusError", status_code=400, code="insufficient_quota", message="content rejected"
    )()

    with pytest.raises(ProviderQuotaExceeded):
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)


def test_client_does_not_map_programming_errors() -> None:
    client, fake = make_client()
    fake.completions.error = ValueError("bug")

    with pytest.raises(ValueError, match="bug"):
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)


def test_key_is_not_exposed_in_error_or_repr() -> None:
    secret = "sk-secret-value"
    client = DashScopeStructuredLLM(api_key=secret, client=FakeClient())

    assert secret not in repr(client)
    with pytest.raises(ProviderNotConfigured) as caught:
        DashScopeStructuredLLM(api_key=" ", client=FakeClient())
    assert secret not in str(caught.value)


def fake_exception_class(name: str, base: type[Exception] = Exception, *, module: str = "openai"):
    def __init__(self, *args, **attributes) -> None:
        base.__init__(self, *args)
        for attribute, value in attributes.items():
            setattr(self, attribute, value)

    return type(name, (base,), {"__module__": module, "__init__": __init__})


FakeAPIStatusError = fake_exception_class("APIStatusError")
FakeBadRequestError = fake_exception_class("BadRequestError", FakeAPIStatusError)
FakeAPIConnectionError = fake_exception_class("APIConnectionError")
FakeAPITimeoutError = fake_exception_class("APITimeoutError", FakeAPIConnectionError)
FakeRequestError = fake_exception_class("RequestError", module="httpx")
FakeConnectError = fake_exception_class("ConnectError", FakeRequestError, module="httpx")
FakeTimeoutException = fake_exception_class("TimeoutException", FakeRequestError, module="httpx")
FakeReadTimeout = fake_exception_class("ReadTimeout", FakeTimeoutException, module="httpx")


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (FakeBadRequestError(), ProviderRequestFailed),
        (FakeAPIConnectionError(), ProviderRequestFailed),
        (FakeAPITimeoutError(), ProviderTimeout),
        (FakeRequestError(), ProviderRequestFailed),
        (FakeConnectError(), ProviderRequestFailed),
        (FakeTimeoutException(), ProviderTimeout),
        (FakeReadTimeout(), ProviderTimeout),
        (FakeBadRequestError(status_code=408), ProviderTimeout),
        (FakeBadRequestError(status_code=504), ProviderTimeout),
    ],
)
def test_client_maps_sdk_and_httpx_exception_subclasses_by_mro(error, expected) -> None:
    client, fake = make_client()
    fake.completions.error = error

    with pytest.raises(expected) as caught:
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)

    assert caught.value.__cause__ is error


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("quota_exhausted", ProviderQuotaExceeded),
        ("insufficient_quota", ProviderQuotaExceeded),
        ("data_inspection_failed", ProviderContentRejected),
        ("content_policy_violation", ProviderContentRejected),
    ],
)
def test_client_maps_only_explicit_dashscope_permanent_codes(code, expected) -> None:
    client, fake = make_client()
    fake.completions.error = FakeBadRequestError(status_code=400, body={"error": {"code": code}})

    with pytest.raises(expected):
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)


def test_client_does_not_classify_billing_address_error_as_quota() -> None:
    client, fake = make_client()
    fake.completions.error = FakeBadRequestError(
        status_code=400, body={"error": {"code": "billing_address_format_invalid"}}
    )

    with pytest.raises(ProviderRequestFailed):
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)


def test_429_rate_code_outranks_misleading_quota_message() -> None:
    client, fake = make_client()
    fake.completions.error = FakeBadRequestError(
        status_code=429, code="rate_limit", message="quota exceeded"
    )

    with pytest.raises(ProviderRateLimited):
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)


@pytest.mark.parametrize(
    ("retry_after", "expected"),
    [
        ("0", 0),
        ("17", 17),
        ("86400", 86400),
        ("86401", None),
        ("-1", None),
        ("1.5", None),
        ("NaN", None),
        ("garbage", None),
    ],
)
def test_retry_after_accepts_only_bounded_nonnegative_integer_seconds(
    retry_after, expected
) -> None:
    client, fake = make_client()
    response = {"headers": {"ReTrY-AfTeR": retry_after}}
    fake.completions.error = FakeBadRequestError(status_code=429, response=response)

    with pytest.raises(ProviderRateLimited) as caught:
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)

    assert caught.value.retry_after_seconds == expected


def test_retry_after_over_python_integer_digit_limit_still_maps_rate_limit() -> None:
    client, fake = make_client()
    fake.completions.error = FakeBadRequestError(
        status_code=429,
        response={"headers": {"Retry-After": "9" * 5001}},
    )

    with pytest.raises(ProviderRateLimited) as caught:
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)

    assert caught.value.retry_after_seconds is None
    assert caught.value.retry_at is None


def test_retry_after_accepts_future_http_date_and_clamps_past_date(monkeypatch) -> None:
    now = datetime(2030, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(dashscope, "_utc_now", lambda: now)
    client, fake = make_client()
    future = (now + timedelta(seconds=10)).strftime("%a, %d %b %Y %H:%M:%S GMT")
    fake.completions.error = FakeBadRequestError(status_code=429, response={"headers": {"retry-after": future}})

    with pytest.raises(ProviderRateLimited) as caught:
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)
    assert caught.value.retry_after_seconds == 10
    assert caught.value.retry_at == now + timedelta(seconds=10)

    past = (now - timedelta(seconds=1)).strftime("%a, %d %b %Y %H:%M:%S GMT")
    fake.completions.error = FakeBadRequestError(status_code=429, response={"headers": {"Retry-After": past}})
    with pytest.raises(ProviderRateLimited) as caught:
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)
    assert caught.value.retry_after_seconds == 0
    assert caught.value.retry_at == now - timedelta(seconds=1)


@pytest.mark.parametrize(
    "retry_at",
    [datetime(2030, 1, 1), True, "Wed, 01 Jan 2030 00:00:00 GMT", object()],
)
def test_rate_limit_contract_discards_invalid_absolute_retry_deadline(retry_at) -> None:
    error = ProviderRateLimited("limited", retry_at=retry_at)

    assert error.retry_at is None


def test_retry_after_reads_case_insensitive_header_object() -> None:
    class HeaderObject:
        def items(self):
            return [("ReTrY-AfTeR", "19")]

    client, fake = make_client()
    fake.completions.error = FakeBadRequestError(
        status_code=429, response=type("Response", (), {"headers": HeaderObject()})()
    )

    with pytest.raises(ProviderRateLimited) as caught:
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)
    assert caught.value.retry_after_seconds == 19


class TypeErrorResult(Result):
    @classmethod
    def model_validate(cls, value, *args, **kwargs):
        raise TypeError("programming type error")


class AttributeErrorResult(Result):
    @classmethod
    def model_validate(cls, value, *args, **kwargs):
        raise AttributeError("programming attribute error")


class KeyboardInterruptResult(Result):
    @classmethod
    def model_validate(cls, value, *args, **kwargs):
        raise KeyboardInterrupt()


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        (TypeErrorResult, TypeError),
        (AttributeErrorResult, AttributeError),
        (KeyboardInterruptResult, KeyboardInterrupt),
    ],
)
def test_model_validation_programming_errors_propagate(schema, expected) -> None:
    client, _ = make_client()

    with pytest.raises(expected):
        client.structured_call(system_prompt="system", user_message="user", output_schema=schema)


def test_client_accepts_dictionary_response() -> None:
    client, fake = make_client()
    fake.completions.response = {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {"function": {"name": OUTPUT_FUNCTION_NAME, "arguments": '{"answer":"dict"}'}}
                    ]
                }
            }
        ]
    }

    assert client.structured_call(system_prompt="system", user_message="user", output_schema=Result) == Result(
        answer="dict"
    )


def test_client_rejects_invalid_dictionary_response() -> None:
    client, fake = make_client()
    fake.completions.response = {"choices": [{"message": {"tool_calls": []}}]}

    with pytest.raises(ProviderOutputInvalid):
        client.structured_call(system_prompt="system", user_message="user", output_schema=Result)


def test_client_without_sdk_or_injected_client_is_not_configured(monkeypatch) -> None:
    monkeypatch.setattr(dashscope, "_openai", None)

    with pytest.raises(ProviderNotConfigured, match="SDK"):
        DashScopeStructuredLLM(api_key="test-key")
