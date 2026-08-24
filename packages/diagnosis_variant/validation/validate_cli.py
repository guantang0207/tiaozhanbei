"""
变式题验证 CLI 工具

用法：
    # 验证单个变式题
    python -m validation.validate_cli validate --variant variant.json --sample math_g001.json

    # 批量验证
    python -m validation.validate_cli batch --samples samples/ --output results.json

    # 只做硬约束验证（不调用 LLM，快速）
    python -m validation.validate_cli validate --variant variant.json --sample math_g001.json --hard-only
"""

import argparse
import json
import sys
from pathlib import Path

# 添加项目根目录到 path
sys.path.insert(0, str(Path(__file__).parent.parent))

from validation import HardValidator, SoftValidator, ValidationResult, SoftScoreResult
from agents.llm_client import LLMClient


def load_json(path: str) -> dict:
    """加载 JSON 文件"""
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def validate_single(
    variant_data: dict,
    sample_data: dict,
    hard_only: bool = False,
    api_key: str = None
) -> dict:
    """
    验证单个变式题

    Args:
        variant_data: 变式题数据 {
            'problem': '题目文本',
            'answer': '答案',
            'solution': '解析',
            'knowledge_points': ['KC_XXX'],
            'difficulty': 2,
            'target_kc': 'KC_XXX',
            'training_focus': '训练重点'
        }
        sample_data: 原始样本数据
        hard_only: 是否只做硬约束验证
        api_key: DashScope API Key

    Returns:
        {
            'hard_validation': {...},
            'soft_validation': {...}  # 如果 hard_only=False
        }
    """
    # 硬约束验证
    hard_validator = HardValidator()
    hard_results = hard_validator.validate_all(
        problem_text=variant_data.get('problem', ''),
        answer=variant_data.get('answer', ''),
        solution=variant_data.get('solution', ''),
        target_kc=variant_data.get('target_kc', ''),
        knowledge_points=variant_data.get('knowledge_points', []),
        difficulty=variant_data.get('difficulty', 2)
    )

    result = {
        'hard_validation': {
            'all_passed': hard_results['all_passed'],
            'results': {
                k: {
                    'passed': v.passed,
                    'message': v.message,
                    'details': v.details
                }
                for k, v in hard_results['results'].items()
            }
        }
    }

    # 软评分验证（可选）
    if not hard_only:
        # 从样本中提取信息
        original_problem = sample_data.get('question', {}).get('text', '')
        original_answer = sample_data.get('question', {}).get('standard_answer', '')
        student_answer = sample_data.get('student_response', {}).get('answer', '')
        error_description = sample_data.get('gold_annotation', {}).get('description', '')

        # 初始化 LLM 客户端
        import os
        if api_key is None:
            api_key = os.environ.get('DASHSCOPE_API_KEY', '')

        if not api_key:
            print("警告：未提供 API Key，跳过软评分验证", file=sys.stderr)
            result['soft_validation'] = {
                'skipped': True,
                'reason': '未提供 API Key'
            }
        else:
            llm_client = LLMClient(api_key=api_key)
            soft_validator = SoftValidator(llm_client)

            # 准备难度调整信息（默认无调整）
            target_difficulty_adjustments = {
                'concept': 0,
                'calculation': 0,
                'reading_load': 0,
                'reasoning_steps': 0,
                'distractors': 0
            }

            soft_results = soft_validator.validate_all(
                original_problem=original_problem,
                original_answer=original_answer,
                student_answer=student_answer,
                error_description=error_description,
                original_difficulty=sample_data.get('question', {}).get('difficulty', 2),
                target_difficulty_adjustments=target_difficulty_adjustments,
                training_focus=variant_data.get('training_focus', ''),
                variant_problem=variant_data.get('problem', ''),
                variant_answer=variant_data.get('answer', ''),
                variant_difficulty=variant_data.get('difficulty', 2)
            )

            result['soft_validation'] = {
                'average_score': soft_results['average_score'],
                'results': {
                    k: {
                        'score': v.score,
                        'message': v.message,
                        'details': v.details
                    }
                    for k, v in soft_results['results'].items()
                }
            }

    return result


