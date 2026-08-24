from datetime import UTC, date, datetime, timedelta

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, event, inspect, select

from app.core.database import Base, SessionLocal, engine, upgrade_local_sqlite_schema
from app.main import app
from app.models import (
    AlgorithmJob,
    AuthSession,
    Course,
    KnowledgePoint,
    Question,
    QuestionKnowledgePoint,
    ReviewRecord,
    Submission,
    Task,
    User,
    WrongAnswer,
)
from conftest import authenticate


def response_data(response, expected_status: int = 200):
    assert response.status_code == expected_status, response.text
    payload = response.json()
    assert payload["code"] == 0
    assert payload["message"] == "success"
    assert payload["requestId"].startswith("req-")
    assert response.headers["x-request-id"] == payload["requestId"]
    return payload["data"]


def test_complete_frontend_flow() -> None:
    with TestClient(app) as client:
        health = response_data(client.get("/api/health"))
        assert health["status"] == "ok"
        assert health["checks"]["database"] is True
        assert health["checks"]["migration"] is True
        assert all(health["checks"]["algorithms"].values())
        authenticate(client)

        create_headers = {"Idempotency-Key": "course-create-flow-0001"}
        created_response = client.post(
            "/api/courses",
            headers=create_headers,
            json={"name": "Python 入门", "goal": "掌握 Python 基础语法"},
        )
        course = response_data(created_response, 201)
        assert {"id", "name", "progress", "time", "chapters"} <= course.keys()
        replayed_course = response_data(
            client.post(
                "/api/courses",
                headers=create_headers,
                json={"name": "Python 入门", "goal": "掌握 Python 基础语法"},
            ),
            201,
        )
        assert replayed_course == course
        with SessionLocal() as db:
            assert len(db.scalars(select(Course)).all()) == 1

        detail = response_data(client.get(f"/api/courses/{course['id']}"))
        assert detail["tasks"] == []

        plan = response_data(client.get(f"/api/courses/{course['id']}/plan"))
        assert plan["courseName"] == "Python 入门"
        assert plan["stages"] == []

        graph = response_data(client.get(f"/api/courses/{course['id']}/knowledge-graph"))
        assert len(graph["nodes"]) == 1
        assert graph["edges"] == []

        job_headers = {"Idempotency-Key": "course-plan-flow-0001"}
        job = client.post(f"/api/llm/plan/{course['id']}", headers=job_headers)
        job_data = response_data(job, 202)
        assert job_data["kind"] == "practice_planning"
        assert job_data["status"] == "pending"
        assert job_data["progress"] == 0
        assert job_data["result"] is None
        assert job_data["error"] is None
        repeated_job = response_data(
            client.post(f"/api/llm/plan/{course['id']}", headers=job_headers), 202
        )
        assert repeated_job == job_data

        study_payload = {
            "courseId": course["id"],
            "seconds": 120,
            "clientAttemptId": "study-time-flow-0001",
        }
        study = response_data(client.post("/api/study-time", json=study_payload))
        repeated_study = response_data(client.post("/api/study-time", json=study_payload))
        assert study["totalSeconds"] == 120
        assert repeated_study == study

        stats = response_data(client.get("/api/user/stats"))
        assert stats["courses"] == 1
        assert stats["totalQuestions"] == 0

        removed_sync = client.post("/api/user/sync")
        assert removed_sync.status_code == 404

        cache_result = response_data(client.delete("/api/user/cache"))
        assert cache_result["success"] is True
        assert cache_result["serverStateChanged"] is False

        # Test isolation is explicit; the user-facing cache action must never delete jobs.
        with SessionLocal() as db:
            db.execute(delete(AlgorithmJob).where(AlgorithmJob.course_id == course["id"]))
            db.commit()


