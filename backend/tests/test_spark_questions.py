import json
from copy import deepcopy

import httpx
import pytest

from app.algorithms.spark_questions import (
    SparkQuestionGenerator,
    SparkQuestionValidationError,
    SparkAuthenticationError,
    SparkConfigurationError,
    SparkQuestionClient,
    SparkResponseError,
    SparkTransientError,
)
from app.algorithms.contracts import ChunkLocator, ChunkReference, ExtractedChunk, KnowledgePointOutput
from app.core.config import Settings


class StubSparkClient:
    def __init__(self, responses: list[str | Exception]) -> None:
        self.responses = list(responses)
        self.messages: list[list[dict[str, str]]] = []

    def complete(self, messages: list[dict[str, str]]) -> str:
        self.messages.append(messages)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def point_fixture(chunk_keys: list[str] | None = None) -> KnowledgePointOutput:
    chunk_keys = chunk_keys or ["chunk-1"]
    return KnowledgePointOutput(
        key="point-1",
        name="牛顿第二定律",
        summary="合外力等于质量与加速度的乘积。",
        difficulty=2,
        chunk_refs=[ChunkReference(chunk_key=key, relevance=1) for key in chunk_keys],
    )


def chunk_fixture(
    key: str = "chunk-1",
    content: str = "物体所受合外力等于质量与加速度的乘积。",
    heading_path: list[str] | None = None,
) -> ExtractedChunk:
    return ExtractedChunk(
        key=key,
        material_id="material-1",
        order=0,
        content=content,
        locator=ChunkLocator(page_start=1, page_end=1, heading_path=heading_path or ["力学"]),
        char_count=len(content),
    )


VALID_BATCH = {
    "questions": [
        {"type": "choice", "question": "题目一", "options": [
            {"key": "A", "text": "甲", "correct": True},
            {"key": "B", "text": "乙", "correct": False},
            {"key": "C", "text": "丙", "correct": False},
            {"key": "D", "text": "丁", "correct": False}],
         "answer": "A", "hint": "提示一", "explanation": "解析一", "difficulty": 2},
        {"type": "choice", "question": "题目二", "options": [
            {"key": "A", "text": "甲", "correct": False},
            {"key": "B", "text": "乙", "correct": True},
            {"key": "C", "text": "丙", "correct": False},
            {"key": "D", "text": "丁", "correct": False}],
         "answer": "B", "hint": "提示二", "explanation": "解析二", "difficulty": 2},
        {"type": "fill", "question": "题目三", "options": None,
         "answer": "答案", "hint": "提示三", "explanation": "解析三", "difficulty": 2},
    ]
}


def test_generator_accepts_exactly_two_choice_and_one_fill() -> None:
    model = StubSparkClient([json.dumps(VALID_BATCH, ensure_ascii=False)])

    result = SparkQuestionGenerator(model, max_retries=0, evidence_char_limit=12000).generate(
        point=point_fixture(), evidence_chunks=[chunk_fixture()], previous_stems=[], round_number=1
    )

    assert [item.type for item in result] == ["choice", "choice", "fill"]


@pytest.mark.parametrize(
    ("second_stem", "previous_stems"),
    [
        (" 牛顿第二定律，说明物体加速度与合外力有什么关系！ ", []),
        ("牛顿第二定律说明：物体的加速度与合外力有何关系？", []),
        (None, ["牛顿第二定律说明：物体的加速度与合外力有何关系？"]),
    ],
)
def test_generator_rejects_normalized_and_highly_similar_stems(
    second_stem: str | None, previous_stems: list[str]
) -> None:
    batch = deepcopy(VALID_BATCH)
    batch["questions"][0]["question"] = "牛顿第二定律说明物体加速度与合外力有什么关系？"
    if second_stem is not None:
        batch["questions"][1]["question"] = second_stem
    model = StubSparkClient([json.dumps(batch, ensure_ascii=False)])

    with pytest.raises(SparkQuestionValidationError):
        SparkQuestionGenerator(model, max_retries=0, evidence_char_limit=12000).generate(
            point=point_fixture(),
            evidence_chunks=[chunk_fixture()],
            previous_stems=previous_stems,
            round_number=1,
        )


def test_generator_accepts_distinct_stems_that_share_only_the_topic() -> None:
    batch = deepcopy(VALID_BATCH)
    batch["questions"][0]["question"] = "牛顿第二定律的数学表达式是什么？"
    batch["questions"][1]["question"] = "牛顿第二定律在哪类参考系中直接适用？"
    model = StubSparkClient([json.dumps(batch, ensure_ascii=False)])

    result = SparkQuestionGenerator(model, max_retries=0, evidence_char_limit=12000).generate(
        point=point_fixture(),
        evidence_chunks=[chunk_fixture()],
        previous_stems=["牛顿第二定律描述了哪些物理量之间的关系？"],
        round_number=1,
    )

    assert [question.question for question in result] == [
        "牛顿第二定律的数学表达式是什么？",
        "牛顿第二定律在哪类参考系中直接适用？",
        "题目三",
    ]


