from __future__ import annotations

from contextlib import nullcontext
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.algorithms import pipeline
from app.algorithms.contracts import (
    PlanStageOutput,
    PracticePlanResult,
    PracticeTaskOutput,
    QuestionOptionOutput,
    QuestionOutput,
)
from app.algorithms.pipeline import build_planning_input, persist_planning_result
from app.core.database import Base, upgrade_local_sqlite_schema
from app.models import (
    AlgorithmJob,
    Course,
    KnowledgePoint,
    KnowledgePointChunk,
    Material,
    Question,
    QuestionKnowledgePoint,
    SourceChunk,
    StudyPlan,
    Submission,
    Task,
    User,
)
from app.services import serialize_course_detail, update_point_proficiency


def test_due_task_course_detail_filters_future_and_preserves_full_plan(
    planning_db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FrozenDate(date):
        @classmethod
        def today(cls) -> date:
            return cls(2026, 8, 11)

    monkeypatch.setattr("app.services.date", FrozenDate)
    user = User(name="due-task-user")
    course = Course(user=user, name="数学", goal="按时完成每日练习")
    tasks = [
        Task(
            course=course,
            chapter="逾期未完成",
            position=0,
            planned_for=FrozenDate.today() - timedelta(days=1),
        ),
        Task(
            course=course,
            chapter="今日未完成",
            position=1,
            planned_for=FrozenDate.today(),
        ),
        Task(
            course=course,
            chapter="未来任务",
            position=2,
            planned_for=FrozenDate.today() + timedelta(days=1),
        ),
        Task(
            course=course,
            chapter="已完成到期任务",
            position=3,
            planned_for=FrozenDate.today() - timedelta(days=2),
        ),
        Task(
            course=course,
            chapter="已归档任务",
            position=4,
            planned_for=FrozenDate.today(),
            status="archived",
        ),
    ]
    planning_db.add_all([user, course, *tasks])
    planning_db.flush()
    questions = [
        Question(course_id=course.id, task=task, question=f"{task.chapter}题", answer="A")
        for task in tasks
    ]
    planning_db.add_all(questions)
    planning_db.flush()
    planning_db.add(
        Submission(
            user_id=user.id,
            course_id=course.id,
            task_id=tasks[3].id,
            question_id=questions[3].id,
            answer="A",
            correct=True,
        )
    )
    expected_stages = [
        {"week": "第1阶段", "title": "当前内容"},
        {"week": "第2阶段", "title": "未来内容"},
    ]
    planning_db.add(
        StudyPlan(course=course, version=1, status="completed", stages=expected_stages)
    )
    planning_db.flush()
    planning_db.info["current_user_id"] = user.id

    detail = serialize_course_detail(planning_db, course)
    plan = planning_db.query(StudyPlan).filter_by(course_id=course.id).one()

    assert [task["id"] for task in detail["tasks"]] == [
        tasks[0].id,
        tasks[1].id,
        tasks[3].id,
    ]
    assert detail["todayTasks"] == 2
    assert plan.stages == expected_stages


def test_follow_up_completion_counts_distinct_progress_submissions(
    planning_db: Session,
) -> None:
    user = User(name="distinct-progress-user")
    course = Course(user=user, name="数学", goal="验证主题进度")
    task = Task(course=course, chapter="极限", position=0)
    planning_db.add_all([user, course, task])
    planning_db.flush()
    first = Question(course_id=course.id, task=task, question="题1", answer="A")
    second = Question(course_id=course.id, task=task, question="题2", answer="B")
    planning_db.add_all([first, second])
    planning_db.flush()
    planning_db.add_all(
        [
            Submission(
                user_id=user.id,
                course_id=course.id,
                task_id=task.id,
                question_id=first.id,
                answer="A",
                correct=True,
                client_attempt_id=f"duplicate-{index}",
            )
            for index in range(2)
        ]
    )
    planning_db.flush()

    assert pipeline.task_is_complete(planning_db, task, user.id) is False

    planning_db.add(
        Submission(
            user_id=user.id,
            course_id=course.id,
            task_id=task.id,
            question_id=second.id,
            answer="B",
            correct=True,
            client_attempt_id="second-question",
        )
    )
    planning_db.flush()

    assert pipeline.task_is_complete(planning_db, task, user.id) is True


def test_follow_up_task_lock_statement_uses_for_update() -> None:
    task = Task(id="task-lock", course_id="course-lock", chapter="lock", position=0)

    sql = str(
        pipeline._follow_up_task_lock_statement(task).compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )

    assert "tasks.id = 'task-lock'" in sql
    assert "tasks.course_id = 'course-lock'" in sql
    assert sql.rstrip().endswith("FOR UPDATE")


def test_follow_up_completion_rejects_mismatched_task_and_course_data(
    planning_db: Session,
) -> None:
    user = User(name="mismatched-progress-user")
    course = Course(user=user, name="目标课程", goal="验证归属")
    other_course = Course(user=user, name="其他课程", goal="验证归属")
    task = Task(course=course, chapter="目标任务", position=0)
    other_task = Task(course=course, chapter="其他任务", position=1)
    planning_db.add_all([user, course, other_course, task, other_task])
    planning_db.flush()
    target_question = Question(
        course_id=course.id, task=task, question="目标题", answer="A"
    )
    wrong_course_question = Question(
        course_id=other_course.id,
        task_id=task.id,
        question="课程归属错误",
        answer="B",
    )
    wrong_task_question = Question(
        course_id=course.id, task=other_task, question="任务归属错误", answer="C"
    )
    planning_db.add_all([target_question, wrong_course_question, wrong_task_question])
    planning_db.flush()
    planning_db.add(
        Submission(
            user_id=user.id,
            course_id=course.id,
            task_id=task.id,
            question_id=target_question.id,
            answer="A",
            correct=True,
        )
    )
    planning_db.flush()

    assert pipeline.task_is_complete(planning_db, task, user.id) is True

    planning_db.query(Submission).delete()
    planning_db.add(
        Submission(
            user_id=user.id,
            course_id=course.id,
            task_id=task.id,
            question_id=wrong_task_question.id,
            answer="C",
            correct=True,
        )
    )
    planning_db.flush()

    assert pipeline.task_is_complete(planning_db, task, user.id) is False

    planning_db.query(Submission).delete()
    planning_db.add(
        Submission(
            user_id=user.id,
            course_id=other_course.id,
            task_id=task.id,
            question_id=target_question.id,
            answer="A",
            correct=True,
        )
    )
    planning_db.flush()

    assert pipeline.task_is_complete(planning_db, task, user.id) is False


def test_follow_up_completion_counts_view_answer_only_for_current_user_progress(
    planning_db: Session,
) -> None:
    user = User(name="progress-owner")
    other_user = User(name="other-progress-user")
    course = Course(user=user, name="答题语义", goal="验证进度")
    task = Task(course=course, chapter="进度任务", position=0)
    planning_db.add_all([user, other_user, course, task])
    planning_db.flush()
    first = Question(course_id=course.id, task=task, question="查看答案题", answer="A")
    second = Question(course_id=course.id, task=task, question="普通题", answer="B")
    planning_db.add_all([first, second])
    planning_db.flush()
    planning_db.add_all(
        [
            Submission(
                user_id=user.id,
                course_id=course.id,
                task_id=task.id,
                question_id=first.id,
                answer="",
                correct=False,
                action="view_answer",
                counts_for_progress=True,
            ),
            Submission(
                user_id=user.id,
                course_id=course.id,
                task_id=task.id,
                question_id=second.id,
                answer="B",
                correct=True,
                counts_for_progress=False,
            ),
            Submission(
                user_id=other_user.id,
                course_id=course.id,
                task_id=task.id,
                question_id=second.id,
                answer="B",
                correct=True,
                counts_for_progress=True,
            ),
        ]
    )
    planning_db.flush()

    assert pipeline.task_is_complete(planning_db, task, user.id) is False

    planning_db.add(
        Submission(
            user_id=user.id,
            course_id=course.id,
            task_id=task.id,
            question_id=second.id,
            answer="B",
            correct=True,
            counts_for_progress=True,
        )
    )
    planning_db.flush()

    assert pipeline.task_is_complete(planning_db, task, user.id) is True


def test_follow_up_dedup_key_is_hashed_bounded_and_deterministic() -> None:
    long_point_key = "p" * 150

    first = pipeline.follow_up_dedup_key(
        course_id="c" * 36,
        point_key=long_point_key,
        task_id="t" * 36,
        next_round=999999,
    )
    repeated = pipeline.follow_up_dedup_key(
        course_id="c" * 36,
        point_key=long_point_key,
        task_id="t" * 36,
        next_round=999999,
    )
    changed = pipeline.follow_up_dedup_key(
        course_id="c" * 36,
        point_key=long_point_key,
        task_id="t" * 36,
        next_round=1000000,
    )

    assert first == repeated
    assert first != changed
    assert first.startswith("practice_planning:follow_up:")
    assert len(first) <= 200


@pytest.mark.parametrize("primary_count", [0, 2])
def test_follow_up_requires_exactly_one_primary_task_link(
    planning_db: Session, primary_count: int
) -> None:
    user = User(name=f"primary-link-{primary_count}")
    course = Course(user=user, name="主知识点绑定", goal="避免模糊续题")
    task = Task(course=course, chapter="绑定任务", position=0)
    points = [
        KnowledgePoint(
            course=course,
            algorithm_key=f"primary-{index}",
            name=f"主知识点{index}",
            proficiency=1,
        )
        for index in range(primary_count)
    ]
    planning_db.add_all([user, course, task, *points])
    planning_db.flush()
    question = Question(
        course_id=course.id,
        task=task,
        question="哪个是主知识点？",
        answer="A",
        knowledge_points=[point.name for point in points],
    )
    planning_db.add(question)
    planning_db.flush()
    planning_db.add_all(
        [
            QuestionKnowledgePoint(
                question_id=question.id,
                knowledge_point_id=point.id,
                is_primary=True,
            )
            for point in points
        ]
    )
    planning_db.add(
        Submission(
            user_id=user.id,
            course_id=course.id,
            task_id=task.id,
            question_id=question.id,
            answer="A",
            correct=True,
        )
    )
    planning_db.flush()

    assert pipeline.enqueue_follow_up_if_needed(planning_db, task, user.id) is None
    assert planning_db.query(AlgorithmJob).count() == 0


def test_follow_up_business_dedup_survives_completed_job(
    planning_db: Session,
) -> None:
    user = User(name="persistent-dedup-user")
    course = Course(user=user, name="持久去重", goal="避免旧任务重复续题")
    point = KnowledgePoint(
        course=course,
        algorithm_key="persistent-primary",
        name="持久去重知识点",
        proficiency=1,
    )
    task = Task(course=course, chapter="持久去重任务", position=0, round=7)
    planning_db.add_all([user, course, point, task])
    planning_db.flush()
    question = Question(
        course_id=course.id,
        task=task,
        question="去重题",
        answer="A",
        knowledge_points=[point.name],
    )
    planning_db.add(question)
    planning_db.flush()
    planning_db.add_all(
        [
            QuestionKnowledgePoint(
                question_id=question.id,
                knowledge_point_id=point.id,
                is_primary=True,
            ),
            Submission(
                user_id=user.id,
                course_id=course.id,
                task_id=task.id,
                question_id=question.id,
                answer="A",
                correct=True,
            ),
        ]
    )
    planning_db.flush()

    first = pipeline.enqueue_follow_up_if_needed(planning_db, task, user.id)
    assert first is not None
    first.status = "completed"
    first.active_dedup_key = None
    planning_db.flush()

    repeated = pipeline.enqueue_follow_up_if_needed(planning_db, task, user.id)

    assert repeated is not None
    assert repeated.id == first.id
    assert planning_db.query(AlgorithmJob).count() == 1

    first.status = "failed"
    planning_db.flush()

    replacement = pipeline.enqueue_follow_up_if_needed(planning_db, task, user.id)

    assert replacement is not None
    assert replacement.id != first.id
    assert planning_db.query(AlgorithmJob).count() == 2


def test_follow_up_primary_point_ignores_question_from_other_course(
    planning_db: Session,
) -> None:
    user = User(name="primary-course-owner")
    course = Course(user=user, name="主课程", goal="验证主知识点归属")
    other_course = Course(user=user, name="其他课程", goal="验证主知识点归属")
    point = KnowledgePoint(
        course=course,
        algorithm_key="course-primary",
        name="主课程知识点",
        proficiency=1,
    )
    task = Task(course=course, chapter="主课程任务", position=0)
    planning_db.add_all([user, course, other_course, point, task])
    planning_db.flush()
    legitimate = Question(
        course_id=course.id,
        task=task,
        question="合法主题",
        answer="A",
        knowledge_points=[point.name],
    )
    mismatched = Question(
        course_id=other_course.id,
        task_id=task.id,
        question="错误课程关联题",
        answer="B",
        knowledge_points=[point.name],
    )
    planning_db.add_all([legitimate, mismatched])
    planning_db.flush()
    planning_db.add_all(
        [
            QuestionKnowledgePoint(
                question_id=mismatched.id,
                knowledge_point_id=point.id,
                is_primary=True,
            ),
            Submission(
                user_id=user.id,
                course_id=course.id,
                task_id=task.id,
                question_id=legitimate.id,
                answer="A",
                correct=True,
            ),
        ]
    )
    planning_db.flush()

    assert pipeline.enqueue_follow_up_if_needed(planning_db, task, user.id) is None
    assert planning_db.query(AlgorithmJob).count() == 0


def test_fresh_schema_applies_daily_practice_defaults() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        user = User(name="schema-user")
        course = Course(user=user, name="每日练习", goal="验证新建表默认值")
        session.add(course)
        session.flush()
        task = Task(course=course, chapter="第一轮", position=0)
        session.add(task)
        session.flush()
        question = Question(
            course_id=course.id,
            task=task,
            question="1 + 1 = ?",
            answer="2",
        )
        session.add(question)
        session.flush()
        submission = Submission(
            user_id=user.id,
            course_id=course.id,
            task_id=task.id,
            question_id=question.id,
            answer="2",
            correct=True,
        )
        session.add(submission)
        session.flush()

        assert task.planned_for == date.today()
        assert task.round == 1
        assert submission.used_hint is False
        assert submission.action == "submit"

    schema = inspect(engine)
    task_columns = {column["name"]: column for column in schema.get_columns("tasks")}
    submission_columns = {
        column["name"]: column for column in schema.get_columns("submissions")
    }
    assert task_columns["planned_for"]["nullable"] is False
    assert task_columns["planned_for"]["default"] == "CURRENT_DATE"
    assert task_columns["round"]["nullable"] is False
    assert task_columns["round"]["default"] == "1"
    assert submission_columns["used_hint"]["nullable"] is False
    assert submission_columns["used_hint"]["default"].lower() in {"0", "false"}
    assert submission_columns["action"]["nullable"] is False
    assert submission_columns["action"]["default"] == "'submit'"
    assert any(
        index["name"] == "ix_tasks_course_planned_for"
        and index["column_names"] == ["course_id", "planned_for"]
        for index in schema.get_indexes("tasks")
    )
    engine.dispose()


def test_upgraded_schema_backfills_daily_practice_outcomes() -> None:
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE tasks ("
            "id VARCHAR(36) PRIMARY KEY, course_id VARCHAR(36) NOT NULL, "
            "chapter VARCHAR(200) NOT NULL, position INTEGER NOT NULL, "
            "created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
        )
        connection.exec_driver_sql(
            "INSERT INTO tasks VALUES "
            "('task-1', 'course-1', '历史任务', 0, "
            "'2026-07-19 23:45:00', '2026-07-19 23:45:00')"
        )
        connection.exec_driver_sql(
            "CREATE TABLE submissions ("
            "id VARCHAR(36) PRIMARY KEY, user_id VARCHAR(36) NOT NULL, "
            "course_id VARCHAR(36) NOT NULL, task_id VARCHAR(36), "
            "question_id VARCHAR(36) NOT NULL, answer TEXT NOT NULL, "
            "correct BOOLEAN NOT NULL, created_at DATETIME NOT NULL, "
            "updated_at DATETIME NOT NULL)"
        )
        connection.exec_driver_sql(
            "INSERT INTO submissions VALUES "
            "('submission-1', 'user-1', 'course-1', 'task-1', 'question-1', "
            "'2', 1, '2026-07-19 23:46:00', '2026-07-19 23:46:00')"
        )
        upgrade_local_sqlite_schema(connection)

        task_row = connection.exec_driver_sql(
            "SELECT planned_for, round FROM tasks WHERE id = 'task-1'"
        ).one()
        submission_row = connection.exec_driver_sql(
            "SELECT used_hint, action FROM submissions WHERE id = 'submission-1'"
        ).one()
        connection.exec_driver_sql(
            "UPDATE tasks SET planned_for = '2030-01-02' WHERE id = 'task-1'"
        )
        upgrade_local_sqlite_schema(connection)
        preserved_planned_for = connection.exec_driver_sql(
            "SELECT planned_for FROM tasks WHERE id = 'task-1'"
        ).scalar_one()
        connection.exec_driver_sql(
            "INSERT INTO tasks "
            "(id, course_id, chapter, position, created_at, updated_at) VALUES "
            "('task-2', 'course-1', '新任务', 1, "
            "'2026-08-11 08:00:00', '2026-08-11 08:00:00')"
        )
        direct_insert_planned_for = connection.exec_driver_sql(
            "SELECT planned_for FROM tasks WHERE id = 'task-2'"
        ).scalar_one()
        database_today = connection.exec_driver_sql("SELECT CURRENT_DATE").scalar_one()

    assert tuple(task_row) == ("2026-07-19", 1)
    assert tuple(submission_row) == (0, "submit")
    assert preserved_planned_for == "2030-01-02"
    assert direct_insert_planned_for == database_today

    schema = inspect(engine)
    task_columns = {column["name"]: column for column in schema.get_columns("tasks")}
    submission_columns = {
        column["name"]: column for column in schema.get_columns("submissions")
    }
    assert task_columns["planned_for"]["nullable"] is False
    assert task_columns["planned_for"]["default"] == "CURRENT_DATE"
    assert task_columns["round"]["nullable"] is False
    assert task_columns["round"]["default"] == "1"
    assert submission_columns["used_hint"]["nullable"] is False
    assert submission_columns["used_hint"]["default"] == "0"
    assert submission_columns["action"]["nullable"] is False
    assert submission_columns["action"]["default"] == "'submit'"
    assert any(
        index["name"] == "ix_tasks_course_planned_for"
        and index["column_names"] == ["course_id", "planned_for"]
        for index in schema.get_indexes("tasks")
    )
    engine.dispose()


@pytest.fixture
def planning_db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("start", "action", "correct", "used_hint", "expected"),
    [
        (1, "submit", True, False, 2),
        (3, "submit", True, False, 3),
        (1, "submit", True, True, 1),
        (1, "submit", False, False, 1),
        (2, "view_answer", False, False, 0),
        (2, "view_answer", True, False, 0),
    ],
)
def test_proficiency_outcomes(
    planning_db: Session,
    start: int,
    action: str,
    correct: bool,
    used_hint: bool,
    expected: int,
) -> None:
    seeded = _seed_planning_course(planning_db)
    point = seeded["point_limit"]
    course = seeded["course"]
    assert isinstance(point, KnowledgePoint)
    assert isinstance(course, Course)
    point.proficiency = start

    update_point_proficiency(
        planning_db,
        course.id,
        [point.name],
        action=action,
        correct=correct,
        used_hint=used_hint,
    )

    assert point.proficiency == expected