def test_error_envelope_and_codes() -> None:
    with TestClient(app) as client:
        authenticate(client)
        missing = client.get("/api/courses/not-found")
        assert missing.status_code == 404
        payload = missing.json()
        assert payload["code"] == 3001
        assert payload["message"] == "课程不存在"
        assert payload["data"] == {}
        assert payload["requestId"].startswith("req-")
        assert missing.headers["x-request-id"] == payload["requestId"]

        invalid = client.post("/api/courses", json={"name": "", "goal": ""})
        assert invalid.status_code == 422
        assert invalid.json()["code"] == 1001


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "   ", "email": "blank-name@example.com", "password": "12345678"},
        {"name": "非法邮箱", "email": "not-an-email", "password": "12345678"},
    ],
)
def test_custom_register_validation_returns_serializable_error(payload: dict) -> None:
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/api/auth/register", json=payload)

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == 2001
    assert body["data"]["errors"]
    assert body["requestId"].startswith("req-")
    assert response.headers["x-request-id"] == body["requestId"]


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "   ", "goal": "正常目标"},
        {"name": "正常课程", "goal": "   "},
    ],
)
def test_custom_course_validation_returns_serializable_error(payload: dict) -> None:
    with TestClient(app, raise_server_exceptions=False) as client:
        authenticate(client)
        response = client.post("/api/courses", json=payload)

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == 1001
    assert body["data"]["errors"]
    assert body["requestId"].startswith("req-")
    assert response.headers["x-request-id"] == body["requestId"]


def test_session_authentication_and_user_isolation() -> None:
    with TestClient(app) as anonymous:
        unauthorized = anonymous.get("/api/courses")
        assert unauthorized.status_code == 401
        assert unauthorized.json()["code"] == 2002

    with TestClient(app) as first:
        first_user = authenticate(first, name="用户甲", email="user-a@example.com")
        raw_session_token = first.cookies.get("zhixue_session")
        session_user = response_data(first.get("/api/auth/session"))
        assert session_user == first_user
        with SessionLocal() as db:
            stored_user = db.scalar(select(User).where(User.id == first_user["id"]))
            stored_session = db.scalar(
                select(AuthSession).where(AuthSession.user_id == first_user["id"])
            )
            assert stored_user is not None
            assert stored_user.password_hash.startswith("scrypt$")
            assert "Test-password-123" not in stored_user.password_hash
            assert stored_session is not None
            assert stored_session.token_hash != raw_session_token
        course = response_data(
            first.post("/api/courses", json={"name": "私有课程", "goal": "验证用户隔离"}),
            201,
        )

        duplicate = first.post(
            "/api/auth/register",
            json={
                "name": "重复用户",
                "email": "USER-A@example.com",
                "password": "Another-password-123",
            },
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["code"] == 1005

    with TestClient(app) as second:
        authenticate(second, name="用户乙", email="user-b@example.com")
        assert response_data(second.get("/api/courses")) == []
        hidden = second.get(f"/api/courses/{course['id']}")
        assert hidden.status_code == 404
        assert hidden.json()["code"] == 3001


def test_login_csrf_and_logout() -> None:
    with TestClient(app) as client:
        authenticate(client, email="login-user@example.com")
        csrf_rejected = client.post(
            "/api/courses",
            headers={"x-csrf-token": "invalid"},
            json={"name": "CSRF", "goal": "应被拒绝"},
        )
        assert csrf_rejected.status_code == 403
        assert csrf_rejected.json()["code"] == 2004

        assert response_data(client.post("/api/auth/logout")) == {"success": True}
        anonymous_session = client.get("/api/auth/session")
        assert anonymous_session.status_code == 200
        assert response_data(anonymous_session) is None

        bad_login = client.post(
            "/api/auth/login",
            json={"email": "login-user@example.com", "password": "wrong-password"},
        )
        assert bad_login.status_code == 401
        assert bad_login.json()["code"] == 2001

        login = client.post(
            "/api/auth/login",
            json={"email": "LOGIN-USER@example.com", "password": "Test-password-123"},
        )
        assert response_data(login)["email"] == "login-user@example.com"
        client.headers["x-csrf-token"] = client.cookies.get("zhixue_csrf")
        assert response_data(client.get("/api/auth/session"))["email"] == "login-user@example.com"


def test_failed_logins_are_rate_limited_with_retry_after(monkeypatch) -> None:
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "login_rate_limit_identity_ip", 3)
    monkeypatch.setattr(settings, "login_rate_limit_ip", 10)
    with TestClient(app) as client:
        authenticate(client, email="rate-limit@example.com")
        response_data(client.post("/api/auth/logout"))

        responses = [
            client.post(
                "/api/auth/login",
                json={"email": "rate-limit@example.com", "password": "wrong-password"},
            )
            for _ in range(3)
        ]

    assert [response.status_code for response in responses] == [401, 401, 429]
    limited = responses[-1]
    assert limited.json()["code"] == 1007
    assert limited.json()["data"]["retryAfterSeconds"] > 0
    assert int(limited.headers["retry-after"]) > 0


