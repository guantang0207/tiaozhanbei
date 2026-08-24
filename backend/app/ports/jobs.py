from typing import Protocol


class JobRepository(Protocol):
    def enqueue_extraction(
        self, *, request: dict, idempotency_key: str | None
    ) -> dict: ...

    def enqueue_planning(
        self, *, request: dict, idempotency_key: str | None
    ) -> dict: ...

    def enqueue_variants(
        self, *, request: dict, idempotency_key: str | None
    ) -> dict: ...

    def get_job(self, job_id: str) -> dict: ...

    def latest_course_job(self, course_id: str, kind: str) -> dict | None: ...

    def generate_questions(
        self, *, request: dict, idempotency_key: str | None
    ) -> dict: ...

    def generate_variants(
        self, *, question_id: str, idempotency_key: str | None
    ) -> dict: ...

    def analyze(self, *, question_id: str, answer: str | None) -> dict: ...

    def legacy_plan(self, *, course_id: str, idempotency_key: str | None) -> dict: ...