def cmd_validate(args):
    """验证单个变式题"""
    variant_data = load_json(args.variant)
    sample_data = load_json(args.sample)

    result = validate_single(
        variant_data=variant_data,
        sample_data=sample_data,
        hard_only=args.hard_only,
        api_key=args.api_key
    )

    # 输出结果
    print(json.dumps(result, ensure_ascii=False, indent=2))

    # 返回退出码
    if not result['hard_validation']['all_passed']:
        return 1
    return 0


def cmd_batch(args):
    """批量验证"""
    samples_dir = Path(args.samples)
    output_file = Path(args.output)

    # 查找所有 sample 文件
    sample_files = sorted(samples_dir.glob('math_g*.json'))

    if not sample_files:
        print(f"错误：在 {samples_dir} 中未找到 sample 文件", file=sys.stderr)
        return 1

    print(f"找到 {len(sample_files)} 个样本文件", file=sys.stderr)

    all_results = {}
    passed_count = 0

    for sample_file in sample_files:
        print(f"处理 {sample_file.name}...", file=sys.stderr)

        # 加载样本
        sample_data = load_json(str(sample_file))

        # 查找对应的变式题文件（如果存在）
        variant_file = sample_file.parent / f"variant_{sample_file.stem}.json"
        if not variant_file.exists():
            print(f"  跳过：未找到变式题文件 {variant_file.name}", file=sys.stderr)
            continue

        variant_data = load_json(str(variant_file))

        # 验证
        result = validate_single(
            variant_data=variant_data,
            sample_data=sample_data,
            hard_only=args.hard_only,
            api_key=args.api_key
        )

        all_results[sample_file.stem] = result

        if result['hard_validation']['all_passed']:
            passed_count += 1
            print(f"  ✓ 硬约束验证通过", file=sys.stderr)
        else:
            print(f"  ✗ 硬约束验证失败", file=sys.stderr)

    # 保存结果
    output_data = {
        'total': len(all_results),
        'passed': passed_count,
        'failed': len(all_results) - passed_count,
        'results': all_results
    }

    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(output_data, f, ensure_ascii=False, indent=2)

    print(f"\n批量验证完成：{passed_count}/{len(all_results)} 通过", file=sys.stderr)
    print(f"结果已保存到 {output_file}", file=sys.stderr)

    return 0 if passed_count == len(all_results) else 1


def main():
    """主函数"""
    parser = argparse.ArgumentParser(
        description='变式题验证工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  # 验证单个变式题
  python -m validation.validate_cli validate --variant variant.json --sample math_g001.json

  # 批量验证
  python -m validation.validate_cli batch --samples samples/ --output results.json

  # 只做硬约束验证
  python -m validation.validate_cli validate --variant variant.json --sample math_g001.json --hard-only
        """
    )

    subparsers = parser.add_subparsers(dest='command', help='子命令')

    # validate 子命令
    validate_parser = subparsers.add_parser('validate', help='验证单个变式题')
    validate_parser.add_argument('--variant', required=True, help='变式题 JSON 文件路径')
    validate_parser.add_argument('--sample', required=True, help='原始样本 JSON 文件路径')
    validate_parser.add_argument('--hard-only', action='store_true', help='只做硬约束验证（不调用 LLM）')
    validate_parser.add_argument('--api-key', help='DashScope API Key（可选，默认从环境变量读取）')

    # batch 子命令
    batch_parser = subparsers.add_parser('batch', help='批量验证')
    batch_parser.add_argument('--samples', required=True, help='样本目录路径')
    batch_parser.add_argument('--output', required=True, help='输出结果 JSON 文件路径')
    batch_parser.add_argument('--hard-only', action='store_true', help='只做硬约束验证')
    batch_parser.add_argument('--api-key', help='DashScope API Key')

    args = parser.parse_args()

    if args.command == 'validate':
        sys.exit(cmd_validate(args))
    elif args.command == 'batch':
        sys.exit(cmd_batch(args))
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == '__main__':
    main()
