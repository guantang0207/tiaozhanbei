"""Fallback policy for subjects without a specialised validator."""

from diagnosis_variant.policies.base import ValidationReport
from diagnosis_variant.schemas import DiagnosticProblem, VariantCandidate


class GeneralPolicy:
    subject_family = "general"

    def validate(self, problem: DiagnosticProblem, candidate: VariantCandidate) -> ValidationReport:
        del problem
        reasons = [] if candidate.source_chunk_keys else ["general candidate requires a source chunk"]
        return ValidationReport(passed=not reasons, reasons=reasons)
