from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class AuthUser:
    id: str
    name: str
    email: str


class CookieWriter(Protocol):
    def set_cookie(self, key: str, value: str = "", **kwargs: Any) -> None: ...

    def delete_cookie(self, key: str, **kwargs: Any) -> None: ...


class DuplicateEmailError(Exception):
    pass


class LoginRateLimitedError(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("login rate limited")
        self.retry_after_seconds = retry_after_seconds


class AuthRepository(Protocol):
    def find_by_email(self, email: str) -> AuthUser | None: ...

    def create_user(self, *, name: str, email: str, password: str) -> AuthUser: ...

    def verify_credentials(self, *, email: str, password: str) -> AuthUser | None: ...

    def enforce_login_rate_limit(self, *, email: str, source_ip: str) -> None: ...

    def record_login_failure(self, *, email: str, source_ip: str) -> None: ...

    def clear_login_failures(self, *, email: str, source_ip: str) -> None: ...

    def cleanup_expired_sessions(self) -> None: ...

    def create_session(self, user_id: str, cookies: CookieWriter) -> None: ...

    def delete_current_session(self, cookies: CookieWriter) -> None: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...
