"""Deterministic language-question checks."""

from diagnosis_variant.policies.base import ValidationReport
from diagnosis_variant.schemas import DiagnosticProblem, VariantCandidate


class LanguagePolicy:
    subject_family = "language"
    _RATIONALE_MARKERS = ("因为", "依据", "语境", "文中", "原文", "解析", "含义", "表达")

    def validate(self, problem: DiagnosticProblem, candidate: VariantCandidate) -> ValidationReport:
        del problem
        solution = candidate.standard_solution.strip()
        reasons = []
        if not any(marker in solution for marker in self._RATIONALE_MARKERS):
            reasons.append("language solution lacks textual rationale")
        return ValidationReport(passed=not reasons, reasons=reasons)
