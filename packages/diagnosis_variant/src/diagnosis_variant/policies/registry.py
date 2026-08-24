"""Runtime-safe subject policy registry."""

from diagnosis_variant.policies.base import SubjectPolicy
from diagnosis_variant.policies.general import GeneralPolicy
from diagnosis_variant.policies.humanities import HumanitiesPolicy
from diagnosis_variant.policies.language import LanguagePolicy
from diagnosis_variant.policies.math import MathPolicy
from diagnosis_variant.policies.programming import ProgrammingPolicy
from diagnosis_variant.policies.science import SciencePolicy


class PolicyRegistry:
    def __init__(self, policies: list[SubjectPolicy]) -> None:
        self._policies = {policy.subject_family: policy for policy in policies}
        if "general" not in self._policies:
            self._policies["general"] = GeneralPolicy()

    def get(self, subject_family: object) -> SubjectPolicy:
        try:
            return self._policies.get(subject_family, self._policies["general"])  # type: ignore[arg-type]
        except TypeError:
            return self._policies["general"]


def default_policy_registry() -> PolicyRegistry:
    return PolicyRegistry(
        [
            MathPolicy(),
            LanguagePolicy(),
            HumanitiesPolicy(),
            SciencePolicy(),
            ProgrammingPolicy(),
            GeneralPolicy(),
        ]
    )
