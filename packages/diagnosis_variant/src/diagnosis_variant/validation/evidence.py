"""One-call batch evidence review with strict candidate correlation."""

import json
from pathlib import Path

from pydantic import Field, ValidationError

from diagnosis_variant.errors import ProviderOutputInvalid
from diagnosis_variant.policies.base import ValidationReport
from diagnosis_variant.ports import StructuredLLM
from diagnosis_variant.schemas import DiagnosticProblem, DiagnosisVerdict, StrictModel, VariantCandidate


class EvidenceCandidateReview(StrictModel):
    candidate_id: str = Field(min_length=1)
    knowledge_point_consistency: float = Field(ge=0, le=1)
    source_support: float = Field(ge=0, le=1)
    answer_solution_consistency: float = Field(ge=0, le=1)
    training_alignment: float = Field(ge=0, le=1)
    unsupported_fact_safety: float = Field(ge=0, le=1)
    hard_failure_reasons: list[str] = Field(default_factory=list)


class EvidenceReviewBatch(StrictModel):
    reviews: list[EvidenceCandidateReview]


_SCORE_FIELDS = (
    "knowledge_point_consistency",
    "source_support",
    "answer_solution_consistency",
    "training_alignment",
    "unsupported_fact_safety",
)


def _load_prompt() -> str:
    return (Path(__file__).parent.parent / "prompts" / "evidence_review.txt").read_text(
        encoding="utf-8"
    )


def _render_input(
    problem: DiagnosticProblem,
    diagnosis: DiagnosisVerdict,
    candidates: list[VariantCandidate],
) -> str:
    data = {
        "problem": problem.model_dump(mode="json"),
        "diagnosis": diagnosis.model_dump(mode="json"),
        "candidates": [candidate.model_dump(mode="json") for candidate in candidates],
    }
    return "证据审查输入（仅 JSON 数据）：\n" + json.dumps(
        data, ensure_ascii=False, sort_keys=True
    )


class EvidenceReviewer:
    def __init__(self, llm: StructuredLLM, *, threshold: float = 0.75) -> None:
        if not 0 <= threshold <= 1:
            raise ValueError("evidence threshold must be between 0 and 1")
        self._llm = llm
        self._threshold = threshold

    def review(
        self,
        problem: DiagnosticProblem,
        diagnosis: DiagnosisVerdict,
        candidates: list[VariantCandidate],
    ) -> dict[str, ValidationReport]:
        candidate_ids = [candidate.candidate_id for candidate in candidates]
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ProviderOutputInvalid("duplicate candidate_id in evidence input")
        if not candidates:
            return {}
        try:
            batch = self._llm.structured_call(
                system_prompt=_load_prompt(),
                user_message=_render_input(problem, diagnosis, candidates),
                output_schema=EvidenceReviewBatch,
                temperature=0.0,
            )
        except ValidationError as error:
            raise ProviderOutputInvalid("invalid evidence review batch") from error

        review_ids = [review.candidate_id for review in batch.reviews]
        if len(review_ids) != len(set(review_ids)):
            raise ProviderOutputInvalid("duplicate candidate_id in evidence review")
        expected = set(candidate_ids)
        actual = set(review_ids)
        unknown = actual - expected
        if unknown:
            raise ProviderOutputInvalid(f"unknown candidate_id in evidence review: {sorted(unknown)}")
        missing = expected - actual
        if missing:
            raise ProviderOutputInvalid(f"missing candidate_id in evidence review: {sorted(missing)}")

        reports: dict[str, ValidationReport] = {}
        for review in batch.reviews:
            reasons = [
                f"{field_name} below evidence threshold {self._threshold:.2f}"
                for field_name in _SCORE_FIELDS
                if getattr(review, field_name) < self._threshold
            ]
            reasons.extend(f"hard failure: {reason}" for reason in review.hard_failure_reasons)
            reports[review.candidate_id] = ValidationReport(passed=not reasons, reasons=reasons)
        return reports
