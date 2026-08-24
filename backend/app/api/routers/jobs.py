from fastapi import APIRouter, Depends, Header, Query, status

from app.application.jobs.services import JobApplicationService
from app.api.dependencies import get_job_service
from app.core.auth import require_session
from app.core.http import ApiJSONResponse
from app.schemas import (
    AlgorithmJobRequest,
    GenerateQuestionsRequest,
    JobResponse,
    SimpleAnswer,
)


router = APIRouter(
    default_response_class=ApiJSONResponse,
    dependencies=[Depends(require_session)],
)


@router.post(
    "/algorithms/knowledge-extraction/jobs",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobResponse,
)
def enqueue_extraction(
    payload: AlgorithmJobRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: JobApplicationService = Depends(get_job_service),
) -> dict:
    return service.enqueue_extraction(payload.model_dump(), idempotency_key)


@router.post(
    "/algorithms/practice-planning/jobs",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobResponse,
)
def enqueue_planning(
    payload: AlgorithmJobRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: JobApplicationService = Depends(get_job_service),
) -> dict:
    return service.enqueue_planning(payload.model_dump(), idempotency_key)


@router.post(
    "/algorithms/variant-generation/jobs",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobResponse,
)
def enqueue_variants(
    payload: AlgorithmJobRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: JobApplicationService = Depends(get_job_service),
) -> dict:
    return service.enqueue_variants(payload.model_dump(), idempotency_key)


@router.get("/algorithm-jobs/{job_id}", response_model=JobResponse)
def algorithm_job(
    job_id: str,
    service: JobApplicationService = Depends(get_job_service),
) -> dict:
    return service.get_job(job_id)


@router.get(
    "/courses/{course_id}/algorithm-jobs/latest",
    response_model=JobResponse | None,
)
def latest_course_job(
    course_id: str,
    kind: str = Query(pattern="^(knowledge_extraction|practice_planning)$"),
    service: JobApplicationService = Depends(get_job_service),
) -> dict | None:
    return service.latest_course_job(course_id, kind)


@router.post(
    "/llm/questions/generate",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobResponse,
)
def llm_questions(
    payload: GenerateQuestionsRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: JobApplicationService = Depends(get_job_service),
) -> dict:
    return service.generate_questions(payload.model_dump(), idempotency_key)


@router.post(
    "/llm/variants/{question_id}",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobResponse,
)
def llm_variants(
    question_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: JobApplicationService = Depends(get_job_service),
) -> dict:
    return service.generate_variants(question_id, idempotency_key)


@router.post("/llm/analyze/{question_id}")
def llm_analyze(
    question_id: str,
    payload: SimpleAnswer,
    service: JobApplicationService = Depends(get_job_service),
) -> dict:
    return service.analyze(question_id, payload.answer)


@router.post(
    "/llm/plan/{course_id}",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobResponse,
)
def llm_plan(
    course_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: JobApplicationService = Depends(get_job_service),
) -> dict:
    return service.legacy_plan(course_id, idempotency_key)
