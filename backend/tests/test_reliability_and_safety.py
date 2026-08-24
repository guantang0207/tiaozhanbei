from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from fastapi.testclient import TestClient
from PIL import Image
import pytest
from sqlalchemy import create_engine, inspect, select, text

from app.algorithms.contracts import MaterialInput
from app.algorithms.kp_extract_adapter import KpExtractAdapter
from app.algorithms.pipeline import (
    JobLeaseLost,
    _claim_next_job,
    _refresh_owned_job,
    _retry_delay,
    claim_next_extraction_job,
)
from app.core.config import Settings
from app.core.database import SessionLocal
from app.core.jobs import enqueue_unique_job
from app.core.storage import cleanup_material_storage, validate_material_file
from app.main import app
from app.models import (
    AlgorithmJob,
    Course,
    KnowledgePoint,
    Material,
    Question,
    Submission,
    Task,
    User,
    utc_now,
)
from app.services import serialize_task
from conftest import authenticate


def response_data(response, expected_status: int = 200):
    assert response.status_code == expected_status, response.text
    return response.json()["data"]


def run_alembic(
    backend_dir: Path,
    working_dir: Path,
    database: Path,
    operation: str,
    revision: str,
) -> None:
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{database.as_posix()}",
        "AUTO_CREATE_TABLES": "false",
        "REQUIRE_WORKER_HEARTBEAT": "false",
        "PYTHONPATH": str(backend_dir),
    }
    runner = (
        "import sys; "
        "from alembic import command; "
        "from alembic.config import Config; "
        "config = Config(sys.argv[1]); "
        "config.set_main_option('script_location', sys.argv[2]); "
        "getattr(command, sys.argv[3])(config, sys.argv[4])"
    )
    subprocess.run(
        [
            sys.executable,
            "-W",
            "error",
            "-c",
            runner,
            str(backend_dir / "alembic.ini"),
            str(backend_dir / "alembic"),
            operation,
            revision,
        ],
        cwd=working_dir,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )


def test_active_job_dedup_is_independent_of_http_idempotency_key() -> None:
    with SessionLocal() as db:
        user = User(name="dedup-user", email="dedup@example.com")
        course = Course(user=user, name="去重测试", goal="验证并发任务去重")
        db.add(course)
        db.flush()
        first, created = enqueue_unique_job(
            db, kind="practice_planning", course_id=course.id, payload={"request": 1}
        )
        second, created_again = enqueue_unique_job(
            db, kind="practice_planning", course_id=course.id, payload={"request": 2}
        )
        assert created is True
        assert created_again is False
        assert second.id == first.id
        db.rollback()


def test_expired_job_lease_is_recovered_and_exponential_delay_is_bounded() -> None:
    with SessionLocal() as db:
        user = User(name="lease-user", email="lease@example.com")
        course = Course(user=user, name="租约测试", goal="验证任务恢复")
        db.add(course)
        db.flush()
        job = AlgorithmJob(
            kind="lease_test",
            course_id=course.id,
            status="running",
            stage="algorithm_running",
            progress=20,
            attempt_count=1,
            max_attempts=3,
            active_dedup_key=f"lease-test:{course.id}",
            lease_expires_at=utc_now() - timedelta(seconds=1),
            worker_id="dead-worker",
        )
        db.add(job)
        db.commit()
        claimed = _claim_next_job(db, kind="lease_test")
        assert claimed is not None
        assert claimed.id == job.id
        assert claimed.status == "running"
        assert claimed.attempt_count == 2
        assert claimed.worker_id != "dead-worker"
        db.delete(claimed)
        db.commit()

    assert 2 <= _retry_delay(1) <= 3
    assert 4 <= _retry_delay(2) <= 5
    assert _retry_delay(10) <= 60


def test_exhausted_extraction_lease_marks_material_failed_and_old_worker_cannot_persist(
    tmp_path: Path,
) -> None:
    with SessionLocal() as db:
        user = User(name="lease-owner", email="lease-owner@example.com")
        course = Course(user=user, name="租约所有权", goal="拒绝过期 worker 结果")
        db.add(course)
        db.flush()
        material = Material(
            course_id=course.id,
            original_name="lease.md",
            content_type="text/markdown",
            size_bytes=5,
            storage_path=str(tmp_path / "lease.md"),
            checksum_sha256="1" * 64,
            processing_status="processing",
            slot=1,
        )
        db.add(material)
        db.flush()
        job = AlgorithmJob(
            kind="knowledge_extraction",
            course_id=course.id,
            status="running",
            stage="algorithm_running",
            progress=20,
            attempt_count=3,
            max_attempts=3,
            input_payload={"materialIds": [material.id]},
            active_dedup_key=f"lease-material:{course.id}",
            lease_expires_at=utc_now() - timedelta(seconds=1),
            worker_id="expired-worker",
        )
        db.add(job)
        db.commit()

        assert claim_next_extraction_job(db) is None
        db.refresh(job)
        db.refresh(material)
        assert job.status == "failed"
        assert job.active_dedup_key is None
        assert material.processing_status == "failed"
        with pytest.raises(JobLeaseLost):
            _refresh_owned_job(db, job_id=job.id, worker_id="expired-worker")
        db.delete(course)
        db.commit()


