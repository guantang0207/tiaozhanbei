"""Deterministic conditional/empirical reasoning checks for science."""

import re

from diagnosis_variant.policies.base import ValidationReport
from diagnosis_variant.schemas import DiagnosticProblem, VariantCandidate


class SciencePolicy:
    subject_family = "science"

    @staticmethod
    def _has_explanation(candidate: VariantCandidate) -> bool:
        compact = re.sub(r"[\W_]+", "", candidate.standard_solution.casefold())
        answer = candidate.standard_answer
        answer_text = answer if isinstance(answer, str) else "".join(answer)
        answer_text = re.sub(r"[\W_]+", "", answer_text.casefold())
        bare_forms = {
            answer_text,
            f"答案{answer_text}",
            f"答案为{answer_text}",
            f"答案是{answer_text}",
            f"选{answer_text}",
            f"选择{answer_text}",
        }
        return len(compact) >= 6 and compact not in bare_forms

    def validate(self, problem: DiagnosticProblem, candidate: VariantCandidate) -> ValidationReport:
        del problem
        reasons = []
        if not self._has_explanation(candidate):
            reasons.append("science solution lacks conditional or empirical reasoning")
        return ValidationReport(passed=not reasons, reasons=reasons)
