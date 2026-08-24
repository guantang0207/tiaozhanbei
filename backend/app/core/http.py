from __future__ import annotations

from contextvars import ContextVar, Token
import re
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import JSONResponse


_request_id: ContextVar[str] = ContextVar("request_id", default="")
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")


def new_request_id() -> str:
    return f"req-{uuid4()}"


def sanitize_request_id(value: str | None, *, max_length: int) -> str:
    if not value or len(value) > max_length or not REQUEST_ID_PATTERN.fullmatch(value):
        return new_request_id()
    return value


def set_request_id(value: str) -> Token[str]:
    return _request_id.set(value)


def reset_request_id(token: Token[str]) -> None:
    _request_id.reset(token)


def get_request_id() -> str:
    return _request_id.get()


class ApiError(HTTPException):
    def __init__(
        self,
        *,
        status_code: int,
        code: int,
        message: str,
        data: Any | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(status_code=status_code, detail=message, headers=headers)
        self.code = code
        self.message = message
        self.data = {} if data is None else data


class ApiJSONResponse(JSONResponse):
    """Wrap successful FastAPI return values in the shared API envelope."""

    def render(self, content: Any) -> bytes:
        if isinstance(content, dict) and {"code", "message", "data", "requestId"} <= content.keys():
            return super().render(content)
        return super().render(
            {
                "code": 0,
                "message": "success",
                "data": content,
                "requestId": get_request_id(),
            }
        )


def error_response(
    *,
    status_code: int,
    code: int,
    message: str,
    data: Any | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        headers=headers,
        content={
            "code": code,
            "message": message,
            "data": {} if data is None else data,
            "requestId": get_request_id(),
        },
    )


DEFAULT_ERROR_CODES = {
    400: 1001,
    401: 2002,
    403: 2005,
    404: 1003,
    405: 1004,
    409: 1005,
    413: 4003,
    415: 4004,
    422: 1001,
    429: 1007,
    500: 1008,
    502: 1009,
    503: 1010,
    504: 1011,
}
