"""
LLM 客户端封装（千问 / OpenAI 兼容协议）

当前配置：
- SDK: openai
- Base URL: DashScope (阿里云千问 API)
- 默认模型: qwen-plus

核心能力：
- 通过 function calling 强制 LLM 输出符合 Pydantic schema 的 JSON
- 自动将 Pydantic 模型转换为 JSON Schema 作为 function 定义
- 解析 tool_calls 响应，提取结构化数据
- Pydantic 二次校验，失败时带错误信息重试

设计原则：
- 单一职责：只负责"给 prompt → 拿回结构化数据"
- 不关心具体 agent 业务逻辑
- 重试次数、温度等由调用方指定
"""

import json
from pathlib import Path
from typing import Any, TypeVar

import structlog
from openai import OpenAI
from pydantic import BaseModel, ValidationError

logger = structlog.get_logger(__name__)

T = TypeVar("T", bound=BaseModel)

# function calling 的固定 function name（我们用单 function 模式强制输出）
OUTPUT_FUNCTION_NAME = "output_structured_result"

# 千问 DashScope OpenAI 兼容端点
DASHSCOPE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"


class LLMClient:
    """
    千问 API 客户端封装（通过 OpenAI 兼容协议）

    用法：
        client = LLMClient(api_key="...", base_url="...", default_model="qwen-plus")
        result = client.structured_call(
            system_prompt="你是一个诊断助手...",
            user_message="请分析这道题...",
            output_schema=DiagnosisOutput,
            temperature=0.0,
        )
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = DASHSCOPE_BASE_URL,
        default_model: str = "qwen-plus",
        max_retries: int = 2,
    ):
        """
        初始化 LLM 客户端。

        Args:
            api_key: DashScope API Key。为 None 时从环境变量 DASHSCOPE_API_KEY 读取
            base_url: API base URL，默认 DashScope 兼容端点
            default_model: 默认使用的模型（如 qwen-plus, qwen-max）
            max_retries: 校验失败时的最大重试次数
        """
        self.client = OpenAI(
            api_key=api_key,
            base_url=base_url,
        )
        self.default_model = default_model
        self.max_retries = max_retries

    def structured_call(
        self,
        system_prompt: str,
        user_message: str,
        output_schema: type[T],
        temperature: float = 0.0,
        model: str | None = None,
        max_retries: int | None = None,
        validation_context: dict[str, Any] | None = None,
    ) -> T:
        """
        调用 LLM 并强制返回符合 output_schema 的结构化数据。

        工作流程：
        1. 将 Pydantic model 转换为 JSON Schema
        2. 构造 function calling 请求（单 function 模式）
        3. 发送请求，解析 tool_calls 响应
        4. 用 Pydantic 校验解析出的数据
        5. 校验失败时，把 ValidationError 反馈给 LLM 重新生成（最多 max_retries 次）

        Args:
            system_prompt: system 指令
            user_message: 用户消息
            output_schema: 期望输出的 Pydantic 模型类
            temperature: 采样温度（0.0 = 确定性输出）
            model: 覆盖默认模型
            max_retries: 覆盖默认重试次数
            validation_context: 传给 Pydantic model_validate 的 context（如 KC 白名单）

        Returns:
            通过 Pydantic 校验的模型实例

        Raises:
            ValidationError: 重试耗尽后仍无法得到合法输出
            openai.APIError: API 调用失败
        """
        actual_model = model or self.default_model
        actual_max_retries = max_retries if max_retries is not None else self.max_retries

        # 构造 function 定义（基于 Pydantic JSON Schema）
        tool = self._build_tool(output_schema)

        # 构造消息列表（会在重试时追加）
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ]

        last_error: ValidationError | None = None

        for attempt in range(actual_max_retries + 1):
            logger.info(
                "llm_call_start",
                model=actual_model,
                temperature=temperature,
                output_schema=output_schema.__name__,
                attempt=attempt + 1,
            )

            # 调用千问 API（OpenAI 兼容）
            response = self.client.chat.completions.create(
                model=actual_model,
                messages=messages,
                tools=[tool],
                tool_choice={
                    "type": "function",
                    "function": {"name": OUTPUT_FUNCTION_NAME},
                },
                temperature=temperature,
            )

            # 提取 function call 输出
            parsed_data = self._extract_tool_output(response)

            if parsed_data is None:
                error_msg = "LLM 响应中没有 function call 输出"
                logger.error("llm_no_tool_use", response=str(response))
                raise RuntimeError(error_msg)

            # Pydantic 校验
            try:
                validate_kwargs: dict[str, Any] = {}
                if validation_context:
                    validate_kwargs["context"] = validation_context
                result = output_schema.model_validate(parsed_data, **validate_kwargs)
                logger.info(
                    "llm_call_success",
                    output_schema=output_schema.__name__,
                    attempt=attempt + 1,
                )
                return result
            except ValidationError as e:
                last_error = e
                logger.warning(
                    "llm_validation_failed",
                    output_schema=output_schema.__name__,
                    attempt=attempt + 1,
                    error=str(e),
                )

                if attempt >= actual_max_retries:
                    logger.error(
                        "llm_retries_exhausted",
                        output_schema=output_schema.__name__,
                        max_retries=actual_max_retries,
                    )
                    raise

                # 构造错误反馈消息，让 LLM 修正
                error_feedback = (
                    f"上一次输出的 JSON 校验失败，错误如下：\n\n"
                    f"```\n{e}\n```\n\n"
                    f"请修正后重新调用 {OUTPUT_FUNCTION_NAME} 函数。"
                    f"注意：必须严格按照 JSON Schema 格式输出。"
                )

                # 追加 assistant + user 消息（OpenAI 格式）
                # 先追加 assistant 的 tool_calls 响应
                assistant_message = response.choices[0].message
                messages.append({
                    "role": "assistant",
                    "content": assistant_message.content,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in (assistant_message.tool_calls or [])
                    ],
                })

                # 追加 tool 响应
                for tc in (assistant_message.tool_calls or []):
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": error_feedback,
                    })

        # 不应该到这里
        if last_error:
            raise last_error
        raise RuntimeError("Unexpected: exhausted retries without error")

    def _build_tool(self, output_schema: type[BaseModel]) -> dict[str, Any]:
        """
        将 Pydantic 模型转换为 OpenAI function calling 的 tool 定义。

        使用 Pydantic 的 JSON Schema 生成能力，确保 schema 与模型严格一致。
        """
        json_schema = output_schema.model_json_schema()

        return {
            "type": "function",
            "function": {
                "name": OUTPUT_FUNCTION_NAME,
                "description": (
                    f"输出符合 {output_schema.__name__} schema 的结构化诊断结果。"
                    f"必须严格按照 JSON Schema 输出，不要添加任何额外字段。"
                ),
                "parameters": json_schema,
            },
        }

    def _extract_tool_output(
        self, response: Any
    ) -> dict[str, Any] | None:
        """
        从 OpenAI API 响应中提取 function call 的 arguments 数据。

        返回解析后的 dict，如果没找到 function call 则返回 None。
        """
        if not response.choices:
            logger.warning("extract_no_choices")
            return None

        message = response.choices[0].message
        logger.debug(
            "extract_message_info",
            has_tool_calls=message.tool_calls is not None,
            tool_calls_count=len(message.tool_calls) if message.tool_calls else 0,
            content_preview=(message.content or "")[:100],
        )

        if not message.tool_calls:
            logger.warning("extract_no_tool_calls")
            return None

        for tool_call in message.tool_calls:
            actual_name = tool_call.function.name
            logger.debug(
                "extract_tool_call",
                actual_name=actual_name,
                expected_name=OUTPUT_FUNCTION_NAME,
                name_match=actual_name == OUTPUT_FUNCTION_NAME,
                args_length=len(tool_call.function.arguments) if tool_call.function.arguments else 0,
            )
            if actual_name == OUTPUT_FUNCTION_NAME:
                # function.arguments 是 JSON 字符串，需要解析
                try:
                    return json.loads(tool_call.function.arguments)
                except json.JSONDecodeError as e:
                    logger.error(
                        "tool_output_json_decode_failed",
                        error=str(e),
                        args_preview=(tool_call.function.arguments or "")[:200],
                    )
                    return None

        logger.warning(
            "extract_no_matching_tool_call",
            available_names=[tc.function.name for tc in message.tool_calls],
        )
        return None


def load_prompt(prompt_name: str) -> str:
    """
    从 prompts/ 目录加载 prompt 文件。

    Args:
        prompt_name: prompt 文件名（如 "alignment.txt"）

    Returns:
        prompt 文本内容
    """
    prompts_dir = Path(__file__).parent.parent / "prompts"
    prompt_path = prompts_dir / prompt_name

    if not prompt_path.exists():
        raise FileNotFoundError(f"Prompt 文件不存在: {prompt_path}")

    return prompt_path.read_text(encoding="utf-8")
