"""Subject-specific validation port and shared report model."""

from typing import Protocol

from pydantic import Field

from diagnosis_variant.schemas import DiagnosticProblem, StrictModel, SubjectFamily, VariantCandidate


class ValidationReport(StrictModel):
    passed: bool
    reasons: list[str] = Field(default_factory=list)


class SubjectPolicy(Protocol):
    subject_family: SubjectFamily

    def validate(
        self, problem: DiagnosticProblem, candidate: VariantCandidate
    ) -> ValidationReport: ...
