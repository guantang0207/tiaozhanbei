"""Typed contracts for the three pluggable learning algorithms.

Algorithm implementations return these Pydantic models.  A worker is expected
to validate the result, persist it, and expose stable business APIs to the
frontend; the frontend should not consume raw algorithm output directly.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, Callable, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel


SCHEMA_VERSION = "1.0"
VARIANT_ALGORITHM_VERSION = "diagnosis-dashscope-v1"

VARIANT_SUBJECT_FAMILIES = frozenset(
    {"math", "language", "humanities", "science", "programming", "general"}
)
VARIANT_DIAGNOSIS_TYPES = frozenset(
    {
        "concept_misunderstanding",
        "fact_recall_error",
        "reasoning_error",
        "procedure_error",
        "calculation_error",
        "reading_comprehension_error",
        "condition_omission",
        "representation_error",
        "expression_error",
        "syntax_error",
        "knowledge_transfer_failure",
        "careless_error",
        "insufficient_evidence",
        "other",
    }
)
RelationType = Literal[
    "prerequisite",
    "part_of",
    "related",
    "applies_to",
    "contrasts_with",
]
QuestionType = Literal["choice", "multiple_choice", "fill", "true_false", "short_answer"]
VariantStrategy = Literal[
    "change_parameters",
    "change_context",
    "change_conditions",
    "inverse_question",
    "target_misconception",
    "increase_difficulty",
    "decrease_difficulty",
]


class AlgorithmNotConfigured(RuntimeError):
    """Raised when a configured API has no algorithm implementation."""


class ContractModel(BaseModel):
    """Base model using snake_case in Python and camelCase in JSON."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
        validate_assignment=True,
    )


class MaterialInput(ContractModel):
    material_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    path: str = Field(min_length=1)
    content_type: str = Field(min_length=1)
    size_bytes: int = Field(gt=0)
    checksum_sha256: str = Field(min_length=64, max_length=64)


class CourseInput(ContractModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=20)
    goal: str = Field(min_length=1, max_length=200)


class ChunkLocator(ContractModel):
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    heading_path: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_page_range(self) -> ChunkLocator:
        if self.page_start and self.page_end and self.page_end < self.page_start:
            raise ValueError("page_end must be greater than or equal to page_start")
        return self


class ExtractedChunk(ContractModel):
    key: str = Field(min_length=1)
    material_id: str = Field(min_length=1)
    order: int = Field(ge=0)
    content: str = Field(min_length=1)
    locator: ChunkLocator
    char_count: int = Field(gt=0)
    token_count: int | None = Field(default=None, gt=0)
    content_hash: str | None = None
    language: str = "zh-CN"
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChunkReference(ContractModel):
    chunk_key: str = Field(min_length=1)
    relevance: float = Field(ge=0, le=1)


class KnowledgePointOutput(ContractModel):
    key: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=150)
    summary: str = Field(min_length=1)
    parent_key: str | None = None
    level: int = Field(default=0, ge=0)
    importance: float = Field(default=0.5, ge=0, le=1)
    difficulty: int = Field(default=1, ge=1, le=5)
    tags: list[str] = Field(default_factory=list)
    chunk_refs: list[ChunkReference] = Field(min_length=1)


class KnowledgeRelationOutput(ContractModel):
    source_key: str = Field(min_length=1)
    target_key: str = Field(min_length=1)
    type: RelationType
    weight: float = Field(default=1, ge=0, le=1)
    description: str | None = None


class ExtractionMetrics(ContractModel):
    material_count: int = Field(ge=0)
    chunk_count: int = Field(ge=0)
    knowledge_point_count: int = Field(ge=0)
    relation_count: int = Field(ge=0)
    duration_ms: int | None = Field(default=None, ge=0)


class MaterialProcessingOutput(ContractModel):
    material_id: str = Field(min_length=1)
    page_count: int | None = Field(default=None, ge=1)
    warnings: list[str] = Field(default_factory=list)


