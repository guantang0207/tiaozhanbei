"""Database worker for extraction, planning and variant jobs."""

from __future__ import annotations

import time
import threading

from app.algorithms.provider import configure_algorithms
from app.algorithms.pipeline import (
    WORKER_INSTANCE_ID,
    run_one_extraction_job,
    run_one_planning_job,
    run_one_variant_job,
)
from app.core.database import SessionLocal, initialize_database
from app.models import WorkerHeartbeat, utc_now


configure_algorithms()


def touch_worker(*, status: str = "running") -> None:
    with SessionLocal() as db:
        heartbeat = db.get(WorkerHeartbeat, WORKER_INSTANCE_ID)
        now = utc_now()
        if heartbeat is None:
            heartbeat = WorkerHeartbeat(
                worker_id=WORKER_INSTANCE_ID,
                status=status,
                started_at=now,
                last_seen_at=now,
            )
            db.add(heartbeat)
        else:
            heartbeat.status = status
            heartbeat.last_seen_at = now
        db.commit()


def worker_heartbeat_loop(stop: threading.Event) -> None:
    from app.core.config import get_settings

    interval = get_settings().worker_heartbeat_seconds
    while not stop.is_set():
        try:
            touch_worker()
        except Exception:
            # The readiness endpoint will expose a stale worker; the worker keeps retrying.
            pass
        stop.wait(interval)


def run_once() -> bool:
    with SessionLocal() as db:
        if run_one_extraction_job(db) is not None:
            return True
        if run_one_planning_job(db) is not None:
            return True
        return run_one_variant_job(db) is not None


def run_forever(*, poll_seconds: float = 2.0) -> None:
    initialize_database()
    stop = threading.Event()
    heartbeat = threading.Thread(
        target=worker_heartbeat_loop,
        args=(stop,),
        name="worker-heartbeat",
        daemon=True,
    )
    heartbeat.start()
    try:
        while True:
            if not run_once():
                time.sleep(poll_seconds)
    finally:
        stop.set()
        heartbeat.join(timeout=2)
        try:
            touch_worker(status="stopped")
        except Exception:
            pass


if __name__ == "__main__":
    run_forever()
