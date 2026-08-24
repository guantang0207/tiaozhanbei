import pytest
from pydantic import ValidationError

from diagnosis_variant.schemas import (
    DiagnosticProblem,
    DiagnosisVerdict,
    GenerationControl,
    KnowledgeConcept,
    QuestionOption,
    SourceEvidence,
    VariantCandidate,
)


def problem() -> DiagnosticProblem:
    return DiagnosticProblem(
        problem_id="q-1",
        course_name="数据结构",
        course_goal="掌握树的遍历",
        question_type="choice",
        problem_text="前序遍历首先访问哪个结点？",
        options=[
            QuestionOption(key="A", text="根结点", correct=True),
            QuestionOption(key="B", text="叶结点", correct=False),
        ],
        standard_answer="A",
        standard_solution="前序遍历顺序为根、左、右。",
        knowledge_concepts=[KnowledgeConcept(key="kp-tree", name="树的遍历")],
        source_evidence=[SourceEvidence(key="chunk-1", content="前序遍历先访问根结点。")],
        difficulty=2,
        student_answer="B",
        student_solution_steps=[],
        used_hint=False,
    )


def candidate_payload() -> dict[str, object]:
    return {
        "candidate_id": "c-1",
        "question_type": "choice",
        "problem_text": "前序遍历首先访问哪个结点？",
        "options": [
            {"key": "A", "text": "根结点", "correct": True},
            {"key": "B", "text": "叶结点", "correct": False},
        ],
        "standard_answer": "A",
        "standard_solution": "前序遍历顺序为根、左、右。",
        "knowledge_point_keys": ["kp-tree"],
        "source_chunk_keys": ["chunk-1"],
        "difficulty": 2,
        "variant_strategy": "change_context",
        "subject_family": "programming",
        "diagnosis_summary": "误解遍历顺序",
    }


def selectable_payload(
    schema: type[DiagnosticProblem] | type[VariantCandidate],
    *,
    question_type: str,
    options: list[dict[str, object]],
    standard_answer: str | list[str],
) -> dict[str, object]:
    if schema is DiagnosticProblem:
        payload = problem().model_dump()
    else:
        payload = candidate_payload()
    payload.update(
        question_type=question_type,
        options=options,
        standard_answer=standard_answer,
    )
    if schema is DiagnosticProblem:
        if question_type == "multiple_choice":
            payload["student_answer"] = [str(options[-1]["key"])]
        elif question_type in {"choice", "true_false"}:
            payload["student_answer"] = str(options[-1]["key"])
        else:
            payload["student_answer"] = "学生答案"
    return payload


def test_choice_problem_requires_answer_to_match_correct_option() -> None:
    payload = problem().model_dump()
    payload["standard_answer"] = "B"
    with pytest.raises(ValidationError, match="answer must match"):
        DiagnosticProblem.model_validate(payload)


def test_variant_candidate_rejects_unknown_question_type() -> None:
    with pytest.raises(ValidationError):
        VariantCandidate(
            candidate_id="c-1",
            question_type="essay_with_video",
            problem_text="题目",
            standard_answer="答案",
            standard_solution="解析",
            knowledge_point_keys=["kp-tree"],
            source_chunk_keys=["chunk-1"],
            difficulty=2,
            variant_strategy="change_context",
            subject_family="programming",
            diagnosis_summary="误解遍历顺序",
        )


def test_variant_candidate_preserves_backend_generation_fields() -> None:
    payload = candidate_payload()
    payload.update(
        hint="先判断遍历中根结点的位置。",
        estimated_seconds=75,
        generation_config={"temperature": 0.4, "round": 2},
    )

    candidate = VariantCandidate.model_validate(payload)

    assert candidate.hint == "先判断遍历中根结点的位置。"
    assert candidate.estimated_seconds == 75
    assert candidate.generation_config == {"temperature": 0.4, "round": 2}


def test_variant_candidate_generation_fields_have_safe_defaults() -> None:
    first = VariantCandidate.model_validate(candidate_payload())
    second = VariantCandidate.model_validate(candidate_payload())

    first.generation_config["round"] = 1

    assert first.hint == ""
    assert first.estimated_seconds is None
    assert second.generation_config == {}


@pytest.mark.parametrize("estimated_seconds", [0, -1])
def test_variant_candidate_rejects_non_positive_estimated_seconds(
    estimated_seconds: int,
) -> None:
    payload = candidate_payload()
    payload["estimated_seconds"] = estimated_seconds

    with pytest.raises(ValidationError, match="estimated_seconds"):
        VariantCandidate.model_validate(payload)


@pytest.mark.parametrize("schema", [DiagnosticProblem, VariantCandidate])
def test_selectable_questions_reject_duplicate_option_keys(
    schema: type[DiagnosticProblem] | type[VariantCandidate],
) -> None:
    payload = selectable_payload(
        schema,
        question_type="choice",
        options=[
            {"key": "A", "text": "根结点", "correct": True},
            {"key": "A", "text": "叶结点", "correct": False},
        ],
        standard_answer="A",
    )

    with pytest.raises(ValidationError, match="option keys must be unique"):
        schema.model_validate(payload)


