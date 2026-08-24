from __future__ import annotations

import json
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.algorithms.contracts import ExtractedChunk, KnowledgePointOutput


STEM_SIMILARITY_THRESHOLD = 0.90
NEGATIVE_POLARITY_MARKERS = ("错误", "不", "非", "未", "无")
NEUTRAL_DEGREE_WORDS = ("非常",)


def _normalize_stem(stem: str) -> str:
    normalized = unicodedata.normalize("NFKC", stem).casefold()
    return "".join(character for character in normalized if character.isalnum())


def _without_neutral_degree_words(normalized_stem: str) -> str:
    for word in NEUTRAL_DEGREE_WORDS:
        normalized_stem = normalized_stem.replace(word, "")
    return normalized_stem


def _has_negative_polarity(normalized_stem: str) -> bool:
    candidate = _without_neutral_degree_words(normalized_stem)
    return any(marker in candidate for marker in NEGATIVE_POLARITY_MARKERS)


def _stems_are_highly_similar(left: str, right: str) -> bool:
    normalized_left = _normalize_stem(left)
    normalized_right = _normalize_stem(right)
    if not normalized_left or not normalized_right:
        return False
    if _has_negative_polarity(normalized_left) != _has_negative_polarity(normalized_right):
        return False
    comparisons = (
        (normalized_left, normalized_right),
        (
            _without_neutral_degree_words(normalized_left),
            _without_neutral_degree_words(normalized_right),
        ),
    )
    return any(
        SequenceMatcher(None, left_candidate, right_candidate).ratio()
        >= STEM_SIMILARITY_THRESHOLD
        for left_candidate, right_candidate in comparisons
    )


class SparkConfigurationError(ValueError):
    pass


class SparkAuthenticationError(RuntimeError):
    pass


class SparkTransientError(RuntimeError):
    pass


class SparkResponseError(RuntimeError):
    pass


class SparkQuestionValidationError(ValueError):
    """Raised when a model completion is not a valid daily-practice batch."""


class GeneratedQuestionOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1)
    text: str = Field(min_length=1)
    correct: bool


class GeneratedQuestionDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["choice", "fill"]
    question: str = Field(min_length=1)
    options: list[GeneratedQuestionOption] | None = None
    answer: str = Field(min_length=1)
    hint: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    difficulty: int = Field(ge=1, le=5)

    @model_validator(mode="after")
    def validate_question_type(self) -> GeneratedQuestionDraft:
        if self.type == "fill":
            if self.options is not None:
                raise ValueError("fill questions must not have options")
            return self

        if self.options is None or len(self.options) != 4:
            raise ValueError("choice questions must have exactly four options")
        keys = [option.key for option in self.options]
        texts = [option.text for option in self.options]
        if len(keys) != len(set(keys)):
            raise ValueError("choice option keys must be unique")
        if len(texts) != len(set(texts)):
            raise ValueError("choice option texts must be unique")
        correct_options = [option for option in self.options if option.correct]
        if len(correct_options) != 1:
            raise ValueError("choice questions must have exactly one correct option")
        if self.answer != correct_options[0].key:
            raise ValueError("choice answer must match the correct option key")
        return self


class GeneratedQuestionBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questions: list[GeneratedQuestionDraft]

    @model_validator(mode="after")
    def validate_daily_practice_batch(self) -> GeneratedQuestionBatch:
        if len(self.questions) != 3:
            raise ValueError("daily practice must contain exactly three questions")
        types = [question.type for question in self.questions]
        if types.count("choice") != 2 or types.count("fill") != 1:
            raise ValueError("daily practice must contain two choice questions and one fill question")
        stems = [question.question for question in self.questions]
        for index, stem in enumerate(stems):
            if any(_stems_are_highly_similar(stem, other) for other in stems[index + 1 :]):
                raise ValueError("question stems must be unique and not highly similar")
        return self


class SparkCompletionClient(Protocol):
    def complete(self, messages: list[dict[str, str]]) -> str: ...


