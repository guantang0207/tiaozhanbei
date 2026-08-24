"""
真实数据训练对准备

从 XES3G5M 数据构建 LLaMA-Factory 格式的训练集。

策略（相比 mock 版本改进）：
1. 使用应用题过滤（排除纯计算题）
2. 同 KC 配对（target_kc 一致）
3. 质量过滤：
   - 源题和目标题都必须是应用题
   - 源题和目标题不能完全相同
   - 题目文本长度适中
4. 智能采样：
   - 每 KC 限制最大对数（避免类别不平衡）
   - 优先选择差异较大的配对（更有训练价值）

用法：
    # 使用真实数据（下载后）
    python -m finetuning.prepare_data_real \
        --data-path datasets/xes3g5m_real \
        --output finetuning/data/train_real.json

    # 使用 mock 数据（测试）
    python -m finetuning.prepare_data_real \
        --data-path datasets/xes3g5m \
        --output finetuning/data/train.json
"""

import argparse
import json
import random
from pathlib import Path

import structlog

from loaders.xes3g5m_loader import XES3G5MLoader

logger = structlog.get_logger(__name__)

# 训练指令
TRAINING_INSTRUCTION = (
    "你是一位小学数学变式题生成专家。"
    "请根据「生成控制条件」，为给定的「原题」生成一道新的变式题。"
    "变式题必须：\n"
    "1. 考察「target_kc」指定的知识点\n"
    "2. 使用指定的数字范围\n"
    "3. 更换题目情境（人物、场景、物品）\n"
    "4. 保持原题的知识结构和运算类型\n"
    "5. 输出 JSON 格式，包含 problem_text、standard_answer、standard_solution 字段"
)


def build_input_section(
    source_question: dict,
    target_kc: str,
    target_kc_name: str = "",
    number_range: tuple[int, int] = (1, 100),
    training_focus: str = "巩固相关知识点",
) -> str:
    """构造输入部分（原题 + 控制条件）。"""
    source_text = source_question.get("problem_text") or source_question.get("text", "")
    source_answer = source_question.get("standard_answer") or source_question.get("answer", "")
    source_solution = source_question.get("standard_solution") or source_question.get("analysis", "")

    kc_display = f"{target_kc} ({target_kc_name})" if target_kc_name else target_kc

    return f"""=== 原题 ===
题目：{source_text}
标准答案：{source_answer}
标准解析：{source_solution}

=== 生成控制条件 ===
target_kc: {kc_display}
training_focus: {training_focus}
number_range: ({number_range[0]}, {number_range[1]})
require_context_change: true
preserve_structure: true
"""


def build_output_section(target_question: dict) -> str:
    """构造输出部分（变式题 JSON）。"""
    target_text = target_question.get("problem_text") or target_question.get("text", "")
    target_answer = target_question.get("standard_answer") or target_question.get("answer", "")
    target_solution = target_question.get("standard_solution") or target_question.get("analysis", "")
    target_kcs = target_question.get("knowledge_concepts") or target_question.get("concept", [])

    output = {
        "problem_text": target_text,
        "standard_answer": target_answer,
        "standard_solution": target_solution,
        "knowledge_points": target_kcs,
    }
    return json.dumps(output, ensure_ascii=False, indent=2)


