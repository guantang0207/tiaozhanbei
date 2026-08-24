"""Dependency-light default algorithms backed by the user's source material.

These implementations deliberately avoid fixed demo courses/questions.  Every
knowledge point, plan task and question is derived from uploaded text.  Teams
can replace any implementation through the public registry without changing
the worker or API contracts.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, timedelta
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from app.algorithms import registry
from app.algorithms.contracts import (
    VARIANT_ALGORITHM_VERSION,
    ChunkLocator,
    ChunkReference,
    CourseInput,
    ExtractedChunk,
    ExtractionMetrics,
    ExtractionResult,
    KnowledgePointOutput,
    KnowledgeRelationOutput,
    LearnerState,
    MaterialInput,
    MaterialProcessingOutput,
    PlanStageOutput,
    PlanningContext,
    PracticePlanResult,
    PracticeTaskOutput,
    QuestionOptionOutput,
    QuestionOutput,
    VariantConstraints,
    VariantGenerationContext,
    VariantGenerationResult,
    VariantMetadata,
    VariantProgressReporter,
)
from app.algorithms.spark_questions import SparkQuestionGenerator


def _stable_key(*parts: str) -> str:
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:20]
    return f"local-{digest}"


def _decode_text(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"无法识别文本编码: {path.name}")


def _read_docx(path: Path) -> str:
    with ZipFile(path) as archive:
        document = ElementTree.fromstring(archive.read("word/document.xml"))
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs: list[str] = []
    for paragraph in document.iter(f"{namespace}p"):
        text = "".join(node.text or "" for node in paragraph.iter(f"{namespace}t"))
        if text.strip():
            paragraphs.append(text.strip())
    return "\n\n".join(paragraphs)


def _read_pdf(path: Path) -> tuple[str, int]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - package install contract
        raise RuntimeError("PDF 解析依赖 pypdf 未安装") from exc
    reader = PdfReader(str(path))
    text = "\n\n".join((page.extract_text() or "").strip() for page in reader.pages)
    return text, len(reader.pages)


def _read_material(material: MaterialInput) -> tuple[str, int | None]:
    path = Path(material.path)
    suffix = path.suffix.casefold()
    if suffix in {".txt", ".md", ".markdown"}:
        return _decode_text(path), None
    if suffix == ".docx":
        return _read_docx(path), None
    if suffix == ".pdf":
        return _read_pdf(path)
    raise ValueError(f"当前知识提取器不支持解析 {suffix or '未知格式'} 资料")


def _split_text(text: str, *, max_chars: int = 1200) -> list[str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", normalized) if part.strip()]
    chunks: list[str] = []
    buffer = ""
    for paragraph in paragraphs:
        if len(paragraph) > max_chars:
            if buffer:
                chunks.append(buffer)
                buffer = ""
            chunks.extend(
                paragraph[index : index + max_chars]
                for index in range(0, len(paragraph), max_chars)
            )
        elif not buffer:
            buffer = paragraph
        elif len(buffer) + len(paragraph) + 2 <= max_chars:
            buffer = f"{buffer}\n\n{paragraph}"
        else:
            chunks.append(buffer)
            buffer = paragraph
    if buffer:
        chunks.append(buffer)
    return chunks


def _point_name(content: str, order: int) -> str:
    first_line = content.splitlines()[0].strip()
    heading = re.sub(r"^#{1,6}\s*", "", first_line).strip(" ：:。,.，")
    if len(heading) > 40:
        heading = re.split(r"[。！？!?；;]", content, maxsplit=1)[0]
    heading = re.sub(r"\s+", " ", heading).strip(" ：:。,.，")[:60]
    return heading or f"资料知识点 {order}"


def _summary(content: str) -> str:
    compact = re.sub(r"\s+", " ", content).strip()
    return compact[:300]


class SourceMaterialKnowledgeExtractor:
    """Extract traceable chunks and knowledge points from uploaded documents."""

    def extract_and_split(
        self, *, files: list[MaterialInput], course: CourseInput
    ) -> ExtractionResult:
        chunks: list[ExtractedChunk] = []
        points: list[KnowledgePointOutput] = []
        materials: list[MaterialProcessingOutput] = []
        used_names: set[str] = set()

        for material in files:
            text, page_count = _read_material(material)
            parts = _split_text(text)
            if not parts:
                raise ValueError(f"资料没有可提取的文本内容: {material.name}")
            materials.append(
                MaterialProcessingOutput(
                    material_id=material.material_id,
                    page_count=page_count,
                )
            )
            for order, content in enumerate(parts):
                chunk_key = _stable_key(material.material_id, "chunk", str(order))
                chunks.append(
                    ExtractedChunk(
                        key=chunk_key,
                        material_id=material.material_id,
                        order=order,
                        content=content,
                        locator=ChunkLocator(),
                        char_count=len(content),
                        content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                        metadata={"sourceName": material.name},
                    )
                )
                base_name = _point_name(content, len(points) + 1)
                name = base_name
                suffix = 2
                while name in used_names:
                    name = f"{base_name[:54]}（{suffix}）"
                    suffix += 1
                used_names.add(name)
                points.append(
                    KnowledgePointOutput(
                        key=_stable_key(course.id, material.material_id, "point", str(order)),
                        name=name,
                        summary=_summary(content),
                        level=0,
                        importance=0.5,
                        difficulty=1,
                        tags=[Path(material.name).suffix.lstrip(".").casefold() or "text"],
                        chunk_refs=[ChunkReference(chunk_key=chunk_key, relevance=1.0)],
                    )
                )

        relations = [
            KnowledgeRelationOutput(
                source_key=points[index - 1].key,
                target_key=points[index].key,
                type="prerequisite",
                weight=0.6,
                description="按资料出现顺序形成的学习先后关系",
            )
            for index in range(1, len(points))
        ]
        return ExtractionResult(
            chunks=chunks,
            knowledge_points=points,
            relations=relations,
            materials=materials,
            metrics=ExtractionMetrics(
                material_count=len(files),
                chunk_count=len(chunks),
                knowledge_point_count=len(points),
                relation_count=len(relations),
            ),
            metadata={"provider": "source-material-default"},
        )


class EvidencePracticePlanner:
    """Build daily practice rounds from persisted evidence and Spark drafts."""

    def __init__(self, question_generator: SparkQuestionGenerator) -> None:
        self._question_generator = question_generator

    def generate(
        self,
        *,
        course: CourseInput,
        knowledge_points: list[KnowledgePointOutput],
        chunks: list[ExtractedChunk],
        learner_state: LearnerState,
        context: PlanningContext | None = None,
    ) -> PracticePlanResult:
        context = context or PlanningContext(planned_start=date.today())
        chunk_by_key = {chunk.key: chunk for chunk in chunks}
        target_keys = set(context.target_knowledge_point_keys)
        selected_points = sorted(
            (
                point
                for point in knowledge_points
                if learner_state.proficiencies.get(point.key, 0) < 3
                and (not target_keys or point.key in target_keys)
            ),
            key=lambda point: (point.level, point.key),
        )
        stages: list[PlanStageOutput] = []
        tasks: list[PracticeTaskOutput] = []
        for order, point in enumerate(selected_points, start=1):
            ordered_refs = sorted(
                (ref for ref in point.chunk_refs if ref.chunk_key in chunk_by_key),
                key=lambda ref: (-ref.relevance, ref.chunk_key),
            )
            source_keys = list(
                dict.fromkeys(ref.chunk_key for ref in ordered_refs)
            )
            if not source_keys:
                raise ValueError(f"知识点缺少有效资料引用: {point.name}")
            round_number = context.rounds.get(point.key, 1)
            round_key = str(round_number)
            evidence_chunks = [chunk_by_key[key] for key in source_keys]
            drafts = self._question_generator.generate(
                point,
                evidence_chunks,
                context.previous_stems.get(point.key, []),
                round_number,
            )
            stage_key = _stable_key(course.id, "stage", point.key, round_key)
            task_key = _stable_key(course.id, "task", point.key, round_key)
            estimated_minutes = max(5, min(30, len(chunk_by_key[source_keys[0]].content) // 120))
            stages.append(
                PlanStageOutput(
                    key=stage_key,
                    order=order,
                    title=point.name,
                    description=point.summary,
                    knowledge_point_keys=[point.key],
                    estimated_minutes=estimated_minutes,
                    target_question_count=len(drafts),
                )
            )
            questions = [
                QuestionOutput(
                    key=_stable_key(
                        course.id,
                        "question",
                        point.key,
                        round_key,
                        str(question_index),
                    ),
                    type=draft.type,
                    question=draft.question,
                    options=(
                        [
                            QuestionOptionOutput(
                                key=option.key,
                                text=option.text,
                                correct=option.correct,
                            )
                            for option in draft.options
                        ]
                        if draft.options is not None
                        else None
                    ),
                    answer=draft.answer,
                    hint=draft.hint,
                    explanation=draft.explanation,
                    knowledge_point_keys=[point.key],
                    source_chunk_keys=source_keys,
                    difficulty=draft.difficulty,
                    estimated_seconds=max(30, estimated_minutes * 20),
                    chapter=point.name,
                )
                for question_index, draft in enumerate(drafts, start=1)
            ]
            tasks.append(
                PracticeTaskOutput(
                    key=task_key,
                    stage_key=stage_key,
                    order=order,
                    title=point.name,
                    knowledge_point_keys=[point.key],
                    source_chunk_keys=source_keys,
                    estimated_minutes=estimated_minutes,
                    target_question_count=len(questions),
                    planned_for=(
                        context.planned_start + timedelta(days=order - 1)
                        if context.mode == "initial"
                        else context.planned_start
                    ),
                    round=round_number,
                    questions=questions,
                )
            )
        return PracticePlanResult(
            stages=stages,
            tasks=tasks,
            metadata={"provider": "spark-daily-practice", "mode": context.mode},
        )


class EvidenceVariantGenerator:
    """Create traceable restatements of an existing evidence-backed question."""

    STRATEGIES = ("change_context", "target_misconception", "increase_difficulty")

    def generate(
        self,
        *,
        context: VariantGenerationContext,
        count: int = 3,
        constraints: VariantConstraints | None = None,
        progress: VariantProgressReporter | None = None,
    ) -> VariantGenerationResult:
        del constraints
        question = context.question
        if progress is not None:
            progress("generating", 20)
        variants: list[QuestionOutput] = []
        for index in range(count):
            strategy = self.STRATEGIES[index % len(self.STRATEGIES)]
            variants.append(
                QuestionOutput(
                    key=_stable_key(question.key, "variant", str(index)),
                    type=question.type,
                    question=f"变式 {index + 1}：请结合原资料重新作答。\n{question.question}",
                    options=question.options,
                    answer=question.answer,
                    hint=question.hint,
                    explanation=question.explanation,
                    knowledge_point_keys=question.knowledge_point_keys,
                    source_chunk_keys=question.source_chunk_keys,
                    difficulty=min(5, question.difficulty + (1 if index == 2 else 0)),
                    estimated_seconds=question.estimated_seconds,
                    chapter=question.chapter,
                    parent_question_id=question.key,
                    variant_strategy=strategy,
                )
            )
        return VariantGenerationResult(
            original_question_id=question.key,
            variants=variants,
            metadata=VariantMetadata(
                requested_count=count,
                generated_count=len(variants),
                algorithm_version=VARIANT_ALGORITHM_VERSION,
                provider="evidence_test",
                model="deterministic",
                subject_family="general",
                diagnosis_type="insufficient_evidence",
                source_submission_id=context.learner_error.submission_id,
                validation_summary={
                    "requested_count": count,
                    "accepted_count": len(variants),
                    "rejected_count": 0,
                    "generation_rounds": 1,
                },
            ),
        )


def register_default_algorithms(
    question_generator: SparkQuestionGenerator | None = None,
) -> None:
    registry.register_knowledge_extractor(SourceMaterialKnowledgeExtractor())
    if question_generator is not None:
        registry.register_practice_planner(EvidencePracticePlanner(question_generator))
