"""
完整流水线 CLI（错题 → 诊断 → 控制 → 变式题 → 验证）

串联 Phase 1 + Phase 2 + Phase 3 + Phase 4。

用法：
    python -m pipeline.full_pipeline \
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
from generator.variant import VariantGenerator
from generator.local_variant import LocalVariantGenerator
from loaders.case_loader import load_case
from pipeline.diagnose import diagnose
from schemas.input import InputProblem
from agents.llm_client import LLMClient
from validation import HardValidator, SoftValidator

logger = structlog.get_logger(__name__)


def cli_main() -> None:
    """完整流水线入口。"""
    parser = argparse.ArgumentParser(
        description="完整流水线：错题 → 诊断 → 控制 → 变式题",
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
    parser.add_argument(
        "--variant-count",
        "-n",
        type=int,
        default=1,
        help="生成变式题数量（默认: 1）",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.7,
        help="生成采样温度（默认: 0.7）",
    )
    parser.add_argument(
        "--use-local",
        action="store_true",
        help="使用本地微调模型（替代 API）生成变式题",
    )
    parser.add_argument(
        "--lora-path",
        default="saves/qwen-variant-gen/lora",
        help="LoRA 适配器路径（默认: saves/qwen-variant-gen/lora）",
    )
    parser.add_argument(
        "--base-model-path",
        default="/new-data/cyb/BigModel/qwen2/qwen2.5/Qwen2.5-7B-Instruct",
        help="基础模型路径",
    )
    parser.add_argument(
        "--device",
        default="cuda:0",
        help="本地模型推理设备（默认: cuda:0）",
    )
    parser.add_argument(
        "--skip-diagnosis",
        action="store_true",
        help="跳过诊断阶段，使用已有诊断结果",
    )
    parser.add_argument(
        "--diagnosis-file",
        default=None,
        help="已有诊断结果文件路径（配合 --skip-diagnosis 使用）",
    )
    parser.add_argument(
        "--skip-control",
        action="store_true",
        help="跳过控制阶段，使用已有控制 JSON",
    )
    parser.add_argument(
        "--control-file",
        default=None,
        help="已有控制 JSON 文件路径（配合 --skip-control 使用）",
    )
    parser.add_argument(
        "--skip-validation",
        action="store_true",
        help="跳过验证阶段（默认执行验证）",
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

    llm = LLMClient(
        api_key=api_key,
        base_url=args.base_url,
        default_model=args.model,
    )

    # === Phase 1: 诊断 ===
    print("\n" + "=" * 60)
    print("Phase 1: 错因诊断")
    print("=" * 60)

    if args.skip_diagnosis:
        diagnosis_path = Path(args.diagnosis_file)
        with open(diagnosis_path, encoding="utf-8") as f:
            from schemas.output import DiagnosisOutput
            diagnosis = DiagnosisOutput.model_validate(json.load(f))
        print(f"⏭️ 跳过诊断，使用已有: {diagnosis_path}")
    else:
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

        diagnosis_path = output_dir / f"diagnosis_{problem.problem_id}_{timestamp}.json"
        with open(diagnosis_path, "w", encoding="utf-8") as f:
            json.dump(diagnosis.model_dump(), f, ensure_ascii=False, indent=2)

    print(f"✅ 诊断完成: {diagnosis_path}")
    print(f"   错误类型: {diagnosis.error_type}")
    print(f"   薄弱 KC: {diagnosis.weak_knowledge_concepts}")
    print(f"   证据充分: {diagnosis.evidence_sufficient}")

    # === Phase 2: 生成控制 ===
    print("\n" + "=" * 60)
    print("Phase 2: 生成控制")
    print("=" * 60)

    if args.skip_control:
        control_path = Path(args.control_file)
        with open(control_path, encoding="utf-8") as f:
            from schemas.generation import GenerationControl
            control = GenerationControl.model_validate(json.load(f))
        print(f"⏭️ 跳过控制，使用已有: {control_path}")
    else:
        engine = RuleEngine(config_path=args.rules)
        control = engine.generate_control(problem, diagnosis)

        control_path = output_dir / f"control_{problem.problem_id}_{timestamp}.json"
        with open(control_path, "w", encoding="utf-8") as f:
            json.dump(control.model_dump(), f, ensure_ascii=False, indent=2)

    print(f"✅ 控制生成: {control_path}")
    print(f"   目标 KC: {control.target_kc}")
    print(f"   训练重点: {control.error_context.training_focus}")
    print(f"   数字范围: {control.constraints.number_range}")

    # === Phase 3: 变式题生成 ===
    print("\n" + "=" * 60)
    print("Phase 3: 变式题生成")
    print("=" * 60)

    if args.use_local:
        # 使用本地微调模型
        print(f"使用本地模型: {args.lora_path}")
        generator = LocalVariantGenerator(
            base_model_path=args.base_model_path,
            lora_path=args.lora_path,
            device=args.device,
            temperature=args.temperature,
        )
    else:
        # 使用 API
        generator = VariantGenerator(llm_client=llm, temperature=args.temperature)

    variants = generator.generate_batch(problem, control, count=args.variant_count)

    # 写入变式题输出
    variant_output = {
        "source_problem_id": problem.problem_id,
        "target_kc": control.target_kc,
        "variants_count": len(variants),
        "variants": [v.model_dump() for v in variants],
    }
    variant_path = output_dir / f"variants_{problem.problem_id}_{timestamp}.json"
    with open(variant_path, "w", encoding="utf-8") as f:
        json.dump(variant_output, f, ensure_ascii=False, indent=2)

    print(f"✅ 变式题生成: {variant_path}")
    print(f"   成功生成: {len(variants)}/{args.variant_count} 道")

    for v in variants:
        print(f"\n   [{v.problem_id}]")
        print(f"   题目: {v.problem_text}")
        print(f"   答案: {v.standard_answer}")
        print(f"   难度: {v.difficulty}")

    # === Phase 4: 验证（可选）===
    if not args.skip_validation:
        print("\n" + "=" * 60)
        print("Phase 4: 变式题验证")
        print("=" * 60)

        hard_validator = HardValidator()

        # 如果有 API key，也做软评分
        api_key = os.environ.get('DASHSCOPE_API_KEY')
        soft_validator = SoftValidator(llm) if api_key else None

        validation_results = []
        passed_count = 0

        for v in variants:
            # 硬约束验证
            hard_result = hard_validator.validate_all(
                problem_text=v.problem_text,
                answer=v.standard_answer,
                solution=v.standard_solution,
                target_kc=control.target_kc,
                knowledge_points=v.knowledge_points,
                difficulty=v.difficulty
            )

            result = {
                'problem_id': v.problem_id,
                'hard_validation': {
                    'all_passed': hard_result['all_passed'],
                    'results': {
                        k: {'passed': v.passed, 'message': v.message}
                        for k, v in hard_result['results'].items()
                    }
                }
            }

            # 软评分验证（可选）
            if soft_validator:
                soft_result = soft_validator.validate_all(
                    original_problem=problem.question_text,
                    original_answer=problem.standard_answer,
                    student_answer=input_data.get('student_response', {}).get('answer', ''),
                    error_description=diagnosis.gold_annotation.description if diagnosis.gold_annotation else '',
                    original_difficulty=problem.difficulty,
                    target_difficulty_adjustments=control.difficulty_adjustments.model_dump(),
                    training_focus=control.error_context.training_focus,
                    variant_problem=v.problem_text,
                    variant_answer=v.standard_answer,
                    variant_difficulty=v.difficulty
                )
                result['soft_validation'] = {
                    'average_score': soft_result['average_score'],
                    'results': {
                        k: {'score': v.score, 'message': v.message}
                        for k, v in soft_result['results'].items()
                    }
                }

            validation_results.append(result)

            if hard_result['all_passed']:
                passed_count += 1
                status = '✓'
            else:
                status = '✗'

            print(f"{status} [{v.problem_id}] 硬约束: {'通过' if hard_result['all_passed'] else '失败'}", end='')
            if soft_validator:
                avg_score = result['soft_validation']['average_score']
                print(f" | 软评分: {avg_score:.2f}")
            else:
                print()

        # 保存验证结果
        validation_output = {
            'source_problem_id': problem.problem_id,
            'total_variants': len(variants),
            'passed_count': passed_count,
            'failed_count': len(variants) - passed_count,
            'results': validation_results
        }
        validation_path = output_dir / f"validation_{problem.problem_id}_{timestamp}.json"
        with open(validation_path, "w", encoding="utf-8") as f:
            json.dump(validation_output, f, ensure_ascii=False, indent=2)

        print(f"\n✅ 验证完成: {validation_path}")
        print(f"   通过: {passed_count}/{len(variants)} 道")

    # === 总结 ===
    print("\n" + "=" * 60)
    print("🎉 完整流水线完成！")
    print("=" * 60)
    print(f"输入: {input_path}")
    print(f"输出文件:")
    print(f"   Phase 1 诊断: {diagnosis_path}")
    print(f"   Phase 2 控制: {control_path}")
    print(f"   Phase 3 变式: {variant_path}")
    if not args.skip_validation:
        print(f"   Phase 4 验证: {validation_path}")


if __name__ == "__main__":
    cli_main()