class SparkQuestionGenerator:
    def __init__(
        self,
        client: SparkCompletionClient,
        *,
        max_retries: int,
        evidence_char_limit: int,
    ) -> None:
        self._client = client
        self._max_retries = max_retries
        self._evidence_char_limit = evidence_char_limit

    def generate(
        self,
        point: KnowledgePointOutput,
        evidence_chunks: list[ExtractedChunk],
        previous_stems: list[str],
        round_number: int,
    ) -> list[GeneratedQuestionDraft]:
        referenced_keys = {reference.chunk_key for reference in point.chunk_refs}
        referenced_evidence = [
            chunk for chunk in evidence_chunks if chunk.key in referenced_keys
        ]
        if not referenced_evidence:
            raise SparkQuestionValidationError("知识点没有可用的引用资料")
        messages = self._build_messages(point, referenced_evidence, previous_stems, round_number)
        for attempt in range(self._max_retries + 1):
            try:
                raw_completion = self._client.complete(messages)
            except SparkAuthenticationError:
                raise
            except SparkTransientError:
                if attempt == self._max_retries:
                    raise
                continue

            try:
                payload = json.loads(self._extract_json(raw_completion))
                batch = GeneratedQuestionBatch.model_validate(payload)
                self._validate_previous_stems(batch, previous_stems)
                return batch.questions
            except (json.JSONDecodeError, ValueError) as error:
                safe_error = self._safe_error(error)
                if attempt == self._max_retries:
                    raise SparkQuestionValidationError(safe_error) from None
                messages.append(
                    {
                        "role": "user",
                        "content": f"上一次输出未通过校验：{safe_error}。请只返回修正后的完整 JSON。",
                    }
                )
        raise AssertionError("unreachable")

    def _build_messages(
        self,
        point: KnowledgePointOutput,
        evidence_chunks: list[ExtractedChunk],
        previous_stems: list[str],
        round_number: int,
    ) -> list[dict[str, str]]:
        evidence = self._format_evidence(evidence_chunks)
        historical_stems = "\n".join(f"- {stem}" for stem in previous_stems)
        if not historical_stems:
            historical_stems = "无历史题干：依据资料原创，不得拒绝命题。"
        schema_example = {
            "questions": [
                {
                    "type": "choice",
                    "question": "第一道题干",
                    "options": [
                        {"key": "A", "text": "选项A", "correct": True},
                        {"key": "B", "text": "选项B", "correct": False},
                        {"key": "C", "text": "选项C", "correct": False},
                        {"key": "D", "text": "选项D", "correct": False},
                    ],
                    "answer": "A",
                    "hint": "提示",
                    "explanation": "解析",
                    "difficulty": 2,
                },
                {
                    "type": "choice",
                    "question": "第二道题干",
                    "options": [
                        {"key": "A", "text": "选项A", "correct": False},
                        {"key": "B", "text": "选项B", "correct": True},
                        {"key": "C", "text": "选项C", "correct": False},
                        {"key": "D", "text": "选项D", "correct": False},
                    ],
                    "answer": "B",
                    "hint": "提示",
                    "explanation": "解析",
                    "difficulty": 2,
                },
                {
                    "type": "fill",
                    "question": "第三道题干",
                    "options": None,
                    "answer": "答案",
                    "hint": "提示",
                    "explanation": "解析",
                    "difficulty": 2,
                },
            ]
        }
        return [
            {
                "role": "system",
                "content": "你是严谨的中文学习题目生成助手。只输出可解析的 JSON，不要 Markdown 或其他文字。",
            },
            {
                "role": "user",
                "content": (
                    f"请为第 {round_number} 轮练习生成恰好 3 题：2 道 choice 和 1 道 fill。\n"
                    f"知识点名称：{point.name}\n知识点摘要：{point.summary}\n"
                    f"目标难度：{point.difficulty}\n\n"
                    f"资料（总长度不超过 {self._evidence_char_limit} 字符，含定位信息）：\n{evidence}\n\n"
                    f"历史题干（不得重复，比较时忽略大小写）：\n{historical_stems}\n\n"
                    "choice 必须有四个 key 和 text 均不重复的选项，仅一个 correct 为 true，"
                    "answer 必须等于该选项 key；fill 的 options 必须为 null；所有题目必须有非空解析。\n"
                    "请返回符合以下 JSON schema 示例的完整对象：\n"
                    f"{json.dumps(schema_example, ensure_ascii=False)}"
                ),
            },
        ]

    def _format_evidence(self, chunks: list[ExtractedChunk]) -> str:
        sections: list[str] = []
        for chunk in chunks:
            locator = chunk.locator
            pages = (
                f"第 {locator.page_start}-{locator.page_end} 页"
                if locator.page_start and locator.page_end
                else "页码未标注"
            )
            heading = " > ".join(locator.heading_path) or "标题未标注"
            header = f"[{chunk.key}; {pages}; {heading}]"
            separator = "\n\n" if sections else ""
            remaining = self._evidence_char_limit - len("\n\n".join(sections))
            content_budget = remaining - len(separator) - len(header) - 1
            if content_budget <= 0:
                continue
            sections.append(f"{header}\n{chunk.content[:content_budget]}")
        if not sections:
            raise SparkQuestionValidationError("资料字符预算不足以包含引用资料定位信息")
        return "\n\n".join(sections)

    @staticmethod
    def _extract_json(raw_completion: str) -> str:
        match = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*", raw_completion, flags=re.DOTALL)
        return match.group(1) if match else raw_completion.strip()

    @staticmethod
    def _validate_previous_stems(
        batch: GeneratedQuestionBatch, previous_stems: list[str]
    ) -> None:
        if any(
            _stems_are_highly_similar(question.question, previous_stem)
            for question in batch.questions
            for previous_stem in previous_stems
        ):
            raise ValueError("question stems must not repeat or highly resemble previous stems")

    @staticmethod
    def _safe_error(error: Exception) -> str:
        return str(error)[:500] or "输出不是有效 JSON"



class SparkQuestionClient:
    def __init__(
        self,
        *,
        api_password: str,
        api_url: str,
        model: str,
        timeout_seconds: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_password:
            raise SparkConfigurationError("SPARK_API_PASSWORD 未配置")
        self._api_password = api_password
        self._api_url = api_url
        self._model = model
        self._client = httpx.Client(timeout=timeout_seconds, transport=transport)

    def complete(self, messages: list[dict[str, str]]) -> str:
        try:
            response = self._client.post(
                self._api_url,
                headers={"Authorization": f"Bearer {self._api_password}"},
                json={"model": self._model, "messages": messages, "stream": False},
            )
        except httpx.RequestError:
            raise SparkTransientError("星火服务请求失败") from None

        if response.status_code in {401, 403}:
            raise SparkAuthenticationError("星火服务认证失败")
        if response.status_code == 429 or response.status_code >= 500:
            raise SparkTransientError("星火服务暂时不可用")
        if response.is_error:
            raise SparkResponseError("星火服务返回错误响应")

        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (IndexError, KeyError, TypeError, ValueError):
            raise SparkResponseError("星火服务返回格式异常") from None
        if not isinstance(content, str):
            raise SparkResponseError("星火服务返回格式异常")
        return content

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "SparkQuestionClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()
