from dataclasses import FrozenInstanceError
from datetime import date

import pytest

from app.domain.practice.entities import (
    PracticeQuestion,
    PracticeSet,
    QuestionKind,
    QuestionOption,
)
from app.domain.practice.errors import InvalidPracticeSet


def choice(key: str, stem: str, answer: str) -> PracticeQuestion:
    return PracticeQuestion(
        key=key,
        kind=QuestionKind.CHOICE,
        stem=stem,
        options=tuple(
            QuestionOption(option_key, f"选项 {option_key}", option_key == answer)
            for option_key in ("A", "B", "C", "D")
        ),
        answer=answer,
        hint="提示",
        explanation="解析",
    )


def fill(key: str, stem: str) -> PracticeQuestion:
    return PracticeQuestion(
        key=key,
        kind=QuestionKind.FILL,
        stem=stem,
        options=(),
        answer="函数极限",
        hint="提示",
        explanation="解析",
    )


def test_practice_set_requires_two_choices_and_one_fill() -> None:
    questions = (
        choice("q1", "题目一", "A"),
        choice("q2", "题目二", "B"),
        fill("q3", "题目三"),
    )

    result = PracticeSet.create("kp-1", date(2026, 8, 16), 1, questions)

    assert result.questions == questions
    assert result.knowledge_point_id == "kp-1"


def test_practice_set_rejects_wrong_question_mix() -> None:
    questions = (
        fill("q1", "题目一"),
        fill("q2", "题目二"),
        fill("q3", "题目三"),
    )

    with pytest.raises(InvalidPracticeSet, match="两道选择题和一道填空题"):
        PracticeSet.create("kp-1", date(2026, 8, 16), 1, questions)


def test_choice_question_requires_four_unique_options_and_one_correct_answer() -> None:
    duplicated = (
        QuestionOption("A", "相同选项", True),
        QuestionOption("B", "相同选项", False),
        QuestionOption("C", "选项 C", False),
        QuestionOption("D", "选项 D", False),
    )

    with pytest.raises(InvalidPracticeSet, match="选项文本必须唯一"):
        PracticeQuestion(
            key="q1",
            kind=QuestionKind.CHOICE,
            stem="题目",
            options=duplicated,
            answer="A",
            hint="提示",
            explanation="解析",
        )


def test_domain_entities_are_immutable() -> None:
    question = fill("q1", "题目一")

    with pytest.raises(FrozenInstanceError):
        question.stem = "被修改"  # type: ignore[misc]
