from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.core.database import SessionLocal
from app.main import app
from app.models import (
    AlgorithmJob,
    Course,
    KnowledgePoint,
    Material,
    Question,
    QuestionKnowledgePoint,
    Submission,
    Task,
)
from conftest import authenticate


pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="PostgreSQL integration database is not configured",
)


def response_data(response, expected_status: int = 200):
    assert response.status_code == expected_status, response.text
    return response.json()["data"]


def test_concurrent_uploads_cannot_exceed_five_course_slots() -> None:
    with TestClient(app) as first, TestClient(app) as second:
        authenticate(first, email="postgres-upload@example.com")
        second.cookies.update(first.cookies)
        second.headers["x-csrf-token"] = first.cookies["zhixue_csrf"]
        course = response_data(
            first.post("/api/courses", json={"name": "并发上传", "goal": "验证数据库槽位锁"}),
            201,
        )
        initial_files = [
            ("files", (f"initial-{index}.md", f"initial {index}".encode(), "text/markdown"))
            for index in range(4)
        ]
        response_data(
            first.post(f"/api/courses/{course['id']}/files", files=initial_files), 201
        )

        barrier = Barrier(2)

        def upload(client: TestClient, name: str):
            barrier.wait()
            return client.post(
                f"/api/courses/{course['id']}/files",
                files={"files": (name, name.encode(), "text/markdown")},
            )

        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(
                executor.map(
                    lambda args: upload(*args),
                    [(first, "race-a.md"), (second, "race-b.md")],
                )
            )
        assert sorted(response.status_code for response in responses) == [201, 400]
        rejected = next(response for response in responses if response.status_code == 400)
        assert rejected.json()["code"] == 4002
        with SessionLocal() as db:
            count = db.scalar(
                select(func.count(Material.id)).where(Material.course_id == course["id"])
            )
            assert count == 5


def test_concurrent_final_answers_schedule_exactly_one_follow_up() -> None:
    with TestClient(app) as first, TestClient(app) as second:
        user = authenticate(
            first, email=f"postgres-follow-up-{uuid4().hex}@example.com"
        )
        second.cookies.update(first.cookies)
        second.headers["x-csrf-token"] = first.cookies["zhixue_csrf"]
        with SessionLocal() as db:
            course = Course(user_id=user["id"], name="并发续题", goal="验证任务行锁")
            point = KnowledgePoint(
                course=course,
                algorithm_key="concurrent-primary",
                name="并发主知识点",
                proficiency=0,
            )
            task = Task(course=course, chapter="并发任务", position=0, round=4)
            db.add_all([course, point, task])
            db.flush()
            questions = [
                Question(
                    course_id=course.id,
                    task=task,
                    question=f"并发题{index}",
                    answer="A",
                    knowledge_points=[point.name],
                )
                for index in range(3)
            ]
            db.add_all(questions)
            db.flush()
            db.add_all(
                [
                    QuestionKnowledgePoint(
                        question_id=question.id,
                        knowledge_point_id=point.id,
                        is_primary=True,
                    )
                    for question in questions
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
                    client_attempt_id="postgres-follow-up-prior",
                )
            )
            db.commit()
            course_id = course.id
            task_id = task.id
            final_question_ids = [questions[1].id, questions[2].id]

        barrier = Barrier(2)

        def submit(client: TestClient, question_id: str):
            barrier.wait()
            return client.post(
                f"/api/courses/{course_id}/tasks/{task_id}/submit",
                json={
                    "questionId": question_id,
                    # Incorrect answers still count for progress but do not update the
                    # shared KnowledgePoint row, so only the Task lock serializes these.
                    "answer": "incorrect",
                    "clientAttemptId": f"postgres-final-{question_id}",
                },
            )

        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(
                executor.map(
                    lambda args: submit(*args),
                    [(first, final_question_ids[0]), (second, final_question_ids[1])],
                )
            )

        assert [response.status_code for response in responses] == [200, 200]
        assert sorted(response_data(response)["followUpScheduled"] for response in responses) == [
            False,
            True,
        ]
        with SessionLocal() as db:
            count = db.scalar(
                select(func.count(AlgorithmJob.id)).where(
                    AlgorithmJob.course_id == course_id,
                    AlgorithmJob.kind == "practice_planning",
                )
            )
            assert count == 1
            db.execute(delete(AlgorithmJob).where(AlgorithmJob.course_id == course_id))
            db.execute(delete(Submission).where(Submission.course_id == course_id))
            course = db.get(Course, course_id)
            assert course is not None
            db.delete(course)
            db.commit()