@pytest.mark.parametrize("schema", [DiagnosticProblem, VariantCandidate])
def test_selectable_questions_reject_options_without_a_correct_answer(
    schema: type[DiagnosticProblem] | type[VariantCandidate],
) -> None:
    payload = selectable_payload(
        schema,
        question_type="multiple_choice",
        options=[
            {"key": "A", "text": "根结点", "correct": False},
            {"key": "B", "text": "叶结点", "correct": False},
        ],
        standard_answer=["A"],
    )

    with pytest.raises(ValidationError, match="require at least one correct option"):
        schema.model_validate(payload)


@pytest.mark.parametrize("schema", [DiagnosticProblem, VariantCandidate])
@pytest.mark.parametrize("question_type", ["choice", "true_false"])
def test_single_answer_questions_reject_multiple_correct_options(
    schema: type[DiagnosticProblem] | type[VariantCandidate],
    question_type: str,
) -> None:
    payload = selectable_payload(
        schema,
        question_type=question_type,
        options=[
            {"key": "A", "text": "正确", "correct": True},
            {"key": "B", "text": "错误", "correct": True},
        ],
        standard_answer="A",
    )

    with pytest.raises(ValidationError, match="require exactly one correct option"):
        schema.model_validate(payload)


@pytest.mark.parametrize("schema", [DiagnosticProblem, VariantCandidate])
@pytest.mark.parametrize(
    "standard_answer",
    [pytest.param(["A"], id="missing-correct-option"), pytest.param(["A", "B", "C"], id="extra-option")],
)
def test_multiple_choice_requires_answer_set_to_match_correct_options(
    schema: type[DiagnosticProblem] | type[VariantCandidate],
    standard_answer: list[str],
) -> None:
    payload = selectable_payload(
        schema,
        question_type="multiple_choice",
        options=[
            {"key": "A", "text": "根结点", "correct": True},
            {"key": "B", "text": "叶结点", "correct": True},
            {"key": "C", "text": "中间结点", "correct": False},
        ],
        standard_answer=standard_answer,
    )

    with pytest.raises(ValidationError, match="answer must match"):
        schema.model_validate(payload)


@pytest.mark.parametrize("schema", [DiagnosticProblem, VariantCandidate])
def test_multiple_choice_accepts_the_complete_correct_answer_set(
    schema: type[DiagnosticProblem] | type[VariantCandidate],
) -> None:
    payload = selectable_payload(
        schema,
        question_type="multiple_choice",
        options=[
            {"key": "A", "text": "根结点", "correct": True},
            {"key": "B", "text": "叶结点", "correct": True},
            {"key": "C", "text": "中间结点", "correct": False},
        ],
        standard_answer=["A", "B"],
    )

    candidate = schema.model_validate(payload)

    assert candidate.standard_answer == ["A", "B"]


@pytest.mark.parametrize("schema", [DiagnosticProblem, VariantCandidate])
@pytest.mark.parametrize("question_type", ["choice", "true_false"])
def test_single_select_standard_answer_must_be_a_nonempty_string(
    schema: type[DiagnosticProblem] | type[VariantCandidate],
    question_type: str,
) -> None:
    payload = selectable_payload(
        schema,
        question_type=question_type,
        options=[
            {"key": "A", "text": "正确", "correct": True},
            {"key": "B", "text": "错误", "correct": False},
        ],
        standard_answer=["A"],
    )

    with pytest.raises(ValidationError, match="non-empty string"):
        schema.model_validate(payload)


@pytest.mark.parametrize("schema", [DiagnosticProblem, VariantCandidate])
@pytest.mark.parametrize("standard_answer", ["A", [], ["A", "A"], ["A", ""]])
def test_multiple_choice_standard_answer_must_be_a_unique_nonempty_list(
    schema: type[DiagnosticProblem] | type[VariantCandidate],
    standard_answer: str | list[str],
) -> None:
    payload = selectable_payload(
        schema,
        question_type="multiple_choice",
        options=[
            {"key": "A", "text": "根结点", "correct": True},
            {"key": "B", "text": "内部结点", "correct": True},
        ],
        standard_answer=standard_answer,
    )

    with pytest.raises(ValidationError, match="unique non-empty list"):
        schema.model_validate(payload)


@pytest.mark.parametrize("schema", [DiagnosticProblem, VariantCandidate])
@pytest.mark.parametrize("question_type", ["fill", "short_answer"])
@pytest.mark.parametrize("options", [[], [{"key": "A", "text": "不应出现"}]])
def test_text_questions_require_options_to_be_none(
    schema: type[DiagnosticProblem] | type[VariantCandidate],
    question_type: str,
    options: list[dict[str, object]],
) -> None:
    payload = selectable_payload(
        schema,
        question_type=question_type,
        options=options,
        standard_answer="根结点",
    )

    with pytest.raises(ValidationError, match="options must be None"):
        schema.model_validate(payload)


