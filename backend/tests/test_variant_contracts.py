from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.algorithms.contracts import (
    ChunkLocator,
    ChunkReference,
    ExtractedChunk,
    KnowledgePointOutput,
    LearnerErrorEvidence,
    QuestionOptionOutput,
    QuestionOutput,
    VariantCourseContext,
    VariantGenerationContext,
)


def make_context(**overrides: object) -> VariantGenerationContext:
    chunk = ExtractedChunk(
        key="chunk-1",
        material_id="material-1",
        order=0,
        content="前序遍历先访问根结点。",
        locator=ChunkLocator(page_start=3, page_end=3, heading_path=["树的遍历"]),
        char_count=11,
    )
    point = KnowledgePointOutput(
        key="kp-tree",
        name="树的遍历",
        summary="掌握前序、中序和后序遍历。",
        chunk_refs=[ChunkReference(chunk_key=chunk.key, relevance=1)],
    )
    data: dict[str, object] = {
        "course": VariantCourseContext(
            id="course-1",
            name="数据结构",
            goal="掌握树的遍历",
            knowledge_points=[point],
            chunks=[chunk],
        ),
        "question": QuestionOutput(
            key="question-1",
            type="choice",
            question="前序遍历首先访问哪个结点？",
            options=[
                QuestionOptionOutput(key="A", text="根结点", correct=True),
                QuestionOptionOutput(key="B", text="叶结点", correct=False),
            ],
            answer="A",
            hint="回忆根结点的访问顺序。",
            explanation="前序遍历顺序是根、左、右。",
            knowledge_point_keys=[point.key],
            source_chunk_keys=[chunk.key],
        ),
        "learner_error": LearnerErrorEvidence(
            submission_id="submission-1",
            answer="B",
            used_hint=True,
            submitted_at=datetime(2026, 8, 21, 8, 30, tzinfo=UTC),
            solution_steps=["先访问叶结点"],
        ),
    }
    data.update(overrides)
    return VariantGenerationContext.model_validate(data)


@pytest.mark.parametrize(
    ("field", "replacement", "message"),
    [
        (
            "knowledge_point_keys",
            ["missing-kp"],
            "unknown question knowledge point",
        ),
        ("source_chunk_keys", ["missing-chunk"], "unknown question source chunk"),
    ],
)
def test_variant_context_rejects_missing_question_references(
    field: str, replacement: list[str], message: str
) -> None:
    valid = make_context()
    question = valid.question.model_copy(update={field: replacement})

    with pytest.raises(ValidationError, match=message):
        make_context(question=question)


@pytest.mark.parametrize("collection", ["knowledge_points", "chunks"])
def test_variant_context_rejects_duplicate_course_keys(collection: str) -> None:
    valid = make_context()
    course = valid.course.model_copy(
        update={collection: [*getattr(valid.course, collection), getattr(valid.course, collection)[0]]}
    )

    with pytest.raises(ValidationError, match="keys must be unique"):
        make_context(course=course)


@pytest.mark.parametrize("answer", ["", "  ", [], ["A", ""], ["A", "A"]])
def test_learner_error_rejects_blank_empty_or_duplicate_answers(answer: object) -> None:
    with pytest.raises(ValidationError, match="answer"):
        LearnerErrorEvidence(
            submission_id="submission-1",
            answer=answer,
            submitted_at=datetime(2026, 8, 21, tzinfo=UTC),
        )


def test_multiple_choice_context_accepts_list_learner_answer() -> None:
    valid = make_context()
    question = valid.question.model_copy(
        update={
            "type": "multiple_choice",
            "options": [
                QuestionOptionOutput(key="A", text="根结点", correct=True),
                QuestionOptionOutput(key="B", text="内部结点", correct=True),
                QuestionOptionOutput(key="C", text="叶结点", correct=False),
            ],
            "answer": ["A", "B"],
        }
    )
    learner = valid.learner_error.model_copy(update={"answer": ["B", "C"]})

    context = make_context(question=question, learner_error=learner)

    assert context.learner_error.answer == ["B", "C"]


def test_single_answer_context_rejects_list_learner_answer() -> None:
    valid = make_context()
    learner = valid.learner_error.model_copy(update={"answer": ["B"]})

    with pytest.raises(ValidationError, match="single-answer"):
        make_context(learner_error=learner)


@pytest.mark.parametrize("question_type", ["choice", "true_false"])
def test_question_output_single_select_answer_requires_nonempty_string(
    question_type: str,
) -> None:
    valid = make_context()
    payload = valid.question.model_dump()
    payload.update(type=question_type, answer=["A"])

    with pytest.raises(ValidationError, match="non-empty string"):
        QuestionOutput.model_validate(payload)


@pytest.mark.parametrize("answer", ["A", [], ["A", "A"], ["A", ""]])
def test_question_output_multiple_choice_requires_unique_nonempty_answer_list(
    answer: str | list[str],
) -> None:
    valid = make_context()
    payload = valid.question.model_dump()
    payload.update(
        type="multiple_choice",
        options=[
            {"key": "A", "text": "根结点", "correct": True},
            {"key": "B", "text": "内部结点", "correct": True},
        ],
        answer=answer,
    )

    with pytest.raises(ValidationError, match="unique non-empty list"):
        QuestionOutput.model_validate(payload)


