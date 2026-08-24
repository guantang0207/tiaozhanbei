from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.algorithms import provider, registry
from app.algorithms.contracts import (
    ChunkLocator,
    ChunkReference,
    CourseInput,
    ExtractedChunk,
    KnowledgePointOutput,
    LearnerState,
    PlanningContext,
)
from app.algorithms.defaults import EvidencePracticePlanner, register_default_algorithms
from app.algorithms.pipeline import (
    build_variant_input,
    run_one_extraction_job,
    run_one_planning_job,
    run_one_variant_job,
)
from app.algorithms.spark_questions import (
    GeneratedQuestionDraft,
    GeneratedQuestionOption,
    SparkConfigurationError,
)
from app.core.config import Settings
from app.core.database import SessionLocal
from app.infrastructure.algorithms.diagnosis_variant_adapter import DiagnosisVariantAdapter
from app.main import app
from app.models import (
    AlgorithmJob,
    KnowledgePointChunk,
    Material,
    Question,
    ReviewRecord,
    SourceChunk,
    StudyPlan,
    Submission,
    Task,
    WrongAnswer,
)
from conftest import authenticate
from diagnosis_variant.schemas import (
    AlgorithmGenerationResult,
    DiagnosisVerdict,
    VariantCandidate,
)


class FakeQuestionGenerator:
    def __init__(self) -> None:
        self.calls: list[tuple[KnowledgePointOutput, list[ExtractedChunk], list[str], int]] = []

    def generate(
        self,
        point: KnowledgePointOutput,
        evidence_chunks: list[ExtractedChunk],
        previous_stems: list[str],
        round_number: int,
    ) -> list[GeneratedQuestionDraft]:
        self.calls.append((point, evidence_chunks, previous_stems, round_number))
        return [
            GeneratedQuestionDraft(
                type="choice",
                question="极限的定义关注什么？",
                options=[
                    GeneratedQuestionOption(key="A", text="变化趋势", correct=True),
                    GeneratedQuestionOption(key="B", text="函数名称", correct=False),
                    GeneratedQuestionOption(key="C", text="图像颜色", correct=False),
                    GeneratedQuestionOption(key="D", text="书写顺序", correct=False),
                ],
                answer="A",
                hint="关注自变量趋近时的函数值。",
                explanation="极限描述的是函数值的变化趋势。",
                difficulty=1,
            ),
            GeneratedQuestionDraft(
                type="choice",
                question="函数极限描述哪一类过程？",
                options=[
                    GeneratedQuestionOption(key="A", text="静态命名", correct=False),
                    GeneratedQuestionOption(key="B", text="趋近过程", correct=True),
                    GeneratedQuestionOption(key="C", text="排版过程", correct=False),
                    GeneratedQuestionOption(key="D", text="存储过程", correct=False),
                ],
                answer="B",
                hint="留意“趋近”。",
                explanation="函数极限刻画自变量趋近时的函数值。",
                difficulty=2,
            ),
            GeneratedQuestionDraft(
                type="fill",
                question="描述函数值趋近趋势的概念是____。",
                answer="函数极限",
                hint="课程中的核心概念。",
                explanation="该描述对应函数极限。",
                difficulty=1,
            ),
        ]


class FakeVariantService:
    """Replace only the external provider; adapter, worker and persistence stay real."""

    def generate(self, problem, count, constraints, on_progress=None):
        del constraints
        if on_progress:
            on_progress("diagnosing", 10)
            on_progress("generating", 45)
            on_progress("validating", 80)
        point_keys = [point.key for point in problem.knowledge_concepts]
        chunk_keys = [chunk.key for chunk in problem.source_evidence]
        candidates = [
            VariantCandidate(
                candidate_id=f"document-pipeline-{index}",
                question_type="choice",
                problem_text=f"函数值在新的趋近条件 {index} 下应关注哪种变化？",
                options=[
                    {"key": "A", "text": "变化趋势", "correct": True},
                    {"key": "B", "text": "排版颜色", "correct": False},
                ],
                standard_answer="A",
                hint="结合函数极限的资料定义。",
                standard_solution="依据课程资料，函数极限关注自变量趋近时函数值的变化趋势。",
                knowledge_point_keys=point_keys,
                source_chunk_keys=chunk_keys,
                difficulty=2,
                variant_strategy="change_conditions",
                subject_family="math",
                diagnosis_summary="针对函数极限概念误解进行训练",
            )
            for index in range(1, count + 1)
        ]
        return AlgorithmGenerationResult(
            candidates=candidates,
            diagnosis=DiagnosisVerdict(
                problem_id=problem.problem_id,
                subject_family="math",
                error_type="concept_misunderstanding",
                error_description="学生答案没有体现函数值的趋近趋势。",
                target_knowledge_point_keys=point_keys,
                confidence=0.9,
                evidence_sufficient=True,
            ),
            validation_summary={
                "requested_count": count,
                "accepted_count": len(candidates),
                "rejected_count": 0,
                "generation_rounds": 1,
            },
        )


