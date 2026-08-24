from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.auth import (
    cleanup_expired_sessions,
    create_session,
    delete_current_session,
    hash_password,
    verify_password,
)
from app.core.http import ApiError
from app.core.login_rate_limit import (
    clear_login_failures,
    enforce_login_rate_limit,
    record_login_failure,
)
from app.models import User
from app.ports.auth import (
    AuthUser,
    CookieWriter,
    DuplicateEmailError,
    LoginRateLimitedError,
)


class SqlAlchemyAuthRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    @staticmethod
    def _to_auth_user(user: User) -> AuthUser:
        return AuthUser(id=user.id, name=user.name, email=user.email or "")

    def find_by_email(self, email: str) -> AuthUser | None:
        user = self._session.scalar(select(User).where(User.email == email))
        return None if user is None else self._to_auth_user(user)

    def create_user(self, *, name: str, email: str, password: str) -> AuthUser:
        user = User(name=name, email=email, password_hash=hash_password(password))
        self._session.add(user)
        try:
            self._session.flush()
        except IntegrityError as exc:
            raise DuplicateEmailError() from exc
        return self._to_auth_user(user)

    def verify_credentials(self, *, email: str, password: str) -> AuthUser | None:
        user = self._session.scalar(select(User).where(User.email == email))
        if user is None or not verify_password(password, user.password_hash):
            return None
        return self._to_auth_user(user)

    @staticmethod
    def _translate_rate_limit(error: ApiError) -> LoginRateLimitedError:
        retry_after = int(error.data.get("retryAfterSeconds", 1))
        return LoginRateLimitedError(retry_after)

    def enforce_login_rate_limit(self, *, email: str, source_ip: str) -> None:
        try:
            enforce_login_rate_limit(self._session, email=email, source_ip=source_ip)
        except ApiError as exc:
            if exc.code != 1007:
                raise
            raise self._translate_rate_limit(exc) from exc

    def record_login_failure(self, *, email: str, source_ip: str) -> None:
        try:
            record_login_failure(self._session, email=email, source_ip=source_ip)
        except ApiError as exc:
            if exc.code != 1007:
                raise
            raise self._translate_rate_limit(exc) from exc

    def clear_login_failures(self, *, email: str, source_ip: str) -> None:
        clear_login_failures(self._session, email=email, source_ip=source_ip)

    def cleanup_expired_sessions(self) -> None:
        cleanup_expired_sessions(self._session)

    def create_session(self, user_id: str, cookies: CookieWriter) -> None:
        user = self._session.get(User, user_id)
        if user is None:
            raise RuntimeError("cannot create a session for a missing user")
        create_session(self._session, cookies, user)

    def delete_current_session(self, cookies: CookieWriter) -> None:
        delete_current_session(self._session, cookies)

    def commit(self) -> None:
        self._session.commit()

    def rollback(self) -> None:
        self._session.rollback()
