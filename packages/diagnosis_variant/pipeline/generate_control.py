"""
生成控制 CLI（单条）

从诊断结果 + 原题输入 生成控制 JSON。

用法：
    python -m pipeline.generate_control \
        --input samples/math_g001.json \
        --diagnosis outputs/diagnosis_math_g001_xxx.json \
        --output outputs/control_math_g001.json
"""

import argparse
import json
import sys
from pathlib import Path

import structlog

from engine.rules import RuleEngine
from loaders.case_loader import load_case
from schemas.input import InputProblem
from schemas.output import DiagnosisOutput

logger = structlog.get_logger(__name__)


def cli_main() -> None:
    """CLI 入口函数。"""
    parser = argparse.ArgumentParser(
        description="从诊断结果生成控制 JSON",
    )
    parser.add_argument(
        "--input",
        "-i",
        required=True,
        help="原题输入 JSON 文件路径",
    )
    parser.add_argument(
        "--diagnosis",
        "-d",
        required=True,
        help="诊断结果 JSON 文件路径",
    )
    parser.add_argument(
        "--output",
        "-o",
        required=True,
        help="输出 JSON 文件路径",
    )
    parser.add_argument(
        "--rules",
        "-r",
        default=None,
        help="规则配置文件路径（默认: config/rules.toml）",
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

    # 读取输入
    input_path = Path(args.input)
    if not input_path.exists():
        logger.error("input_file_not_found", path=str(input_path))
        sys.exit(1)

    with open(input_path, encoding="utf-8") as f:
        raw_data = json.load(f)

    # 格式转换（如果是嵌套格式）
    if "case_id" in raw_data and "question" in raw_data:
        input_data = load_case(raw_data)
        logger.info("input_converted", case_id=input_data.get("problem_id"))
    else:
        input_data = raw_data

    problem = InputProblem.model_validate(input_data)

    # 读取诊断结果
    diagnosis_path = Path(args.diagnosis)
    if not diagnosis_path.exists():
        logger.error("diagnosis_file_not_found", path=str(diagnosis_path))
        sys.exit(1)

    with open(diagnosis_path, encoding="utf-8") as f:
        diagnosis_data = json.load(f)

    diagnosis = DiagnosisOutput.model_validate(diagnosis_data)

    # 初始化规则引擎
    engine = RuleEngine(config_path=args.rules)

    # 生成控制 JSON
    control = engine.generate_control(problem, diagnosis)

    # 写入输出
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(control.model_dump(), f, ensure_ascii=False, indent=2)

    logger.info("control_written", path=str(output_path))
    print(f"\n✅ 生成控制 JSON 已写入: {output_path}")
    print(f"   目标 KC: {control.target_kc}")
    print(f"   训练重点: {control.error_context.training_focus}")
    print(f"   数字范围: {control.constraints.number_range}")


if __name__ == "__main__":
    cli_main()
