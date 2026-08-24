"""
变式题生成 CLI

从 GenerationControl JSON 生成变式题。

用法：
    python -m pipeline.generate_variant \
        --control outputs/control_math_g001_xxx.json \
        --output outputs/variant_math_g001.json
"""

import argparse
import json
import os
import sys
from pathlib import Path

import structlog

from agents.llm_client import LLMClient
from generator.variant import VariantGenerator
from schemas.generation import GenerationControl
from schemas.input import InputProblem

logger = structlog.get_logger(__name__)


def cli_main() -> None:
    """CLI 入口函数。"""
    parser = argparse.ArgumentParser(
        description="从生成控制 JSON 生成变式题",
    )
    parser.add_argument(
        "--control",
        "-c",
        required=True,
        help="生成控制 JSON 文件路径",
    )
    parser.add_argument(
        "--input",
        "-i",
        required=True,
        help="原题输入 JSON 文件路径（提供结构参考）",
    )
    parser.add_argument(
        "--output",
        "-o",
        required=True,
        help="输出 JSON 文件路径",
    )
    parser.add_argument(
        "--count",
        "-n",
        type=int,
        default=1,
        help="生成变式题数量（默认: 1）",
    )
    parser.add_argument(
        "--model",
        default="qwen-plus",
        help="LLM 模型（默认: qwen-plus）",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.7,
        help="采样温度（默认: 0.7）",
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

    # 读取控制 JSON
    control_path = Path(args.control)
    if not control_path.exists():
        logger.error("control_file_not_found", path=str(control_path))
        sys.exit(1)

    with open(control_path, encoding="utf-8") as f:
        control_data = json.load(f)

    control = GenerationControl.model_validate(control_data)

    # 读取原题输入
    input_path = Path(args.input)
    if not input_path.exists():
        logger.error("input_file_not_found", path=str(input_path))
        sys.exit(1)

    with open(input_path, encoding="utf-8") as f:
        raw_data = json.load(f)

    # 格式转换
    from loaders.case_loader import load_case
    if "case_id" in raw_data and "question" in raw_data:
        input_data = load_case(raw_data)
    else:
        input_data = raw_data

    problem = InputProblem.model_validate(input_data)

    # 初始化 LLM 客户端和生成器
    llm = LLMClient(api_key=api_key, default_model=args.model)
    generator = VariantGenerator(llm_client=llm, temperature=args.temperature)

    # 生成变式题
    print(f"\n=== 生成变式题 ===")
    print(f"原题: {problem.problem_id}")
    print(f"目标 KC: {control.target_kc}")
    print(f"训练重点: {control.error_context.training_focus}")
    print(f"生成数量: {args.count}")
    print()

    variants = generator.generate_batch(problem, control, count=args.count)

    # 写入输出
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    output_data = {
        "source_problem_id": problem.problem_id,
        "target_kc": control.target_kc,
        "variants_count": len(variants),
        "variants": [v.model_dump() for v in variants],
    }

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output_data, f, ensure_ascii=False, indent=2)

    print(f"\n✅ 生成完成！输出文件: {output_path}")
    print(f"   成功生成: {len(variants)}/{args.count} 道变式题")
    for v in variants:
        print(f"\n   变式题 {v.problem_id}:")
        print(f"   题目: {v.problem_text[:60]}...")
        print(f"   答案: {v.standard_answer}")
        print(f"   难度: {v.difficulty}")


if __name__ == "__main__":
    cli_main()