def planner_inputs():
    course = CourseInput(id="course-calculus", name="高等数学", goal="掌握函数极限")
    point = KnowledgePointOutput(
        key="kp-limit",
        name="函数极限",
        summary="函数极限描述自变量趋近时函数值的变化趋势。",
        difficulty=2,
        chunk_refs=[ChunkReference(chunk_key="chunk-limit", relevance=1)],
    )
    chunk = ExtractedChunk(
        key="chunk-limit",
        material_id="material-calculus",
        order=0,
        content="函数极限描述自变量趋近某一点时函数值的变化趋势。",
        locator=ChunkLocator(page_start=1, page_end=1, heading_path=["函数极限"]),
        char_count=25,
    )
    context = PlanningContext(
        mode="follow_up",
        target_knowledge_point_keys=["kp-limit"],
        planned_start=date(2026, 8, 12),
        rounds={"kp-limit": 4},
        previous_stems={"kp-limit": ["上一轮题干"]},
    )
    return course, point, chunk, context


def test_planner_maps_three_generated_questions_to_one_round_task() -> None:
    generator = FakeQuestionGenerator()
    planner = EvidencePracticePlanner(generator)
    course, point, chunk, context = planner_inputs()
    other_point = KnowledgePointOutput(
        key="kp-continuity",
        name="函数连续性",
        summary="函数连续性要求极限值等于函数值。",
        difficulty=2,
        chunk_refs=[ChunkReference(chunk_key="chunk-continuity", relevance=1)],
    )
    other_chunk = ExtractedChunk(
        key="chunk-continuity",
        material_id="material-calculus",
        order=1,
        content="函数在一点连续，需要该点极限值等于函数值。",
        locator=ChunkLocator(page_start=2, page_end=2, heading_path=["函数连续性"]),
        char_count=22,
    )

    result = planner.generate(
        course=course,
        knowledge_points=[other_point, point],
        chunks=[other_chunk, chunk],
        learner_state=LearnerState(proficiencies={point.key: 2, other_point.key: 1}),
        context=context,
    )

    assert len(result.stages) == 1
    assert len(result.tasks) == 1
    task = result.tasks[0]
    assert task.target_question_count == 3
    assert task.planned_for == date(2026, 8, 12)
    assert task.round == 4
    assert [question.question for question in task.questions] == [
        "极限的定义关注什么？",
        "函数极限描述哪一类过程？",
        "描述函数值趋近趋势的概念是____。",
    ]
    assert len({question.key for question in task.questions}) == 3
    assert all(question.knowledge_point_keys == [point.key] for question in task.questions)
    assert all(question.source_chunk_keys == [chunk.key] for question in task.questions)
    assert generator.calls == [(point, [chunk], ["上一轮题干"], 4)]

    repeated = planner.generate(
        course=course,
        knowledge_points=[point],
        chunks=[chunk],
        learner_state=LearnerState(proficiencies={point.key: 2}),
        context=context,
    )
    assert [question.key for question in repeated.tasks[0].questions] == [
        question.key for question in task.questions
    ]

    next_round_context = PlanningContext(
        mode="follow_up",
        target_knowledge_point_keys=["kp-limit"],
        planned_start=date(2026, 8, 13),
        rounds={"kp-limit": 5},
        previous_stems={"kp-limit": ["本轮新增历史题干"]},
    )
    next_round = planner.generate(
        course=course,
        knowledge_points=[point],
        chunks=[chunk],
        learner_state=LearnerState(proficiencies={point.key: 2}),
        context=next_round_context,
    )
    assert {question.key for question in next_round.tasks[0].questions}.isdisjoint(
        question.key for question in task.questions
    )