def test_docx_image_limit_and_retention_only_remove_failed_materials(tmp_path: Path) -> None:
    image_bytes = BytesIO()
    Image.new("RGB", (2, 2), color="white").save(image_bytes, format="PNG")
    document = tmp_path / "limited.docx"
    with ZipFile(document, "w") as archive:
        archive.writestr("word/document.xml", "<w:document xmlns:w='urn:test'/>")
        archive.writestr("word/media/image.png", image_bytes.getvalue())
    restrictive = Settings(upload_dir=tmp_path, max_docx_image_pixels=3)
    permissive = Settings(upload_dir=tmp_path, max_docx_image_pixels=4)
    assert validate_material_file(document, ".docx", restrictive) is False
    assert validate_material_file(document, ".docx", permissive) is True

    failed_path = tmp_path / "failed.md"
    processed_path = tmp_path / "processed.md"
    failed_path.write_text("failed", encoding="utf-8")
    processed_path.write_text("processed", encoding="utf-8")
    old = utc_now() - timedelta(days=2)
    with SessionLocal() as db:
        user = User(name="retention-user", email="retention@example.com")
        course = Course(user=user, name="保留策略", goal="只清理失败资料")
        db.add(course)
        db.flush()
        failed = Material(
            course_id=course.id,
            original_name="failed.md",
            content_type="text/markdown",
            size_bytes=6,
            storage_path=str(failed_path),
            checksum_sha256="2" * 64,
            processing_status="failed",
            slot=1,
            created_at=old,
            updated_at=old,
        )
        processed = Material(
            course_id=course.id,
            original_name="processed.md",
            content_type="text/markdown",
            size_bytes=9,
            storage_path=str(processed_path),
            checksum_sha256="3" * 64,
            processing_status="processed",
            slot=2,
            created_at=old,
            updated_at=old,
        )
        db.add_all([failed, processed])
        db.commit()
        assert cleanup_material_storage(
            db, Settings(upload_dir=tmp_path, material_retention_days=1)
        ) == 1
        assert db.get(Material, failed.id) is None
        assert db.get(Material, processed.id) is not None
        assert not failed_path.exists()
        assert processed_path.exists()
        db.delete(course)
        db.commit()


def test_archived_task_cannot_be_practiced_and_variants_do_not_change_progress() -> None:
    with TestClient(app) as client:
        user = authenticate(client, email="archive@example.com")
        course = response_data(
            client.post("/api/courses", json={"name": "归档测试", "goal": "验证历史题隔离"}),
            201,
        )
        with SessionLocal() as db:
            task = Task(course_id=course["id"], chapter="历史任务", position=0, status="archived")
            db.add(task)
            db.flush()
            original = Question(
                course_id=course["id"],
                task_id=task.id,
                question="原题",
                type="fill",
                answer="答案",
                explanation="解析",
            )
            db.add(original)
            db.flush()
            variant = Question(
                course_id=course["id"],
                task_id=task.id,
                parent_question_id=original.id,
                question="变式",
                type="fill",
                answer="答案",
                explanation="解析",
            )
            db.add(variant)
            db.flush()
            db.add_all(
                [
                    Submission(
                        user_id=user["id"],
                        course_id=course["id"],
                        task_id=task.id,
                        question_id=original.id,
                        answer="答案",
                        correct=True,
                        counts_for_progress=True,
                        client_attempt_id="original-progress-1",
                    ),
                    Submission(
                        user_id=user["id"],
                        course_id=course["id"],
                        task_id=task.id,
                        question_id=variant.id,
                        answer="答案",
                        correct=True,
                        counts_for_progress=False,
                        client_attempt_id="variant-progress-1",
                    ),
                ]
            )
            db.info["current_user_id"] = user["id"]
            db.flush()
            serialized = serialize_task(db, task)
            assert serialized["status"] == "done"
            assert "正确率100%" in serialized["desc"]
            task_id = task.id
            question_id = original.id
            db.commit()

        hidden = client.get(f"/api/courses/{course['id']}/tasks/{task_id}/questions")
        assert hidden.status_code == 404
        submit = client.post(
            f"/api/courses/{course['id']}/tasks/{task_id}/submit",
            json={"questionId": question_id, "answer": "答案", "action": "submit"},
        )
        assert submit.status_code == 404