@pytest.mark.parametrize(
    ("first_stem", "second_stem"),
    [
        ("函数在何处连续？", "函数在何处不连续？"),
        ("以下说法正确的是？", "以下说法不正确的是？"),
        ("该关系属于线性关系？", "该关系属于非线性关系？"),
        ("关于该定律的说法正确的是？", "关于该定律的说法错误的是？"),
    ],
)
def test_generator_accepts_highly_similar_stems_with_different_polarity(
    first_stem: str, second_stem: str
) -> None:
    batch = deepcopy(VALID_BATCH)
    batch["questions"][0]["question"] = first_stem
    batch["questions"][1]["question"] = second_stem
    model = StubSparkClient([json.dumps(batch, ensure_ascii=False)])

    result = SparkQuestionGenerator(model, max_retries=0, evidence_char_limit=12000).generate(
        point=point_fixture(),
        evidence_chunks=[chunk_fixture()],
        previous_stems=[],
        round_number=1,
    )

    assert [question.question for question in result[:2]] == [first_stem, second_stem]


def test_generator_rejects_duplicate_stems_obscured_by_neutral_degree_words() -> None:
    batch = deepcopy(VALID_BATCH)
    batch["questions"][0]["question"] = "以下说法正确的是？"
    batch["questions"][1]["question"] = "以下说法非常正确的是？"
    model = StubSparkClient([json.dumps(batch, ensure_ascii=False)])

    with pytest.raises(SparkQuestionValidationError):
        SparkQuestionGenerator(model, max_retries=0, evidence_char_limit=12000).generate(
            point=point_fixture(),
            evidence_chunks=[chunk_fixture()],
            previous_stems=[],
            round_number=1,
        )


def invalid_batch(kind: str) -> dict:
    batch = deepcopy(VALID_BATCH)
    questions = batch["questions"]
    if kind == "one_question":
        batch["questions"] = questions[:1]
    elif kind == "two_questions":
        batch["questions"] = questions[:2]
    elif kind == "four_questions":
        batch["questions"] = questions + [deepcopy(questions[2])]
        batch["questions"][3]["question"] = "题目四"
    elif kind == "wrong_type_mix":
        questions[2]["type"] = "choice"
        questions[2]["options"] = deepcopy(questions[0]["options"])
        questions[2]["answer"] = "A"
    elif kind == "duplicate_stems":
        questions[1]["question"] = questions[0]["question"].upper()
    elif kind == "duplicate_options":
        questions[0]["options"][1]["key"] = "A"
        questions[0]["options"][1]["text"] = "甲"
    elif kind == "two_correct_options":
        questions[0]["options"][1]["correct"] = True
    elif kind == "mismatched_answer":
        questions[0]["answer"] = "B"
    elif kind == "fill_with_options":
        questions[2]["options"] = []
    else:
        raise AssertionError(f"unsupported invalid batch: {kind}")
    return batch


@pytest.mark.parametrize(
    "kind, previous_stems",
    [
        ("one_question", []),
        ("two_questions", []),
        ("four_questions", []),
        ("wrong_type_mix", []),
        ("duplicate_stems", []),
        ("duplicate_options", []),
        ("two_correct_options", []),
        ("mismatched_answer", []),
        ("fill_with_options", []),
        ("previous_stem", ["题目一"]),
    ],
)
def test_generator_retries_invalid_model_batches_until_validation_exhaustion(
    kind: str, previous_stems: list[str]
) -> None:
    batch = VALID_BATCH if kind == "previous_stem" else invalid_batch(kind)
    model = StubSparkClient(
        [json.dumps(batch, ensure_ascii=False), json.dumps(batch, ensure_ascii=False)]
    )

    with pytest.raises(SparkQuestionValidationError):
        SparkQuestionGenerator(model, max_retries=1, evidence_char_limit=12000).generate(
            point=point_fixture(),
            evidence_chunks=[chunk_fixture()],
            previous_stems=previous_stems,
            round_number=1,
        )

    assert len(model.messages) == 2


