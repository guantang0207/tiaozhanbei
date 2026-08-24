from __future__ import annotations

from dataclasses import dataclass

from app.ports.users import UserRepository


@dataclass(frozen=True, slots=True)
class ReportStudyTimeCommand:
    course_id: str
    seconds: int
    client_attempt_id: str | None
    request_value: dict


class UserApplicationService:
    def __init__(self, repository: UserRepository) -> None:
        self._repository = repository

    def profile(self) -> dict:
        return self._repository.profile()

    def stats(self) -> dict:
        return self._repository.stats()

    def report_study_time(self, command: ReportStudyTimeCommand) -> dict:
        return self._repository.report_study_time(
            course_id=command.course_id,
            seconds=command.seconds,
            client_attempt_id=command.client_attempt_id,
            request_value=command.request_value,
        )

    def clear_cache(self) -> dict:
        return self._repository.clear_cache()
