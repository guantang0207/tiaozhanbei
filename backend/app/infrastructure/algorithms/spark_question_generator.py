from __future__ import annotations

from typing import Protocol

from app.algorithms.contracts import (
    ChunkLocator,
    ChunkReference,
    ExtractedChunk,
    KnowledgePointOutput,
)
from app.algorithms.spark_questions import GeneratedQuestionDraft
from app.domain.practice.entities import (
    PracticeQuestion,
    PracticeSet,
    QuestionKind,
    QuestionOption,
)
from app.ports.practice import QuestionGenerationRequest


class LegacyQuestionGenerator(Protocol):
    def generate(
        self,
        point: KnowledgePointOutput,
        evidence_chunks: list[ExtractedChunk],
        previous_stems: list[str],
        round_number: int,
    ) -> list[GeneratedQuestionDraft]: ...


class SparkQuestionGeneratorAdapter:
    def __init__(self, generator: LegacyQuestionGenerator) -> None:
        self._generator = generator

    def generate(self, request: QuestionGenerationRequest) -> PracticeSet:
        evidence_chunks = [
            ExtractedChunk(
                key=chunk.key,
                material_id=chunk.material_id,
                order=chunk.order,
                content=chunk.content,
                locator=ChunkLocator(
                    page_start=chunk.page_start,
                    page_end=chunk.page_end,
                    heading_path=list(chunk.heading_path),
                ),
                char_count=len(chunk.content),
            )
            for chunk in request.evidence_chunks
        ]
        point = KnowledgePointOutput(
            key=request.knowledge_point_id,
            name=request.knowledge_point_name,
            summary=request.knowledge_point_summary,
            difficulty=request.difficulty,
            chunk_refs=[
                ChunkReference(chunk_key=chunk.key, relevance=1)
                for chunk in request.evidence_chunks
            ],
        )
        drafts = self._generator.generate(
            point,
            evidence_chunks,
            list(request.previous_stems),
            request.round,
        )
        questions = tuple(
            self._to_domain_question(request, index, draft)
            for index, draft in enumerate(drafts)
        )
        return PracticeSet.create(
            request.knowledge_point_id,
            request.planned_for,
            request.round,
            questions,
        )

    @staticmethod
    def _to_domain_question(
        request: QuestionGenerationRequest,
        index: int,
        draft: GeneratedQuestionDraft,
    ) -> PracticeQuestion:
        options = tuple(
            QuestionOption(option.key, option.text, option.correct)
            for option in (draft.options or ())
        )
        return PracticeQuestion(
            key=f"{request.knowledge_point_id}:r{request.round}:q{index + 1}",
            kind=QuestionKind(draft.type),
            stem=draft.question,
            options=options,
            answer=draft.answer,
            hint=draft.hint,
            explanation=draft.explanation,
            difficulty=draft.difficulty,
            knowledge_point_keys=(request.knowledge_point_id,),
            source_chunk_keys=tuple(chunk.key for chunk in request.evidence_chunks),
        )
