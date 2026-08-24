from __future__ import annotations

from dataclasses import dataclass

from app.application.auth.errors import (
    EmailAlreadyRegistered,
    InvalidCredentials,
    LoginRateLimited,
)
from app.ports.auth import (
    AuthRepository,
    AuthUser,
    CookieWriter,
    DuplicateEmailError,
    LoginRateLimitedError,
)


@dataclass(frozen=True, slots=True)
class RegisterCommand:
    name: str
    email: str
    password: str


@dataclass(frozen=True, slots=True)
class LoginCommand:
    email: str
    password: str


def serialize_auth_user(user: AuthUser) -> dict[str, str]:
    return {"id": user.id, "name": user.name, "email": user.email}


class AuthApplicationService:
    def __init__(self, repository: AuthRepository) -> None:
        self._repository = repository

    def register(self, command: RegisterCommand, cookies: CookieWriter) -> dict[str, str]:
        if self._repository.find_by_email(command.email) is not None:
            raise EmailAlreadyRegistered()
        try:
            user = self._repository.create_user(
                name=command.name,
                email=command.email,
                password=command.password,
            )
            self._repository.cleanup_expired_sessions()
            self._repository.create_session(user.id, cookies)
            self._repository.commit()
        except DuplicateEmailError as exc:
            self._repository.rollback()
            raise EmailAlreadyRegistered() from exc
        return serialize_auth_user(user)

    def login(
        self,
        command: LoginCommand,
        source_ip: str,
        cookies: CookieWriter,
    ) -> dict[str, str]:
        try:
            self._repository.enforce_login_rate_limit(
                email=command.email,
                source_ip=source_ip,
            )
        except LoginRateLimitedError as exc:
            raise LoginRateLimited(exc.retry_after_seconds) from exc
        user = self._repository.verify_credentials(
            email=command.email,
            password=command.password,
        )
        if user is None:
            try:
                self._repository.record_login_failure(
                    email=command.email,
                    source_ip=source_ip,
                )
            except LoginRateLimitedError as exc:
                raise LoginRateLimited(exc.retry_after_seconds) from exc
            raise InvalidCredentials()
        self._repository.clear_login_failures(email=command.email, source_ip=source_ip)
        self._repository.cleanup_expired_sessions()
        self._repository.create_session(user.id, cookies)
        self._repository.commit()
        return serialize_auth_user(user)

    @staticmethod
    def session(user: AuthUser | None) -> dict[str, str] | None:
        return None if user is None else serialize_auth_user(user)

    def logout(self, cookies: CookieWriter) -> dict[str, bool]:
        self._repository.delete_current_session(cookies)
        self._repository.commit()
        return {"success": True}
