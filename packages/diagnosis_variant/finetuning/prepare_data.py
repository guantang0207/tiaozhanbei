"""
微调数据准备（Fine-tuning Data Preparation）

从 XES3G5M 数据构建 LLaMA-Factory 格式的训练集。

策略：
- 对同一 KC 下的每对题目 (source, target) 构建一个训练样本
- input = source 原题 + 控制条件（target_kc = 该 KC）
- output = target 变式题

格式（LLaMA-Factory alpaca 格式）：
{
    "instruction": "根据以下生成控制条件，为原题生成一道变式题。",
    "input": "...",
    "output": "..."
}

用法：
    python -m finetuning.prepare_data \
        --output finetuning/data/train.json \
        --max-per-kc 20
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
    number_range: tuple[int, int] = (1, 100),
    training_focus: str = "巩固相关知识点",
) -> str:
    """构造输入部分（原题 + 控制条件）。"""
    return f"""=== 原题 ===
题目：{source_question['text']}
标准答案：{source_question['answer']}
标准解析：{source_question['analysis']}

=== 生成控制条件 ===
target_kc: {target_kc}
training_focus: {training_focus}
number_range: ({number_range[0]}, {number_range[1]})
require_context_change: true
preserve_structure: true
"""


def build_output_section(target_question: dict) -> str:
    """构造输出部分（变式题 JSON）。"""
    output = {
        "problem_text": target_question["text"],
        "standard_answer": target_question["answer"],
        "standard_solution": target_question["analysis"],
        "knowledge_points": target_question["concept"],
    }
    return json.dumps(output, ensure_ascii=False, indent=2)


def prepare_training_data(
    loader: XES3G5MLoader,
    max_pairs_per_kc: int = 20,
    seed: int = 42,
) -> list[dict[str, str]]:
    """
    从 XES3G5M 数据构建训练样本。

    Args:
        loader: XES3G5M 数据加载器
        max_pairs_per_kc: 每个 KC 最多生成的样本数
        seed: 随机种子

    Returns:
        alpaca 格式训练样本列表
    """
    random.seed(seed)
    samples = []

    # 获取所有叶子 KC（题目关联的 KC）
    leaf_kcs = loader.get_leaf_kcs()
    logger.info("preparing_data", leaf_kc_count=len(leaf_kcs))

    for kc_id in leaf_kcs:
        questions = loader.get_questions_by_kc(kc_id)

        if len(questions) < 2:
            logger.debug("kc_skipped_too_few_questions", kc_id=kc_id, count=len(questions))
            continue

        # 生成 (source, target) 对
        pairs = []
        for i, source in enumerate(questions):
            for j, target in enumerate(questions):
                if i != j:  # 源题和目标题不能相同
                    pairs.append((source, target))

        # 限制每 KC 最大样本数
        if len(pairs) > max_pairs_per_kc:
            pairs = random.sample(pairs, max_pairs_per_kc)

        kc_name = loader.get_kc_name(kc_id)
        training_focus = f"巩固{kc_name}知识点"

        for source, target in pairs:
            sample = {
                "instruction": TRAINING_INSTRUCTION,
                "input": build_input_section(source, kc_id, training_focus=training_focus),
                "output": build_output_section(target),
                # 附加元数据（便于分析，不参与训练）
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
            question_count=len(questions),
            pair_count=len(pairs),
        )

    # 打乱顺序
    random.shuffle(samples)
    logger.info("data_prepared", total_samples=len(samples))

    return samples


def cli_main() -> None:
    """CLI 入口。"""
    parser = argparse.ArgumentParser(
        description="从 XES3G5M 准备微调训练数据",
    )
    parser.add_argument(
        "--data-path",
        default=None,
        help="XES3G5M 数据目录路径",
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
        default=20,
        help="每个 KC 最多生成的样本数（默认: 20）",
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

    # 显示一个样本示例
    if samples:
        print("\n=== 样本示例 ===")
        example = samples[0]
        print(f"Instruction: {example['instruction'][:100]}...")
        print(f"\nInput:\n{example['input']}")
        print(f"\nOutput:\n{example['output']}")


if __name__ == "__main__":
    cli_main()
