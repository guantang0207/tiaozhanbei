from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Protocol, runtime_checkable

from app.domain.practice.entities import PracticePlan, PracticeSet


@dataclass(frozen=True, slots=True)
class EvidenceChunk:
    key: str
    material_id: str
    order: int
    content: str
    page_start: int | None = None
    page_end: int | None = None
    heading_path: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class QuestionGenerationRequest:
    knowledge_point_id: str
    knowledge_point_name: str
    knowledge_point_summary: str
    difficulty: int
    evidence_chunks: tuple[EvidenceChunk, ...]
    previous_stems: tuple[str, ...]
    planned_for: date
    round: int


@dataclass(frozen=True, slots=True)
class PlanningRequest:
    course_id: str
    course_name: str
    goal: str
    knowledge_point_ids: tuple[str, ...]
    planned_start: date


@runtime_checkable
class QuestionGenerator(Protocol):
    def generate(self, request: QuestionGenerationRequest) -> PracticeSet: ...


@runtime_checkable
class LearningPlanner(Protocol):
    def build_plan(self, request: PlanningRequest) -> PracticePlan: ...
