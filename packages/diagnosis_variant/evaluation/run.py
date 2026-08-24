"""
评测 CLI 入口

用法：
    python -m evaluation.run --samples-dir samples/ --output-dir outputs/
"""

import argparse
import json
import os
import sys
from pathlib import Path

import structlog

from evaluation import evaluate_batch
from loaders.case_loader import load_case_file
from pipeline.diagnose import diagnose

logger = structlog.get_logger(__name__)


def run_evaluation(
    samples_dir: Path,
    api_key: str,
    base_url: str | None = None,
    model: str = "qwen-plus",
    output_dir: Path | None = None,
) -> dict:
    """
    对 samples_dir 中所有样例运行诊断并评测。

    Args:
        samples_dir: 样例目录
        api_key: DashScope API Key
        base_url: API base URL
        model: LLM 模型
        output_dir: 输出目录（可选）

    Returns:
        评测结果 dict
    """
    diagnoses = {}

    # 遍历所有样例文件
    sample_files = sorted(samples_dir.glob("math_g*.json"))
    logger.info("evaluation_start", sample_count=len(sample_files))

    for sample_file in sample_files:
        case_id = sample_file.stem
        logger.info("processing_case", case_id=case_id)

        try:
            flat_input, gold_annotation = load_case_file(sample_file)
            diagnosis = diagnose(
                input_data=flat_input,
                api_key=api_key,
                base_url=base_url,
                model=model,
            )
            diagnoses[case_id] = diagnosis
            logger.info(
                "case_done",
                case_id=case_id,
                error_type=diagnosis.error_type,
            )
        except Exception as e:
            logger.error(
                "case_failed",
                case_id=case_id,
                error=str(e),
                error_type=type(e).__name__,
            )
            continue

    # 评测
    result = evaluate_batch(samples_dir, diagnoses)

    # 输出结果
    if output_dir:
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / "evaluation_result.json"
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        logger.info("evaluation_written", path=str(output_path))

    return result


def cli_main() -> None:
    """评测 CLI 入口。"""
    parser = argparse.ArgumentParser(
        description="错题诊断评测（批量运行 + 准确率计算）",
    )
    parser.add_argument(
        "--samples-dir",
        "-s",
        required=True,
        help="样例目录路径",
    )
    parser.add_argument(
        "--output-dir",
        "-o",
        default="outputs/",
        help="输出目录路径（默认: outputs/）",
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

    # 获取 API key
    api_key = os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        logger.error("api_key_missing")
        logger.error("hint", message="请设置环境变量 DASHSCOPE_API_KEY")
        sys.exit(1)

    samples_dir = Path(args.samples_dir)
    output_dir = Path(args.output_dir)

    if not samples_dir.exists():
        logger.error("samples_dir_not_found", path=str(samples_dir))
        sys.exit(1)

    # 运行评测
    try:
        result = run_evaluation(
            samples_dir=samples_dir,
            api_key=api_key,
            base_url=args.base_url,
            model=args.model,
            output_dir=output_dir,
        )
    except Exception as e:
        logger.error("evaluation_failed", error=str(e), error_type=type(e).__name__)
        sys.exit(1)

    # 打印汇总
    summary = result["summary"]
    print("\n" + "=" * 60)
    print("评测汇总")
    print("=" * 60)
    print(f"总样本数: {summary['total_cases']}")
    print(f"错误类型准确率: {summary['error_type_accuracy']:.2%} ({summary['error_type_correct']}/{summary['total_cases']})")
    print(f"KC 准确率: {summary['kc_accuracy']:.2%} (可评测 {summary['kc_evaluable']} 个)")
    print(f"第一错误步骤准确率: {summary['first_error_step_accuracy']:.2%} (可评测 {summary['step_evaluable']} 个)")
    print(f"人工复核判断准确率: {summary['human_review_accuracy']:.2%} ({summary['human_review_correct']}/{summary['total_cases']})")
    print("=" * 60)

    # 打印每个 case 的详情
    print("\n各 case 详情：")
    for case_result in result["per_case"]:
        print(f"\n  [{case_result['case_id']}]")
        print(f"    错误类型: {'✅' if case_result['error_type_match'] else '❌'} 预测={case_result['predicted_error_type']} 标注={case_result['gold_error_type']}")
        print(f"    KC: {case_result['kc_match']}")
        print(f"    步骤: {case_result['first_error_step_match']}")
        print(f"    人工复核: {'✅' if case_result['human_review_match'] else '❌'}")


if __name__ == "__main__":
    cli_main()
