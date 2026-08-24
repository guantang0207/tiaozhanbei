from app.ports.jobs import JobRepository


class JobApplicationService:
    def __init__(self, repository: JobRepository) -> None:
        self._repository = repository

    def enqueue_extraction(self, request: dict, idempotency_key: str | None) -> dict:
        return self._repository.enqueue_extraction(
            request=request, idempotency_key=idempotency_key
        )

    def enqueue_planning(self, request: dict, idempotency_key: str | None) -> dict:
        return self._repository.enqueue_planning(
            request=request, idempotency_key=idempotency_key
        )

    def enqueue_variants(self, request: dict, idempotency_key: str | None) -> dict:
        return self._repository.enqueue_variants(
            request=request, idempotency_key=idempotency_key
        )

    def get_job(self, job_id: str) -> dict:
        return self._repository.get_job(job_id)

    def latest_course_job(self, course_id: str, kind: str) -> dict | None:
        return self._repository.latest_course_job(course_id, kind)

    def generate_questions(self, request: dict, idempotency_key: str | None) -> dict:
        return self._repository.generate_questions(
            request=request, idempotency_key=idempotency_key
        )

    def generate_variants(self, question_id: str, idempotency_key: str | None) -> dict:
        return self._repository.generate_variants(
            question_id=question_id, idempotency_key=idempotency_key
        )

    def analyze(self, question_id: str, answer: str | None) -> dict:
        return self._repository.analyze(question_id=question_id, answer=answer)

    def legacy_plan(self, course_id: str, idempotency_key: str | None) -> dict:
        return self._repository.legacy_plan(
            course_id=course_id, idempotency_key=idempotency_key
        )