def test_successful_login_clears_same_source_failures(monkeypatch) -> None:
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "login_rate_limit_identity_ip", 3)
    monkeypatch.setattr(settings, "login_rate_limit_ip", 10)
    with TestClient(app) as client:
        authenticate(client, email="rate-reset@example.com")
        response_data(client.post("/api/auth/logout"))
        for _ in range(2):
            failed = client.post(
                "/api/auth/login",
                json={"email": "rate-reset@example.com", "password": "wrong-password"},
            )
            assert failed.status_code == 401

        logged_in = client.post(
            "/api/auth/login",
            json={"email": "rate-reset@example.com", "password": "Test-password-123"},
        )
        response_data(logged_in)
        client.headers["x-csrf-token"] = client.cookies.get("zhixue_csrf")
        response_data(client.post("/api/auth/logout"))

        after_reset = [
            client.post(
                "/api/auth/login",
                json={"email": "rate-reset@example.com", "password": "wrong-password"},
            ).status_code
            for _ in range(2)
        ]

    assert after_reset == [401, 401]


@pytest.mark.skipif(engine.dialect.name != "sqlite", reason="SQLite compatibility migration")
def test_legacy_placeholder_cleanup_preserves_real_course_content() -> None:
    with TestClient(app) as client:
        authenticate(client, email="legacy-cleanup@example.com")
        course_data = response_data(
            client.post("/api/courses", json={"name": "迁移测试", "goal": "验证精确清理"}),
            201,
        )

    with SessionLocal() as db:
        seed_tasks = [
            Task(course_id=course_data["id"], chapter="第1章·基础概念", position=0, status="doing"),
            Task(course_id=course_data["id"], chapter="第2章·核心原理", position=1),
            Task(course_id=course_data["id"], chapter="第3章·实践应用", position=2),
            Task(course_id=course_data["id"], chapter="第4章·综合提升", position=3),
        ]
        real_task = Task(course_id=course_data["id"], chapter="用户真实任务", position=10)
        db.add_all([*seed_tasks, real_task])
        db.flush()
        db.add(KnowledgePoint(course_id=course_data["id"], name="迁移测试基础"))
        db.add(
            Question(
                course_id=course_data["id"],
                task_id=seed_tasks[0].id,
                question="关于“迁移测试”基础学习，第 1 题：哪种描述更合理？",
                answer="A",
                explanation=(
                    "理解并能解释核心概念，是进入后续练习的基础。"
                    "正式题目将在知识提取算法接入后生成。"
                ),
            )
        )
        db.commit()

    upgrade_local_sqlite_schema()

    with SessionLocal() as db:
        tasks = list(db.scalars(select(Task).where(Task.course_id == course_data["id"])).all())
        questions = list(
            db.scalars(select(Question).where(Question.course_id == course_data["id"])).all()
        )
        points = list(
            db.scalars(
                select(KnowledgePoint).where(KnowledgePoint.course_id == course_data["id"])
            ).all()
        )
        assert [task.chapter for task in tasks] == ["用户真实任务"]
        assert questions == []
        assert points == []
        course = db.get(Course, course_data["id"])
        assert course is not None
        db.delete(course)
        db.commit()


def test_database_schema_contains_every_model_table_and_column() -> None:
    inspector = inspect(engine)
    for table in Base.metadata.tables.values():
        assert inspector.has_table(table.name), table.name
        actual_columns = {column["name"] for column in inspector.get_columns(table.name)}
        expected_columns = {column.name for column in table.columns}
        assert expected_columns <= actual_columns, (
            table.name,
            sorted(expected_columns - actual_columns),
        )


