from __future__ import annotations

from typing import Protocol


class UserRepository(Protocol):
    def profile(self) -> dict: ...

    def stats(self) -> dict: ...

    def report_study_time(
        self,
        *,
        course_id: str,
        seconds: int,
        client_attempt_id: str | None,
        request_value: dict,
    ) -> dict: ...

    def clear_cache(self) -> dict: ...
