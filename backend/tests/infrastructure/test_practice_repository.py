from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.domain.practice.entities import QuestionKind
from app.infrastructure.persistence.sqlalchemy_practice_repository import (
    SqlAlchemyPracticeRepository,
    SqlAlchemyUnitOfWork,
)
from app.models import Course, KnowledgePoint, Question, Submission, Task, User, WrongAnswer
from app.ports.repositories import SubmissionDraft


def seed(session: Session) -> tuple[User, Course, Task, Question]:
    user = User(name="测试用户", email="repository@example.com")
    course = Course(user=user, name="高等数学", goal="掌握函数极限")
    point = KnowledgePoint(course=course, name="函数极限", proficiency=1)
    task = Task(course=course, chapter="函数极限", position=0, status="pending")
    session.add_all([user, course, point, task])
    session.flush()
    question = Question(
        course_id=course.id,
        task=task,
        type="choice",
        question="函数极限关注什么？",
        options=[
            {"key": "A", "text": "趋近趋势", "correct": True},
            {"key": "B", "text": "函数名称", "correct": False},
            {"key": "C", "text": "图像颜色", "correct": False},
            {"key": "D", "text": "书写顺序", "correct": False},
        ],
        answer="A",
        hint="回忆趋近过程。",
        explanation="答案是趋近趋势。",
        knowledge_points=["函数极限"],
        position=0,
    )
    session.add(question)
    session.flush()
    return user, course, task, question


def test_sqlalchemy_repository_maps_question_and_persists_attempt_state() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        user, course, task, question = seed(session)
        repository = SqlAlchemyPracticeRepository(session)

        state = repository.get_question_for_user(user.id, question.id)

        assert state is not None
        assert state.kind is QuestionKind.CHOICE
        assert state.options[0].is_correct is True
        assert state.active is True
        submission = repository.save_submission(
            SubmissionDraft(
                user_id=user.id,
                course_id=course.id,
                task_id=task.id,
                question_id=question.id,
                answer="B",
                correct=False,
                counts_for_progress=True,
                action="submit",
                used_hint=False,
                client_attempt_id="attempt-1",
            )
        )
        repository.set_proficiency(course.id, "函数极限", 0)
        repository.update_wrong_answer(
            user_id=user.id,
            course_id=course.id,
            question_id=question.id,
            answer="B",
            correct=False,
        )
        session.commit()

        assert submission.correct is False
        assert repository.has_progress_submission(user.id, task.id, question.id) is True
        assert repository.get_proficiency(course.id, "函数极限") == 0
        assert session.scalar(select(func.count(Submission.id))) == 1
        assert session.scalar(select(func.count(WrongAnswer.id))) == 1
    engine.dispose()


def test_sqlalchemy_unit_of_work_rolls_back_failed_use_case() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        unit_of_work = SqlAlchemyUnitOfWork(session)
        try:
            with unit_of_work:
                seed(session)
                raise RuntimeError("stop")
        except RuntimeError:
            pass

        assert session.scalar(select(func.count(User.id))) == 0
    engine.dispose()