def test_proficiency_updates_each_unique_point_name_once(planning_db: Session) -> None:
    seeded = _seed_planning_course(planning_db)
    course = seeded["course"]
    point_limit = seeded["point_limit"]
    point_continuity = seeded["point_continuity"]
    assert isinstance(course, Course)
    assert isinstance(point_limit, KnowledgePoint)
    assert isinstance(point_continuity, KnowledgePoint)

    update_point_proficiency(
        planning_db,
        course.id,
        [point_limit.name, point_limit.name, point_continuity.name],
        action="submit",
        correct=True,
        used_hint=False,
    )

    assert point_limit.proficiency == 2
    assert point_continuity.proficiency == 1


def _seed_planning_course(db: Session) -> dict[str, object]:
    user = User(name="planning-user")
    course = Course(user=user, name="微积分", goal="掌握极限与连续")
    material = Material(
        course=course,
        original_name="calculus.md",
        content_type="text/markdown",
        size_bytes=128,
        storage_path="/tmp/calculus.md",
        checksum_sha256="a" * 64,
        processing_status="processed",
        slot=0,
    )
    point_limit = KnowledgePoint(
        course=course,
        algorithm_key="kp-limit",
        name="函数极限",
        description="函数值的趋近趋势",
        proficiency=1,
    )
    point_continuity = KnowledgePoint(
        course=course,
        algorithm_key="kp-continuity",
        name="函数连续性",
        description="极限值等于函数值",
        proficiency=0,
    )
    db.add_all([user, course, material, point_limit, point_continuity])
    db.flush()
    chunk_limit = SourceChunk(
        course_id=course.id,
        material=material,
        external_key="chunk-limit",
        position=0,
        content="函数极限描述自变量趋近时函数值的趋势。",
        page_start=1,
        page_end=1,
        heading_path=["函数极限"],
        char_count=22,
    )
    chunk_continuity = SourceChunk(
        course_id=course.id,
        material=material,
        external_key="chunk-continuity",
        position=1,
        content="连续要求函数极限值等于函数值。",
        page_start=2,
        page_end=2,
        heading_path=["函数连续性"],
        char_count=17,
    )
    db.add_all([chunk_limit, chunk_continuity])
    db.flush()
    db.add_all(
        [
            KnowledgePointChunk(
                knowledge_point_id=point_limit.id,
                chunk_id=chunk_limit.id,
                relevance=1.0,
            ),
            KnowledgePointChunk(
                knowledge_point_id=point_continuity.id,
                chunk_id=chunk_continuity.id,
                relevance=1.0,
            ),
        ]
    )
    db.flush()
    return {
        "user": user,
        "course": course,
        "point_limit": point_limit,
        "point_continuity": point_continuity,
        "chunk_limit": chunk_limit,
        "chunk_continuity": chunk_continuity,
    }


