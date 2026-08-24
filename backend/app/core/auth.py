from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import Depends, Request, Response, Security
from fastapi.security import APIKeyCookie
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.http import ApiError
from app.models import AuthSession, User


PASSWORD_SCHEME = "scrypt"
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
session_cookie_scheme = APIKeyCookie(
    name=get_settings().session_cookie_name,
    auto_error=False,
    scheme_name="SessionCookie",
)


def utc_now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P
    )
    return f"{PASSWORD_SCHEME}${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_encode(salt)}${_encode(derived)}"


def verify_password(password: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    try:
        scheme, n, r, p, salt, expected = encoded.split("$", 5)
        if scheme != PASSWORD_SCHEME:
            return False
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=_decode(salt),
            n=int(n),
            r=int(r),
            p=int(p),
        )
        return hmac.compare_digest(actual, _decode(expected))
    except (ValueError, TypeError):
        return False


def _cookie_options() -> dict:
    settings = get_settings()
    return {
        "path": "/",
        "secure": settings.session_cookie_secure,
        "samesite": "lax",
        "max_age": settings.session_ttl_seconds,
    }


def create_session(db: Session, response: Response, user: User) -> AuthSession:
    settings = get_settings()
    raw_token = secrets.token_urlsafe(32)
    raw_csrf = secrets.token_urlsafe(32)
    session = AuthSession(
        user_id=user.id,
        token_hash=_hash_token(raw_token),
        csrf_token_hash=_hash_token(raw_csrf),
        expires_at=utc_now() + timedelta(seconds=settings.session_ttl_seconds),
    )
    db.add(session)
    db.flush()
    options = _cookie_options()
    response.set_cookie(
        settings.session_cookie_name,
        raw_token,
        httponly=True,
        **options,
    )
    response.set_cookie(
        settings.csrf_cookie_name,
        raw_csrf,
        httponly=False,
        **options,
    )
    return session


def clear_session_cookies(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(settings.session_cookie_name, path="/")
    response.delete_cookie(settings.csrf_cookie_name, path="/")


def cleanup_expired_sessions(db: Session) -> None:
    db.execute(delete(AuthSession).where(AuthSession.expires_at <= utc_now()))


def require_session(
    request: Request,
    raw_token: str | None = Security(session_cookie_scheme),
    db: Session = Depends(get_db),
) -> User:
    if not raw_token:
        raise ApiError(status_code=401, code=2002, message="请先登录")
    session = db.scalar(
        select(AuthSession).where(AuthSession.token_hash == _hash_token(raw_token))
    )
    if session is None:
        raise ApiError(status_code=401, code=2004, message="登录凭证无效，请重新登录")
    if _as_utc(session.expires_at) <= utc_now():
        db.delete(session)
        db.commit()
        raise ApiError(status_code=401, code=2003, message="登录状态已过期，请重新登录")
    if request.method in UNSAFE_METHODS:
        csrf_token = request.headers.get("x-csrf-token", "")
        if not csrf_token or not hmac.compare_digest(
            _hash_token(csrf_token), session.csrf_token_hash
        ):
            raise ApiError(status_code=403, code=2004, message="请求校验失败，请刷新后重试")
    user = db.get(User, session.user_id)
    if user is None:
        db.delete(session)
        db.commit()
        raise ApiError(status_code=404, code=2006, message="用户不存在，请重新登录")
    session.last_seen_at = utc_now()
    db.info["current_user_id"] = user.id
    db.info["auth_session_id"] = session.id
    request.state.user_id = user.id
    return user


def optional_session(
    raw_token: str | None = Security(session_cookie_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    """Resolve a session for status checks without treating anonymity as an error."""

    if not raw_token:
        return None
    session = db.scalar(
        select(AuthSession).where(AuthSession.token_hash == _hash_token(raw_token))
    )
    if session is None:
        return None
    if _as_utc(session.expires_at) <= utc_now():
        db.delete(session)
        db.commit()
        return None
    user = db.get(User, session.user_id)
    if user is None:
        db.delete(session)
        db.commit()
        return None
    return user


def current_user_id(db: Session) -> str:
    user_id = db.info.get("current_user_id")
    if not user_id:
        raise ApiError(status_code=401, code=2002, message="请先登录")
    return str(user_id)


def delete_current_session(db: Session, response: Response) -> None:
    session_id = db.info.get("auth_session_id")
    if session_id:
        db.execute(delete(AuthSession).where(AuthSession.id == session_id))
    clear_session_cookies(response)
