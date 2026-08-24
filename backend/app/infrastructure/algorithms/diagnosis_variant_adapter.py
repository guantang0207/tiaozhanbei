"""Backend adapter for diagnosis-driven, evidence-validated variants."""

from __future__ import annotations

import hashlib
import json
from typing import Protocol

from app.algorithms.contracts import (
    QuestionOptionOutput,
    QuestionOutput,
    VariantConstraints,
    VARIANT_ALGORITHM_VERSION,
    VariantGenerationContext,
    VariantGenerationResult,
    VariantMetadata,
    VariantProgressReporter,
)
from diagnosis_variant.schemas import (
    AlgorithmGenerationResult,
    DiagnosticProblem,
    GenerationConstraints,
    KnowledgeConcept,
    QuestionOption,
    SourceEvidence,
    VariantCandidate,
)


_SUMMARY_NUMERIC_RULES = {
    "requested_count": lambda value: value > 0,
    "accepted_count": lambda value: value >= 0,
    "rejected_count": lambda value: value >= 0,
    "generation_rounds": lambda value: value > 0,
}


class DiagnosisVariantService(Protocol):
    def generate(
        self,
        problem: DiagnosticProblem,
        count: int,
        constraints: GenerationConstraints,
        on_progress: VariantProgressReporter | None = None,
    ) -> AlgorithmGenerationResult: ...


def _stable_variant_key(
    context: VariantGenerationContext,
    candidate: VariantCandidate,
    index: int,
) -> str:
    identity = "\0".join(
        (
            context.learner_error.submission_id,
            context.question.key,
            candidate.candidate_id,
            str(index),
        )
    )
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]
    return f"variant-{digest}"


def _truncate_texts(texts: list[str], limit: int) -> list[str]:
    normalized = [text.strip() for text in texts]
    if any(not text for text in normalized):
        raise ValueError("variant evidence content must be non-empty")
    if limit < len(normalized):
        raise ValueError(
            "evidence character budget is too small to preserve every referenced item"
        )

    lengths = [1] * len(normalized)
    remaining = limit - len(normalized)
    while remaining:
        changed = False
        for index, text in enumerate(normalized):
            if lengths[index] >= len(text):
                continue
            lengths[index] += 1
            remaining -= 1
            changed = True
            if remaining == 0:
                break
        if not changed:
            break
    return [text[:length] for text, length in zip(normalized, lengths, strict=True)]


def _locator_text(locator: object) -> str:
    payload = locator.model_dump(mode="json", exclude_none=True)
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


