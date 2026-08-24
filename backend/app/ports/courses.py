from __future__ import annotations

from typing import BinaryIO, Protocol


class UploadedMaterial(Protocol):
    filename: str | None
    content_type: str | None
    file: BinaryIO


class CourseRepository(Protocol):
    def list_courses(self) -> list[dict]: ...

    def create_course(
        self, *, name: str, goal: str, idempotency_key: str | None
    ) -> dict: ...

    def course_detail(self, course_id: str) -> dict: ...

    def upload_materials(
        self,
        *,
        course_id: str,
        files: list[UploadedMaterial],
        idempotency_key: str | None,
    ) -> list[dict]: ...

    def list_materials(self, course_id: str) -> list[dict]: ...

    def delete_material(self, course_id: str, material_id: str) -> dict: ...

    def knowledge_graph(self, course_id: str) -> dict: ...
