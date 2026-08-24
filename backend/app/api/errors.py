import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.application.auth.errors import (
    EmailAlreadyRegistered,
    InvalidCredentials,
    LoginRateLimited,
)
from app.application.health.errors import ServiceNotReady
from app.application.practice.errors import InvalidPracticeAction, PracticeUseCaseError
from app.core.http import DEFAULT_ERROR_CODES, ApiError, error_response


logger = logging.getLogger(__name__)


def serializable_validation_errors(exc: RequestValidationError) -> list[dict[str, Any]]:
    """Return validation details without leaking non-JSON exception objects."""

    return jsonable_encoder(
        exc.errors(),
        custom_encoder={BaseException: lambda error: str(error)},
    )


def install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error_handler(_: Request, exc: ApiError):
        return error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            data=exc.data,
            headers=exc.headers,
        )

    @app.exception_handler(PracticeUseCaseError)
    async def practice_error_handler(_: Request, exc: PracticeUseCaseError):
        return error_response(
            status_code=400 if isinstance(exc, InvalidPracticeAction) else 404,
            code=exc.code,
            message=exc.message,
        )

    @app.exception_handler(EmailAlreadyRegistered)
    async def duplicate_email_handler(_: Request, exc: EmailAlreadyRegistered):
        return error_response(status_code=409, code=exc.code, message=exc.message)

    @app.exception_handler(InvalidCredentials)
    async def invalid_credentials_handler(_: Request, exc: InvalidCredentials):
        return error_response(status_code=401, code=exc.code, message=exc.message)

    @app.exception_handler(LoginRateLimited)
    async def login_rate_limited_handler(_: Request, exc: LoginRateLimited):
        retry_after = str(exc.retry_after_seconds)
        return error_response(
            status_code=429,
            code=exc.code,
            message=exc.message,
            data={"retryAfterSeconds": exc.retry_after_seconds},
            headers={"Retry-After": retry_after},
        )

    @app.exception_handler(ServiceNotReady)
    async def service_not_ready_handler(_: Request, exc: ServiceNotReady):
        return error_response(
            status_code=503,
            code=1010,
            message="服务尚未就绪",
            data={"status": "not_ready", "checks": exc.checks},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        code = 2001 if request.url.path in {"/api/auth/register", "/api/auth/login"} else 1001
        return error_response(
            status_code=422,
            code=code,
            message="请求参数校验失败",
            data={"errors": serializable_validation_errors(exc)},
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(_: Request, exc: StarletteHTTPException):
        return error_response(
            status_code=exc.status_code,
            code=DEFAULT_ERROR_CODES.get(exc.status_code, 1008),
            message=str(exc.detail),
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def unhandled_exception(request: Request, exc: Exception):
        logger.exception(
            "unhandled request error method=%s route=%s requestId=%s userId=%s",
            request.method,
            request.url.path,
            request.state.request_id if hasattr(request.state, "request_id") else "",
            getattr(request.state, "user_id", "anonymous"),
            exc_info=exc,
        )
        return error_response(status_code=500, code=1008, message="服务器内部错误")
