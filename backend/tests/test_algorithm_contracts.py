import hashlib
from datetime import date

import pytest
from pydantic import ValidationError
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.algorithms.contracts import (
    ChunkLocator,
    ChunkReference,
    CourseInput,
    ExtractedChunk,
    ExtractionResult,
    KnowledgePointOutput,
    KnowledgeRelationOutput,
    LearnerState,
    MaterialInput,
    PlanStageOutput,
    PlanningContext,
    PracticePlanResult,
    PracticeTaskOutput,
    QuestionOptionOutput,
    QuestionOutput,
    VariantGenerationResult,
    VariantMetadata,
)
from app.algorithms.defaults import SourceMaterialKnowledgeExtractor


def sample_chunk() -> ExtractedChunk:
    return ExtractedChunk(
        key="chunk-1",
        material_id="material-1",
        order=0,
        content="函数极限描述函数值的变化趋势。",
        locator=ChunkLocator(page_start=1, page_end=2, heading_path=["函数与极限"]),
        char_count=16,
        token_count=10,
        content_hash="sha256:test",
    )


def sample_point() -> KnowledgePointOutput:
    return KnowledgePointOutput(
        key="kp-limit",
        name="函数极限",
        summary="描述函数值在自变量趋近某一点时的变化趋势。",
        importance=0.9,
        difficulty=2,
        chunk_refs=[ChunkReference(chunk_key="chunk-1", relevance=0.95)],
    )


def sample_question(**overrides: object) -> QuestionOutput:
    data = {
        "key": "question-1",
        "type": "choice",
        "question": "当 x 趋近于 1 时，2x+1 的极限是多少？",
        "options": [
            QuestionOptionOutput(key="A", text="1", correct=False),
            QuestionOptionOutput(key="B", text="2", correct=False),
            QuestionOptionOutput(key="C", text="3", correct=True),
        ],
        "answer": "C",
        "explanation": "线性函数连续，直接代入得到 3。",
        "knowledge_point_keys": ["kp-limit"],
        "source_chunk_keys": ["chunk-1"],
        "difficulty": 1,
    }
    data.update(overrides)
    return QuestionOutput.model_validate(data)


def test_extraction_result_validates_and_serializes_camel_case() -> None:
    result = ExtractionResult(
        chunks=[sample_chunk()],
        knowledge_points=[sample_point()],
        relations=[],
    )

    payload = result.model_dump(mode="json", by_alias=True)
    assert payload["schemaVersion"] == "1.0"
    assert payload["knowledgePoints"][0]["chunkRefs"][0]["chunkKey"] == "chunk-1"


def test_extraction_rejects_unknown_references() -> None:
    point = sample_point().model_copy(
        update={"chunk_refs": [ChunkReference(chunk_key="missing", relevance=1)]}
    )
    with pytest.raises(ValidationError, match="unknown chunk reference"):
        ExtractionResult(chunks=[sample_chunk()], knowledge_points=[point])


def test_extraction_rejects_invalid_relation_endpoints() -> None:
    relation = KnowledgeRelationOutput(
        source_key="kp-limit",
        target_key="missing",
        type="prerequisite",
    )
    with pytest.raises(ValidationError, match="relation endpoints"):
        ExtractionResult(
            chunks=[sample_chunk()],
            knowledge_points=[sample_point()],
            relations=[relation],
        )


def test_choice_answer_must_match_correct_option() -> None:
    with pytest.raises(ValidationError, match="answer must match"):
        sample_question(answer="A")


def test_practice_plan_validates_stage_references() -> None:
    result = PracticePlanResult(
        stages=[
            PlanStageOutput(
                key="stage-1",
                order=1,
                title="函数与极限",
                knowledge_point_keys=["kp-limit"],
                estimated_minutes=30,
                target_question_count=5,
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
                estimated_minutes=30,
                target_question_count=5,
                planned_for=date(2026, 8, 12),
                round=2,
                questions=[sample_question()],
            )
        ],
    )
    assert result.tasks[0].questions[0].answer == "C"


def test_variant_result_requires_parent_and_strategy() -> None:
    variant = sample_question(
        key="variant-1",
        parent_question_id="question-db-id",
        variant_strategy="change_parameters",
    )
    result = VariantGenerationResult(
        original_question_id="question-db-id",
        variants=[variant],
        metadata=VariantMetadata(
            requested_count=3,
            generated_count=1,
            algorithm_version="0.1.0",
            provider="diagnosis_dashscope",
            model="qwen-plus",
            subject_family="math",
            diagnosis_type="calculation_error",
            source_submission_id="submission-1",
            validation_summary={"accepted_count": 1},
        ),
        warnings=["仅生成 1 道通过校验的变式题"],
    )
    assert result.metadata.generated_count == 1


def test_input_models_accept_camel_case() -> None:
    course = CourseInput.model_validate({"id": "course-1", "name": "高等数学", "goal": "掌握极限"})
    state = LearnerState.model_validate({"dailyMinutes": 30, "proficiencies": {"kp-limit": 1}})
    assert course.name == "高等数学"
    assert state.daily_minutes == 30


def test_planning_context_accepts_round_and_history_maps() -> None:
    context = PlanningContext.model_validate(
        {
            "mode": "follow_up",
            "targetKnowledgePointKeys": ["kp-limit"],
            "plannedStart": "2026-08-12",
            "rounds": {"kp-limit": 3},
            "previousStems": {"kp-limit": ["旧题干"]},
        }
    )

    assert context.planned_start == date(2026, 8, 12)
    assert context.rounds == {"kp-limit": 3}
    assert context.previous_stems == {"kp-limit": ["旧题干"]}


def test_default_extractor_reads_a_real_pdf(tmp_path) -> None:
    pdf_path = tmp_path / "limits.pdf"
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 72 200 Td (Calculus limits and continuity) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(content)
    with pdf_path.open("wb") as output:
        writer.write(output)

    raw = pdf_path.read_bytes()
    result = SourceMaterialKnowledgeExtractor().extract_and_split(
        course=CourseInput(id="course-pdf", name="PDF课程", goal="验证 PDF 解析"),
        files=[
            MaterialInput(
                material_id="material-pdf",
                name=pdf_path.name,
                path=str(pdf_path),
                content_type="application/pdf",
                size_bytes=len(raw),
                checksum_sha256=hashlib.sha256(raw).hexdigest(),
            )
        ],
    )

    assert result.materials[0].page_count == 1
    assert "Calculus limits" in result.chunks[0].content
    assert result.knowledge_points[0].chunk_refs[0].chunk_key == result.chunks[0].key
