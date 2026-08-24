from __future__ import annotations

import hashlib
import logging
import math
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.algorithms.pipeline import enqueue_extraction_job
from app.core.auth import current_user_id
from app.core.config import get_settings
from app.core.http import ApiError, get_request_id
from app.core.idempotency import complete_idempotency, reserve_idempotency
from app.core.storage import cleanup_upload_paths, is_path_in_upload_root, validate_material_file
from app.models import (
    AlgorithmJob,
    Course,
    KnowledgePoint,
    KnowledgePointRelation,
    Material,
    new_id,
)
from app.ports.courses import UploadedMaterial
from app.services import serialize_course_detail, serialize_course_summary


ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".markdown"}
logger = logging.getLogger(__name__)


class SqlAlchemyCourseRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def _get_course(self, course_id: str) -> Course:
        user_id = current_user_id(self._session)
        course = self._session.scalar(
            select(Course)
            .options(selectinload(Course.tasks), selectinload(Course.knowledge_points))
            .where(Course.id == course_id, Course.user_id == user_id)
        )
        if course is None:
            raise ApiError(status_code=404, code=3001, message="课程不存在")
        return course

    def list_courses(self) -> list[dict]:
        user_id = current_user_id(self._session)
        courses = self._session.scalars(
            select(Course)
            .options(selectinload(Course.tasks))
            .where(Course.user_id == user_id)
            .order_by(Course.updated_at.desc())
        ).all()
        proficiency_rows = self._session.execute(
            select(Course.id, func.coalesce(func.avg(KnowledgePoint.proficiency), 0))
            .outerjoin(
                KnowledgePoint,
                (KnowledgePoint.course_id == Course.id)
                & KnowledgePoint.is_active.is_(True),
            )
            .where(Course.user_id == user_id)
            .group_by(Course.id)
        ).all()
        mastery_by_course = {
            course_id: round(float(average) / 3 * 100)
            for course_id, average in proficiency_rows
        }
        return [
            serialize_course_summary(
                self._session,
                course,
                mastery=mastery_by_course.get(course.id, 0),
            )
            for course in courses
        ]

    def create_course(
        self, *, name: str, goal: str, idempotency_key: str | None
    ) -> dict:
        reservation = reserve_idempotency(
            self._session,
            scope="course:create",
            key=idempotency_key,
            request_value={"name": name, "goal": goal},
        )
        if reservation.is_replay:
            assert isinstance(reservation.replay_payload, dict)
            return reservation.replay_payload
        course = Course(user_id=current_user_id(self._session), name=name, goal=goal)
        self._session.add(course)
        self._session.flush()
        result = serialize_course_summary(self._session, course)
        complete_idempotency(reservation, result)
        self._session.commit()
        return result

    def course_detail(self, course_id: str) -> dict:
        return serialize_course_detail(self._session, self._get_course(course_id))

    def upload_materials(
        self,
        *,
        course_id: str,
        files: list[UploadedMaterial],
        idempotency_key: str | None,
    ) -> list[dict]:
        self._get_course(course_id)
        settings = get_settings()
        if not 1 <= len(files) <= 5:
            raise ApiError(status_code=400, code=4002, message="每次需上传 1 至 5 个文件")

        validated: list[tuple[UploadedMaterial, str, str, int, str]] = []
        for upload in files:
            safe_name = Path(upload.filename or "unnamed").name
            suffix = Path(safe_name).suffix.lower()
            if suffix not in ALLOWED_EXTENSIONS:
                raise ApiError(
                    status_code=415,
                    code=4004,
                    message=f"不支持的文件类型: {safe_name}",
                    data={"fileName": safe_name},
                )
            size = 0
            digest = hashlib.sha256()
            while chunk := upload.file.read(1024 * 1024):
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    upload.file.seek(0)
                    raise ApiError(
                        status_code=413,
                        code=4003,
                        message=f"文件超过 20MB: {safe_name}",
                        data={
                            "fileName": safe_name,
                            "maxBytes": settings.max_upload_bytes,
                        },
                    )
                digest.update(chunk)
            upload.file.seek(0)
            if size == 0:
                raise ApiError(
                    status_code=400,
                    code=4005,
                    message=f"文件内容为空: {safe_name}",
                    data={"fileName": safe_name},
                )
            validated.append((upload, safe_name, suffix, size, digest.hexdigest()))

        reservation = reserve_idempotency(
            self._session,
            scope=f"course:{course_id}:upload",
            key=idempotency_key,
            request_value=[
                {
                    "name": safe_name,
                    "contentType": upload.content_type,
                    "size": size,
                    "sha256": checksum,
                }
                for upload, safe_name, _, size, checksum in validated
            ],
        )
        if reservation.is_replay:
            assert isinstance(reservation.replay_payload, list)
            return reservation.replay_payload

        locked_course = self._session.scalar(
            select(Course)
            .where(
                Course.id == course_id,
                Course.user_id == current_user_id(self._session),
            )
            .with_for_update()
        )
        if locked_course is None:
            raise ApiError(status_code=404, code=3001, message="课程不存在")
        existing_materials = list(
            self._session.scalars(
                select(Material).where(Material.course_id == course_id)
            ).all()
        )
        if len(existing_materials) + len(files) > 5:
            raise ApiError(status_code=400, code=4002, message="每门课程最多保存 5 个资料文件")
        total_bytes = sum(item.size_bytes for item in existing_materials) + sum(
            item[3] for item in validated
        )
        if total_bytes > settings.max_course_upload_bytes:
            raise ApiError(
                status_code=413,
                code=4003,
                message="课程资料总大小超过限制",
                data={"maxCourseBytes": settings.max_course_upload_bytes},
            )
        occupied_slots = {item.slot for item in existing_materials}
        free_slots = [slot for slot in range(1, 6) if slot not in occupied_slots]

        target_dir = settings.upload_dir.resolve() / course_id
        saved: list[Material] = []
        written_paths: list[Path] = []
        partial_paths: list[Path] = []
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            for slot, validated_upload in zip(
                free_slots[: len(validated)], validated, strict=True
            ):
                upload, safe_name, suffix, expected_size, expected_checksum = (
                    validated_upload
                )
                material_id = new_id()
                target = target_dir / f"{material_id}{suffix}"
                partial = target.with_suffix(f"{suffix}.part")
                partial_paths.append(partial)
                size = 0
                digest = hashlib.sha256()
                with partial.open("wb") as output:
                    while chunk := upload.file.read(1024 * 1024):
                        size += len(chunk)
                        if size > settings.max_upload_bytes:
                            raise ApiError(
                                status_code=413,
                                code=4003,
                                message=f"文件超过 20MB: {safe_name}",
                                data={
                                    "fileName": safe_name,
                                    "maxBytes": settings.max_upload_bytes,
                                },
                            )
                        digest.update(chunk)
                        output.write(chunk)
                if size == 0:
                    raise ApiError(
                        status_code=400,
                        code=4005,
                        message=f"文件内容为空: {safe_name}",
                        data={"fileName": safe_name},
                    )
                if size != expected_size or digest.hexdigest() != expected_checksum:
                    raise ApiError(
                        status_code=409,
                        code=1006,
                        message=f"上传文件在处理期间发生变化: {safe_name}",
                        data={"fileName": safe_name},
                    )
                if not validate_material_file(partial, suffix, settings):
                    raise ApiError(
                        status_code=400,
                        code=4005,
                        message=f"文件内容与扩展名不匹配: {safe_name}",
                        data={"fileName": safe_name},
                    )
                partial.replace(target)
                written_paths.append(target)
                material = Material(
                    id=material_id,
                    course_id=course_id,
                    original_name=safe_name,
                    content_type=upload.content_type or "application/octet-stream",
                    size_bytes=size,
                    storage_path=str(target),
                    checksum_sha256=expected_checksum,
                    processing_status="queued",
                    slot=slot,
                )
                self._session.add(material)
                saved.append(material)
            self._session.flush()
            all_ids = list(
                self._session.scalars(
                    select(Material.id).where(Material.course_id == course_id)
                ).all()
            )
            job = enqueue_extraction_job(
                self._session,
                course_id=course_id,
                material_ids=all_ids,
            )
            result = [
                {
                    "id": item.id,
                    "name": item.original_name,
                    "size": item.size_bytes,
                    "sha256": item.checksum_sha256,
                    "status": item.processing_status,
                    "jobId": job.id,
                }
                for item in saved
            ]
            complete_idempotency(reservation, result)
            self._session.commit()
        except OSError as exc:
            self._session.rollback()
            cleanup_upload_paths([*written_paths, *partial_paths], settings)
            logger.exception(
                "material storage failure course=%s requestId=%s",
                course_id,
                get_request_id(),
            )
            raise ApiError(
                status_code=500,
                code=4006,
                message="资料文件写入失败，请重试",
            ) from exc
        except IntegrityError as exc:
            self._session.rollback()
            cleanup_upload_paths([*written_paths, *partial_paths], settings)
            raise ApiError(
                status_code=400,
                code=4002,
                message="课程资料数量已达到上限",
            ) from exc
        except Exception:
            self._session.rollback()
            cleanup_upload_paths([*written_paths, *partial_paths], settings)
            raise
        return result

    def list_materials(self, course_id: str) -> list[dict]:
        self._get_course(course_id)
        rows = self._session.scalars(
            select(Material)
            .where(Material.course_id == course_id)
            .order_by(Material.created_at)
        ).all()
        return [
            {
                "id": item.id,
                "name": item.original_name,
                "size": item.size_bytes,
                "mimeType": item.content_type,
                "sha256": item.checksum_sha256,
                "status": item.processing_status,
            }
            for item in rows
        ]

    def delete_material(self, course_id: str, material_id: str) -> dict:
        self._get_course(course_id)
        material = self._session.scalar(
            select(Material).where(
                Material.id == material_id,
                Material.course_id == course_id,
            )
        )
        if material is None:
            raise ApiError(status_code=404, code=4007, message="资料文件不存在")
        active_jobs = self._session.scalars(
            select(AlgorithmJob).where(
                AlgorithmJob.course_id == course_id,
                AlgorithmJob.status.in_(("pending", "running")),
            )
        ).all()
        if any(
            material_id in (job.input_payload or {}).get("materialIds", [])
            for job in active_jobs
        ):
            raise ApiError(status_code=409, code=4009, message="资料正在解析，暂时不能删除")

        path = Path(material.storage_path)
        settings = get_settings()
        if not is_path_in_upload_root(path, settings) or not path.is_file():
            raise ApiError(status_code=404, code=4007, message="资料文件实体不存在")
        staged = path.with_name(f"{path.name}.deleting")
        try:
            path.replace(staged)
            self._session.delete(material)
            self._session.commit()
        except OSError as exc:
            self._session.rollback()
            logger.exception(
                "material delete storage failure material=%s requestId=%s",
                material_id,
                get_request_id(),
            )
            raise ApiError(
                status_code=500,
                code=4006,
                message="资料文件删除失败，请重试",
            ) from exc
        except Exception:
            self._session.rollback()
            if staged.exists() and not path.exists():
                staged.replace(path)
            raise
        try:
            staged.unlink(missing_ok=True)
        except OSError:
            logger.exception("failed to remove staged material %s", material_id)
        return {"success": True, "materialId": material_id}

    def knowledge_graph(self, course_id: str) -> dict:
        course = self._get_course(course_id)
        center_id = f"course-{course.id}"
        nodes = [
            {
                "id": center_id,
                "label": course.name,
                "x": 160,
                "y": 220,
                "type": "center",
            }
        ]
        edges: list[dict] = []
        active_points = [point for point in course.knowledge_points if point.is_active]
        point_count = len(active_points)
        radius = max(150, min(420, 90 + point_count * 14))
        for index, point in enumerate(active_points):
            angle = (
                2 * math.pi * index / point_count - math.pi / 2
                if point_count
                else 0
            )
            node_type = (
                "mastered"
                if point.proficiency >= 3
                else "learning"
                if point.proficiency
                else "unmastered"
            )
            nodes.append(
                {
                    "id": point.id,
                    "label": point.name,
                    "x": round(160 + radius * math.cos(angle)),
                    "y": round(220 + radius * math.sin(angle)),
                    "type": node_type,
                    "proficiency": point.proficiency,
                }
            )
            edges.append({"from": center_id, "to": point.id})
        visible_ids = {node["id"] for node in nodes}
        relations = self._session.scalars(
            select(KnowledgePointRelation).where(
                KnowledgePointRelation.course_id == course_id
            )
        ).all()
        edges.extend(
            {
                "from": relation.source_id,
                "to": relation.target_id,
                "type": relation.type,
                "weight": relation.weight,
            }
            for relation in relations
            if relation.source_id in visible_ids and relation.target_id in visible_ids
        )
        return {"nodes": nodes, "edges": edges}