def test_daily_submit_persists_outcome_audit_and_replays_proficiency_once() -> None:
    with TestClient(app) as client:
        user = authenticate(client, email="daily-outcomes@example.com")
        with SessionLocal() as db:
            course = Course(
                user_id=user["id"],
                name="熟悉度规则",
                goal="验证答题结果",
            )
            point = KnowledgePoint(course=course, name="函数极限", proficiency=1)
            task = Task(course=course, chapter="每日练习", position=0)
            db.add_all([course, point, task])
            db.flush()
            questions = [
                Question(
                    course_id=course.id,
                    task=task,
                    question=stem,
                    answer="2",
                    explanation="因为 1 + 1 = 2。",
                    knowledge_points=[point.name],
                )
                for stem in ["无提示题", "提示题", "查看答案题"]
            ]
            db.add_all(questions)
            db.commit()
            course_id = course.id
            task_id = task.id
            point_id = point.id
            question_ids = [question.id for question in questions]

        submit_path = f"/api/courses/{course_id}/tasks/{task_id}/submit"
        unhinted_payload = {
            "questionId": question_ids[0],
            "answer": "2",
            "clientAttemptId": "daily-unhinted-0001",
        }
        unhinted = response_data(client.post(submit_path, json=unhinted_payload))
        replayed = response_data(client.post(submit_path, json=unhinted_payload))

        assert unhinted["correct"] is True
        assert replayed == unhinted
        with SessionLocal() as db:
            point = db.get(KnowledgePoint, point_id)
            assert point is not None
            assert point.proficiency == 2
            unhinted_rows = list(
                db.scalars(
                    select(Submission).where(
                        Submission.question_id == question_ids[0]
                    )
                ).all()
            )
            assert len(unhinted_rows) == 1
            assert unhinted_rows[0].used_hint is False
            assert unhinted_rows[0].action == "submit"

        hinted = response_data(
            client.post(
                submit_path,
                json={
                    "questionId": question_ids[1],
                    "answer": "2",
                    "usedHint": True,
                    "clientAttemptId": "daily-hinted-0001",
                },
            )
        )
        assert hinted["correct"] is True
        with SessionLocal() as db:
            point = db.get(KnowledgePoint, point_id)
            hinted_row = db.scalar(
                select(Submission).where(Submission.question_id == question_ids[1])
            )
            assert point is not None
            assert point.proficiency == 2
            assert hinted_row is not None
            assert hinted_row.correct is True
            assert hinted_row.used_hint is True
            assert hinted_row.action == "submit"

        viewed = response_data(
            client.post(
                submit_path,
                json={
                    "questionId": question_ids[2],
                    "action": "view_answer",
                    "clientAttemptId": "daily-view-answer-0001",
                },
            )
        )
        assert viewed["correct"] is False
        assert viewed["correctAnswer"] == "2"
        with SessionLocal() as db:
            point = db.get(KnowledgePoint, point_id)
            viewed_row = db.scalar(
                select(Submission).where(Submission.question_id == question_ids[2])
            )
            assert point is not None
            assert point.proficiency == 0
            assert viewed_row is not None
            assert viewed_row.used_hint is False
            assert viewed_row.action == "view_answer"
            db.execute(delete(ReviewRecord).where(ReviewRecord.course_id == course_id))
            db.execute(delete(WrongAnswer).where(WrongAnswer.course_id == course_id))
            db.execute(delete(Submission).where(Submission.course_id == course_id))
            course = db.get(Course, course_id)
            assert course is not None
            db.delete(course)
            db.commit()


def test_daily_submit_only_first_progress_attempt_changes_proficiency() -> None:
    with TestClient(app) as client:
        user = authenticate(client, email="daily-root-progress-once@example.com")
        with SessionLocal() as db:
            course = Course(user_id=user["id"], name="根题去重", goal="避免重复计分")
            point = KnowledgePoint(course=course, name="根题知识点", proficiency=1)
            task = Task(course=course, chapter="每日练习", position=0)
            db.add_all([course, point, task])
            db.flush()
            question = Question(
                course_id=course.id,
                task=task,
                question="根题",
                answer="A",
                knowledge_points=[point.name],
            )
            db.add(question)
            db.commit()
            course_id = course.id
            task_id = task.id
            point_id = point.id
            question_id = question.id

        path = f"/api/courses/{course_id}/tasks/{task_id}/submit"
        response_data(
            client.post(
                path,
                json={
                    "questionId": question_id,
                    "answer": "A",
                    "clientAttemptId": "root-progress-first-0001",
                },
            )
        )
        response_data(
            client.post(
                path,
                json={
                    "questionId": question_id,
                    "action": "view_answer",
                    "clientAttemptId": "root-progress-second-0001",
                },
            )
        )

        with SessionLocal() as db:
            point = db.get(KnowledgePoint, point_id)
            rows = list(
                db.scalars(
                    select(Submission)
                    .where(Submission.question_id == question_id)
                    .order_by(Submission.created_at, Submission.id)
                ).all()
            )
            assert point is not None
            assert point.proficiency == 2
            assert [row.counts_for_progress for row in rows] == [True, False]
            db.execute(delete(WrongAnswer).where(WrongAnswer.course_id == course_id))
            db.execute(delete(Submission).where(Submission.course_id == course_id))
            course = db.get(Course, course_id)
            assert course is not None
            db.delete(course)
            db.commit()


