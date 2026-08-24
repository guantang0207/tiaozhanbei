import pytest
from datetime import date
from pydantic import ValidationError

from app.algorithms.contracts import PlanStageOutput, PracticePlanResult, PracticeTaskOutput


def test_planning_result_rejects_a_task_without_generated_questions() -> None:
    """A completed practice plan must never leave its task with zero questions."""
    with pytest.raises(ValidationError):
        PracticePlanResult(
            stages=[
                PlanStageOutput(
                    key="stage-1",
                    order=1,
                    title="函数与极限",
                    knowledge_point_keys=["kp-limit"],
                    estimated_minutes=20,
                    target_question_count=1,
                )
            ],
            tasks=[
                PracticeTaskOutput(
                    key="task-1",
                    stage_key="stage-1",
                    order=1,
                    title="函数极限练习",
                    knowledge_point_keys=["kp-limit"],
                    source_chunk_keys=["chunk-1"],
                    estimated_minutes=20,
                    target_question_count=1,
                    planned_for=date(2026, 8, 12),
                    round=1,
                    questions=[],
                )
            ],
        )


def test_fully_mastered_plan_may_have_no_stages_or_tasks() -> None:
    result = PracticePlanResult(stages=[], tasks=[])

    assert result.stages == []
    assert result.tasks == []