def test_upload_slots_request_id_sanitization_and_complete_graph() -> None:
    with TestClient(app) as client:
        authenticate(client, email="upload-slots@example.com")
        course = response_data(
            client.post("/api/courses", json={"name": "资料槽位", "goal": "验证文件配额"}),
            201,
        )
        files = [
            ("files", (f"note-{index}.md", f"# 资料 {index}".encode(), "text/markdown"))
            for index in range(5)
        ]
        uploaded = response_data(
            client.post(f"/api/courses/{course['id']}/files", files=files), 201
        )
        assert len(uploaded) == 5
        overflow = client.post(
            f"/api/courses/{course['id']}/files",
            files={"files": ("overflow.md", b"overflow", "text/markdown")},
        )
        assert overflow.status_code == 400
        assert overflow.json()["code"] == 4002
        with SessionLocal() as db:
            slots = db.scalars(
                select(Material.slot).where(Material.course_id == course["id"])
            ).all()
            assert sorted(slots) == [1, 2, 3, 4, 5]
            for index in range(10):
                db.add(
                    KnowledgePoint(
                        course_id=course["id"], name=f"知识点 {index}", is_active=True
                    )
                )
            db.commit()
        graph = response_data(client.get(f"/api/courses/{course['id']}/knowledge-graph"))
        assert len(graph["nodes"]) == 11

        health = client.get("/api/health", headers={"x-request-id": "bad id/value" * 20})
        assert health.status_code == 200
        assert health.headers["x-request-id"].startswith("req-")