def test_task_questions_marks_completed_root_questions_for_current_user() -> None:
    with TestClient(app) as client:
        user = authenticate(client, email="daily-question-resume@example.com")
        with SessionLocal() as db:
            course = Course(user_id=user["id"], name="进度恢复", goal="继续未完成题")
            task = Task(course=course, chapter="每日练习", position=0)
            db.add_all([course, task])
            db.flush()
            first = Question(
                course_id=course.id,
                task=task,
                question="已完成题",
                answer="A",
                position=0,
            )
            second = Question(
                course_id=course.id,
                task=task,
                question="未完成题",
                answer="B",
                position=1,
            )
            db.add_all([first, second])
            db.flush()
            db.add(
                Submission(
                    user_id=user["id"],
                    course_id=course.id,
                    task_id=task.id,
                    question_id=first.id,
                    answer="A",
                    correct=True,
                    counts_for_progress=True,
                )
            )
            db.commit()
            course_id = course.id
            task_id = task.id

        questions = response_data(
            client.get(f"/api/courses/{course_id}/tasks/{task_id}/questions")
        )
        assert [(item["question"], item["completed"]) for item in questions] == [
            ("已完成题", True),
            ("未完成题", False),
        ]

        with SessionLocal() as db:
            db.execute(delete(Submission).where(Submission.course_id == course_id))
            course = db.get(Course, course_id)
            assert course is not None
            db.delete(course)
            db.commit()


def test_task_questions_orders_root_questions_by_explicit_position() -> None:
    with TestClient(app) as client:
        user = authenticate(client, email="daily-question-order@example.com")
        with SessionLocal() as db:
            course = Course(user_id=user["id"], name="题目顺序", goal="稳定恢复位置")
            task = Task(course=course, chapter="每日练习", position=0)
            db.add_all([course, task])
            db.flush()
            later = Question(
                id="00000000-0000-0000-0000-000000000001",
                course_id=course.id,
                task=task,
                question="后创建题",
                answer="B",
                position=1,
                created_at=datetime(2026, 8, 11, 8, 0, tzinfo=UTC),
            )
            earlier = Question(
                id="ffffffff-ffff-ffff-ffff-ffffffffffff",
                course_id=course.id,
                task=task,
                question="先创建题",
                answer="A",
                position=0,
                created_at=datetime(2026, 8, 11, 8, 0, tzinfo=UTC),
            )
            db.add_all([later, earlier])
            db.commit()
            course_id = course.id
            task_id = task.id

        questions = response_data(
            client.get(f"/api/courses/{course_id}/tasks/{task_id}/questions")
        )
        assert [item["question"] for item in questions] == ["先创建题", "后创建题"]

        with SessionLocal() as db:
            course = db.get(Course, course_id)
            assert course is not None
            db.delete(course)
            db.commit()