def _add_historical_question(
    db: Session,
    *,
    course: Course,
    point: KnowledgePoint,
    stem: str,
    primary: bool = True,
) -> Question:
    question = Question(course_id=course.id, question=stem, answer="答案")
    db.add(question)
    db.flush()
    db.add(
        QuestionKnowledgePoint(
            question_id=question.id,
            knowledge_point_id=point.id,
            is_primary=primary,
        )
    )
    db.flush()
    return question


def _planning_job(db: Session, *, course: Course, payload: dict) -> AlgorithmJob:
    job = AlgorithmJob(
        kind="practice_planning",
        course_id=course.id,
        status="running",
        input_payload=payload,
    )
    db.add(job)
    db.flush()
    return job


def _question_output(
    *, key: str, point_key: str, chunk_key: str, question: str, invalid_point: bool = False
) -> QuestionOutput:
    if key.endswith("3"):
        return QuestionOutput(
            key=key,
            type="fill",
            question=question,
            answer="函数极限",
            explanation="由资料可知答案是函数极限。",
            knowledge_point_keys=["missing-point" if invalid_point else point_key],
            source_chunk_keys=[chunk_key],
        )
    answer = "A" if key.endswith("1") else "B"
    return QuestionOutput(
        key=key,
        type="choice",
        question=question,
        options=[
            QuestionOptionOutput(key="A", text="趋近趋势", correct=answer == "A"),
            QuestionOptionOutput(key="B", text="函数取值", correct=answer == "B"),
            QuestionOptionOutput(key="C", text="定义域颜色", correct=False),
            QuestionOptionOutput(key="D", text="书写次序", correct=False),
        ],
        answer=answer,
        explanation="该题由课程资料直接推出。",
        knowledge_point_keys=["missing-point" if invalid_point else point_key],
        source_chunk_keys=[chunk_key],
    )