class ExtractionResult(ContractModel):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    chunks: list[ExtractedChunk]
    knowledge_points: list[KnowledgePointOutput]
    relations: list[KnowledgeRelationOutput] = Field(default_factory=list)
    materials: list[MaterialProcessingOutput] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    metrics: ExtractionMetrics | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_references(self) -> ExtractionResult:
        chunk_keys = [chunk.key for chunk in self.chunks]
        point_keys = [point.key for point in self.knowledge_points]
        if len(chunk_keys) != len(set(chunk_keys)):
            raise ValueError("chunk keys must be unique")
        if len(point_keys) != len(set(point_keys)):
            raise ValueError("knowledge point keys must be unique")

        known_chunks = set(chunk_keys)
        known_points = set(point_keys)
        parents: dict[str, str] = {}
        for point in self.knowledge_points:
            if point.parent_key and point.parent_key not in known_points:
                raise ValueError(f"unknown parent knowledge point: {point.parent_key}")
            if point.parent_key == point.key:
                raise ValueError("a knowledge point cannot be its own parent")
            if point.parent_key:
                parents[point.key] = point.parent_key
            for reference in point.chunk_refs:
                if reference.chunk_key not in known_chunks:
                    raise ValueError(f"unknown chunk reference: {reference.chunk_key}")

        for point_key in known_points:
            visited: set[str] = set()
            cursor = point_key
            while cursor in parents:
                if cursor in visited:
                    raise ValueError("knowledge point parent relationships cannot contain cycles")
                visited.add(cursor)
                cursor = parents[cursor]

        for relation in self.relations:
            if relation.source_key not in known_points or relation.target_key not in known_points:
                raise ValueError("relation endpoints must reference known knowledge points")
            if relation.source_key == relation.target_key:
                raise ValueError("knowledge point relations cannot be self-referential")

        if self.metrics:
            expected = (
                self.metrics.chunk_count,
                self.metrics.knowledge_point_count,
                self.metrics.relation_count,
            )
            actual = (len(self.chunks), len(self.knowledge_points), len(self.relations))
            if expected != actual:
                raise ValueError("metrics counts must match the returned collections")
        return self


class LearnerState(ContractModel):
    daily_minutes: int = Field(default=30, gt=0)
    target_days: int | None = Field(default=None, gt=0)
    proficiencies: dict[str, int] = Field(default_factory=dict)
    recent_wrong_knowledge_point_ids: list[str] = Field(default_factory=list)


class PlanningContext(ContractModel):
    mode: Literal["initial", "follow_up"] = "initial"
    target_knowledge_point_keys: list[str] = Field(default_factory=list)
    planned_start: date
    rounds: dict[str, int] = Field(default_factory=dict)
    previous_stems: dict[str, list[str]] = Field(default_factory=dict)


class QuestionOptionOutput(ContractModel):
    key: str = Field(min_length=1)
    text: str = Field(min_length=1)
    correct: bool = False