def test_initial_planner_schedules_one_knowledge_point_per_day() -> None:
    generator = FakeQuestionGenerator()
    planner = EvidencePracticePlanner(generator)
    course, point, chunk, _ = planner_inputs()
    second_point = KnowledgePointOutput(
        key="kp-series",
        name="数列极限",
        summary="数列极限描述项随序号增长的趋近趋势。",
        difficulty=2,
        chunk_refs=[ChunkReference(chunk_key="chunk-series", relevance=1)],
    )
    second_chunk = ExtractedChunk(
        key="chunk-series",
        material_id="material-calculus",
        order=1,
        content="数列极限描述数列项随序号增长时的趋近趋势。",
        locator=ChunkLocator(page_start=2, page_end=2, heading_path=["数列极限"]),
        char_count=23,
    )
    planned_start = date(2026, 8, 12)

    result = planner.generate(
        course=course,
        knowledge_points=[second_point, point],
        chunks=[second_chunk, chunk],
        learner_state=LearnerState(proficiencies={point.key: 0, second_point.key: 0}),
        context=PlanningContext(mode="initial", planned_start=planned_start),
    )

    assert [task.planned_for for task in result.tasks] == [
        planned_start,
        planned_start + timedelta(days=1),
    ]


def test_planner_orders_point_evidence_by_relevance_before_generation() -> None:
    generator = FakeQuestionGenerator()
    planner = EvidencePracticePlanner(generator)
    course, point, _, context = planner_inputs()
    point = point.model_copy(
        update={
            "chunk_refs": [
                ChunkReference(chunk_key="chunk-low", relevance=0.2),
                ChunkReference(chunk_key="chunk-tie-z", relevance=0.7),
                ChunkReference(chunk_key="chunk-high", relevance=0.9),
                ChunkReference(chunk_key="chunk-tie-a", relevance=0.7),
            ]
        }
    )
    chunks = [
        ExtractedChunk(
            key=key,
            material_id="material-calculus",
            order=index,
            content=key,
            locator=ChunkLocator(),
            char_count=len(key),
        )
        for index, key in enumerate(
            ["chunk-low", "chunk-tie-z", "chunk-high", "chunk-tie-a"]
        )
    ]

    result = planner.generate(
        course=course,
        knowledge_points=[point],
        chunks=chunks,
        learner_state=LearnerState(proficiencies={point.key: 0}),
        context=context,
    )

    expected = ["chunk-high", "chunk-tie-a", "chunk-tie-z", "chunk-low"]
    assert [chunk.key for chunk in generator.calls[0][1]] == expected
    assert result.tasks[0].source_chunk_keys == expected


def test_planner_omits_mastered_points_without_generating_questions() -> None:
    generator = FakeQuestionGenerator()
    planner = EvidencePracticePlanner(generator)
    course, point, chunk, context = planner_inputs()

    result = planner.generate(
        course=course,
        knowledge_points=[point],
        chunks=[chunk],
        learner_state=LearnerState(proficiencies={point.key: 3}),
        context=context,
    )

    assert result.stages == []
    assert result.tasks == []
    assert generator.calls == []


def test_provider_defers_missing_spark_password_until_planning(monkeypatch) -> None:
    settings = Settings(_env_file=None, spark_api_password=None)
    monkeypatch.setattr(provider, "get_settings", lambda: settings)

    provider.configure_algorithms()

    course, point, chunk, context = planner_inputs()
    with pytest.raises(SparkConfigurationError, match="SPARK_API_PASSWORD 未配置"):
        registry.practice_planner.generate(
            course=course,
            knowledge_points=[point],
            chunks=[chunk],
            learner_state=LearnerState(proficiencies={point.key: 2}),
            context=context,
        )


