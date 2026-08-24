"""Subject-specific validation policies."""

from .base import SubjectPolicy, ValidationReport
from .general import GeneralPolicy
from .humanities import HumanitiesPolicy
from .language import LanguagePolicy
from .math import MathPolicy
from .programming import ProgrammingPolicy
from .registry import PolicyRegistry, default_policy_registry
from .science import SciencePolicy

__all__ = [
    "GeneralPolicy",
    "HumanitiesPolicy",
    "LanguagePolicy",
    "MathPolicy",
    "PolicyRegistry",
    "ProgrammingPolicy",
    "SciencePolicy",
    "SubjectPolicy",
    "ValidationReport",
    "default_policy_registry",
]