@pytest.mark.parametrize("question_type", ["fill", "short_answer"])
@pytest.mark.parametrize("options", [[], [{"key": "A", "text": "不应出现"}]])
def test_question_output_text_types_require_options_none(
    question_type: str, options: list[dict[str, object]]
) -> None:
    valid = make_context()
    payload = valid.question.model_dump()
    payload.update(type=question_type, options=options, answer="根结点")

    with pytest.raises(ValidationError, match="options must be None"):
        QuestionOutput.model_validate(payload)


@pytest.mark.parametrize("question_type", ["fill", "short_answer"])
@pytest.mark.parametrize("answer", ["", [], ["根", "根"], ["根", ""]])
def test_question_output_text_answer_is_nonempty_and_unique_when_listed(
    question_type: str, answer: str | list[str]
) -> None:
    valid = make_context()
    payload = valid.question.model_dump()
    payload.update(type=question_type, options=None, answer=answer)

    with pytest.raises(ValidationError, match="answer"):
        QuestionOutput.model_validate(payload)


@pytest.mark.parametrize(
    ("question_type", "answer", "message"),
    [
        ("choice", ["B"], "single-answer"),
        ("multiple_choice", "B", "unique non-empty list"),
        ("multiple_choice", ["B", "outside"], "known question options"),
        ("fill", [], "answer"),
    ],
)
def test_variant_context_validates_learner_answer_shape_for_question_type(
    question_type: str,
    answer: str | list[str],
    message: str,
) -> None:
    valid = make_context()
    if question_type == "multiple_choice":
        question = valid.question.model_copy(
            update={
                "type": question_type,
                "options": [
                    QuestionOptionOutput(key="A", text="根结点", correct=True),
                    QuestionOptionOutput(key="B", text="内部结点", correct=True),
                    QuestionOptionOutput(key="C", text="叶结点", correct=False),
                ],
                "answer": ["A", "B"],
            }
        )
    elif question_type == "fill":
        question = valid.question.model_copy(
            update={"type": question_type, "options": None, "answer": "根结点"}
        )
    else:
        question = valid.question
    learner = valid.learner_error.model_copy(update={"answer": answer})

    with pytest.raises(ValidationError, match=message):
        make_context(question=question, learner_error=learner)


def test_learner_error_rejects_naive_submission_time() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        LearnerErrorEvidence(
            submission_id="submission-1",
            answer="B",
            submitted_at=datetime(2026, 8, 21, 8, 30),
        )


def test_learner_error_normalizes_aware_time_and_serializes_camel_case() -> None:
    evidence = LearnerErrorEvidence.model_validate(
        {
            "submissionId": "submission-1",
            "answer": "B",
            "usedHint": True,
            "submittedAt": "2026-08-21T16:30:00+08:00",
            "solutionSteps": ["选择 B"],
        }
    )

    payload = evidence.model_dump(mode="json", by_alias=True)
    assert evidence.submitted_at == datetime(2026, 8, 21, 8, 30, tzinfo=UTC)
    assert payload == {
        "submissionId": "submission-1",
        "answer": "B",
        "usedHint": True,
        "submittedAt": "2026-08-21T08:30:00Z",
        "solutionSteps": ["选择 B"],
    }


@pytest.mark.parametrize(
    ("question_type", "options", "answer"),
    [
        (
            "choice",
            [
                {"key": "A", "text": "正确", "correct": True},
                {"key": "B", "text": "错误", "correct": False},
            ],
            "A",
        ),
        (
            "true_false",
            [
                {"key": "T", "text": "正确", "correct": True},
                {"key": "F", "text": "错误", "correct": False},
            ],
            "T",
        ),
        (
            "multiple_choice",
            [
                {"key": "A", "text": "根结点", "correct": True},
                {"key": "B", "text": "内部结点", "correct": True},
                {"key": "C", "text": "叶结点", "correct": False},
            ],
            ["A", "B"],
        ),
        ("fill", None, "根结点"),
        ("short_answer", None, ["根结点", "内部结点"]),
    ],
)
def test_question_output_accepts_each_legal_answer_shape(
    question_type: str,
    options: list[dict[str, object]] | None,
    answer: str | list[str],
) -> None:
    valid = make_context()
    payload = valid.question.model_dump()
    payload.update(type=question_type, options=options, answer=answer)

    question = QuestionOutput.model_validate(payload)

    assert question.answer == answer


def test_variant_context_accepts_list_answer_for_text_question() -> None:
    valid = make_context()
    question = QuestionOutput.model_validate(
        {
            **valid.question.model_dump(),
            "type": "short_answer",
            "options": None,
            "answer": ["根结点", "内部结点"],
        }
    )
    learner = LearnerErrorEvidence(
        submission_id="submission-1",
        answer=["叶结点"],
        submitted_at=datetime(2026, 8, 21, 8, 30, tzinfo=UTC),
    )

    context = make_context(question=question, learner_error=learner)

    assert context.learner_error.answer == ["叶结点"]