def _planning_result(
    *,
    task_key: str,
    point_key: str = "kp-limit",
    chunk_key: str = "chunk-limit",
    planned_for: date = date(2026, 8, 12),
    round_number: int = 1,
    invalid_second_question: bool = False,
) -> PracticePlanResult:
    questions = [
        _question_output(
            key=f"{task_key}-q1",
            point_key=point_key,
            chunk_key=chunk_key,
            question="函数极限首先关注什么？",
        ),
        _question_output(
            key=f"{task_key}-q2",
            point_key=point_key,
            chunk_key=chunk_key,
            question="函数极限描述哪类过程？",
            invalid_point=invalid_second_question,
        ),
        _question_output(
            key=f"{task_key}-q3",
            point_key=point_key,
            chunk_key=chunk_key,
            question="描述趋近趋势的概念是____。",
        ),
    ]
    return PracticePlanResult(
        stages=[
            PlanStageOutput(
                key=f"{task_key}-stage",
                order=1,
                title="函数极限",
                knowledge_point_keys=[point_key],
                estimated_minutes=10,
                target_question_count=3,
            )
        ],
        tasks=[
            PracticeTaskOutput(
                key=task_key,
                stage_key=f"{task_key}-stage",
                order=1,
                title="函数极限",
                knowledge_point_keys=[point_key],
                source_chunk_keys=[chunk_key],
                estimated_minutes=10,
                target_question_count=3,
                planned_for=planned_for,
                round=round_number,
                questions=questions,
            )
        ],
    )


