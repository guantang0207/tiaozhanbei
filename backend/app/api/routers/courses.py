from fastapi import APIRouter, Depends, File, Header, UploadFile, status

from app.application.courses.services import CourseApplicationService, CreateCourseCommand
from app.api.dependencies import get_course_service
from app.core.auth import require_session
from app.core.http import ApiJSONResponse
from app.schemas import CourseCreate


router = APIRouter(
    default_response_class=ApiJSONResponse,
    dependencies=[Depends(require_session)],
)


@router.get("/courses")
def list_courses(
    service: CourseApplicationService = Depends(get_course_service),
) -> list[dict]:
    return service.list_courses()


@router.post("/courses", status_code=status.HTTP_201_CREATED)
def create_course(
    payload: CourseCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: CourseApplicationService = Depends(get_course_service),
) -> dict:
    return service.create_course(
        CreateCourseCommand(
            name=payload.name,
            goal=payload.goal,
            idempotency_key=idempotency_key,
        )
    )


@router.get("/courses/{course_id}")
def course_detail(
    course_id: str,
    service: CourseApplicationService = Depends(get_course_service),
) -> dict:
    return service.course_detail(course_id)


@router.post("/courses/{course_id}/files", status_code=status.HTTP_201_CREATED)
@router.post(
    "/courses/{course_id}/materials",
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def upload_materials(
    course_id: str,
    files: list[UploadFile] = File(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: CourseApplicationService = Depends(get_course_service),
) -> list[dict]:
    return service.upload_materials(
        course_id=course_id,
        files=files,
        idempotency_key=idempotency_key,
    )


@router.get("/courses/{course_id}/files")
def list_materials(
    course_id: str,
    service: CourseApplicationService = Depends(get_course_service),
) -> list[dict]:
    return service.list_materials(course_id)


@router.delete("/courses/{course_id}/files/{material_id}")
def delete_material(
    course_id: str,
    material_id: str,
    service: CourseApplicationService = Depends(get_course_service),
) -> dict:
    return service.delete_material(course_id, material_id)


@router.get("/courses/{course_id}/knowledge-graph")
def knowledge_graph(
    course_id: str,
    service: CourseApplicationService = Depends(get_course_service),
) -> dict:
    return service.knowledge_graph(course_id)
