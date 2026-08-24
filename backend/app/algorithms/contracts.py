"""Typed contracts for the three pluggable learning algorithms.

Algorithm implementations return these Pydantic models.  A worker is expected
to validate the result, persist it, and expose stable business APIs to the
frontend; the frontend should not consume raw algorithm output directly.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel


SCHEMA_VERSION = "1.0"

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


class VariantMetadata(ContractModel):
    requested_count: int = Field(gt=0)
    generated_count: int = Field(ge=0)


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
        question: QuestionOutput,
        count: int = 3,
        constraints: VariantConstraints | None = None,
    ) -> VariantGenerationResult: ...
