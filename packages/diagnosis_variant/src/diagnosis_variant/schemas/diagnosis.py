"""Problem and diagnosis contracts shared by all algorithm providers."""

from typing import TypeAlias

from pydantic import Field, model_validator

from .common import (
    ErrorType,
    KnowledgeConcept,
    QuestionOption,
    QuestionType,
    SourceEvidence,
    StrictModel,
    SubjectFamily,
)

Answer: TypeAlias = str | list[str]


def _validate_answer_shape(
    question_type: QuestionType,
    answer: Answer,
    *,
    label: str = "standard answer",
) -> None:
    if question_type in {"choice", "true_false"}:
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError(f"{label} must be a non-empty string")
        return
    if question_type == "multiple_choice":
        if (
            not isinstance(answer, list)
            or not answer
            or any(not item.strip() for item in answer)
            or len(answer) != len(set(answer))
        ):
            raise ValueError(f"{label} must be a unique non-empty list")
        return
    if isinstance(answer, str):
        if not answer.strip():
            raise ValueError(f"{label} cannot be blank")
        return
    if (
        not answer
        or any(not item.strip() for item in answer)
        or len(answer) != len(set(answer))
    ):
        raise ValueError(f"{label} list must be non-empty with unique non-empty items")


def _validate_choice_answer(
    question_type: QuestionType,
    options: list[QuestionOption] | None,
    answer: Answer,
) -> None:
    """Apply the backend's exact option and answer rules for selectable questions."""
    _validate_answer_shape(question_type, answer)
    if question_type in {"fill", "short_answer"}:
        if options is not None:
            raise ValueError(f"{question_type} question options must be None")
        return
    if not options:
        raise ValueError(f"{question_type} questions require options")

    option_keys = [option.key for option in options]
    if len(option_keys) != len(set(option_keys)):
        raise ValueError("question option keys must be unique")
    correct_keys = {option.key for option in options if option.correct}
    submitted_answers = {answer} if isinstance(answer, str) else set(answer)
    if not correct_keys:
        raise ValueError("choice questions require at least one correct option")
    if question_type in {"choice", "true_false"} and len(correct_keys) != 1:
        raise ValueError(f"{question_type} questions require exactly one correct option")
    if correct_keys != submitted_answers:
        raise ValueError("answer must match the options marked as correct")


def _validate_student_answer(
    question_type: QuestionType,
    options: list[QuestionOption] | None,
    answer: Answer,
) -> None:
    _validate_answer_shape(question_type, answer, label="student answer")
    if question_type not in {"choice", "multiple_choice", "true_false"}:
        return
    option_keys = {option.key for option in options or []}
    submitted_answers = [answer] if isinstance(answer, str) else answer
    if any(item not in option_keys for item in submitted_answers):
        raise ValueError("student answer must reference known option keys")


class DiagnosticProblem(StrictModel):
    problem_id: str = Field(min_length=1)
    course_name: str = Field(min_length=1)
    course_goal: str = Field(min_length=1)
    question_type: QuestionType
    problem_text: str = Field(min_length=1)
    options: list[QuestionOption] | None = None
    standard_answer: Answer
    standard_solution: str = Field(min_length=1)
    knowledge_concepts: list[KnowledgeConcept] = Field(min_length=1)
    source_evidence: list[SourceEvidence] = Field(min_length=1)
    difficulty: int = Field(ge=1, le=5)
    student_answer: Answer
    student_solution_steps: list[str] = Field(default_factory=list)
    used_hint: bool = False

    @model_validator(mode="after")
    def validate_choice_answer(self) -> "DiagnosticProblem":
        _validate_choice_answer(self.question_type, self.options, self.standard_answer)
        _validate_student_answer(self.question_type, self.options, self.student_answer)
        return self


class EvidenceReview(StrictModel):
    evidence_key: str = Field(min_length=1)
    supports_diagnosis: bool
    explanation: str = Field(min_length=1)


class DiagnosisVerdict(StrictModel):
    problem_id: str = Field(min_length=1)
    subject_family: SubjectFamily
    error_type: ErrorType
    error_description: str = Field(min_length=1)
    first_error_step: int | None = Field(default=None, ge=0)
    target_knowledge_point_keys: list[str] = Field(default_factory=list)
    evidence_reviews: list[EvidenceReview] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    evidence_sufficient: bool
    needs_human_review: bool = False
