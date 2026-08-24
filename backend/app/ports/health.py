from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class ReadinessResult:
    ready: bool
    checks: dict[str, object]


class ReadinessProbe(Protocol):
    def check(self) -> ReadinessResult: ...
