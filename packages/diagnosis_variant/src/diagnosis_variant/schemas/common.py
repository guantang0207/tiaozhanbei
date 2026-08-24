"""Shared strict models and value types for the public algorithm contract."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

QuestionType = Literal["choice", "multiple_choice", "fill", "true_false", "short_answer"]
SubjectFamily = Literal["math", "language", "humanities", "science", "programming", "general"]
VariantStrategy = Literal[
    "change_parameters",
    "change_context",
    "change_conditions",
    "inverse_question",
    "target_misconception",
    "increase_difficulty",
    "decrease_difficulty",
]
ErrorType = Literal[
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
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QuestionOption(StrictModel):
    key: str = Field(min_length=1)
    text: str = Field(min_length=1)
    correct: bool = False


class KnowledgeConcept(StrictModel):
    key: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""


class SourceEvidence(StrictModel):
    key: str = Field(min_length=1)
    content: str = Field(min_length=1)
    locator: str = ""