def test_generator_sends_required_correction_message_and_accepts_fixed_fenced_json() -> None:
    model = StubSparkClient(
        [
            json.dumps(invalid_batch("mismatched_answer"), ensure_ascii=False),
            f"```json\n{json.dumps(VALID_BATCH, ensure_ascii=False)}\n```",
        ]
    )

    result = SparkQuestionGenerator(model, max_retries=1, evidence_char_limit=12000).generate(
        point=point_fixture(), evidence_chunks=[chunk_fixture()], previous_stems=[], round_number=1
    )

    assert [item.type for item in result] == ["choice", "choice", "fill"]
    assert len(model.messages) == 2
    correction = model.messages[1][-1]
    assert correction["role"] == "user"
    assert correction["content"].startswith("上一次输出未通过校验：")
    assert correction["content"].endswith("。请只返回修正后的完整 JSON。")


def test_generator_does_not_retry_authentication_failure() -> None:
    model = StubSparkClient([SparkAuthenticationError("星火服务认证失败")])

    with pytest.raises(SparkAuthenticationError):
        SparkQuestionGenerator(model, max_retries=2, evidence_char_limit=12000).generate(
            point=point_fixture(), evidence_chunks=[chunk_fixture()], previous_stems=[], round_number=1
        )

    assert len(model.messages) == 1


def test_generator_retries_transient_failure_without_correction_message() -> None:
    model = StubSparkClient(
        [
            SparkTransientError("星火服务暂时不可用"),
            json.dumps(VALID_BATCH, ensure_ascii=False),
        ]
    )

    result = SparkQuestionGenerator(model, max_retries=1, evidence_char_limit=12000).generate(
        point=point_fixture(), evidence_chunks=[chunk_fixture()], previous_stems=[], round_number=1
    )

    assert [item.type for item in result] == ["choice", "choice", "fill"]
    assert len(model.messages) == 2
    assert all(message["content"].startswith("上一次输出未通过校验：") is False for message in model.messages[1][2:])


def test_generator_only_sends_evidence_referenced_by_the_knowledge_point() -> None:
    referenced = chunk_fixture(key="chunk-1", content="仅允许的资料")
    unrelated = chunk_fixture(key="chunk-2", content="不得发送的无关资料")
    model = StubSparkClient([json.dumps(VALID_BATCH, ensure_ascii=False)])

    SparkQuestionGenerator(model, max_retries=0, evidence_char_limit=12000).generate(
        point=point_fixture(),
        evidence_chunks=[referenced, unrelated],
        previous_stems=[],
        round_number=1,
    )

    prompt = model.messages[0][1]["content"]
    assert "仅允许的资料" in prompt
    assert "不得发送的无关资料" not in prompt
    assert "[chunk-2;" not in prompt


@pytest.mark.parametrize(
    "evidence_chunks",
    [
        [],
        [chunk_fixture(key="unrelated", content="无关资料")],
    ],
)
def test_generator_rejects_empty_or_unreferenced_evidence_before_model_call(
    evidence_chunks: list[ExtractedChunk],
) -> None:
    model = StubSparkClient([json.dumps(VALID_BATCH, ensure_ascii=False)])

    with pytest.raises(SparkQuestionValidationError):
        SparkQuestionGenerator(model, max_retries=0, evidence_char_limit=12000).generate(
            point=point_fixture(),
            evidence_chunks=evidence_chunks,
            previous_stems=[],
            round_number=1,
        )

    assert model.messages == []


def test_generator_bounds_rendered_evidence_including_locator_and_separator_overhead() -> None:
    first = chunk_fixture(key="chunk-1", content="AB", heading_path=["H"])
    second = chunk_fixture(key="chunk-2", content="CD", heading_path=["H"])
    expected_first_block = "[chunk-1; 第 1-1 页; H]\nAB"
    evidence_limit = len(expected_first_block)
    model = StubSparkClient([json.dumps(VALID_BATCH, ensure_ascii=False)])

    SparkQuestionGenerator(
        model, max_retries=0, evidence_char_limit=evidence_limit
    ).generate(
        point=point_fixture(["chunk-1", "chunk-2"]),
        evidence_chunks=[first, second],
        previous_stems=[],
        round_number=1,
    )

    prompt = model.messages[0][1]["content"]
    evidence = prompt.split(f"资料（总长度不超过 {evidence_limit} 字符，含定位信息）：\n", 1)[1].split(
        "\n\n历史题干", 1
    )[0]
    assert evidence == expected_first_block
    assert len(evidence) == len(expected_first_block)


def test_generator_prompt_schema_example_has_two_choice_and_one_fill_entry() -> None:
    model = StubSparkClient([json.dumps(VALID_BATCH, ensure_ascii=False)])

    SparkQuestionGenerator(model, max_retries=0, evidence_char_limit=12000).generate(
        point=point_fixture(), evidence_chunks=[chunk_fixture()], previous_stems=[], round_number=1
    )

    prompt = model.messages[0][1]["content"]
    example = json.loads(prompt.split("请返回符合以下 JSON schema 示例的完整对象：\n", 1)[1])
    assert [question["type"] for question in example["questions"]] == ["choice", "choice", "fill"]


