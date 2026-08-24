import json
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from diagnosis_variant.schemas import DiagnosticProblem, GenerationConstraints
from diagnosis_variant.service import VariantGenerationService


FIXTURE_DIR = Path(__file__).parent / "fixtures"


@dataclass(frozen=True)
class ScriptCall:
    schema: str
    temperature: float


class ScriptedStructuredLLM:
    """Strict offline implementation of the public StructuredLLM contract."""

    def __init__(self, script: list[dict[str, Any]]) -> None:
        self._script = deque(script)
        self.calls: list[ScriptCall] = []

    def structured_call(
        self,
        *,
        system_prompt: str,
        user_message: str,
        output_schema: type[Any],
        temperature: float = 0.0,
    ) -> Any:
        assert system_prompt
        assert user_message
        assert self._script, f"unexpected {output_schema.__name__} call"
        scripted = self._script.popleft()
        assert scripted["schema"] == output_schema.__name__
        self.calls.append(ScriptCall(output_schema.__name__, temperature))
        return output_schema.model_validate(scripted["response"])

    def assert_consumed(self) -> None:
        assert list(self._script) == []


def load_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURE_DIR / f"{name}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "fixture_name",
    ["math", "language", "humanities", "science", "programming", "general"],
)
def test_cross_subject_case_generates_grounded_variants(fixture_name: str) -> None:
    case = load_fixture(fixture_name)
    fake_llm = ScriptedStructuredLLM(case["llmScript"])

    result = VariantGenerationService(fake_llm).generate(
        DiagnosticProblem.model_validate(case["problem"]),
        count=3,
        constraints=GenerationConstraints(),
    )

    assert result.diagnosis.subject_family == case["expectedSubjectFamily"]
    assert len(result.candidates) == 3
    assert all(
        candidate.problem_text != case["problem"]["problem_text"]
        for candidate in result.candidates
    )
    assert all(candidate.source_chunk_keys for candidate in result.candidates)
    assert all(
        candidate.subject_family == case["expectedSubjectFamily"]
        for candidate in result.candidates
    )
    assert [call.schema for call in fake_llm.calls] == [
        "AlignmentResult",
        "HypothesisList",
        "DiagnosisVerdict",
        "CandidateBatch",
        "EvidenceReviewBatch",
    ]
    fake_llm.assert_consumed()
