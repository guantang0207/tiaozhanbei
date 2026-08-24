from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.algorithms.registry import algorithm_status
from app.core.config import get_settings
from app.core.http import get_request_id
from app.models import WorkerHeartbeat
from app.ports.health import ReadinessResult


logger = logging.getLogger(__name__)


class SqlAlchemyReadinessProbe:
    def __init__(self, session: Session) -> None:
        self._session = session

    def check(self) -> ReadinessResult:
        settings = get_settings()
        checks: dict[str, object] = {}
        try:
            self._session.execute(text("SELECT 1"))
            migration = self._session.scalar(
                text("SELECT version FROM schema_migrations WHERE version = '007'")
            )
            checks["database"] = True
            checks["migration"] = migration == "007"
        except Exception:
            logger.exception("health database check failed requestId=%s", get_request_id())
            checks["database"] = False
            checks["migration"] = False

        algorithms = algorithm_status()
        checks["algorithms"] = algorithms
        algorithms_ready = all(algorithms.values())
        spark_ready = bool(settings.spark_api_password)
        checks["externalServices"] = {
            "spark": {"required": True, "configured": spark_ready}
        }

        worker_ready = True
        latest_heartbeat = None
        if settings.require_worker_heartbeat and checks["database"]:
            latest_heartbeat = self._session.scalar(
                select(func.max(WorkerHeartbeat.last_seen_at)).where(
                    WorkerHeartbeat.status == "running"
                )
            )
            if latest_heartbeat is None:
                worker_ready = False
            else:
                if latest_heartbeat.tzinfo is None:
                    latest_heartbeat = latest_heartbeat.replace(tzinfo=UTC)
                worker_ready = latest_heartbeat >= datetime.now(UTC) - timedelta(
                    seconds=settings.worker_stale_seconds
                )
        checks["worker"] = {
            "required": settings.require_worker_heartbeat,
            "ready": worker_ready,
            "lastSeenAt": latest_heartbeat,
        }
        ready = bool(
            checks["database"]
            and checks["migration"]
            and algorithms_ready
            and spark_ready
            and worker_ready
        )
        return ReadinessResult(ready=ready, checks=checks)
