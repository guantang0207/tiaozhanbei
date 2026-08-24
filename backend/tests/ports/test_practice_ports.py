from typing import get_type_hints

from app.domain.practice.entities import PracticePlan, PracticeSet
from app.ports.practice import LearningPlanner, QuestionGenerator


def test_practice_ports_expose_stable_operations() -> None:
    assert "generate" in QuestionGenerator.__dict__
    assert "build_plan" in LearningPlanner.__dict__
    assert get_type_hints(QuestionGenerator.generate)["return"] is PracticeSet
    assert get_type_hints(LearningPlanner.build_plan)["return"] is PracticePlan
