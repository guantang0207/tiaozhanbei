from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class IdempotencyState:
    token: Any
    replay_payload: dict | None
    is_replay: bool


class PracticeRouteContext(Protocol):
    def require_course(self, course_id: str) -> None: ...

    def require_active_task(self, course_id: str, task_id: str) -> None: ...

    def list_tasks(self, course_id: str) -> list[dict]: ...

    def list_task_questions(self, course_id: str, task_id: str) -> list[dict]: ...

    def list_course_questions(self, course_id: str) -> list[dict]: ...

    def resolve_hint_question_id(
        self, course_id: str, task_id: str, question_id: str | None
    ) -> str | None: ...

    def current_user_id(self) -> str: ...

    def wrong_answer_exists(self, question_id: str) -> bool: ...

    def reserve_idempotency(
        self, *, scope: str, key: str | None, request_value: dict
    ) -> IdempotencyState: ...

    def complete_idempotency(self, state: IdempotencyState, response: dict) -> None: ...

    def commit(self) -> None: ...
