from datetime import date
import json

import pytest

from app.algorithms.contracts import ExtractedChunk, KnowledgePointOutput
from app.algorithms.spark_questions import GeneratedQuestionDraft
from app.domain.practice.entities import QuestionKind
from app.domain.practice.errors import InvalidPracticeSet
from app.infrastructure.algorithms.spark_question_generator import SparkQuestionGeneratorAdapter
from app.ports.practice import EvidenceChunk, QuestionGenerationRequest


VALID_COMPLETION = json.dumps(
    {
        "questions": [
            {
                "type": "choice",
                "question": "函数极限首先关注什么？",
                "options": [
                    {"key": "A", "text": "趋近趋势", "correct": True},
                    {"key": "B", "text": "函数名称", "correct": False},
                    {"key": "C", "text": "图像颜色", "correct": False},
                    {"key": "D", "text": "书写顺序", "correct": False},
                ],
                "answer": "A",
                "hint": "关注自变量趋近时的函数值。",
                "explanation": "极限描述函数值的变化趋势。",
                "difficulty": 2,
            },
            {
                "type": "choice",
                "question": "函数极限描述哪类过程？",
                "options": [
                    {"key": "A", "text": "静态命名", "correct": False},
                    {"key": "B", "text": "趋近过程", "correct": True},
                    {"key": "C", "text": "排版过程", "correct": False},
                    {"key": "D", "text": "存储过程", "correct": False},
                ],
                "answer": "B",
                "hint": "留意趋近。",
                "explanation": "极限刻画趋近过程。",
                "difficulty": 2,
            },
            {
                "type": "fill",
                "question": "描述函数值趋近趋势的概念是____。",
                "options": None,
                "answer": "函数极限",
                "hint": "课程中的核心概念。",
                "explanation": "该描述对应函数极限。",
                "difficulty": 2,
            },
        ]
    },
    ensure_ascii=False,
)


class CompletionClient:
    def complete(self, messages: list[dict[str, str]]) -> str:
        assert messages
        return VALID_COMPLETION


def request() -> QuestionGenerationRequest:
    return QuestionGenerationRequest(
        knowledge_point_id="kp-limit",
        knowledge_point_name="函数极限",
        knowledge_point_summary="函数值随自变量趋近而变化的趋势。",
        difficulty=2,
        evidence_chunks=(
            EvidenceChunk(
                key="chunk-limit",
                material_id="material-calculus",
                order=0,
                content="函数极限描述自变量趋近某一点时函数值的变化趋势。",
                page_start=1,
                page_end=1,
                heading_path=("函数极限",),
            ),
        ),
        previous_stems=(),
        planned_for=date(2026, 8, 16),
        round=1,
    )


def test_adapter_returns_valid_domain_practice_set() -> None:
    from app.algorithms.spark_questions import SparkQuestionGenerator

    legacy = SparkQuestionGenerator(CompletionClient(), max_retries=0, evidence_char_limit=4000)
    adapter = SparkQuestionGeneratorAdapter(legacy)

    result = adapter.generate(request())

    assert result.knowledge_point_id == "kp-limit"
    assert result.planned_for == date(2026, 8, 16)
    assert result.round == 1
    assert [question.kind for question in result.questions] == [
        QuestionKind.CHOICE,
        QuestionKind.CHOICE,
        QuestionKind.FILL,
    ]
    assert result.questions[0].answer == "A"
    assert result.questions[0].options[0].text == "趋近趋势"
    assert result.questions[2].hint == "课程中的核心概念。"


class InvalidLegacyGenerator:
    def generate(
        self,
        point: KnowledgePointOutput,
        evidence_chunks: list[ExtractedChunk],
        previous_stems: list[str],
        round_number: int,
    ) -> list[GeneratedQuestionDraft]:
        assert point.key == "kp-limit"
        assert evidence_chunks
        assert previous_stems == []
        assert round_number == 1
        return [
            GeneratedQuestionDraft(
                type="fill",
                question=f"填空题 {index}",
                answer="答案",
                hint="提示",
                explanation="解析",
                difficulty=1,
            )
            for index in range(3)
        ]


def test_adapter_rejects_malformed_legacy_batch_instead_of_returning_none() -> None:
    adapter = SparkQuestionGeneratorAdapter(InvalidLegacyGenerator())

    with pytest.raises(InvalidPracticeSet, match="两道选择题和一道填空题"):
        adapter.generate(request())
