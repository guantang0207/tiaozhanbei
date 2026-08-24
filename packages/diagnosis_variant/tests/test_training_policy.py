from types import SimpleNamespace

import pytest

from diagnosis_variant.schemas import DiagnosisVerdict

from .fakes import make_problem


def make_verdict(error_type: str) -> DiagnosisVerdict:
    return DiagnosisVerdict(
        problem_id="q-tree-1",
        subject_family="programming",
        error_type=error_type,
        error_description="用于训练控制映射的诊断。",
        target_knowledge_point_keys=["kp-tree"],
        confidence=0.8,
        evidence_sufficient=True,
    )


@pytest.mark.parametrize(
    ("error_type", "expected"),
    [
        ("concept_misunderstanding", (0, -1, -1, 0, -1)),
        ("fact_recall_error", (-1, 0, -1, -1, -1)),
        ("reasoning_error", (0, -1, 0, -1, 0)),
        ("procedure_error", (0, -1, 0, -1, 0)),
        ("calculation_error", (0, -1, 0, 0, 0)),
        ("reading_comprehension_error", (0, 0, -1, 0, -1)),
        ("condition_omission", (0, 0, -1, 0, -1)),
        ("representation_error", (0, -1, 0, 0, 0)),
        ("expression_error", (0, 0, -1, 0, 0)),
        ("syntax_error", (0, 0, 0, -1, -1)),
        ("knowledge_transfer_failure", (0, -1, 0, 0, 0)),
        ("careless_error", (0, -1, 0, 0, -1)),
        ("insufficient_evidence", (-1, -1, -1, -1, -1)),
        ("other", (-1, 0, -1, -1, -1)),
    ],
)
def test_training_policy_applies_every_error_adjustment(error_type, expected) -> None:
    from diagnosis_variant.engine.training_policy import TrainingPolicy

    control = TrainingPolicy().build(make_problem(), make_verdict(error_type))

    assert (
        control.concept,
        control.calculation,
        control.reading_load,
        control.reasoning_steps,
        control.distractors,
    ) == expected


def test_training_policy_uses_other_adjustment_for_unrecognised_runtime_error_type() -> None:
    from diagnosis_variant.engine.training_policy import TrainingPolicy

    unrecognised_verdict = SimpleNamespace(error_type="provider_extension")

    control = TrainingPolicy().build(make_problem(), unrecognised_verdict)

    assert (
        control.concept,
        control.calculation,
        control.reading_load,
        control.reasoning_steps,
        control.distractors,
    ) == (-1, 0, -1, -1, -1)
