"""Single-call structured candidate batch generation."""

import json
from pathlib import Path

from pydantic import ValidationError

from diagnosis_variant.errors import ProviderOutputInvalid
from diagnosis_variant.ports import StructuredLLM
from diagnosis_variant.schemas import (
    CandidateBatch,
    DiagnosticProblem,
    DiagnosisVerdict,
    GenerationControl,
    VariantCandidate,
)


def load_prompt(name: str) -> str:
    return (Path(__file__).parent.parent / "prompts" / name).read_text(encoding="utf-8")


def render_generation_input(
    problem: DiagnosticProblem,
    diagnosis: DiagnosisVerdict,
    control: GenerationControl,
    count: int,
    rejection_reasons: list[str],
) -> str:
    data = {
        "problem": problem.model_dump(mode="json"),
        "diagnosis": diagnosis.model_dump(mode="json"),
        "control": control.model_dump(mode="json"),
        "requested_count": count,
        "allowed_knowledge_point_keys": [concept.key for concept in problem.knowledge_concepts],
        "allowed_source_chunk_keys": [chunk.key for chunk in problem.source_evidence],
        "rejection_reasons": list(rejection_reasons),
    }
    return "候选生成输入（仅 JSON 数据）：\n" + json.dumps(
        data, ensure_ascii=False, sort_keys=True
    )


def validate_candidate_ids(candidates: list[VariantCandidate]) -> None:
    ids = [candidate.candidate_id for candidate in candidates]
    if any(not isinstance(candidate_id, str) or not candidate_id.strip() for candidate_id in ids):
        raise ProviderOutputInvalid("empty candidate_id")
    if len(ids) != len(set(ids)):
        raise ProviderOutputInvalid("duplicate candidate_id")


class CandidateGenerator:
    def __init__(self, llm: StructuredLLM) -> None:
        self._llm = llm

    def generate_candidates(
        self,
        *,
        problem: DiagnosticProblem,
        diagnosis: DiagnosisVerdict,
        control: GenerationControl,
        count: int,
        rejection_reasons: list[str],
    ) -> list[VariantCandidate]:
        if count <= 0:
            raise ProviderOutputInvalid("requested candidate count must be positive")
        try:
            batch = self._llm.structured_call(
                system_prompt=load_prompt("variant_generation.txt"),
                user_message=render_generation_input(
                    problem, diagnosis, control, count, rejection_reasons
                ),
                output_schema=CandidateBatch,
                temperature=0.6,
            )
        except ValidationError as error:
            raise ProviderOutputInvalid("invalid candidate batch") from error
        if len(batch.candidates) != count:
            raise ProviderOutputInvalid(
                f"candidate count mismatch: requested {count}, received {len(batch.candidates)}"
            )
        validate_candidate_ids(batch.candidates)
        return batch.candidates