@pytest.mark.parametrize(
    ("starting_proficiency", "expected_scheduled", "expected_job_count"),
    [(1, True, 1), (2, False, 0)],
)
def test_follow_up_is_queued_once_for_incomplete_primary_mastery(
    starting_proficiency: int,
    expected_scheduled: bool,
    expected_job_count: int,
) -> None:
    suffix = f"{starting_proficiency}-{expected_job_count}"
    with TestClient(app) as client:
        user = authenticate(client, email=f"follow-up-{suffix}@example.com")
        with SessionLocal() as db:
            course = Course(user_id=user["id"], name="续题课程", goal="巩固薄弱点")
            primary = KnowledgePoint(
                course=course,
                algorithm_key="kp-primary",
                name="主知识点",
                proficiency=starting_proficiency,
            )
            secondary = KnowledgePoint(
                course=course,
                algorithm_key="kp-secondary",
                name="次知识点",
                proficiency=0,
            )
            task = Task(course=course, chapter="第2轮练习", position=0, round=2)
            db.add_all([course, primary, secondary, task])
            db.flush()
            questions = [
                Question(
                    course_id=course.id,
                    task=task,
                    question=stem,
                    answer="A",
                    knowledge_points=[secondary.name, primary.name],
                )
                for stem in ["已作答题", "最后一题"]
            ]
            db.add_all(questions)
            db.flush()
            for question in questions:
                db.add_all(
                    [
                        QuestionKnowledgePoint(
                            question_id=question.id,
                            knowledge_point_id=secondary.id,
                            is_primary=False,
                        ),
                        QuestionKnowledgePoint(
                            question_id=question.id,
                            knowledge_point_id=primary.id,
                            is_primary=True,
                        ),
                    ]
                )
            db.add(
                Submission(
                    user_id=user["id"],
                    course_id=course.id,
                    task_id=task.id,
                    question_id=questions[0].id,
                    answer="A",
                    correct=True,
                    client_attempt_id=f"follow-up-prior-{suffix}",
                )
            )
            db.commit()
            course_id = course.id
            task_id = task.id
            final_question_id = questions[1].id

        payload = {
            "questionId": final_question_id,
            "answer": "A",
            "clientAttemptId": f"follow-up-final-{suffix}",
        }
        first = response_data(
            client.post(f"/api/courses/{course_id}/tasks/{task_id}/submit", json=payload)
        )
        replayed = response_data(
            client.post(f"/api/courses/{course_id}/tasks/{task_id}/submit", json=payload)
        )

        assert first["followUpScheduled"] is expected_scheduled
        assert replayed == first
        with SessionLocal() as db:
            jobs = list(
                db.scalars(
                    select(AlgorithmJob).where(
                        AlgorithmJob.course_id == course_id,
                        AlgorithmJob.kind == "practice_planning",
                    )
                ).all()
            )
            assert len(jobs) == expected_job_count
            if expected_scheduled:
                assert jobs[0].input_payload == {
                    "mode": "follow_up",
                    "knowledgePointKeys": ["kp-primary"],
                    "plannedFor": (date.today() + timedelta(days=1)).isoformat(),
                    "previousTaskId": task_id,
                }
                assert all(
                    character in "0123456789abcdef"
                    for character in (jobs[0].active_dedup_key or "").rsplit(":", 1)[-1]
                )
                assert len(jobs[0].active_dedup_key or "") <= 200
                jobs[0].status = "completed"
                jobs[0].active_dedup_key = None
                db.commit()

        if expected_scheduled:
            after_completion = response_data(
                client.post(
                    f"/api/courses/{course_id}/tasks/{task_id}/submit",
                    json={
                        "questionId": final_question_id,
                        "answer": "A",
                        "usedHint": True,
                        "clientAttemptId": f"follow-up-after-completion-{suffix}",
                    },
                )
            )
            assert after_completion["followUpScheduled"] is True

        with SessionLocal() as db:
            jobs = list(
                db.scalars(
                    select(AlgorithmJob).where(
                        AlgorithmJob.course_id == course_id,
                        AlgorithmJob.kind == "practice_planning",
                    )
                ).all()
            )
            assert len(jobs) == expected_job_count
            db.execute(delete(AlgorithmJob).where(AlgorithmJob.course_id == course_id))
            db.execute(delete(Submission).where(Submission.course_id == course_id))
            course = db.get(Course, course_id)
            assert course is not None
            db.delete(course)
            db.commit()


def test_follow_up_task_lock_precedes_submission_and_proficiency_writes() -> None:
    with TestClient(app) as client:
        user = authenticate(client, email="follow-up-lock-order@example.com")
        with SessionLocal() as db:
            course = Course(user_id=user["id"], name="锁顺序", goal="避免锁升级死锁")
            point = KnowledgePoint(
                course=course,
                algorithm_key="lock-order-primary",
                name="锁顺序知识点",
                proficiency=1,
            )
            task = Task(course=course, chapter="锁顺序任务", position=0)
            db.add_all([course, point, task])
            db.flush()
            question = Question(
                course_id=course.id,
                task=task,
                question="锁顺序题",
                answer="A",
                knowledge_points=[point.name],
            )
            db.add(question)
            db.flush()
            db.add(
                QuestionKnowledgePoint(
                    question_id=question.id,
                    knowledge_point_id=point.id,
                    is_primary=True,
                )
            )
            db.commit()
            course_id = course.id
            task_id = task.id
            question_id = question.id

        statements: list[str] = []

        def capture_statement(
            _connection, _cursor, statement, _parameters, _context, _executemany
        ) -> None:
            statements.append(" ".join(statement.lower().split()))

        event.listen(engine, "before_cursor_execute", capture_statement)
        try:
            submitted = response_data(
                client.post(
                    f"/api/courses/{course_id}/tasks/{task_id}/submit",
                    json={
                        "questionId": question_id,
                        "answer": "A",
                        "clientAttemptId": "follow-up-lock-order-attempt",
                    },
                )
            )
        finally:
            event.remove(engine, "before_cursor_execute", capture_statement)

        assert submitted["followUpScheduled"] is True
        submission_insert = next(
            index
            for index, statement in enumerate(statements)
            if statement.startswith("insert into submissions")
        )
        task_lock_selects = [
            index
            for index, statement in enumerate(statements)
            if statement.startswith("select")
            and "from tasks" in statement
            and "tasks.id =" in statement
        ]
        assert len(task_lock_selects) >= 2
        assert max(task_lock_selects) < submission_insert

        with SessionLocal() as db:
            db.execute(delete(AlgorithmJob).where(AlgorithmJob.course_id == course_id))
            db.execute(delete(Submission).where(Submission.course_id == course_id))
            course = db.get(Course, course_id)
            assert course is not None
            db.delete(course)
            db.commit()