def _combine_planning_results(
    first: PracticePlanResult, second: PracticePlanResult
) -> PracticePlanResult:
    return PracticePlanResult(
        stages=[*first.stages, *second.stages],
        tasks=[*first.tasks, *second.tasks],
    )


def _run_planning_job_with_result(
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    *,
    course: Course,
    payload: dict,
    result: PracticePlanResult,
) -> AlgorithmJob:
    job = AlgorithmJob(
        kind="practice_planning",
        course_id=course.id,
        status="pending",
        input_payload=payload,
    )
    db.add(job)
    db.commit()

    class ResultPlanner:
        def generate(self, **_: object) -> PracticePlanResult:
            return result

    monkeypatch.setattr(pipeline.registry, "practice_planner", ResultPlanner())
    monkeypatch.setattr(
        pipeline,
        "job_lease_heartbeat",
        lambda *_args, **_kwargs: nullcontext(),
    )
    completed = pipeline.run_one_planning_job(db)
    assert completed is not None
    return completed


def test_initial_planning_context_uses_today_round_one_and_capped_primary_stems(
    planning_db: Session,
) -> None:
    seeded = _seed_planning_course(planning_db)
    course = seeded["course"]
    point_limit = seeded["point_limit"]
    point_continuity = seeded["point_continuity"]
    assert isinstance(course, Course)
    assert isinstance(point_limit, KnowledgePoint)
    assert isinstance(point_continuity, KnowledgePoint)
    for index in range(22):
        _add_historical_question(
            planning_db,
            course=course,
            point=point_limit,
            stem=f"极限历史题干 {index:02d}",
        )
    _add_historical_question(
        planning_db,
        course=course,
        point=point_continuity,
        stem="连续性历史题干",
    )
    _add_historical_question(
        planning_db,
        course=course,
        point=point_limit,
        stem="非主知识点关联题干",
        primary=False,
    )
    job = _planning_job(planning_db, course=course, payload={"mode": "initial"})

    _, points, _, _, context = build_planning_input(planning_db, job)

    assert {point.key for point in points} == {"kp-limit", "kp-continuity"}
    assert context.mode == "initial"
    assert context.target_knowledge_point_keys == ["kp-limit", "kp-continuity"]
    assert context.planned_start == date.today()
    assert context.rounds == {"kp-limit": 1, "kp-continuity": 1}
    assert len(context.previous_stems["kp-limit"]) == 20
    assert "非主知识点关联题干" not in context.previous_stems["kp-limit"]
    assert context.previous_stems["kp-continuity"] == ["连续性历史题干"]


