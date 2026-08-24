"""Composition of universal, subject and evidence validation."""

from diagnosis_variant.policies import PolicyRegistry, ValidationReport, default_policy_registry
from diagnosis_variant.schemas import DiagnosticProblem, DiagnosisVerdict, GenerationControl, VariantCandidate
from diagnosis_variant.validation.evidence import EvidenceReviewer
from diagnosis_variant.validation.universal import UniversalValidator


class ValidationPipeline:
    def __init__(
        self,
        evidence_reviewer: EvidenceReviewer,
        *,
        universal_validator: UniversalValidator | None = None,
        policy_registry: PolicyRegistry | None = None,
    ) -> None:
        self._evidence = evidence_reviewer
        self._universal = universal_validator or UniversalValidator()
        self._policies = policy_registry or default_policy_registry()

    def validate_batch(
        self,
        problem: DiagnosticProblem,
        diagnosis: DiagnosisVerdict,
        control: GenerationControl,
        candidates: list[VariantCandidate],
    ) -> list[tuple[VariantCandidate, ValidationReport]]:
        evidence_reports = self._evidence.review(problem, diagnosis, candidates)
        policy = self._policies.get(diagnosis.subject_family)
        results: list[tuple[VariantCandidate, ValidationReport]] = []
        for candidate in candidates:
            universal = self._universal.validate(problem, candidate, control.constraints)
            subject = policy.validate(problem, candidate)
            evidence = evidence_reports[candidate.candidate_id]
            reasons = [*universal.reasons, *subject.reasons, *evidence.reasons]
            results.append((candidate, ValidationReport(passed=not reasons, reasons=reasons)))
        return results