def prepare_training_data(
    loader: XES3G5MLoader,
    max_pairs_per_kc: int = 50,
    min_text_length: int = 15,
    seed: int = 42,
) -> list[dict[str, str]]:
    """
    从 XES3G5M 数据构建训练样本。

    改进点（相比 mock 版本）：
    - 应用题过滤
    - 文本长度过滤
    - 智能采样（优先差异大的配对）
    """
    random.seed(seed)
    samples = []

    # 获取所有应用题
    word_problems = loader.get_word_problems()
    logger.info("filtered_word_problems", count=len(word_problems))

    # 按 KC 分组（只考虑应用题）
    kc_to_word_problems: dict[str, list[dict]] = {}
    for q in word_problems:
        concepts = q.get("knowledge_concepts") or q.get("concept") or []
        for cid in concepts:
            kc_to_word_problems.setdefault(cid, []).append(q)

    logger.info(
        "kc_distribution",
        kcs_with_problems=len(kc_to_word_problems),
        avg_per_kc=sum(len(qs) for qs in kc_to_word_problems.values()) / max(len(kc_to_word_problems), 1),
    )

    # 对每个 KC 生成训练对
    for kc_id, questions in kc_to_word_problems.items():
        if len(questions) < 2:
            logger.debug("kc_skipped_too_few", kc_id=kc_id, count=len(questions))
            continue

        # 生成所有可能的配对
        pairs = []
        for i, source in enumerate(questions):
            for j, target in enumerate(questions):
                if i == j:
                    continue

                # 质量过滤
                source_text = source.get("problem_text") or source.get("text", "")
                target_text = target.get("problem_text") or target.get("text", "")

                if len(source_text) < min_text_length or len(target_text) < min_text_length:
                    continue

                # 检查情境差异（简单启发式：前 10 个字符不同）
                if source_text[:10] == target_text[:10]:
                    continue

                pairs.append((source, target))

        if not pairs:
            logger.debug("kc_no_valid_pairs", kc_id=kc_id)
            continue

        # 智能采样
        if len(pairs) > max_pairs_per_kc:
            # 优先选择情境差异大的配对（通过文本长度差异估算）
            def diversity_score(pair):
                s_len = len(pair[0].get("problem_text") or pair[0].get("text", ""))
                t_len = len(pair[1].get("problem_text") or pair[1].get("text", ""))
                return abs(s_len - t_len)  # 长度差异大 = 情境差异大

            pairs.sort(key=diversity_score, reverse=True)
            pairs = pairs[:max_pairs_per_kc]
        else:
            random.shuffle(pairs)

        kc_name = loader.get_kc_name(kc_id)
        training_focus = f"巩固{kc_name}知识点" if kc_name else "巩固相关知识点"

        # 数字范围（简单启发式：基于题目中的数字）
        number_range = _estimate_number_range(questions)

        for source, target in pairs:
            sample = {
                "instruction": TRAINING_INSTRUCTION,
                "input": build_input_section(
                    source, kc_id, kc_name, number_range, training_focus
                ),
                "output": build_output_section(target),
                "_meta": {
                    "source_qid": source.get("qid", ""),
                    "target_qid": target.get("qid", ""),
                    "kc_id": kc_id,
                },
            }
            samples.append(sample)

        logger.info(
            "kc_processed",
            kc_id=kc_id,
            kc_name=kc_name,
            question_count=len(questions),
            pair_count=len(pairs),
        )

    # 打乱
    random.shuffle(samples)
    logger.info("data_prepared", total_samples=len(samples))

    return samples


def _estimate_number_range(questions: list[dict]) -> tuple[int, int]:
    """从题目中估计数字范围。"""
    import re

    all_numbers = []
    for q in questions:
        text = q.get("problem_text") or q.get("text", "")
        numbers = re.findall(r"\d+", text)
        all_numbers.extend(int(n) for n in numbers if n.isdigit())

    if not all_numbers:
        return (1, 100)

    # 取 5%-95% 分位数作为范围
    all_numbers.sort()
    low_idx = max(0, len(all_numbers) // 20)
    high_idx = min(len(all_numbers) - 1, len(all_numbers) * 19 // 20)

    low = max(1, all_numbers[low_idx] - 5)
    high = all_numbers[high_idx] + 5

    return (low, high)


def cli_main() -> None:
    """CLI 入口。"""
    parser = argparse.ArgumentParser(
        description="从 XES3G5M 准备真实数据微调训练集",
    )
    parser.add_argument(
        "--data-path",
        default=None,
        help="XES3G5M 数据目录路径（None 则自动检测）",
    )
    parser.add_argument(
        "--output",
        "-o",
        required=True,
        help="输出 JSON 文件路径",
    )
    parser.add_argument(
        "--max-per-kc",
        type=int,
        default=50,
        help="每个 KC 最多生成的样本数（默认: 50）",
    )
    parser.add_argument(
        "--min-text-length",
        type=int,
        default=15,
        help="题目文本最小长度（默认: 15）",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="随机种子",
    )

    args = parser.parse_args()

    # 配置 structlog
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.dev.ConsoleRenderer(),
        ],
    )

    # 加载数据
    loader = XES3G5MLoader(data_path=args.data_path)
    logger.info("data_loaded", **loader.summary())

    # 准备训练数据
    samples = prepare_training_data(
        loader,
        max_pairs_per_kc=args.max_per_kc,
        min_text_length=args.min_text_length,
        seed=args.seed,
    )

    # 写入文件
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(samples, f, ensure_ascii=False, indent=2)

    logger.info("data_written", path=str(output_path), sample_count=len(samples))
    print(f"\n✅ 训练数据已写入: {output_path}")
    print(f"   样本总数: {len(samples)}")

    # 显示样本示例
    if samples:
        print("\n=== 样本示例 ===")
        example = samples[0]
        print(f"Instruction: {example['instruction'][:100]}...")
        print(f"\nInput:\n{example['input']}")
        print(f"\nOutput:\n{example['output']}")


if __name__ == "__main__":
    cli_main()