def test_spark_settings_provide_daily_practice_defaults() -> None:
    settings = Settings(spark_api_password=None, _env_file=None)

    assert settings.spark_api_password is None
    assert settings.spark_api_url == "https://spark-api-open.xf-yun.com/agent/v1/chat/completions"
    assert settings.spark_model == "spark-x"
    assert settings.spark_timeout_seconds == 60
    assert settings.spark_max_retries == 2
    assert settings.spark_evidence_char_limit == 12000


def test_spark_client_uses_openai_compatible_contract() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers["Authorization"]
        seen["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    client = SparkQuestionClient(
        api_password="secret",
        api_url="https://spark-api-open.xf-yun.com/agent/v1/chat/completions",
        model="spark-x",
        timeout_seconds=12,
        transport=httpx.MockTransport(handler),
    )

    assert client.complete([{"role": "user", "content": "出题"}]) == "{}"
    assert seen == {
        "url": "https://spark-api-open.xf-yun.com/agent/v1/chat/completions",
        "authorization": "Bearer secret",
        "payload": {
            "model": "spark-x",
            "messages": [{"role": "user", "content": "出题"}],
            "stream": False,
        },
    }


def test_spark_client_rejects_missing_api_password_without_exposing_a_secret() -> None:
    with pytest.raises(SparkConfigurationError) as exc_info:
        SparkQuestionClient(
            api_password="",
            api_url="https://spark-api-open.xf-yun.com/agent/v1/chat/completions",
            model="spark-x",
            timeout_seconds=12,
        )

    assert "secret" not in str(exc_info.value)


@pytest.mark.parametrize("status_code", [401, 403])
def test_spark_client_classifies_authentication_failures_without_exposing_secret(
    status_code: int,
) -> None:
    client = SparkQuestionClient(
        api_password="secret",
        api_url="https://spark-api-open.xf-yun.com/agent/v1/chat/completions",
        model="spark-x",
        timeout_seconds=12,
        transport=httpx.MockTransport(lambda request: httpx.Response(status_code)),
    )

    with pytest.raises(SparkAuthenticationError) as exc_info:
        client.complete([{"role": "user", "content": "出题"}])

    assert "secret" not in str(exc_info.value)


@pytest.mark.parametrize("status_code", [429, 500, 503])
def test_spark_client_classifies_transient_failures_without_exposing_secret(
    status_code: int,
) -> None:
    client = SparkQuestionClient(
        api_password="secret",
        api_url="https://spark-api-open.xf-yun.com/agent/v1/chat/completions",
        model="spark-x",
        timeout_seconds=12,
        transport=httpx.MockTransport(lambda request: httpx.Response(status_code)),
    )

    with pytest.raises(SparkTransientError) as exc_info:
        client.complete([{"role": "user", "content": "出题"}])

    assert "secret" not in str(exc_info.value)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"choices": []},
        {"choices": [{}]},
        {"choices": [{"message": {}}]},
    ],
)
def test_spark_client_rejects_malformed_success_envelopes_without_exposing_secret(
    payload: dict,
) -> None:
    client = SparkQuestionClient(
        api_password="secret",
        api_url="https://spark-api-open.xf-yun.com/agent/v1/chat/completions",
        model="spark-x",
        timeout_seconds=12,
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload)),
    )

    with pytest.raises(SparkResponseError) as exc_info:
        client.complete([{"role": "user", "content": "出题"}])

    assert "secret" not in str(exc_info.value)


@pytest.mark.parametrize("content", [None, 42, {"question": "题目"}])
def test_spark_client_rejects_non_string_completion_content(content: object) -> None:
    client = SparkQuestionClient(
        api_password="secret",
        api_url="https://spark-api-open.xf-yun.com/agent/v1/chat/completions",
        model="spark-x",
        timeout_seconds=12,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"choices": [{"message": {"content": content}}]}
            )
        ),
    )

    with pytest.raises(SparkResponseError):
        client.complete([{"role": "user", "content": "出题"}])


def test_spark_client_context_manager_closes_http_connection() -> None:
    with SparkQuestionClient(
        api_password="secret",
        api_url="https://spark-api-open.xf-yun.com/agent/v1/chat/completions",
        model="spark-x",
        timeout_seconds=12,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})
        ),
    ) as client:
        assert client.complete([{"role": "user", "content": "出题"}]) == "{}"

    assert client._client.is_closed