def test_follow_up_planning_context_keeps_requested_point_and_advances_round(
    planning_db: Session,
) -> None:
    seeded = _seed_planning_course(planning_db)
    course = seeded["course"]
    assert isinstance(course, Course)
    previous = Task(
        course=course,
        chapter="函数极限第 3 轮",
        position=0,
        round=3,
        planned_for=date(2026, 8, 11),
    )
    planning_db.add(previous)
    planning_db.flush()
    job = _planning_job(
        planning_db,
        course=course,
        payload={
            "mode": "follow_up",
            "knowledgePointKeys": ["kp-limit"],
            "plannedFor": "2026-08-12",
            "previousTaskId": previous.id,
        },
    )

    _, points, chunks, learner_state, context = build_planning_input(planning_db, job)

    assert [point.key for point in points] == ["kp-limit"]
    assert [chunk.key for chunk in chunks] == ["chunk-limit"]
    assert learner_state.proficiencies == {"kp-limit": 1}
    assert context.mode == "follow_up"
    assert context.target_knowledge_point_keys == ["kp-limit"]
    assert context.planned_start == date(2026, 8, 12)
    assert context.rounds == {"kp-limit": 4}


def test_planning_context_rejects_unknown_payload_fields_and_cross_course_references(
    planning_db: Session,
) -> None:
    seeded = _seed_planning_course(planning_db)
    course = seeded["course"]
    user = seeded["user"]
    assert isinstance(course, Course)
    assert isinstance(user, User)
    other_course = Course(user=user, name="线性代数", goal="掌握矩阵")
    other_point = KnowledgePoint(
        course=other_course,
        algorithm_key="kp-matrix",
        name="矩阵",
        description="矩阵基础",
    )
    other_task = Task(course=other_course, chapter="矩阵", position=0, round=6)
    planning_db.add_all([other_course, other_point, other_task])
    planning_db.flush()

    unknown_field_job = _planning_job(
        planning_db,
        course=course,
        payload={"mode": "initial", "extractionJobId": "not-an-accepted-field"},
    )
    with pytest.raises(pipeline.JobInputError, match="字段"):
        build_planning_input(planning_db, unknown_field_job)

    cross_point_job = _planning_job(
        planning_db,
        course=course,
        payload={
            "mode": "follow_up",
            "knowledgePointKeys": [other_point.algorithm_key],
            "plannedFor": "2026-08-12",
            "previousTaskId": other_task.id,
        },
    )
    with pytest.raises(pipeline.JobInputError, match="知识点"):
        build_planning_input(planning_db, cross_point_job)

    own_point_cross_task_job = _planning_job(
        planning_db,
        course=course,
        payload={
            "mode": "follow_up",
            "knowledgePointKeys": ["kp-limit"],
            "plannedFor": "2026-08-12",
            "previousTaskId": other_task.id,
        },
    )
    with pytest.raises(pipeline.JobInputError, match="上一任务"):
        build_planning_input(planning_db, own_point_cross_task_job)


