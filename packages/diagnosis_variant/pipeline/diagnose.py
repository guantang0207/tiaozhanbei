"""
诊断流水线（Diagnosis Pipeline）

串联三个 Agent，完成从错题输入到诊断输出的端到端流程。

用法：
    # Python API
    from pipeline.diagnose import diagnose
    result = diagnose(input_data_dict)

    # CLI
    python -m pipeline.diagnose --input samples/placeholder.json --output outputs/
"""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import structlog

from agents.alignment import AlignmentAgent
from agents.hypothesis import HypothesisAgent
from agents.llm_client import LLMClient
from agents.verdict import VerdictAgent
from schemas.input import InputProblem
from schemas.output import DiagnosisOutput

logger = structlog.get_logger(__name__)


def diagnose(
    input_data: dict,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str = "qwen-plus",
    verdict_model: str | None = None,
    max_retries: int = 2,
) -> DiagnosisOutput:
    """
    端到端诊断流水线。

    Args:
        input_data: 输入数据 dict（符合 InputProblem schema）
        api_key: DashScope API Key（None 则从环境变量 DASHSCOPE_API_KEY 读取）
        base_url: API base URL（None 则用千问 DashScope 兼容端点）
        model: 默认模型（默认 qwen-plus）
        verdict_model: 裁决 Agent 使用的模型（可选，不指定则用默认模型）
        max_retries: LLM 校验失败重试次数

    Returns:
        DiagnosisOutput: 最终诊断结果

    Raises:
        pydantic.ValidationError: 输入数据不符合 schema
        openai.APIError: API 调用失败
    """
    # 1. 解析 & 校验输入
    logger.info("pipeline_start", problem_id=input_data.get("problem_id"))
    problem = InputProblem.model_validate(input_data)
    logger.info("input_validated", problem_id=problem.problem_id)

    # 2. 初始化 LLM 客户端
    llm_kwargs: dict = {
        "default_model": model,
        "max_retries": max_retries,
    }
    if api_key:
        llm_kwargs["api_key"] = api_key
    if base_url:
        llm_kwargs["base_url"] = base_url

    llm = LLMClient(**llm_kwargs)

    # 3. Agent 1: 作答对齐
    logger.info("agent_1_start")
    alignment_agent = AlignmentAgent(llm_client=llm)
    alignment_result = alignment_agent.run(problem)
    logger.info(
        "agent_1_done",
        first_deviation=alignment_result.first_deviation_step,
    )

    # 4. Agent 2: 错因假设
    logger.info("agent_2_start")
    hypothesis_agent = HypothesisAgent(llm_client=llm)
    hypothesis_list = hypothesis_agent.run(problem, alignment_result)
    logger.info(
        "agent_2_done",
        hypothesis_count=len(hypothesis_list.hypotheses),
    )

    # 5. Agent 3: 诊断裁决
    logger.info("agent_3_start")
    verdict_agent = VerdictAgent(
        llm_client=llm,
        model=verdict_model,
    )
    diagnosis = verdict_agent.run(problem, alignment_result, hypothesis_list)
    logger.info("agent_3_done", error_type=diagnosis.error_type)

    # 6. 最终二次校验（双保险）
    DiagnosisOutput.model_validate(
        diagnosis.model_dump(),
        context={"allowed_kcs": set(problem.knowledge_concepts)},
    )

    logger.info("pipeline_done", problem_id=diagnosis.problem_id)
    return diagnosis


def cli_main() -> None:
    """CLI 入口函数。"""
    parser = argparse.ArgumentParser(
        description="错题诊断流水线（MVP）",
    )
    parser.add_argument(
        "--input",
        "-i",
        required=True,
        help="输入 JSON 文件路径",
    )
    parser.add_argument(
        "--output",
        "-o",
        required=True,
        help="输出目录路径",
    )
    parser.add_argument(
        "--model",
        default="qwen-plus",
        help="默认 LLM 模型（默认: qwen-plus）",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="API base URL（不指定则用千问 DashScope 兼容端点）",
    )
    parser.add_argument(
        "--verdict-model",
        default=None,
        help="裁决 Agent 使用的模型（不指定则用默认模型）",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=2,
        help="LLM 校验失败重试次数（默认: 2）",
    )

    args = parser.parse_args()

    # 配置 structlog
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.dev.set_exc_info,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.ConsoleRenderer(),
        ],
    )

    # 读取输入（支持用户嵌套格式和扁平格式）
    input_path = Path(args.input)
    if not input_path.exists():
        logger.error("input_file_not_found", path=str(input_path))
        sys.exit(1)

    with open(input_path, encoding="utf-8") as f:
        raw_data = json.load(f)

    # 如果是用户的嵌套格式（含 case_id + question），转换为扁平格式
    if "case_id" in raw_data and "question" in raw_data:
        from loaders.case_loader import load_case
        input_data = load_case(raw_data)
        logger.info(
            "input_converted",
            case_id=input_data.get("problem_id"),
            format="nested → flat",
        )
    else:
        input_data = raw_data

    logger.info("input_loaded", path=str(input_path), problem_id=input_data.get("problem_id"))

    # 获取 API key
    api_key = os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        logger.error("api_key_missing")
        logger.error("hint", message="请设置环境变量 DASHSCOPE_API_KEY")
        sys.exit(1)

    # 运行诊断
    try:
        result = diagnose(
            input_data=input_data,
            api_key=api_key,
            base_url=args.base_url,
            model=args.model,
            verdict_model=args.verdict_model,
            max_retries=args.max_retries,
        )
    except Exception as e:
        logger.error("pipeline_failed", error=str(e), error_type=type(e).__name__)
        sys.exit(1)

    # 写入输出
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_filename = f"diagnosis_{result.problem_id}_{timestamp}.json"
    output_path = output_dir / output_filename

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(result.model_dump(), f, ensure_ascii=False, indent=2)

    logger.info("output_written", path=str(output_path))
    print(f"\n✅ 诊断完成！输出文件: {output_path}")
    print(f"   错误类型: {result.error_type}")
    print(f"   证据充分: {result.evidence_sufficient}")
    print(f"   需要人工复核: {result.needs_human_review}")


if __name__ == "__main__":
    cli_main()
