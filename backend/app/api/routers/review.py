from fastapi import APIRouter, Depends, Query

from app.application.review.services import RedoWrongAnswerCommand, ReviewApplicationService
from app.api.dependencies import get_review_service
from app.core.auth import require_session
from app.core.http import ApiJSONResponse
from app.schemas import SimpleAnswer


router = APIRouter(
    default_response_class=ApiJSONResponse,
    dependencies=[Depends(require_session)],
)


@router.get("/wrong-answers")
def wrong_answers(
    courseId: str | None = None,
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=100, ge=1, le=100),
    service: ReviewApplicationService = Depends(get_review_service),
) -> dict:
    return service.list_wrong_answers(
        course_id=courseId,
        page=page,
        page_size=pageSize,
    )


@router.get("/wrong-answers/{wrong_id}")
def wrong_answer_detail(
    wrong_id: str,
    service: ReviewApplicationService = Depends(get_review_service),
) -> dict:
    return service.detail(wrong_id)


@router.post("/wrong-answers/{wrong_id}/redo")
def redo_wrong_answer(
    wrong_id: str,
    payload: SimpleAnswer,
    service: ReviewApplicationService = Depends(get_review_service),
) -> dict:
    return service.redo(
        RedoWrongAnswerCommand(
            wrong_id=wrong_id,
            answer=payload.answer,
            action=payload.action,
            used_hint=payload.usedHint,
            client_attempt_id=payload.clientAttemptId,
            request_value=payload.model_dump(),
        )
    )


@router.get("/wrong-answers/{wrong_id}/hint")
def wrong_hint(
    wrong_id: str,
    service: ReviewApplicationService = Depends(get_review_service),
) -> dict:
    return service.hint(wrong_id)


@router.get("/wrong-answers/{wrong_id}/solution")
def wrong_solution(
    wrong_id: str,
    service: ReviewApplicationService = Depends(get_review_service),
) -> dict:
    return service.solution(wrong_id)


@router.delete("/wrong-answers/{wrong_id}")
def delete_wrong_answer(
    wrong_id: str,
    service: ReviewApplicationService = Depends(get_review_service),
) -> dict:
    return service.delete(wrong_id)


@router.post("/wrong-answers/{wrong_id}/review")
def mark_wrong_reviewed(
    wrong_id: str,
    service: ReviewApplicationService = Depends(get_review_service),
) -> dict:
    return service.mark_reviewed(wrong_id)
