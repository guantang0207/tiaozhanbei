from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


PracticeAction = Literal["submit", "view_answer"]


@dataclass(frozen=True, slots=True)
class SubmitAnswerCommand:
    user_id: str
    course_id: str
    task_id: str
    question_id: str
    answer: str
    action: PracticeAction
    used_hint: bool
    client_attempt_id: str


@dataclass(frozen=True, slots=True)
class SubmitAnswerResult:
    submission_id: str
    correct: bool
    counts_for_progress: bool
    correct_answer: str
    explanation: str
    follow_up_scheduled: bool = False


@dataclass(frozen=True, slots=True)
class GetHintQuery:
    user_id: str
    course_id: str
    task_id: str
    question_id: str


@dataclass(frozen=True, slots=True)
class HintResult:
    hint: str
