from __future__ import annotations

from dataclasses import dataclass

from app.ports.courses import CourseRepository, UploadedMaterial


@dataclass(frozen=True, slots=True)
class CreateCourseCommand:
    name: str
    goal: str
    idempotency_key: str | None


class CourseApplicationService:
    def __init__(self, repository: CourseRepository) -> None:
        self._repository = repository

    def list_courses(self) -> list[dict]:
        return self._repository.list_courses()

    def create_course(self, command: CreateCourseCommand) -> dict:
        return self._repository.create_course(
            name=command.name,
            goal=command.goal,
            idempotency_key=command.idempotency_key,
        )

    def course_detail(self, course_id: str) -> dict:
        return self._repository.course_detail(course_id)

    def upload_materials(
        self,
        *,
        course_id: str,
        files: list[UploadedMaterial],
        idempotency_key: str | None,
    ) -> list[dict]:
        return self._repository.upload_materials(
            course_id=course_id,
            files=files,
            idempotency_key=idempotency_key,
        )

    def list_materials(self, course_id: str) -> list[dict]:
        return self._repository.list_materials(course_id)

    def delete_material(self, course_id: str, material_id: str) -> dict:
        return self._repository.delete_material(course_id, material_id)

    def knowledge_graph(self, course_id: str) -> dict:
        return self._repository.knowledge_graph(course_id)
