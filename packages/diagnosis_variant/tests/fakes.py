from collections import deque
from dataclasses import dataclass
from typing import Any

from diagnosis_variant.schemas import DiagnosticProblem


def make_problem(*, student_solution_steps: list[str] | None = None) -> DiagnosticProblem:
    return DiagnosticProblem(
        problem_id="q-tree-1",
        course_name="数据结构",
        course_goal="掌握树的遍历",
        question_type="choice",
        problem_text="前序遍历首先访问哪个结点？",
        options=[
            {"key": "A", "text": "根结点", "correct": True},
            {"key": "B", "text": "叶结点", "correct": False},
        ],
        standard_answer="A",
        standard_solution="前序遍历顺序为根、左、右。",
        knowledge_concepts=[{"key": "kp-tree", "name": "树的遍历"}],
        source_evidence=[{"key": "chunk-tree", "content": "前序遍历先访问根结点。"}],
        difficulty=2,
        student_answer="B",
        student_solution_steps=student_solution_steps or [],
    )


@dataclass(frozen=True)
class Call:
    system_prompt: str
    user_message: str
    output_schema: type[Any]
    temperature: float


class QueueLLM:
    def __init__(self) -> None:
        self._responses: deque[dict[str, Any]] = deque()
        self.calls: list[Call] = []

    def push_alignment(self, **overrides: Any) -> None:
        self._responses.append(
            {
                "first_difference": "学生选择 B，标准答案为 A",
                "first_error_step": None,
                **overrides,
            }
        )

    def push_hypotheses(self, **overrides: Any) -> None:
        self._responses.append(
            {"error_types": ["concept_misunderstanding"], **overrides}
        )

    def push_valid_alignment_and_hypotheses(self) -> None:
        self.push_alignment()
        self.push_hypotheses()

    def push_verdict(self, **overrides: Any) -> None:
        self._responses.append(
            {
                "problem_id": "q-tree-1",
                "subject_family": "programming",
                "error_type": "concept_misunderstanding",
                "error_description": "将前序遍历的首访问结点误判为叶结点。",
                "first_error_step": None,
                "target_knowledge_point_keys": ["kp-tree"],
                "evidence_reviews": [
                    {
                        "evidence_key": "chunk-tree",
                        "supports_diagnosis": True,
                        "explanation": "资料说明前序遍历先访问根结点。",
                    }
                ],
                "confidence": 0.82,
                "evidence_sufficient": True,
                "needs_human_review": False,
                **overrides,
            }
        )

    def push_response(self, payload: dict[str, Any]) -> None:
        """Queue a complete structured response for Task 3 tests."""
        self._responses.append(payload)

    @property
    def generation_call_count(self) -> int:
        return sum(call.output_schema.__name__ == "CandidateBatch" for call in self.calls)

    @property
    def evidence_call_count(self) -> int:
        return sum(call.output_schema.__name__ == "EvidenceReviewBatch" for call in self.calls)

    def structured_call(
        self,
        *,
        system_prompt: str,
        user_message: str,
        output_schema: type[Any],
        temperature: float = 0.0,
    ) -> Any:
        self.calls.append(Call(system_prompt, user_message, output_schema, temperature))
        return output_schema.model_validate(self._responses.popleft())
