"""Bounded end-to-end diagnosis and validated variant generation."""

from collections import Counter
import math

from diagnosis_variant.agents.diagnosis import DiagnosisService
from diagnosis_variant.engine.training_policy import TrainingPolicy
from diagnosis_variant.errors import ProviderOutputInvalid
from diagnosis_variant.generator import CandidateGenerator
from diagnosis_variant.ports import ProgressReporter, StructuredLLM
from diagnosis_variant.schemas import (
    AlgorithmGenerationResult,
    DiagnosticProblem,
    GenerationConstraints,
)
from diagnosis_variant.validation import EvidenceReviewer, ValidationPipeline, normalize_text


def emit_progress(reporter: ProgressReporter | None, stage: str, percentage: int) -> None:
    if reporter is not None:
        reporter(stage, percentage)


class VariantGenerationService:
    def __init__(
        self,
        llm: StructuredLLM,
        *,
        review_llm: StructuredLLM | None = None,
        min_review_score: float = 0.75,
        max_generation_rounds: int = 2,
    ) -> None:
        if type(max_generation_rounds) is not int or not 1 <= max_generation_rounds <= 2:
            raise ValueError("max_generation_rounds must be an integer between 1 and 2")
        if (
            isinstance(min_review_score, bool)
            or not isinstance(min_review_score, (int, float))
            or not math.isfinite(min_review_score)
            or not 0 <= min_review_score <= 1
        ):
            raise ValueError("min_review_score must be a number between 0 and 1")
        self._max_generation_rounds = max_generation_rounds
        self._diagnosis = DiagnosisService(llm)
        self._training = TrainingPolicy()
        self._generator = CandidateGenerator(llm)
        self._validation = ValidationPipeline(
            EvidenceReviewer(
                review_llm if review_llm is not None else llm,
                threshold=float(min_review_score),
            )
        )

    def generate(
        self,
        problem: DiagnosticProblem,
        count: int,
        constraints: GenerationConstraints,
        on_progress: ProgressReporter | None = None,
    ) -> AlgorithmGenerationResult:
        if type(count) is not int or count <= 0:
            raise ValueError("count must be a positive integer")

        emit_progress(on_progress, "diagnosing", 10)
        diagnosis = self._diagnosis.diagnose(problem)
        base_control = self._training.build(problem, diagnosis)
        control = base_control.model_copy(
            update={"requested_count": count, "constraints": constraints}
        )

        accepted = []
        rejection_reasons: list[str] = []
        seen_ids: set[str] = set()
        seen_stems: set[str] = set()
        rejected_count = 0
        generation_rounds = 0
        progress_span = 70 / self._max_generation_rounds

        for round_index in range(self._max_generation_rounds):
            generation_progress = 20 + int(round_index * progress_span)
            validation_progress = 20 + int((round_index + 0.5) * progress_span)
            emit_progress(on_progress, "generating", generation_progress)
            batch = self._generator.generate_candidates(
                problem=problem,
                diagnosis=diagnosis,
                control=control,
                count=count - len(accepted),
                rejection_reasons=rejection_reasons,
            )
            generation_rounds += 1

            fresh_candidates = []
            for candidate in batch:
                normalized_stem = normalize_text(candidate.problem_text)
                duplicate_reasons: list[str] = []
                if candidate.candidate_id in seen_ids:
                    duplicate_reasons.append("candidate_id duplicates an earlier generation round")
                if normalized_stem in seen_stems:
                    duplicate_reasons.append("candidate stem duplicates an earlier generation round")
                seen_ids.add(candidate.candidate_id)
                seen_stems.add(normalized_stem)
                if duplicate_reasons:
                    rejection_reasons.extend(duplicate_reasons)
                    rejected_count += 1
                else:
                    fresh_candidates.append(candidate)

            emit_progress(on_progress, "validating", validation_progress)
            reports = self._validation.validate_batch(
                problem, diagnosis, control, fresh_candidates
            )
            for candidate, report in reports:
                if report.passed:
                    accepted.append(candidate)
                else:
                    rejected_count += 1
                    rejection_reasons.extend(report.reasons)
            if len(accepted) >= count:
                break

        if not accepted:
            raise ProviderOutputInvalid("no candidate passed validation")

        selected = accepted[:count]
        warnings = (
            []
            if len(selected) >= count
            else [f"仅生成 {len(selected)} 道通过校验的变式题"]
        )
        emit_progress(on_progress, "completed", 100)
        return AlgorithmGenerationResult(
            candidates=selected,
            diagnosis=diagnosis,
            validation_summary={
                "requested_count": count,
                "accepted_count": len(selected),
                "rejected_count": rejected_count,
                "rejection_reasons": rejection_reasons,
                "rejection_reason_counts": dict(Counter(rejection_reasons)),
                "generation_rounds": generation_rounds,
            },
            warnings=warnings,
        )
