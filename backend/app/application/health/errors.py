from __future__ import annotations


class ServiceNotReady(Exception):
    def __init__(self, checks: dict[str, object]) -> None:
        super().__init__("service is not ready")
        self.checks = checks
