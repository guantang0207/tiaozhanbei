"""
端到端 CLI（错题 → 诊断 → 生成控制）

串联 Phase 1 诊断 + Phase 2 规则引擎。

用法：
    python -m pipeline.end_to_end \
        --input samples/math_g001.json \
        --output-dir outputs/
"""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import structlog

from engine.rules import RuleEngine
from loaders.case_loader import load_case
from pipeline.diagnose import diagnose
from schemas.input import InputProblem

logger = structlog.get_logger(__name__)


def cli_main() -> None:
    """端到端 CLI 入口。"""
    parser = argparse.ArgumentParser(
        description="端到端流水线：错题 → 诊断 → 生成控制",
    )
    parser.add_argument(
        "--input",
        "-i",
        required=True,
        help="错题输入 JSON 文件路径",
    )
    parser.add_argument(
        "--output-dir",
        "-o",
        required=True,
        help="输出目录",
    )
    parser.add_argument(
        "--model",
        default="qwen-plus",
        help="LLM 模型（默认: qwen-plus）",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="API base URL",
    )
    parser.add_argument(
        "--rules",
        default=None,
        help="规则配置文件路径",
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

    # 检查 API Key
    api_key = os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        logger.error("api_key_missing")
        logger.error("hint", message="请设置环境变量 DASHSCOPE_API_KEY")
        sys.exit(1)

    # 读取输入
    input_path = Path(args.input)
    if not input_path.exists():
        logger.error("input_file_not_found", path=str(input_path))
        sys.exit(1)

    with open(input_path, encoding="utf-8") as f:
        raw_data = json.load(f)

    # 格式转换
    if "case_id" in raw_data and "question" in raw_data:
        input_data = load_case(raw_data)
        logger.info("input_converted", case_id=input_data.get("problem_id"))
    else:
        input_data = raw_data

    problem = InputProblem.model_validate(input_data)
    logger.info("input_loaded", problem_id=problem.problem_id)

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    # Phase 1: 诊断
    print("\n=== Phase 1: 错因诊断 ===")
    try:
        diagnosis = diagnose(
            input_data=input_data,
            api_key=api_key,
            base_url=args.base_url,
            model=args.model,
        )
    except Exception as e:
        logger.error("diagnosis_failed", error=str(e), error_type=type(e).__name__)
        sys.exit(1)

    # 保存诊断结果
    diagnosis_path = output_dir / f"diagnosis_{problem.problem_id}_{timestamp}.json"
    with open(diagnosis_path, "w", encoding="utf-8") as f:
        json.dump(diagnosis.model_dump(), f, ensure_ascii=False, indent=2)

    print(f"✅ 诊断完成: {diagnosis_path}")
    print(f"   错误类型: {diagnosis.error_type}")
    print(f"   证据充分: {diagnosis.evidence_sufficient}")

    # Phase 2: 生成控制
    print("\n=== Phase 2: 生成控制 ===")
    engine = RuleEngine(config_path=args.rules)
    control = engine.generate_control(problem, diagnosis)

    # 保存控制 JSON
    control_path = output_dir / f"control_{problem.problem_id}_{timestamp}.json"
    with open(control_path, "w", encoding="utf-8") as f:
        json.dump(control.model_dump(), f, ensure_ascii=False, indent=2)

    print(f"✅ 生成控制 JSON: {control_path}")
    print(f"   目标 KC: {control.target_kc}")
    print(f"   训练重点: {control.error_context.training_focus}")
    print(f"   数字范围: {control.constraints.number_range}")
    print(f"   难度调整: {control.difficulty_adjustments.model_dump()}")

    print("\n" + "=" * 60)
    print(f"🎉 端到端完成！输出文件：")
    print(f"   诊断结果: {diagnosis_path}")
    print(f"   生成控制: {control_path}")
    print("=" * 60)


if __name__ == "__main__":
    cli_main()