def test_planning_job_preserves_missing_spark_password_error(monkeypatch) -> None:
    settings = Settings(_env_file=None, spark_api_password=None)
    monkeypatch.setattr(provider, "get_settings", lambda: settings)
    material_content = "# 导数\n\n导数描述函数在一点附近的瞬时变化率。".encode()

    with TestClient(app) as client:
        provider.configure_algorithms()
        authenticate(client)
        course = response_data(
            client.post("/api/courses", json={"name": "微分学", "goal": "掌握导数"}),
            201,
        )
        uploaded = response_data(
            client.post(
                f"/api/courses/{course['id']}/files",
                files={"files": ("derivative.md", material_content, "text/markdown")},
            ),
            201,
        )[0]

        with SessionLocal() as db:
            extraction = run_one_extraction_job(db)
            assert extraction is not None
            assert extraction.id == uploaded["jobId"]
            assert extraction.status == "completed"
            planning = run_one_planning_job(db)

            assert planning is not None
            assert planning.course_id == course["id"]
            assert planning.status == "failed"
            assert planning.error_code == 7001
            assert planning.error == "SPARK_API_PASSWORD 未配置"


def response_data(response, expected_status: int = 200):
    assert response.status_code == expected_status, response.text
    payload = response.json()
    assert payload["code"] == 0
    assert payload["requestId"].startswith("req-")
    assert response.headers["x-request-id"] == payload["requestId"]
    return payload["data"]


