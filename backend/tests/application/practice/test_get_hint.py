from app.application.practice.dto import GetHintQuery
from app.application.practice.services import PracticeApplicationService
from tests.application.practice.fakes import InMemoryPracticeRepository, InMemoryUnitOfWork
from tests.application.practice.test_submit_answer import question


def test_get_hint_returns_authorized_question_hint_without_write() -> None:
    repository = InMemoryPracticeRepository(question())
    unit_of_work = InMemoryUnitOfWork(repository)
    service = PracticeApplicationService(lambda: unit_of_work)

    result = service.get_hint(
        GetHintQuery(
            user_id="user-1",
            course_id="course-1",
            task_id="task-1",
            question_id="question-1",
        )
    )

    assert result.hint == "先回忆定义。"
    assert unit_of_work.commits == 0