def test_wrong_answer_redo_hint_uses_outcome_semantics_without_counting_progress() -> None:
    with TestClient(app) as client:
        user = authenticate(client, email="redo-outcomes@example.com")
        with SessionLocal() as db:
            course = Course(user_id=user["id"], name="错题重做", goal="验证提示语义")
            point = KnowledgePoint(course=course, name="导数", proficiency=2)
            task = Task(course=course, chapter="错题练习", position=0)
            db.add_all([course, point, task])
            db.flush()
            question = Question(
                course_id=course.id,
                task=task,
                question="1 + 1 = ?",
                answer="2",
                explanation="基础加法。",
                knowledge_points=[point.name],
            )
            db.add(question)
            db.commit()
            course_id = course.id
            task_id = task.id
            question_id = question.id
            point_id = point.id

        response_data(
            client.post(
                f"/api/courses/{course_id}/tasks/{task_id}/submit",
                json={
                    "questionId": question_id,
                    "answer": "3",
                    "clientAttemptId": "daily-wrong-redo-0001",
                },
            )
        )
        with SessionLocal() as db:
            wrong = db.scalar(
                select(WrongAnswer).where(WrongAnswer.question_id == question_id)
            )
            assert wrong is not None
            wrong_id = wrong.id

        redo = response_data(
            client.post(
                f"/api/wrong-answers/{wrong_id}/redo",
                json={
                    "answer": "2",
                    "usedHint": True,
                    "clientAttemptId": "wrong-redo-hinted-0001",
                },
            )
        )
        assert redo["correct"] is True
        assert redo["removedFromWrong"] is True

        with SessionLocal() as db:
            point = db.get(KnowledgePoint, point_id)
            redo_row = db.scalar(
                select(Submission).where(
                    Submission.client_attempt_id == "wrong-redo-hinted-0001"
                )
            )
            assert point is not None
            assert point.proficiency == 2
            assert redo_row is not None
            assert redo_row.correct is True
            assert redo_row.counts_for_progress is False
            assert redo_row.used_hint is True
            assert redo_row.action == "submit"
            db.execute(delete(ReviewRecord).where(ReviewRecord.course_id == course_id))
            db.execute(delete(WrongAnswer).where(WrongAnswer.course_id == course_id))
            db.execute(delete(Submission).where(Submission.course_id == course_id))
            course = db.get(Course, course_id)
            assert course is not None
            db.delete(course)
            db.commit()


def test_daily_submit_creates_each_missing_proficiency_point_once() -> None:
    with TestClient(app) as client:
        user = authenticate(client, email="missing-points@example.com")
        with SessionLocal() as db:
            course = Course(user_id=user["id"], name="缺失知识点", goal="验证自动初始化")
            task = Task(course=course, chapter="每日练习", position=0)
            db.add_all([course, task])
            db.flush()
            question = Question(
                course_id=course.id,
                task=task,
                question="1 + 1 = ?",
                answer="2",
                explanation="基础加法。",
                knowledge_points=["新知识点甲", "新知识点甲", "新知识点乙"],
            )
            db.add(question)
            db.commit()
            course_id = course.id
            task_id = task.id
            question_id = question.id

        submitted = response_data(
            client.post(
                f"/api/courses/{course_id}/tasks/{task_id}/submit",
                json={
                    "questionId": question_id,
                    "answer": "2",
                    "clientAttemptId": "missing-points-submit-0001",
                },
            )
        )
        assert submitted["correct"] is True

        with SessionLocal() as db:
            points = list(
                db.scalars(
                    select(KnowledgePoint)
                    .where(KnowledgePoint.course_id == course_id)
                    .order_by(KnowledgePoint.name)
                ).all()
            )
            assert [(point.name, point.proficiency) for point in points] == [
                ("新知识点乙", 1),
                ("新知识点甲", 1),
            ]
            db.execute(delete(Submission).where(Submission.course_id == course_id))
            course = db.get(Course, course_id)
            assert course is not None
            db.delete(course)
            db.commit()