def test_initial_planning_persistence_archives_only_unstarted_generated_tasks(
    planning_db: Session,
) -> None:
    seeded = _seed_planning_course(planning_db)
    course = seeded["course"]
    user = seeded["user"]
    assert isinstance(course, Course)
    assert isinstance(user, User)
    previous_job = AlgorithmJob(kind="practice_planning", course_id=course.id, input_payload={})
    planning_db.add(previous_job)
    planning_db.flush()
    unstarted = Task(
        course=course,
        chapter="待替换任务",
        position=0,
        status="pending",
        algorithm_key="old-unstarted",
        source_job_id=previous_job.id,
    )
    completed = Task(
        course=course,
        chapter="已完成任务",
        position=1,
        status="completed",
        algorithm_key="old-completed",
        source_job_id=previous_job.id,
    )
    manual = Task(course=course, chapter="人工任务", position=2, status="pending")
    planning_db.add_all([unstarted, completed, manual])
    planning_db.flush()
    unstarted_question = _add_historical_question(
        planning_db,
        course=course,
        point=seeded["point_limit"],
        stem="待替换旧题",
    )
    unstarted_question.task_id = unstarted.id
    completed_question = _add_historical_question(
        planning_db,
        course=course,
        point=seeded["point_limit"],
        stem="已完成旧题",
    )
    completed_question.task_id = completed.id
    submission = Submission(
        user_id=user.id,
        course_id=course.id,
        task_id=completed.id,
        question_id=completed_question.id,
        answer="答案",
        correct=True,
    )
    planning_db.add(submission)
    planning_db.flush()
    current_job = _planning_job(planning_db, course=course, payload={"mode": "initial"})

    persist_planning_result(
        planning_db,
        job=current_job,
        result=_planning_result(task_key="new-initial", round_number=1),
    )

    planning_db.refresh(unstarted)
    planning_db.refresh(completed)
    planning_db.refresh(manual)
    planning_db.refresh(submission)
    new_task = planning_db.query(Task).filter(Task.source_job_id == current_job.id).one()
    assert unstarted.status == "archived"
    assert completed.status == "completed"
    assert manual.status == "pending"
    assert submission.task_id == completed.id
    assert submission.question_id == completed_question.id
    assert completed_question.task_id == completed.id
    assert unstarted_question.task_id == unstarted.id
    assert new_task.planned_for == date(2026, 8, 12)
    assert new_task.round == 1
    assert len(new_task.questions) == 3
    assert [question.position for question in new_task.questions] == [0, 1, 2]


def test_follow_up_planning_persistence_only_appends_one_task(
    planning_db: Session,
) -> None:
    seeded = _seed_planning_course(planning_db)
    course = seeded["course"]
    assert isinstance(course, Course)
    existing = Task(
        course=course,
        chapter="既有任务",
        position=0,
        status="pending",
        algorithm_key="existing-task",
    )
    planning_db.add(existing)
    planning_db.flush()
    existing_question = _add_historical_question(
        planning_db,
        course=course,
        point=seeded["point_continuity"],
        stem="不相关旧题",
    )
    existing_question.task_id = existing.id
    planning_db.flush()
    original_position = existing.position
    job = _planning_job(
        planning_db,
        course=course,
        payload={
            "mode": "follow_up",
            "knowledgePointKeys": ["kp-limit"],
            "plannedFor": "2026-08-13",
            "previousTaskId": existing.id,
        },
    )

    persist_planning_result(
        planning_db,
        job=job,
        result=_planning_result(
            task_key="follow-up-round-2",
            planned_for=date(2026, 8, 13),
            round_number=2,
        ),
    )

    planning_db.refresh(existing)
    planning_db.refresh(existing_question)
    appended = planning_db.query(Task).filter(Task.source_job_id == job.id).one()
    assert existing.status == "pending"
    assert existing.position == original_position
    assert existing_question.task_id == existing.id
    assert appended.id != existing.id
    assert appended.planned_for == date(2026, 8, 13)
    assert appended.round == 2
    assert len(appended.questions) == 3


