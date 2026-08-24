from __future__ import annotations

from collections.abc import Callable

from app.application.practice.dto import (
    GetHintQuery,
    HintResult,
    SubmitAnswerCommand,
    SubmitAnswerResult,
)
from app.application.practice.errors import InvalidPracticeAction, PracticeQuestionNotFound
from app.domain.practice.entities import QuestionKind
from app.ports.repositories import QuestionState, SubmissionDraft, SubmissionResult, UnitOfWork


def _is_correct(question: QuestionState, answer: str) -> bool:
    if question.kind is QuestionKind.FILL:
        return answer.strip().casefold() == question.answer.strip().casefold()
    if not question.options:
        return answer.strip().casefold() == question.answer.strip().casefold()
    return any(
        option.key == answer and option.is_correct
        for option in question.options
    )


def _result(
    question: QuestionState,
    submission: SubmissionResult,
    *,
    follow_up_scheduled: bool = False,
) -> SubmitAnswerResult:
    return SubmitAnswerResult(
        submission_id=submission.submission_id,
        correct=submission.correct,
        counts_for_progress=submission.counts_for_progress,
        correct_answer=question.answer,
        explanation=question.explanation,
        follow_up_scheduled=follow_up_scheduled,
    )


class PracticeApplicationService:
    def __init__(self, unit_of_work_factory: Callable[[], UnitOfWork]) -> None:
        self._unit_of_work_factory = unit_of_work_factory

    def submit_answer(self, command: SubmitAnswerCommand) -> SubmitAnswerResult:
        if command.action == "submit" and not command.answer.strip():
            raise InvalidPracticeAction("请先提交答案")
        with self._unit_of_work_factory() as unit_of_work:
            question = unit_of_work.practice.get_question_for_user(
                command.user_id, command.question_id
            )
            if (
                question is None
                or not question.active
                or question.course_id != command.course_id
                or question.task_id != command.task_id
            ):
                raise PracticeQuestionNotFound()
            replay = unit_of_work.practice.get_submission_by_key(
                command.user_id,
                command.question_id,
                command.client_attempt_id,
            )
            if replay is not None:
                return _result(question, replay)

            if not unit_of_work.practice.lock_task(command.user_id, command.task_id):
                raise PracticeQuestionNotFound()

            correct = (
                False
                if command.action == "view_answer"
                else _is_correct(question, command.answer)
            )
            counts_for_progress = not unit_of_work.practice.has_progress_submission(
                command.user_id,
                command.task_id,
                question.root_question_id,
            )
            submission = unit_of_work.practice.save_submission(
                SubmissionDraft(
                    user_id=command.user_id,
                    course_id=command.course_id,
                    task_id=command.task_id,
                    question_id=command.question_id,
                    answer=command.answer,
                    correct=correct,
                    counts_for_progress=counts_for_progress,
                    action=command.action,
                    used_hint=command.used_hint,
                    client_attempt_id=command.client_attempt_id,
                )
            )
            if counts_for_progress:
                for point_name in dict.fromkeys(question.knowledge_points):
                    current = unit_of_work.practice.get_proficiency(
                        command.course_id, point_name
                    )
                    if command.action == "view_answer":
                        updated = 0
                    elif correct and not command.used_hint:
                        updated = min(3, current + 1)
                    else:
                        updated = current
                    if updated != current:
                        unit_of_work.practice.set_proficiency(
                            command.course_id, point_name, updated
                        )
            unit_of_work.practice.update_wrong_answer(
                user_id=command.user_id,
                course_id=command.course_id,
                question_id=command.question_id,
                answer=command.answer,
                correct=correct,
            )
            follow_up_scheduled = unit_of_work.practice.schedule_follow_up(
                command.user_id, command.task_id
            )
            unit_of_work.commit()
            return _result(
                question,
                submission,
                follow_up_scheduled=follow_up_scheduled,
            )

    def get_hint(self, query: GetHintQuery) -> HintResult:
        with self._unit_of_work_factory() as unit_of_work:
            question = unit_of_work.practice.get_question_for_user(
                query.user_id, query.question_id
            )
            if (
                question is None
                or not question.active
                or question.course_id != query.course_id
                or question.task_id != query.task_id
            ):
                raise PracticeQuestionNotFound()
            if not question.hint.strip():
                raise InvalidPracticeAction("题目暂无提示")
            return HintResult(hint=question.hint)