def test_upload_queues_and_persists_extraction_result() -> None:
    material_content = "# 函数极限\n\n函数极限描述自变量趋近某一点时函数值的变化趋势。".encode()
    with TestClient(app) as client:
        register_default_algorithms(FakeQuestionGenerator())
        authenticate(client)
        course = response_data(
            client.post("/api/courses", json={"name": "高等数学", "goal": "掌握函数与极限"}),
            201,
        )
        response = client.post(
            f"/api/courses/{course['id']}/files",
            headers={"Idempotency-Key": "upload-calculus-notes-0001"},
            files={
                "files": (
                    "calculus.md",
                    material_content,
                    "text/markdown",
                )
            },
        )
        upload_result = response_data(response, 201)
        uploaded = upload_result[0]
        assert uploaded["status"] == "queued"
        assert len(uploaded["sha256"]) == 64
        replayed_upload = response_data(
            client.post(
                f"/api/courses/{course['id']}/files",
                headers={"Idempotency-Key": "upload-calculus-notes-0001"},
                files={
                    "files": (
                        "calculus.md",
                        material_content,
                        "text/markdown",
                    )
                },
            ),
            201,
        )
        assert replayed_upload == upload_result
        changed_content = material_content[:-1] + (b"A" if material_content[-1:] != b"A" else b"B")
        conflicting_upload = client.post(
            f"/api/courses/{course['id']}/files",
            headers={"Idempotency-Key": "upload-calculus-notes-0001"},
            files={"files": ("calculus.md", changed_content, "text/markdown")},
        )
        assert conflicting_upload.status_code == 409
        assert conflicting_upload.json()["code"] == 1006

        queued = response_data(client.get(f"/api/algorithm-jobs/{uploaded['jobId']}"))
        assert queued["stage"] == "queued"
        assert queued["progress"] == 0

        with SessionLocal() as db:
            completed = run_one_extraction_job(db)
            assert completed is not None
            assert completed.status == "completed"
            assert completed.output_payload["nextJobId"]
            assert db.scalar(
                select(func.count(SourceChunk.id)).where(SourceChunk.course_id == course["id"])
            ) == 1
            assert db.scalar(
                select(func.count(KnowledgePointChunk.chunk_id))
                .join(SourceChunk, KnowledgePointChunk.chunk_id == SourceChunk.id)
                .where(SourceChunk.course_id == course["id"])
            ) == 1
            assert db.scalar(
                select(func.count(Material.id)).where(Material.course_id == course["id"])
            ) == 1
            planning = run_one_planning_job(db)
            assert planning is not None
            assert planning.status == "completed"
            assert db.scalar(select(func.count(StudyPlan.id))) == 1
            assert db.scalar(select(func.count(Task.id))) == 1
            assert db.scalar(select(func.count(Question.id))) == 3

        result = response_data(client.get(f"/api/algorithm-jobs/{uploaded['jobId']}"))
        assert result["status"] == "completed"
        assert result["stage"] == "persisted"
        assert result["progress"] == 100
        assert result["result"]["knowledgePointCount"] == 1

        plan = response_data(client.get(f"/api/courses/{course['id']}/plan"))
        assert len(plan["stages"]) == 1
        detail = response_data(client.get(f"/api/courses/{course['id']}"))
        task_id = detail["tasks"][0]["id"]
        questions = response_data(
            client.get(f"/api/courses/{course['id']}/tasks/{task_id}/questions")
        )
        question = questions[0]
        assert "answer" not in question

        wrong_payload = {
            "questionId": question["id"],
            "answer": "B",
            "action": "submit",
            "clientAttemptId": "answer-calculus-0001",
        }
        first_answer = response_data(
            client.post(
                f"/api/courses/{course['id']}/tasks/{task_id}/submit",
                json=wrong_payload,
            )
        )
        repeated_answer = response_data(
            client.post(
                f"/api/courses/{course['id']}/tasks/{task_id}/submit",
                json=wrong_payload,
            )
        )
        assert repeated_answer == first_answer
        with SessionLocal() as db:
            assert db.scalar(select(func.count(Submission.id))) == 1
            wrong_submission_id = db.scalar(
                select(Submission.id).where(Submission.question_id == question["id"])
            )
            assert wrong_submission_id is not None

        registry.register_variant_generator(
            DiagnosisVariantAdapter(FakeVariantService()),
            provider="diagnosis_dashscope",
            model="qwen-plus",
            production_ready=True,
        )

        wrong_page = response_data(client.get(f"/api/wrong-answers?courseId={course['id']}"))
        wrong_id = wrong_page["items"][0]["id"]
        redo_payload = {
            "answer": "A",
            "action": "submit",
            "clientAttemptId": "redo-calculus-0001",
        }
        first_redo = response_data(
            client.post(f"/api/wrong-answers/{wrong_id}/redo", json=redo_payload)
        )
        repeated_redo = response_data(
            client.post(f"/api/wrong-answers/{wrong_id}/redo", json=redo_payload)
        )
        assert repeated_redo == first_redo
        with SessionLocal() as db:
            assert db.scalar(select(func.count(Submission.id))) == 2
            assert db.scalar(select(func.count(ReviewRecord.id))) == 1
            assert db.scalar(select(func.count(WrongAnswer.id))) == 0

        variant_headers = {"Idempotency-Key": "variant-calculus-0001"}
        variant_job = response_data(
            client.post(f"/api/llm/variants/{question['id']}", headers=variant_headers),
            202,
        )
        repeated_variant_job = response_data(
            client.post(f"/api/llm/variants/{question['id']}", headers=variant_headers),
            202,
        )
        assert repeated_variant_job == variant_job
        with SessionLocal() as db:
            queued_variant = db.get(AlgorithmJob, variant_job["id"])
            assert queued_variant is not None
            assert queued_variant.input_payload["sourceSubmissionId"] == wrong_submission_id
            assert queued_variant.input_payload["count"] == 3
            build_variant_input(db, job=queued_variant)
            completed_variants = run_one_variant_job(db)
            assert completed_variants is not None
            assert completed_variants.status == "completed"
            assert completed_variants.output_payload["sourceSubmissionId"] == wrong_submission_id
            assert completed_variants.output_payload["provider"] == "diagnosis_dashscope"
        variants = response_data(client.get(f"/api/questions/{question['id']}/variants"))
        assert len(variants) == 3
        assert all(not item["question"].startswith("变式 ") for item in variants)


def test_upload_rejects_unsupported_file_without_creating_a_job() -> None:
    with TestClient(app) as client:
        authenticate(client)
        course = response_data(
            client.post("/api/courses", json={"name": "安全上传", "goal": "验证资料上传边界"}),
            201,
        )
        response = client.post(
            f"/api/courses/{course['id']}/materials",
            files={"files": ("payload.exe", b"bad", "application/octet-stream")},
        )
        assert response.status_code == 415
        payload = response.json()
        assert payload["code"] == 4004
        assert payload["requestId"]