def test_planning_persistence_rolls_back_entire_three_question_batch_on_failure(
    planning_db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed_planning_course(planning_db)
    course = seeded["course"]
    assert isinstance(course, Course)
    baseline = Task(course=course, chapter="基线任务", position=0, status="pending")
    planning_db.add(baseline)
    planning_db.commit()
    job = AlgorithmJob(
        kind="practice_planning",
        course_id=course.id,
        status="pending",
        input_payload={"mode": "initial"},
    )
    planning_db.add(job)
    planning_db.commit()

    class InvalidBatchPlanner:
        def generate(self, **_: object) -> PracticePlanResult:
            return _planning_result(
                task_key="invalid-batch",
                invalid_second_question=True,
            )

    monkeypatch.setattr(pipeline.registry, "practice_planner", InvalidBatchPlanner())
    monkeypatch.setattr(
        pipeline,
        "job_lease_heartbeat",
        lambda *_args, **_kwargs: nullcontext(),
    )

    failed = pipeline.run_one_planning_job(planning_db)

    assert failed is not None
    assert failed.id == job.id
    assert failed.status == "failed"
    assert planning_db.query(Task).filter(Task.source_job_id == job.id).count() == 0
    assert planning_db.query(Question).filter(Question.source_job_id == job.id).count() == 0
    planning_db.refresh(baseline)
    assert baseline.status == "pending"


def test_planning_persistence_rejects_duplicate_question_keys_across_tasks_atomically(
    planning_db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed_planning_course(planning_db)
    course = seeded["course"]
    assert isinstance(course, Course)
    planning_db.commit()
    first = _planning_result(task_key="first-task")
    second = _planning_result(
        task_key="second-task",
        point_key="kp-continuity",
        chunk_key="chunk-continuity",
    )
    duplicate_key = first.tasks[0].questions[0].key
    second_task = second.tasks[0].model_copy(
        update={
            "questions": [
                second.tasks[0].questions[0].model_copy(update={"key": duplicate_key}),
                *second.tasks[0].questions[1:],
            ]
        }
    )
    duplicate_result = PracticePlanResult(
        stages=[*first.stages, *second.stages],
        tasks=[first.tasks[0], second_task],
    )

    failed = _run_planning_job_with_result(
        planning_db,
        monkeypatch,
        course=course,
        payload={"mode": "initial"},
        result=duplicate_result,
    )

    assert failed.status == "failed"
    assert failed.error_code == 7007
    assert planning_db.query(Task).filter(Task.source_job_id == failed.id).count() == 0
    assert planning_db.query(Question).filter(Question.source_job_id == failed.id).count() == 0


@pytest.mark.parametrize(
    "mismatch",
    ["extra_task", "wrong_point", "wrong_stage_point", "wrong_date", "wrong_round"],
)
def test_follow_up_persistence_rejects_result_that_does_not_match_job_context(
    planning_db: Session,
    monkeypatch: pytest.MonkeyPatch,
    mismatch: str,
) -> None:
    seeded = _seed_planning_course(planning_db)
    course = seeded["course"]
    assert isinstance(course, Course)
    previous = Task(
        course=course,
        chapter="函数极限第 3 轮",
        position=0,
        status="completed",
        round=3,
        planned_for=date(2026, 8, 11),
    )
    planning_db.add(previous)
    planning_db.commit()
    result = _planning_result(
        task_key="follow-up-round-4",
        planned_for=date(2026, 8, 12),
        round_number=4,
    )
    if mismatch == "extra_task":
        result = _combine_planning_results(
            result,
            _planning_result(
                task_key="unexpected-extra-task",
                point_key="kp-continuity",
                chunk_key="chunk-continuity",
                planned_for=date(2026, 8, 12),
                round_number=4,
            ),
        )
    elif mismatch == "wrong_point":
        result = _planning_result(
            task_key="wrong-local-point",
            point_key="kp-continuity",
            chunk_key="chunk-continuity",
            planned_for=date(2026, 8, 12),
            round_number=4,
        )
    elif mismatch == "wrong_stage_point":
        result = PracticePlanResult(
            stages=[
                result.stages[0].model_copy(
                    update={"knowledge_point_keys": ["kp-continuity"]}
                )
            ],
            tasks=result.tasks,
        )
    elif mismatch == "wrong_date":
        result = PracticePlanResult(
            stages=result.stages,
            tasks=[
                result.tasks[0].model_copy(update={"planned_for": date(2026, 8, 13)})
            ],
        )
    elif mismatch == "wrong_round":
        result = PracticePlanResult(
            stages=result.stages,
            tasks=[result.tasks[0].model_copy(update={"round": 3})],
        )

    failed = _run_planning_job_with_result(
        planning_db,
        monkeypatch,
        course=course,
        payload={
            "mode": "follow_up",
            "knowledgePointKeys": ["kp-limit"],
            "plannedFor": "2026-08-12",
            "previousTaskId": previous.id,
        },
        result=result,
    )

    assert failed.status == "failed"
    assert failed.error_code == 7007
    assert planning_db.query(Task).filter(Task.source_job_id == failed.id).count() == 0
    assert planning_db.query(Question).filter(Question.source_job_id == failed.id).count() == 0
    planning_db.refresh(previous)
    assert previous.status == "completed"