def test_variant_submit_persists_outcome_audit_and_is_idempotent() -> None:
    with TestClient(app) as client:
        user = authenticate(client, email="variant-outcomes@example.com")
        with SessionLocal() as db:
            course = Course(user_id=user["id"], name="变式审计", goal="验证提交语义")
            point = KnowledgePoint(course=course, name="数列", proficiency=2)
            task = Task(course=course, chapter="变式练习", position=0)
            db.add_all([course, point, task])
            db.flush()
            original = Question(
                course_id=course.id,
                task=task,
                question="原题",
                answer="2",
                knowledge_points=[point.name],
            )
            db.add(original)
            db.flush()
            variant = Question(
                course_id=course.id,
                task=task,
                parent_question_id=original.id,
                question="变式题",
                answer="3",
                knowledge_points=[point.name],
            )
            db.add(variant)
            db.commit()
            course_id = course.id
            variant_id = variant.id
            point_id = point.id

        payload = {
            "action": "view_answer",
            "usedHint": True,
            "clientAttemptId": "variant-view-answer-0001",
        }
        first = response_data(client.post(f"/api/variants/{variant_id}/submit", json=payload))
        replayed = response_data(
            client.post(f"/api/variants/{variant_id}/submit", json=payload)
        )
        assert first["correct"] is False
        assert first["correctAnswer"] == "3"
        assert replayed == first

        with SessionLocal() as db:
            point = db.get(KnowledgePoint, point_id)
            rows = list(
                db.scalars(
                    select(Submission).where(Submission.question_id == variant_id)
                ).all()
            )
            assert point is not None
            assert point.proficiency == 0
            assert len(rows) == 1
            assert rows[0].action == "view_answer"
            assert rows[0].used_hint is True
            assert rows[0].counts_for_progress is False
            db.execute(delete(WrongAnswer).where(WrongAnswer.course_id == course_id))
            db.execute(delete(Submission).where(Submission.course_id == course_id))
            course = db.get(Course, course_id)
            assert course is not None
            db.delete(course)
            db.commit()


def test_wrong_answer_redo_view_answer_preserves_wrong_and_resets_proficiency() -> None:
    with TestClient(app) as client:
        user = authenticate(client, email="redo-view-answer@example.com")
        with SessionLocal() as db:
            course = Course(user_id=user["id"], name="错题查看答案", goal="验证归零语义")
            point = KnowledgePoint(course=course, name="积分", proficiency=2)
            task = Task(course=course, chapter="错题练习", position=0)
            db.add_all([course, point, task])
            db.flush()
            question = Question(
                course_id=course.id,
                task=task,
                question="1 + 1 = ?",
                answer="2",
                knowledge_points=[point.name],
            )
            db.add(question)
            db.flush()
            wrong = WrongAnswer(
                user_id=user["id"],
                course_id=course.id,
                question_id=question.id,
                last_answer="3",
            )
            db.add(wrong)
            db.commit()
            course_id = course.id
            wrong_id = wrong.id
            point_id = point.id

        viewed = response_data(
            client.post(
                f"/api/wrong-answers/{wrong_id}/redo",
                json={
                    "action": "view_answer",
                    "usedHint": True,
                    "clientAttemptId": "redo-view-answer-0001",
                },
            )
        )
        assert viewed["correct"] is False
        assert viewed["correctAnswer"] == "2"
        assert viewed["removedFromWrong"] is False

        with SessionLocal() as db:
            point = db.get(KnowledgePoint, point_id)
            preserved = db.get(WrongAnswer, wrong_id)
            row = db.scalar(
                select(Submission).where(
                    Submission.client_attempt_id == "redo-view-answer-0001"
                )
            )
            assert point is not None
            assert point.proficiency == 0
            assert preserved is not None
            assert row is not None
            assert row.action == "view_answer"
            assert row.used_hint is True
            assert row.counts_for_progress is False
            db.execute(delete(ReviewRecord).where(ReviewRecord.course_id == course_id))
            db.execute(delete(WrongAnswer).where(WrongAnswer.course_id == course_id))
            db.execute(delete(Submission).where(Submission.course_id == course_id))
            course = db.get(Course, course_id)
            assert course is not None
            db.delete(course)
            db.commit()
