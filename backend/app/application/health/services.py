from __future__ import annotations

from app.application.health.errors import ServiceNotReady
from app.ports.health import ReadinessProbe


class HealthApplicationService:
    def __init__(self, probe: ReadinessProbe) -> None:
        self._probe = probe

    def readiness(self) -> dict[str, object]:
        result = self._probe.check()
        if not result.ready:
            raise ServiceNotReady(result.checks)
        return {"status": "ok", "checks": result.checks}