def _validate_answer_shape(
    question_type: QuestionType,
    answer: str | list[str],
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


class QuestionOutput(ContractModel):
    key: str = Field(min_length=1)
    type: QuestionType
    question: str = Field(min_length=1)
    options: list[QuestionOptionOutput] | None = None
    answer: str | list[str]
    hint: str = ""
    explanation: str = Field(min_length=1)
    knowledge_point_keys: list[str] = Field(min_length=1)
    source_chunk_keys: list[str] = Field(min_length=1)
    difficulty: int = Field(default=1, ge=1, le=5)
    estimated_seconds: int | None = Field(default=None, gt=0)
    chapter: str | None = None
    parent_question_id: str | None = None
    variant_strategy: VariantStrategy | None = None

    @model_validator(mode="after")
    def validate_answer(self) -> QuestionOutput:
        _validate_answer_shape(self.type, self.answer)
        if self.type in {"fill", "short_answer"}:
            if self.options is not None:
                raise ValueError(f"{self.type} question options must be None")
            return self
        choice_types = {"choice", "multiple_choice", "true_false"}
        if self.type not in choice_types:
            return self
        if not self.options:
            raise ValueError(f"{self.type} questions require options")

        option_keys = [option.key for option in self.options]
        if len(option_keys) != len(set(option_keys)):
            raise ValueError("question option keys must be unique")
        correct_keys = {option.key for option in self.options if option.correct}
        submitted_answers = {self.answer} if isinstance(self.answer, str) else set(self.answer)
        if not correct_keys:
            raise ValueError("choice questions require at least one correct option")
        if self.type in {"choice", "true_false"} and len(correct_keys) != 1:
            raise ValueError(f"{self.type} questions require exactly one correct option")
        if correct_keys != submitted_answers:
            raise ValueError("answer must match the options marked as correct")
        return self


class PlanStageOutput(ContractModel):
    key: str = Field(min_length=1)
    order: int = Field(ge=1)
    title: str = Field(min_length=1)
    description: str = ""
    knowledge_point_keys: list[str] = Field(min_length=1)
    estimated_minutes: int = Field(gt=0)
    target_question_count: int = Field(gt=0)


class PracticeTaskOutput(ContractModel):
    key: str = Field(min_length=1)
    stage_key: str = Field(min_length=1)
    order: int = Field(ge=1)
    title: str = Field(min_length=1)
    knowledge_point_keys: list[str] = Field(min_length=1)
    source_chunk_keys: list[str] = Field(min_length=1)
    estimated_minutes: int = Field(gt=0)
    target_question_count: int = Field(gt=0)
    planned_for: date
    round: int
    questions: list[QuestionOutput] = Field(
        min_length=1,
        description="A persisted practice task must include at least one generated question",
    )


class PracticePlanResult(ContractModel):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    stages: list[PlanStageOutput]
    tasks: list[PracticeTaskOutput]
    warnings: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_stage_references(self) -> PracticePlanResult:
        stage_keys = [stage.key for stage in self.stages]
        task_keys = [task.key for task in self.tasks]
        if len(stage_keys) != len(set(stage_keys)):
            raise ValueError("stage keys must be unique")
        if len(task_keys) != len(set(task_keys)):
            raise ValueError("task keys must be unique")
        known_stages = set(stage_keys)
        for task in self.tasks:
            if task.stage_key not in known_stages:
                raise ValueError(f"unknown stage reference: {task.stage_key}")
        return self


class VariantConstraints(ContractModel):
    same_knowledge_points: bool = True
    difficulty_delta: int = Field(default=1, ge=0, le=2)
    avoid_duplicate_stem: bool = True


class LearnerErrorEvidence(ContractModel):
    submission_id: str = Field(min_length=1)
    answer: str | list[str]
    used_hint: bool = False
    submitted_at: datetime
    solution_steps: list[str] = Field(default_factory=list)

    @field_validator("answer")
    @classmethod
    def validate_learner_answer(cls, value: str | list[str]) -> str | list[str]:
        if isinstance(value, str):
            if not value.strip():
                raise ValueError("learner answer cannot be blank")
            return value
        if not value or any(not item.strip() for item in value):
            raise ValueError("learner answer list cannot be empty or contain blank items")
        if len(value) != len(set(value)):
            raise ValueError("learner answer list cannot contain duplicate items")
        return value

    @field_validator("solution_steps")
    @classmethod
    def validate_solution_steps(cls, value: list[str]) -> list[str]:
        if any(not step.strip() for step in value):
            raise ValueError("solution steps cannot contain blank items")
        return value

    @field_validator("submitted_at")
    @classmethod
    def require_aware_submission_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("submitted_at must be timezone-aware")
        return value.astimezone(UTC)


class VariantCourseContext(ContractModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    goal: str = Field(min_length=1)
    knowledge_points: list[KnowledgePointOutput] = Field(min_length=1)
    chunks: list[ExtractedChunk] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_keys_and_references(self) -> VariantCourseContext:
        point_keys = [point.key for point in self.knowledge_points]
        chunk_keys = [chunk.key for chunk in self.chunks]
        if len(point_keys) != len(set(point_keys)):
            raise ValueError("course knowledge point keys must be unique")
        if len(chunk_keys) != len(set(chunk_keys)):
            raise ValueError("course chunk keys must be unique")
        known_chunks = set(chunk_keys)
        for point in self.knowledge_points:
            for reference in point.chunk_refs:
                if reference.chunk_key not in known_chunks:
                    raise ValueError(
                        f"unknown course chunk reference: {reference.chunk_key}"
                    )
        return self


class VariantGenerationContext(ContractModel):
    course: VariantCourseContext
    question: QuestionOutput
    learner_error: LearnerErrorEvidence

    @model_validator(mode="after")
    def validate_question_context(self) -> VariantGenerationContext:
        point_keys = self.question.knowledge_point_keys
        chunk_keys = self.question.source_chunk_keys
        if len(point_keys) != len(set(point_keys)):
            raise ValueError("question knowledge point keys must be unique")
        if len(chunk_keys) != len(set(chunk_keys)):
            raise ValueError("question source chunk keys must be unique")

        known_points = {point.key for point in self.course.knowledge_points}
        known_chunks = {chunk.key for chunk in self.course.chunks}
        missing_points = [key for key in point_keys if key not in known_points]
        if missing_points:
            raise ValueError(f"unknown question knowledge point: {missing_points[0]}")
        missing_chunks = [key for key in chunk_keys if key not in known_chunks]
        if missing_chunks:
            raise ValueError(f"unknown question source chunk: {missing_chunks[0]}")

        answer = self.learner_error.answer
        try:
            _validate_answer_shape(self.question.type, answer, label="student answer")
        except ValueError as error:
            if self.question.type in {"choice", "true_false"}:
                raise ValueError(
                    "student answer for a single-answer question must be a non-empty string"
                ) from error
            raise
        if self.question.type in {"choice", "multiple_choice", "true_false"}:
            option_keys = {option.key for option in self.question.options or []}
            answers = [answer] if isinstance(answer, str) else answer
            if any(item not in option_keys for item in answers):
                raise ValueError("learner answer must reference known question options")
        return self


class VariantMetadata(ContractModel):
    requested_count: int = Field(gt=0)
    generated_count: int = Field(ge=0)
    algorithm_version: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    subject_family: str = Field(min_length=1)
    diagnosis_type: str = Field(min_length=1)
    source_submission_id: str = Field(min_length=1)
    validation_summary: dict[str, Any] = Field(default_factory=dict)


class VariantGenerationResult(ContractModel):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    original_question_id: str = Field(min_length=1)
    variants: list[QuestionOutput]
    warnings: list[str] = Field(default_factory=list)
    metadata: VariantMetadata

    @model_validator(mode="after")
    def validate_variants(self) -> VariantGenerationResult:
        if self.metadata.generated_count != len(self.variants):
            raise ValueError("generated_count must equal the number of variants")
        if self.metadata.generated_count > self.metadata.requested_count:
            raise ValueError("generated_count cannot exceed requested_count")
        keys = [variant.key for variant in self.variants]
        if len(keys) != len(set(keys)):
            raise ValueError("variant keys must be unique")
        for variant in self.variants:
            if variant.parent_question_id != self.original_question_id:
                raise ValueError("each variant must reference original_question_id")
            if variant.variant_strategy is None:
                raise ValueError("each variant must declare variant_strategy")
        return self


@runtime_checkable
class KnowledgeExtractor(Protocol):
    def extract_and_split(
        self,
        *,
        files: list[MaterialInput],
        course: CourseInput,
    ) -> ExtractionResult: ...


@runtime_checkable
class PracticePlanner(Protocol):
    def generate(
        self,
        *,
        course: CourseInput,
        knowledge_points: list[KnowledgePointOutput],
        chunks: list[ExtractedChunk],
        learner_state: LearnerState,
        context: PlanningContext | None = None,
    ) -> PracticePlanResult: ...


@runtime_checkable
class VariantGenerator(Protocol):
    def generate(
        self,
        *,
        context: VariantGenerationContext,
        count: int = 3,
        constraints: VariantConstraints | None = None,
        progress: VariantProgressReporter | None = None,
    ) -> VariantGenerationResult: ...


VariantProgressReporter = Callable[[str, int], None]
