"""Question-variant generation controls and output contracts."""

from typing import Any

from pydantic import Field, model_validator

from .common import QuestionOption, QuestionType, StrictModel, SubjectFamily, VariantStrategy
from .diagnosis import Answer, DiagnosisVerdict, _validate_choice_answer


class GenerationConstraints(StrictModel):
    same_knowledge_points: bool = True
    difficulty_delta: int = Field(default=1, ge=0, le=2)
    avoid_duplicate_stem: bool = True


class GenerationControl(StrictModel):
    requested_count: int = Field(default=1, gt=0)
    constraints: GenerationConstraints = Field(default_factory=GenerationConstraints)
    concept: int = Field(default=0, ge=-1, le=1)
    calculation: int = Field(default=0, ge=-1, le=1)
    reading_load: int = Field(default=0, ge=-1, le=1)
    reasoning_steps: int = Field(default=0, ge=-1, le=1)
    distractors: int = Field(default=0, ge=-1, le=1)


class VariantCandidate(StrictModel):
    candidate_id: str = Field(min_length=1)
    question_type: QuestionType
    problem_text: str = Field(min_length=1)
    options: list[QuestionOption] | None = None
    standard_answer: Answer
    hint: str = ""
    standard_solution: str = Field(min_length=1)
    knowledge_point_keys: list[str] = Field(min_length=1)
    source_chunk_keys: list[str] = Field(min_length=1)
    difficulty: int = Field(ge=1, le=5)
    estimated_seconds: int | None = Field(default=None, gt=0)
    variant_strategy: VariantStrategy
    subject_family: SubjectFamily
    diagnosis_summary: str = Field(min_length=1)
    generation_config: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_choice_answer(self) -> "VariantCandidate":
        _validate_choice_answer(self.question_type, self.options, self.standard_answer)
        return self


class CandidateBatch(StrictModel):
    candidates: list[VariantCandidate]


class AlgorithmGenerationResult(StrictModel):
    candidates: list[VariantCandidate]
    diagnosis: DiagnosisVerdict
    validation_summary: dict = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
