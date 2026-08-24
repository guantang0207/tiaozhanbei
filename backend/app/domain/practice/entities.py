from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.domain.practice.errors import InvalidPracticeSet


def _require_text(value: str, field: str) -> None:
    if not value.strip():
        raise InvalidPracticeSet(f"{field}不能为空")


class QuestionKind(StrEnum):
    CHOICE = "choice"
    FILL = "fill"


@dataclass(frozen=True, slots=True)
class QuestionOption:
    key: str
    text: str
    is_correct: bool

    def __post_init__(self) -> None:
        _require_text(self.key, "选项键")
        _require_text(self.text, "选项文本")


@dataclass(frozen=True, slots=True)
class PracticeQuestion:
    key: str
    kind: QuestionKind
    stem: str
    options: tuple[QuestionOption, ...]
    answer: str
    hint: str
    explanation: str
    difficulty: int = 1
    knowledge_point_keys: tuple[str, ...] = ()
    source_chunk_keys: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for value, field in (
            (self.key, "题目键"),
            (self.stem, "题干"),
            (self.answer, "答案"),
            (self.hint, "提示"),
            (self.explanation, "解析"),
        ):
            _require_text(value, field)
        if not 1 <= self.difficulty <= 5:
            raise InvalidPracticeSet("题目难度必须在 1 到 5 之间")
        if self.kind is QuestionKind.FILL:
            if self.options:
                raise InvalidPracticeSet("填空题不能包含选项")
            return
        if len(self.options) != 4:
            raise InvalidPracticeSet("选择题必须包含四个选项")
        option_keys = [option.key for option in self.options]
        option_texts = [option.text for option in self.options]
        if len(set(option_keys)) != len(option_keys):
            raise InvalidPracticeSet("选项键必须唯一")
        if len(set(option_texts)) != len(option_texts):
            raise InvalidPracticeSet("选项文本必须唯一")
        correct_keys = [option.key for option in self.options if option.is_correct]
        if len(correct_keys) != 1:
            raise InvalidPracticeSet("选择题必须且只能有一个正确选项")
        if correct_keys[0] != self.answer:
            raise InvalidPracticeSet("选择题答案必须匹配正确选项")


@dataclass(frozen=True, slots=True)
class PracticeSet:
    knowledge_point_id: str
    planned_for: date
    round: int
    questions: tuple[PracticeQuestion, ...]

    @classmethod
    def create(
        cls,
        knowledge_point_id: str,
        planned_for: date,
        round: int,
        questions: tuple[PracticeQuestion, ...],
    ) -> PracticeSet:
        _require_text(knowledge_point_id, "知识点标识")
        if round < 1:
            raise InvalidPracticeSet("练习轮次必须大于等于 1")
        if len(questions) != 3:
            raise InvalidPracticeSet("每轮练习必须包含三道题")
        choice_count = sum(question.kind is QuestionKind.CHOICE for question in questions)
        fill_count = sum(question.kind is QuestionKind.FILL for question in questions)
        if choice_count != 2 or fill_count != 1:
            raise InvalidPracticeSet("每轮练习必须包含两道选择题和一道填空题")
        if len({question.key for question in questions}) != len(questions):
            raise InvalidPracticeSet("每轮练习的题目键必须唯一")
        normalized_stems = {question.stem.strip().casefold() for question in questions}
        if len(normalized_stems) != len(questions):
            raise InvalidPracticeSet("每轮练习的题干必须唯一")
        return cls(knowledge_point_id, planned_for, round, questions)


@dataclass(frozen=True, slots=True)
class PracticePlan:
    practice_sets: tuple[PracticeSet, ...]
