import pytest

from app.application.practice.dto import SubmitAnswerCommand
from app.application.practice.errors import PracticeQuestionNotFound
from app.application.practice.services import PracticeApplicationService
from app.domain.practice.entities import QuestionKind, QuestionOption
from app.ports.repositories import QuestionState, SubmissionResult
from tests.application.practice.fakes import InMemoryPracticeRepository, InMemoryUnitOfWork


def question() -> QuestionState:
    return QuestionState(
        id="question-1",
        course_id="course-1",
        task_id="task-1",
        parent_question_id=None,
        kind=QuestionKind.CHOICE,
        answer="A",
        options=(
            QuestionOption("A", "正确选项", True),
            QuestionOption("B", "错误选项 B", False),
            QuestionOption("C", "错误选项 C", False),
            QuestionOption("D", "错误选项 D", False),
        ),
        hint="先回忆定义。",
        explanation="A 对应定义。",
        knowledge_points=("函数极限",),
        active=True,
    )


def command(**overrides: object) -> SubmitAnswerCommand:
    values: dict[str, object] = {
        "user_id": "user-1",
        "course_id": "course-1",
        "task_id": "task-1",
        "question_id": "question-1",
        "answer": "A",
        "action": "submit",
        "used_hint": False,
        "client_attempt_id": "attempt-1",
    }
    values.update(overrides)
    return SubmitAnswerCommand(**values)


def service() -> tuple[PracticeApplicationService, InMemoryPracticeRepository, InMemoryUnitOfWork]:
    repository = InMemoryPracticeRepository(question())
    unit_of_work = InMemoryUnitOfWork(repository)
    return PracticeApplicationService(lambda: unit_of_work), repository, unit_of_work


def test_view_answer_forces_incorrect_and_resets_proficiency() -> None:
    target, repository, unit_of_work = service()
    repository.proficiency["函数极限"] = 2

    result = target.submit_answer(command(action="view_answer", answer=""))

    assert result.correct is False
    assert repository.proficiency["函数极限"] == 0
    assert repository.wrong_question_ids == {"question-1"}
    assert unit_of_work.commits == 1


def test_correct_answer_without_hint_increments_proficiency_once() -> None:
    target, repository, unit_of_work = service()

    result = target.submit_answer(command())

    assert result.correct is True
    assert result.counts_for_progress is True
    assert repository.scheduled_follow_ups == [("user-1", "task-1")]
    assert result.follow_up_scheduled is True
    assert repository.proficiency["函数极限"] == 2
    assert unit_of_work.commits == 1


def test_correct_answer_with_hint_does_not_increment_proficiency() -> None:
    target, repository, _ = service()

    result = target.submit_answer(command(used_hint=True))

    assert result.correct is True
    assert repository.proficiency["函数极限"] == 1


def test_replayed_attempt_returns_existing_result_without_new_write() -> None:
    target, repository, unit_of_work = service()
    existing = SubmissionResult(
        submission_id="submission-existing",
        correct=True,
        counts_for_progress=True,
        action="submit",
        used_hint=False,
    )
    repository.seed_submission("user-1", "question-1", "attempt-1", existing)

    result = target.submit_answer(command())

    assert result.correct is True
    assert repository.saved_drafts == []
    assert repository.proficiency["函数极限"] == 1
    assert unit_of_work.commits == 0


def test_mismatched_course_is_rejected_without_commit() -> None:
    target, _, unit_of_work = service()

    with pytest.raises(PracticeQuestionNotFound):
        target.submit_answer(command(course_id="course-other"))

    assert unit_of_work.commits == 0
    assert unit_of_work.rollbacks == 1