def test_kp_extract_json_adapter_maps_optional_provider_contract(tmp_path: Path) -> None:
    (tmp_path / "chunks.json").write_text(
        json.dumps(
            {
                "chunks": [
                    {
                        "chunk_id": "c1",
                        "page_start": 1,
                        "page_end": 1,
                        "content_type": "definition",
                        "clean_text": "函数是集合之间的映射。",
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (tmp_path / "knowledge_points.json").write_text(
        json.dumps(
            {
                "points": [
                    {
                        "id": "KP-1",
                        "title": "函数定义",
                        "content": "函数是映射。",
                        "confidence": 0.9,
                        "source_chunk_ids": [0],
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (tmp_path / "knowledge_graph.json").write_text(
        json.dumps({"edges": []}), encoding="utf-8"
    )
    material = MaterialInput(
        material_id="material-1",
        name="functions.md",
        path=str(tmp_path / "functions.md"),
        content_type="text/markdown",
        size_bytes=10,
        checksum_sha256="0" * 64,
    )
    chunks, points, relations, result = KpExtractAdapter()._map_output(material, tmp_path)
    assert chunks[0].material_id == material.material_id
    assert points[0].chunk_refs[0].chunk_key == chunks[0].key
    assert relations == []
    assert result.material_id == material.material_id


def test_alembic_upgrade_and_disposable_rollback(tmp_path: Path) -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    database = tmp_path / "alembic.db"
    run_alembic(backend_dir, tmp_path, database, "upgrade", "head")
    migration_engine = create_engine(f"sqlite:///{database.as_posix()}")
    assert inspect(migration_engine).has_table("worker_heartbeats")
    with migration_engine.connect() as connection:
        versions = connection.exec_driver_sql(
            "SELECT version FROM schema_migrations ORDER BY version"
        ).scalars().all()
        assert versions == ["001", "002", "003", "004", "005", "006", "007"]
    assert inspect(migration_engine).has_table("login_failures")
    run_alembic(backend_dir, tmp_path, database, "downgrade", "base")
    assert not inspect(migration_engine).has_table("users")
    assert not inspect(migration_engine).has_table("schema_migrations")
    migration_engine.dispose()


def test_alembic_migration_upgrades_revision_004_to_current(tmp_path: Path) -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    database = tmp_path / "revision-upgrade.db"
    run_alembic(
        backend_dir, tmp_path, database, "upgrade", "004_current_schema"
    )
    migration_engine = create_engine(f"sqlite:///{database.as_posix()}")
    schema_004 = inspect(migration_engine)
    assert "planned_for" not in {
        column["name"] for column in schema_004.get_columns("tasks")
    }
    assert "used_hint" not in {
        column["name"] for column in schema_004.get_columns("submissions")
    }
    assert "position" not in {
        column["name"] for column in schema_004.get_columns("questions")
    }
    with migration_engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO tasks "
            "(id, course_id, chapter, position, status, target_questions, "
            "created_at, updated_at) VALUES "
            "('task-before-005', 'course-1', '历史任务', 0, 'pending', 5, "
            "'2026-07-18 23:00:00', '2026-07-18 23:00:00')"
        )
        connection.exec_driver_sql(
            "INSERT INTO questions "
            "(id, course_id, task_id, type, question, answer, hint, explanation, "
            "difficulty, knowledge_points, created_at, updated_at) VALUES "
            "('question-later', 'course-1', 'task-before-005', 'fill', 'later', 'B', '', '', "
            "1, '[]', '2026-07-18 23:02:00', '2026-07-18 23:02:00'), "
            "('question-earlier', 'course-1', 'task-before-005', 'fill', 'earlier', 'A', '', '', "
            "1, '[]', '2026-07-18 23:01:00', '2026-07-18 23:01:00')"
        )

    run_alembic(backend_dir, tmp_path, database, "upgrade", "head")
    schema_current = inspect(migration_engine)
    assert {"planned_for", "round"}.issubset(
        {column["name"] for column in schema_current.get_columns("tasks")}
    )
    assert {"used_hint", "action"}.issubset(
        {column["name"] for column in schema_current.get_columns("submissions")}
    )
    assert "position" in {
        column["name"] for column in schema_current.get_columns("questions")
    }
    assert any(
        index["name"] == "ix_tasks_course_planned_for"
        and index["column_names"] == ["course_id", "planned_for"]
        for index in schema_current.get_indexes("tasks")
    )
    task_index_names = {index["name"] for index in schema_current.get_indexes("tasks")}
    assert {"ix_tasks_course_id", "ix_tasks_source_job_id"}.issubset(task_index_names)
    task_foreign_key_targets = {
        foreign_key["referred_table"]
        for foreign_key in schema_current.get_foreign_keys("tasks")
    }
    assert {"courses", "algorithm_jobs"}.issubset(task_foreign_key_targets)
    assert any(
        index["name"] == "ix_questions_task_position"
        and index["column_names"] == ["task_id", "position"]
        for index in schema_current.get_indexes("questions")
    )
    with migration_engine.connect() as connection:
        versions = connection.exec_driver_sql(
            "SELECT version FROM schema_migrations ORDER BY version"
        ).scalars().all()
        planned_for = connection.exec_driver_sql(
            "SELECT planned_for FROM tasks WHERE id = 'task-before-005'"
        ).scalar_one()
        alembic_revision = connection.exec_driver_sql(
            "SELECT version_num FROM alembic_version"
        ).scalar_one()
        question_positions = connection.exec_driver_sql(
            "SELECT id, position FROM questions "
            "WHERE task_id = 'task-before-005' ORDER BY position"
        ).all()
    assert versions == ["001", "002", "003", "004", "005", "006", "007"]
    assert planned_for == "2026-07-18"
    assert question_positions == [("question-earlier", 0), ("question-later", 1)]
    assert alembic_revision == "007_login_rate_limit"
    migration_engine.dispose()


def test_health_requires_schema_migration_007() -> None:
    with TestClient(app) as client:
        try:
            with SessionLocal.begin() as db:
                db.execute(text("DELETE FROM schema_migrations"))
                db.execute(
                    text("INSERT INTO schema_migrations(version) VALUES ('006')")
                )
            stale = client.get("/api/health")
            assert stale.status_code == 503
            assert stale.json()["data"]["checks"]["migration"] is False

            with SessionLocal.begin() as db:
                db.execute(text("DELETE FROM schema_migrations"))
                db.execute(
                    text("INSERT INTO schema_migrations(version) VALUES ('007')")
                )
            current = client.get("/api/health")
            assert current.status_code == 200
            assert current.json()["data"]["checks"]["migration"] is True
        finally:
            with SessionLocal.begin() as db:
                db.execute(text("DELETE FROM schema_migrations"))
                db.execute(
                    text(
                        "INSERT INTO schema_migrations(version) VALUES "
                        "('004'), ('005'), ('006'), ('007')"
                    )
                )


def test_alembic_upgrades_pre_auth_sqlite_database(tmp_path: Path) -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    database = tmp_path / "legacy.db"
    legacy_engine = create_engine(f"sqlite:///{database.as_posix()}")
    with legacy_engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE users ("
            "id VARCHAR(36) PRIMARY KEY, name VARCHAR(80) NOT NULL, "
            "study_days INTEGER NOT NULL DEFAULT 0, "
            "created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
        )
    run_alembic(backend_dir, tmp_path, database, "upgrade", "head")
    upgraded = inspect(legacy_engine)
    assert {"email", "password_hash"}.issubset(
        {column["name"] for column in upgraded.get_columns("users")}
    )
    assert upgraded.has_table("worker_heartbeats")
    legacy_engine.dispose()
