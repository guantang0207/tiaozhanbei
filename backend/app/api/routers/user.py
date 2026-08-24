from fastapi import APIRouter, Depends

from app.application.users.services import ReportStudyTimeCommand, UserApplicationService
from app.api.dependencies import get_user_service
from app.core.auth import require_session
from app.core.http import ApiJSONResponse
from app.schemas import StudyTimeReport


router = APIRouter(
    default_response_class=ApiJSONResponse,
    dependencies=[Depends(require_session)],
)


@router.get("/user/profile")
def user_profile(
    service: UserApplicationService = Depends(get_user_service),
) -> dict:
    return service.profile()


@router.get("/user/stats")
def user_stats(
    service: UserApplicationService = Depends(get_user_service),
) -> dict:
    return service.stats()


@router.post("/study-time")
def report_study_time(
    payload: StudyTimeReport,
    service: UserApplicationService = Depends(get_user_service),
) -> dict:
    return service.report_study_time(
        ReportStudyTimeCommand(
            course_id=payload.courseId,
            seconds=payload.seconds,
            client_attempt_id=payload.clientAttemptId,
            request_value=payload.model_dump(),
        )
    )


@router.delete("/user/cache")
def clear_user_cache(
    service: UserApplicationService = Depends(get_user_service),
) -> dict:
    return service.clear_cache()