class DiagnosisVariantAdapter:
    def __init__(
        self,
        service: DiagnosisVariantService,
        *,
        provider: str = "diagnosis_dashscope",
        model: str = "qwen-plus",
        evidence_char_limit: int = 12_000,
    ) -> None:
        normalized_provider = provider.strip() if isinstance(provider, str) else ""
        normalized_model = model.strip() if isinstance(model, str) else ""
        if not normalized_provider:
            raise ValueError("variant provider must be non-empty")
        if not normalized_model:
            raise ValueError("variant model must be non-empty")
        if type(evidence_char_limit) is not int or evidence_char_limit <= 0:
            raise ValueError("evidence_char_limit must be a positive integer")
        self._service = service
        self._provider = normalized_provider
        self._model = normalized_model
        self._evidence_char_limit = evidence_char_limit

    def generate(
        self,
        *,
        context: VariantGenerationContext,
        count: int = 3,
        constraints: VariantConstraints | None = None,
        progress: VariantProgressReporter | None = None,
    ) -> VariantGenerationResult:
        problem = self._to_problem(context)
        backend_constraints = constraints or VariantConstraints()
        result = self._service.generate(
            problem,
            count,
            GenerationConstraints.model_validate(backend_constraints.model_dump()),
            on_progress=progress,
        )
        known_points = set(context.question.knowledge_point_keys)
        known_chunks = set(context.question.source_chunk_keys)
        variants = [
            self._to_question(
                context=context,
                candidate=candidate,
                index=index,
                known_points=known_points,
                known_chunks=known_chunks,
            )
            for index, candidate in enumerate(result.candidates)
        ]
        validation_summary = {
            key: value
            for key, rule in _SUMMARY_NUMERIC_RULES.items()
            if type(value := result.validation_summary.get(key)) is int and rule(value)
        }
        return VariantGenerationResult(
            original_question_id=context.question.key,
            variants=variants,
            warnings=list(result.warnings),
            metadata=VariantMetadata(
                requested_count=count,
                generated_count=len(variants),
                algorithm_version=VARIANT_ALGORITHM_VERSION,
                provider=self._provider,
                model=self._model,
                subject_family=result.diagnosis.subject_family,
                diagnosis_type=result.diagnosis.error_type,
                source_submission_id=context.learner_error.submission_id,
                validation_summary=validation_summary,
            ),
        )

    def _to_problem(self, context: VariantGenerationContext) -> DiagnosticProblem:
        point_by_key = {point.key: point for point in context.course.knowledge_points}
        chunk_by_key = {chunk.key: chunk for chunk in context.course.chunks}
        try:
            points = [point_by_key[key] for key in context.question.knowledge_point_keys]
        except KeyError as error:
            raise ValueError(f"missing referenced knowledge point: {error.args[0]}") from error
        try:
            chunks = [chunk_by_key[key] for key in context.question.source_chunk_keys]
        except KeyError as error:
            raise ValueError(f"missing referenced source chunk: {error.args[0]}") from error

        texts = [point.summary for point in points] + [chunk.content for chunk in chunks]
        budgeted = _truncate_texts(texts, self._evidence_char_limit)
        descriptions = budgeted[: len(points)]
        contents = budgeted[len(points) :]
        options = (
            [QuestionOption.model_validate(option.model_dump()) for option in context.question.options]
            if context.question.options
            else None
        )
        return DiagnosticProblem(
            problem_id=context.question.key,
            course_name=context.course.name,
            course_goal=context.course.goal,
            question_type=context.question.type,
            problem_text=context.question.question,
            options=options,
            standard_answer=context.question.answer,
            standard_solution=context.question.explanation,
            knowledge_concepts=[
                KnowledgeConcept(key=point.key, name=point.name, description=description)
                for point, description in zip(points, descriptions, strict=True)
            ],
            source_evidence=[
                SourceEvidence(
                    key=chunk.key,
                    content=content,
                    locator=_locator_text(chunk.locator),
                )
                for chunk, content in zip(chunks, contents, strict=True)
            ],
            difficulty=context.question.difficulty,
            student_answer=context.learner_error.answer,
            student_solution_steps=context.learner_error.solution_steps,
            used_hint=context.learner_error.used_hint,
        )

    @staticmethod
    def _to_question(
        *,
        context: VariantGenerationContext,
        candidate: VariantCandidate,
        index: int,
        known_points: set[str],
        known_chunks: set[str],
    ) -> QuestionOutput:
        if not set(candidate.knowledge_point_keys).issubset(known_points):
            raise ValueError("candidate references a knowledge point outside the original question")
        if not set(candidate.source_chunk_keys).issubset(known_chunks):
            raise ValueError("candidate references a source chunk outside the original question")
        return QuestionOutput(
            key=_stable_variant_key(context, candidate, index),
            type=candidate.question_type,
            question=candidate.problem_text,
            options=(
                [
                    QuestionOptionOutput.model_validate(option.model_dump())
                    for option in candidate.options
                ]
                if candidate.options
                else None
            ),
            answer=candidate.standard_answer,
            hint=candidate.hint,
            explanation=candidate.standard_solution,
            knowledge_point_keys=candidate.knowledge_point_keys,
            source_chunk_keys=candidate.source_chunk_keys,
            difficulty=candidate.difficulty,
            estimated_seconds=candidate.estimated_seconds,
            chapter=context.question.chapter,
            parent_question_id=context.question.key,
            variant_strategy=candidate.variant_strategy,
        )
