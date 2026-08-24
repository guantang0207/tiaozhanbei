from uuid import uuid4

from fastapi import APIRouter, Depends, Query

from app.application.practice.dto import GetHintQuery, SubmitAnswerCommand
from app.application.practice.services import PracticeApplicationService
from app.api.dependencies import get_practice_route_context, get_practice_service
from app.core.auth import require_session
from app.core.http import ApiError, ApiJSONResponse
from app.ports.practice_http import PracticeRouteContext
from app.schemas import AnswerSubmit


router = APIRouter(
    default_response_class=ApiJSONResponse,
    dependencies=[Depends(require_session)],
)


@router.get("/courses/{course_id}/tasks")
def daily_tasks(
    course_id: str,
    context: PracticeRouteContext = Depends(get_practice_route_context),
) -> list[dict]:
    return context.list_tasks(course_id)


@router.get("/courses/{course_id}/tasks/{task_id}/questions")
def task_questions(
    course_id: str,
    task_id: str,
    context: PracticeRouteContext = Depends(get_practice_route_context),
) -> list[dict]:
    return context.list_task_questions(course_id, task_id)


@router.get("/courses/{course_id}/questions")
def course_questions(
    course_id: str,
    context: PracticeRouteContext = Depends(get_practice_route_context),
) -> list[dict]:
    return context.list_course_questions(course_id)


@router.post("/courses/{course_id}/tasks/{task_id}/submit")
def submit_task_answer(
    course_id: str,
    task_id: str,
    payload: AnswerSubmit,
    context: PracticeRouteContext = Depends(get_practice_route_context),
    service: PracticeApplicationService = Depends(get_practice_service),
) -> dict:
    context.require_course(course_id)
    context.require_active_task(course_id, task_id)
    reservation = context.reserve_idempotency(
        scope=f"task:{task_id}:question:{payload.questionId}:submit",
        key=payload.clientAttemptId,
        request_value=payload.model_dump(),
    )
    if reservation.is_replay:
        assert reservation.replay_payload is not None
        return reservation.replay_payload
    user_id = context.current_user_id()
    wrong_exists = context.wrong_answer_exists(payload.questionId)
    result = service.submit_answer(
        SubmitAnswerCommand(
            user_id=user_id,
            course_id=course_id,
            task_id=task_id,
            question_id=payload.questionId,
            answer=payload.answer or "",
            action=payload.action,
            used_hint=payload.usedHint,
            client_attempt_id=payload.clientAttemptId or str(uuid4()),
        )
    )
    response = {
        "correct": result.correct,
        "correctAnswer": result.correct_answer,
        "explanation": result.explanation,
        "addedToWrong": not result.correct and not wrong_exists,
        "followUpScheduled": result.follow_up_scheduled,
    }
    context.complete_idempotency(reservation, response)
    context.commit()
    return response


@router.get("/courses/{course_id}/tasks/{task_id}/hint")
def task_hint(
    course_id: str,
    task_id: str,
    questionId: str | None = Query(default=None),
    context: PracticeRouteContext = Depends(get_practice_route_context),
    service: PracticeApplicationService = Depends(get_practice_service),
) -> dict:
    context.require_course(course_id)
    context.require_active_task(course_id, task_id)
    selected_question_id = context.resolve_hint_question_id(
        course_id, task_id, questionId
    )
    if selected_question_id is None:
        raise ApiError(status_code=404, code=5010, message="任务中没有题目")
    result = service.get_hint(
        GetHintQuery(
            user_id=context.current_user_id(),
            course_id=course_id,
            task_id=task_id,
            question_id=selected_question_id,
        )
    )
    return {"hint": result.hint}
