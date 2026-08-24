from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.auth import current_user_id
from app.core.http import ApiError
from app.models import IdempotencyRecord


IDEMPOTENCY_KEY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,99}$")


@dataclass(frozen=True)
class IdempotencyReservation:
    record: IdempotencyRecord | None = None
    replay_payload: dict | list | None = None
    is_replay: bool = False


def request_fingerprint(value: Any) -> str:
    serialized = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def reserve_idempotency(
    db: Session,
    *,
    scope: str,
    key: str | None,
    request_value: Any,
) -> IdempotencyReservation:
    """Reserve a write key or replay its first completed response.

    Keys are optional for backwards-compatible API clients.  The maintained
    frontend supplies them for every critical write path.
    """

    if not key:
        return IdempotencyReservation()
    if not IDEMPOTENCY_KEY_PATTERN.fullmatch(key):
        raise ApiError(
            status_code=400,
            code=1001,
            message="幂等键格式错误",
            data={"field": "Idempotency-Key"},
        )

    user_id = current_user_id(db)
    fingerprint = request_fingerprint(request_value)
    existing = db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.user_id == user_id,
            IdempotencyRecord.scope == scope,
            IdempotencyRecord.key == key,
        )
    )
    if existing is not None:
        return _existing_reservation(existing, fingerprint)

    record = IdempotencyRecord(
        user_id=user_id,
        scope=scope,
        key=key,
        request_hash=fingerprint,
        status="processing",
    )
    db.add(record)
    try:
        db.flush()
    except IntegrityError:
        # A concurrent request won the unique constraint.  Roll back this
        # empty reservation transaction, then read and replay/reject it.
        db.rollback()
        existing = db.scalar(
            select(IdempotencyRecord).where(
                IdempotencyRecord.user_id == user_id,
                IdempotencyRecord.scope == scope,
                IdempotencyRecord.key == key,
            )
        )
        if existing is None:
            raise
        return _existing_reservation(existing, fingerprint)
    return IdempotencyReservation(record=record)


def _existing_reservation(record: IdempotencyRecord, fingerprint: str) -> IdempotencyReservation:
    if record.request_hash != fingerprint:
        raise ApiError(
            status_code=409,
            code=1006,
            message="同一幂等键不能用于不同请求",
        )
    if record.status != "completed":
        raise ApiError(
            status_code=409,
            code=1006,
            message="相同请求正在处理中，请稍后查询结果",
        )
    return IdempotencyReservation(
        record=record,
        replay_payload=record.response_payload,
        is_replay=True,
    )


def complete_idempotency(
    reservation: IdempotencyReservation, response_payload: dict | list
) -> None:
    if reservation.record is None:
        return
    reservation.record.status = "completed"
    reservation.record.response_payload = response_payload