@pytest.mark.parametrize("schema", [DiagnosticProblem, VariantCandidate])
@pytest.mark.parametrize("question_type", ["fill", "short_answer"])
@pytest.mark.parametrize("standard_answer", ["", [], ["根", "根"], ["根", ""]])
def test_text_question_answer_must_be_nonempty_and_unique_when_listed(
    schema: type[DiagnosticProblem] | type[VariantCandidate],
    question_type: str,
    standard_answer: str | list[str],
) -> None:
    payload = selectable_payload(
        schema,
        question_type=question_type,
        options=None,
        standard_answer=standard_answer,
    )

    with pytest.raises(ValidationError, match="answer"):
        schema.model_validate(payload)


@pytest.mark.parametrize(
    ("question_type", "student_answer", "options", "message"),
    [
        (
            "choice",
            ["B"],
            [
                {"key": "A", "text": "根结点", "correct": True},
                {"key": "B", "text": "叶结点", "correct": False},
            ],
            "non-empty string",
        ),
        (
            "multiple_choice",
            "B",
            [
                {"key": "A", "text": "根结点", "correct": True},
                {"key": "B", "text": "内部结点", "correct": True},
                {"key": "C", "text": "叶结点", "correct": False},
            ],
            "unique non-empty list",
        ),
        (
            "multiple_choice",
            ["B", "outside"],
            [
                {"key": "A", "text": "根结点", "correct": True},
                {"key": "B", "text": "内部结点", "correct": True},
            ],
            "known option keys",
        ),
        ("fill", [], None, "answer"),
    ],
)
def test_diagnostic_problem_validates_student_answer_shape(
    question_type: str,
    student_answer: str | list[str],
    options: list[dict[str, object]] | None,
    message: str,
) -> None:
    payload = problem().model_dump()
    payload.update(
        question_type=question_type,
        options=options,
        standard_answer=(
            ["A", "B"]
            if question_type == "multiple_choice"
            else "A" if question_type in {"choice", "true_false"} else "根结点"
        ),
        student_answer=student_answer,
    )

    with pytest.raises(ValidationError, match=message):
        DiagnosticProblem.model_validate(payload)


def test_diagnostic_problem_accepts_wrong_but_well_shaped_multiple_choice_answer() -> None:
    payload = problem().model_dump()
    payload.update(
        question_type="multiple_choice",
        options=[
            {"key": "A", "text": "根结点", "correct": True},
            {"key": "B", "text": "内部结点", "correct": True},
            {"key": "C", "text": "叶结点", "correct": False},
        ],
        standard_answer=["A", "B"],
        student_answer=["B", "C"],
    )

    diagnostic = DiagnosticProblem.model_validate(payload)

    assert diagnostic.student_answer == ["B", "C"]


@pytest.mark.parametrize("schema", [DiagnosticProblem, VariantCandidate])
@pytest.mark.parametrize(
    ("question_type", "options", "standard_answer"),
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
def test_question_schemas_accept_each_legal_answer_shape(
    schema: type[DiagnosticProblem] | type[VariantCandidate],
    question_type: str,
    options: list[dict[str, object]] | None,
    standard_answer: str | list[str],
) -> None:
    payload = selectable_payload(
        schema,
        question_type=question_type,
        options=options,
        standard_answer=standard_answer,
    )

    model = schema.model_validate(payload)

    assert model.standard_answer == standard_answer


def verdict_payload() -> dict[str, object]:
    return {
        "problem_id": "q-1",
        "subject_family": "programming",
        "error_type": "concept_misunderstanding",
        "error_description": "误解了前序遍历顺序。",
        "target_knowledge_point_keys": ["kp-tree"],
        "confidence": 0.8,
        "evidence_sufficient": True,
    }


def test_diagnosis_verdict_requires_subject_family() -> None:
    payload = verdict_payload()
    del payload["subject_family"]

    with pytest.raises(ValidationError, match="subject_family"):
        DiagnosisVerdict.model_validate(payload)


def test_diagnosis_verdict_rejects_unknown_subject_family() -> None:
    payload = verdict_payload()
    payload["subject_family"] = "astronomy"

    with pytest.raises(ValidationError, match="subject_family"):
        DiagnosisVerdict.model_validate(payload)


TRAINING_ADJUSTMENT_FIELDS = [
    "concept",
    "calculation",
    "reading_load",
    "reasoning_steps",
    "distractors",
]


def test_generation_control_defaults_all_training_adjustments_to_zero() -> None:
    control = GenerationControl()

    assert tuple(getattr(control, field) for field in TRAINING_ADJUSTMENT_FIELDS) == (0, 0, 0, 0, 0)


@pytest.mark.parametrize("field", TRAINING_ADJUSTMENT_FIELDS)
@pytest.mark.parametrize("adjustment", [-2, 2])
def test_generation_control_rejects_out_of_range_training_adjustment(field: str, adjustment: int) -> None:
    with pytest.raises(ValidationError):
        GenerationControl(**{field: adjustment})


@pytest.mark.parametrize("field", TRAINING_ADJUSTMENT_FIELDS)
@pytest.mark.parametrize("adjustment", [-1, 0, 1])
def test_generation_control_accepts_training_adjustment_boundaries(field: str, adjustment: int) -> None:
    control = GenerationControl(**{field: adjustment})

    assert getattr(control, field) == adjustment
