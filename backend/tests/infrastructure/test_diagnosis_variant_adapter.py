from datetime import UTC, datetime

import pytest

from app.algorithms.contracts import (
    ChunkLocator,
    ChunkReference,
    ExtractedChunk,
    KnowledgePointOutput,
    LearnerErrorEvidence,
    QuestionOptionOutput,
    QuestionOutput,
    VariantConstraints,
    VariantCourseContext,
    VariantGenerationContext,
)
from app.infrastructure.algorithms.diagnosis_variant_adapter import DiagnosisVariantAdapter
from diagnosis_variant.schemas import (
    AlgorithmGenerationResult,
    DiagnosisVerdict,
    VariantCandidate,
)


def candidate(
    candidate_id: str = "candidate-model-id", **overrides: object
) -> VariantCandidate:
    payload: dict[str, object] = {
        "candidate_id": candidate_id,
        "question_type": "choice",
        "problem_text": "后序遍历最后访问哪个结点？",
        "options": [
            {"key": "A", "text": "根结点", "correct": True},
            {"key": "B", "text": "叶结点", "correct": False},
        ],
        "standard_answer": "A",
        "hint": "想一想根结点何时被访问。",
        "standard_solution": "后序遍历最后访问根结点。",
        "knowledge_point_keys": ["kp-tree"],
        "source_chunk_keys": ["chunk-tree"],
        "difficulty": 3,
        "estimated_seconds": 80,
        "variant_strategy": "change_context",
        "subject_family": "programming",
        "diagnosis_summary": "针对遍历顺序误解进行训练",
        "generation_config": {"round": 1},
    }
    payload.update(overrides)
    return VariantCandidate.model_validate(payload)


def algorithm_result(*candidates: VariantCandidate) -> AlgorithmGenerationResult:
    return AlgorithmGenerationResult(
        candidates=list(candidates),
        diagnosis=DiagnosisVerdict(
            problem_id="question-1",
            subject_family="programming",
            error_type="concept_misunderstanding",
            error_description="混淆了遍历顺序。",
            target_knowledge_point_keys=["kp-tree"],
            confidence=0.91,
            evidence_sufficient=True,
        ),
        validation_summary={"accepted_count": len(candidates), "generation_rounds": 1},
        warnings=["审查结果已收敛"],
    )


class FakeService:
    def __init__(self, result: AlgorithmGenerationResult) -> None:
        self.result = result
        self.calls: list[dict[str, object]] = []

    def generate(self, problem, count, constraints, on_progress=None):
        self.calls.append(
            {
                "problem": problem,
                "count": count,
                "constraints": constraints,
                "on_progress": on_progress,
            }
        )
        return self.result


def make_context(
    *,
    submission_id: str = "submission-1",
    point_keys: list[str] | None = None,
    chunk_keys: list[str] | None = None,
) -> VariantGenerationContext:
    points = [
        KnowledgePointOutput(
            key="kp-tree",
            name="树的遍历",
            summary="前序、中序和后序遍历具有不同访问次序。",
            chunk_refs=[ChunkReference(chunk_key="chunk-tree", relevance=1)],
        ),
        KnowledgePointOutput(
            key="kp-graph",
            name="图的遍历",
            summary="广度优先和深度优先遍历图。",
            chunk_refs=[ChunkReference(chunk_key="chunk-graph", relevance=1)],
        ),
    ]
    chunks = [
        ExtractedChunk(
            key="chunk-tree",
            material_id="material-1",
            order=0,
            content="前序遍历先访问根结点，后序遍历最后访问根结点。",
            locator=ChunkLocator(page_start=4, page_end=4, heading_path=["树"]),
            char_count=24,
        ),
        ExtractedChunk(
            key="chunk-graph",
            material_id="material-1",
            order=1,
            content="广度优先遍历使用队列。",
            locator=ChunkLocator(page_start=8, page_end=8, heading_path=["图"]),
            char_count=11,
        ),
    ]
    return VariantGenerationContext(
        course=VariantCourseContext(
            id="course-1",
            name="数据结构",
            goal="掌握树和图",
            knowledge_points=points,
            chunks=chunks,
        ),
        question=QuestionOutput(
            key="question-1",
            type="choice",
            question="前序遍历首先访问哪个结点？",
            options=[
                QuestionOptionOutput(key="A", text="根结点", correct=True),
                QuestionOptionOutput(key="B", text="叶结点", correct=False),
            ],
            answer="A",
            hint="回忆访问顺序。",
            explanation="前序遍历先访问根结点。",
            knowledge_point_keys=point_keys or ["kp-tree"],
            source_chunk_keys=chunk_keys or ["chunk-tree"],
            difficulty=2,
            estimated_seconds=60,
            chapter="树",
        ),
        learner_error=LearnerErrorEvidence(
            submission_id=submission_id,
            answer="B",
            used_hint=True,
            submitted_at=datetime(2026, 8, 21, 9, 0, tzinfo=UTC),
            solution_steps=["选择叶结点"],
        ),
    )


