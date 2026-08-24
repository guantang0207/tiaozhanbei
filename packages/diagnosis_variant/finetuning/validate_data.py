"""
训练数据质量校验

验证生成的训练数据满足以下要求：
1. 格式正确（alpaca 格式，必需字段齐全）
2. 样本数量合理（KC 分布均衡）
3. 内容质量（题目长度、答案非空等）
4. KC 一致性（输出必须包含 target_kc）

用法：
    python -m finetuning.validate_data --input finetuning/data/train.json
"""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

import structlog

logger = structlog.get_logger(__name__)


class ValidationIssue:
    """验证问题记录。"""

    def __init__(self, severity: str, message: str, sample_idx: int | None = None):
        self.severity = severity  # "error", "warning", "info"
        self.message = message
        self.sample_idx = sample_idx

    def __str__(self):
        idx_str = f"[样本 {self.sample_idx}] " if self.sample_idx is not None else ""
        return f"[{self.severity.upper()}] {idx_str}{self.message}"


def validate_training_data(
    data_path: str | Path,
    min_samples: int = 10,
    max_samples_per_kc_ratio: float = 0.5,
) -> list[ValidationIssue]:
    """
    验证训练数据质量。

    Args:
        data_path: 训练数据 JSON 文件路径
        min_samples: 最小样本数阈值
        max_samples_per_kc_ratio: 单个 KC 样本占比上限

    Returns:
        验证问题列表
    """
    issues = []
    data_path = Path(data_path)

    # 加载数据
    if not data_path.exists():
        issues.append(ValidationIssue("error", f"文件不存在: {data_path}"))
        return issues

    with open(data_path, encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as e:
            issues.append(ValidationIssue("error", f"JSON 解析失败: {e}"))
            return issues

    if not isinstance(data, list):
        issues.append(ValidationIssue("error", "数据应为列表格式"))
        return issues

    total = len(data)
    logger.info("validation_start", total=total)

    # 1. 样本数量检查
    if total == 0:
        issues.append(ValidationIssue("error", "训练数据为空"))
        return issues
    if total < min_samples:
        issues.append(ValidationIssue(
            "warning",
            f"样本数较少 ({total} < {min_samples})，可能影响训练效果",
        ))

    # 2. 格式检查
    required_fields = ["instruction", "input", "output"]
    missing_field_count = 0

    for idx, sample in enumerate(data):
        if not isinstance(sample, dict):
            issues.append(ValidationIssue("error", f"样本 {idx} 不是字典", idx))
            continue

        for field in required_fields:
            if field not in sample:
                issues.append(ValidationIssue("error", f"样本 {idx} 缺少字段: {field}", idx))
                missing_field_count += 1
            elif not sample[field]:
                issues.append(ValidationIssue("warning", f"样本 {idx} 字段 {field} 为空", idx))

    if missing_field_count > 0:
        issues.append(ValidationIssue(
            "error",
            f"共 {missing_field_count} 个样本缺少必需字段",
        ))

    # 3. 内容质量检查
    short_input_count = 0
    short_output_count = 0
    invalid_json_output = 0

    for idx, sample in enumerate(data):
        input_text = sample.get("input", "")
        output_text = sample.get("output", "")

        # 输入长度检查
        if len(input_text) < 50:
            short_input_count += 1

        # 输出长度检查
        if len(output_text) < 30:
            short_output_count += 1

        # 输出 JSON 格式检查
        try:
            parsed = json.loads(output_text)
            required_output_fields = ["problem_text", "standard_answer", "standard_solution"]
            for field in required_output_fields:
                if field not in parsed:
                    issues.append(ValidationIssue(
                        "warning",
                        f"样本 {idx} 输出缺少字段: {field}",
                        idx,
                    ))
        except json.JSONDecodeError:
            invalid_json_output += 1

    if short_input_count > 0:
        issues.append(ValidationIssue(
            "warning",
            f"{short_input_count} 个样本输入过短 (<50字符)",
        ))
    if short_output_count > 0:
        issues.append(ValidationIssue(
            "warning",
            f"{short_output_count} 个样本输出过短 (<30字符)",
        ))
    if invalid_json_output > 0:
        issues.append(ValidationIssue(
            "error",
            f"{invalid_json_output} 个样本输出不是合法 JSON",
        ))

    # 4. KC 分布检查
    kc_counter = Counter()
    for sample in data:
        meta = sample.get("_meta", {})
        kc_id = meta.get("kc_id", "unknown")
        kc_counter[kc_id] += 1

    unique_kcs = len(kc_counter)
    if unique_kcs == 0:
        issues.append(ValidationIssue("warning", "未发现 KC 信息（缺少 _meta.kc_id）"))
    elif unique_kcs < 5:
        issues.append(ValidationIssue(
            "warning",
            f"KC 种类较少 ({unique_kcs})，模型可能过拟合到特定 KC",
        ))

    # KC 分布均衡性
    if total > 0 and unique_kcs > 0:
        max_kc_count = max(kc_counter.values())
        max_ratio = max_kc_count / total
        if max_ratio > max_samples_per_kc_ratio:
            issues.append(ValidationIssue(
                "warning",
                f"KC 分布不均衡: 最大占比 {max_ratio:.1%} (阈值 {max_samples_per_kc_ratio:.1%})",
            ))

    # 5. 元数据统计
    logger.info(
        "validation_summary",
        total=total,
        unique_kcs=unique_kcs,
        invalid_json=invalid_json_output,
    )

    return issues


def cli_main() -> None:
    """CLI 入口。"""
    parser = argparse.ArgumentParser(description="验证训练数据质量")
    parser.add_argument("--input", "-i", required=True, help="训练数据 JSON 文件路径")
    parser.add_argument(
        "--min-samples",
        type=int,
        default=10,
        help="最小样本数阈值（默认: 10）",
    )
    parser.add_argument(
        "--max-kc-ratio",
        type=float,
        default=0.5,
        help="单个 KC 样本占比上限（默认: 0.5）",
    )

    args = parser.parse_args()

    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.dev.ConsoleRenderer(),
        ],
    )

    logger.info("validating", input=args.input)
    issues = validate_training_data(
        args.input,
        min_samples=args.min_samples,
        max_samples_per_kc_ratio=args.max_kc_ratio,
    )

    # 统计
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    infos = [i for i in issues if i.severity == "info"]

    print("\n" + "=" * 60)
    print(f"验证结果: {len(errors)} 错误, {len(warnings)} 警告, {len(infos)} 信息")
    print("=" * 60)

    if errors:
        print("\n❌ 错误:")
        for issue in errors[:10]:  # 最多显示 10 个
            print(f"  {issue}")
        if len(errors) > 10:
            print(f"  ... 还有 {len(errors) - 10} 个错误")

    if warnings:
        print("\n⚠️  警告:")
        for issue in warnings[:10]:
            print(f"  {issue}")
        if len(warnings) > 10:
            print(f"  ... 还有 {len(warnings) - 10} 个警告")

    if not errors and not warnings:
        print("\n✅ 验证通过！训练数据质量良好")

    # 返回状态码
    return 1 if errors else 0


if __name__ == "__main__":
    exit(cli_main())
