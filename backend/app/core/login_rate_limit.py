from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.http import ApiError
from app.models import LoginFailure


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _identifiers(email: str, source_ip: str) -> tuple[str, str]:
    return _digest(email.strip().casefold()), _digest(source_ip.strip() or "unknown")


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _retry_after_seconds(db: Session, *, email_hash: str, source_ip_hash: str) -> int:
    settings = get_settings()
    cutoff = datetime.now(UTC) - timedelta(seconds=settings.login_rate_limit_window_seconds)
    oldest = db.scalar(
        select(func.min(LoginFailure.occurred_at)).where(
            LoginFailure.source_ip_hash == source_ip_hash,
            LoginFailure.occurred_at >= cutoff,
        )
    )
    identity_oldest = db.scalar(
        select(func.min(LoginFailure.occurred_at)).where(
            LoginFailure.email_hash == email_hash,
            LoginFailure.source_ip_hash == source_ip_hash,
            LoginFailure.occurred_at >= cutoff,
        )
    )
    candidates = [value for value in (oldest, identity_oldest) if value is not None]
    if not candidates:
        return 1
    release_at = max(_as_utc(value) for value in candidates) + timedelta(
        seconds=settings.login_rate_limit_window_seconds
    )
    return max(1, math.ceil((release_at - datetime.now(UTC)).total_seconds()))


def enforce_login_rate_limit(db: Session, *, email: str, source_ip: str) -> None:
    settings = get_settings()
    email_hash, source_ip_hash = _identifiers(email, source_ip)
    now = datetime.now(UTC)
    retention_cutoff = now - timedelta(seconds=settings.login_failure_retention_seconds)
    window_cutoff = now - timedelta(seconds=settings.login_rate_limit_window_seconds)
    db.execute(delete(LoginFailure).where(LoginFailure.occurred_at < retention_cutoff))
    ip_count = db.scalar(
        select(func.count(LoginFailure.id)).where(
            LoginFailure.source_ip_hash == source_ip_hash,
            LoginFailure.occurred_at >= window_cutoff,
        )
    ) or 0
    identity_ip_count = db.scalar(
        select(func.count(LoginFailure.id)).where(
            LoginFailure.email_hash == email_hash,
            LoginFailure.source_ip_hash == source_ip_hash,
            LoginFailure.occurred_at >= window_cutoff,
        )
    ) or 0
    if (
        ip_count < settings.login_rate_limit_ip
        and identity_ip_count < settings.login_rate_limit_identity_ip
    ):
        return
    retry_after = _retry_after_seconds(
        db, email_hash=email_hash, source_ip_hash=source_ip_hash
    )
    raise ApiError(
        status_code=429,
        code=1007,
        message="登录尝试过于频繁，请稍后重试",
        data={"retryAfterSeconds": retry_after},
        headers={"Retry-After": str(retry_after)},
    )


def record_login_failure(db: Session, *, email: str, source_ip: str) -> None:
    email_hash, source_ip_hash = _identifiers(email, source_ip)
    db.add(LoginFailure(email_hash=email_hash, source_ip_hash=source_ip_hash))
    db.commit()
    enforce_login_rate_limit(db, email=email, source_ip=source_ip)


def clear_login_failures(db: Session, *, email: str, source_ip: str) -> None:
    email_hash, source_ip_hash = _identifiers(email, source_ip)
    db.execute(
        delete(LoginFailure).where(
            LoginFailure.email_hash == email_hash,
            LoginFailure.source_ip_hash == source_ip_hash,
        )
    )