def test_adapter_maps_only_referenced_context_and_preserves_candidate_fields() -> None:
    service = FakeService(algorithm_result(candidate()))
    adapter = DiagnosisVariantAdapter(
        service,
        provider="diagnosis_dashscope",
        model="qwen-variant-test",
        evidence_char_limit=500,
    )
    def progress(stage, percentage):
        return None

    result = adapter.generate(
        context=make_context(),
        count=1,
        constraints=VariantConstraints(difficulty_delta=2),
        progress=progress,
    )

    assert len(service.calls) == 1
    call = service.calls[0]
    problem = call["problem"]
    assert problem.problem_id == "question-1"
    assert problem.student_answer == "B"
    assert problem.student_solution_steps == ["选择叶结点"]
    assert problem.used_hint is True
    assert problem.course_name == "数据结构"
    assert [concept.key for concept in problem.knowledge_concepts] == ["kp-tree"]
    assert [evidence.key for evidence in problem.source_evidence] == ["chunk-tree"]
    assert "page_start" in problem.source_evidence[0].locator
    assert call["count"] == 1
    assert call["constraints"].difficulty_delta == 2
    assert call["on_progress"] is progress

    variant = result.variants[0]
    assert variant.key == "variant-65f1ca348f776600d1f5b0c0e92326a8"
    assert variant.key != "candidate-model-id"
    assert variant.options == [
        QuestionOptionOutput(key="A", text="根结点", correct=True),
        QuestionOptionOutput(key="B", text="叶结点", correct=False),
    ]
    assert variant.answer == "A"
    assert variant.hint == "想一想根结点何时被访问。"
    assert variant.explanation == "后序遍历最后访问根结点。"
    assert variant.knowledge_point_keys == ["kp-tree"]
    assert variant.source_chunk_keys == ["chunk-tree"]
    assert variant.difficulty == 3
    assert variant.estimated_seconds == 80
    assert variant.chapter == "树"
    assert variant.parent_question_id == "question-1"
    assert variant.variant_strategy == "change_context"
    assert result.warnings == ["审查结果已收敛"]
    assert result.metadata.model_dump() == {
        "requested_count": 1,
        "generated_count": 1,
        "algorithm_version": "diagnosis-dashscope-v1",
        "provider": "diagnosis_dashscope",
        "model": "qwen-variant-test",
        "subject_family": "programming",
        "diagnosis_type": "concept_misunderstanding",
        "source_submission_id": "submission-1",
        "validation_summary": {"accepted_count": 1, "generation_rounds": 1},
    }


def test_adapter_applies_one_deterministic_total_budget_without_emptying_evidence() -> None:
    service = FakeService(algorithm_result(candidate()))
    context = make_context(
        point_keys=["kp-tree", "kp-graph"],
        chunk_keys=["chunk-tree", "chunk-graph"],
    )
    adapter = DiagnosisVariantAdapter(service, evidence_char_limit=4)

    adapter.generate(context=context, count=1)

    problem = service.calls[0]["problem"]
    texts = [concept.description for concept in problem.knowledge_concepts] + [
        evidence.content for evidence in problem.source_evidence
    ]
    assert texts == ["前", "广", "前", "广"]
    assert sum(map(len, texts)) == 4
    assert all(texts)
    assert [evidence.key for evidence in problem.source_evidence] == [
        "chunk-tree",
        "chunk-graph",
    ]
    assert all(evidence.locator for evidence in problem.source_evidence)


def test_adapter_rejects_insufficient_budget_before_service_call() -> None:
    service = FakeService(algorithm_result(candidate()))
    adapter = DiagnosisVariantAdapter(service, evidence_char_limit=1)

    with pytest.raises(ValueError, match="evidence character budget"):
        adapter.generate(context=make_context(), count=1)

    assert service.calls == []


def test_adapter_keys_are_repeatable_and_submission_scoped_even_for_duplicate_model_ids() -> None:
    duplicate_candidates = algorithm_result(
        candidate("reused"),
        candidate("reused", problem_text="另一个题干"),
    )
    service = FakeService(duplicate_candidates)
    adapter = DiagnosisVariantAdapter(service)

    first = adapter.generate(context=make_context(), count=2)
    repeated = adapter.generate(context=make_context(), count=2)
    other_submission = adapter.generate(
        context=make_context(submission_id="submission-2"), count=2
    )

    first_keys = [variant.key for variant in first.variants]
    assert first_keys == [variant.key for variant in repeated.variants]
    assert len(set(first_keys)) == 2
    assert set(first_keys).isdisjoint(variant.key for variant in other_submission.variants)


def test_adapter_metadata_never_persists_model_controlled_summary_text() -> None:
    sentinel = "SYSTEM_SECRET answer=B chunk=FULL_SOURCE"
    unsafe = algorithm_result(candidate()).model_copy(
        update={
            "validation_summary": {
                "requested_count": True,
                "accepted_count": sentinel,
                "rejected_count": 2,
                "generation_rounds": 1,
                "rejection_reasons": [sentinel],
                "rejection_reason_counts": {sentinel: 1},
                sentinel: 9,
                "nested": {"model_text": sentinel},
            }
        }
    )
    service = FakeService(unsafe)

    result = DiagnosisVariantAdapter(service).generate(context=make_context(), count=1)

    serialized = result.metadata.model_dump_json()
    assert result.metadata.validation_summary == {
        "rejected_count": 2,
        "generation_rounds": 1,
    }
    assert sentinel not in serialized
    assert "rejection_reasons" not in serialized
    assert "rejection_reason_counts" not in serialized
    assert "nested" not in serialized
