"""
评测模块（Evaluation）

对比诊断输出（DiagnosisOutput）与人工标注（GoldAnnotation），计算准确率等指标。
"""

import json
from pathlib import Path
from typing import Any

import structlog
from pydantic import BaseModel, ValidationError

from loaders.case_loader import load_gold_annotation
from schemas.gold import GoldAnnotation
from schemas.output import DiagnosisOutput

logger = structlog.get_logger(__name__)


class EvaluationResult(BaseModel):
    """单个 case 的评测结果。"""

    case_id: str
    # 错误类型评测
    error_type_match: bool
    predicted_error_type: str | None
    gold_error_type: str | None
    # KC 评测
    kc_match: bool | None  # None 表示 gold 中无 target_kc
    predicted_kc: list[str]
    gold_kc: str | None
    # 步骤评测
    first_error_step_match: bool | None  # None 表示 gold 中无 first_error_step
    predicted_step: int | None
    gold_step: int | None
    # 人工复核评测
    human_review_match: bool
    predicted_human_review: bool
    gold_human_review: bool
    # 证据充分性
    evidence_sufficient: bool


def evaluate_single(
    diagnosis: DiagnosisOutput,
    gold: GoldAnnotation,
    case_id: str,
) -> EvaluationResult:
    """
    评测单个 case。

    Args:
        diagnosis: 系统诊断输出
        gold: 人工标注
        case_id: case 标识

    Returns:
        EvaluationResult
    """
    # 错误类型匹配
    error_type_match = (
        diagnosis.error_type == gold.primary_error_type
        if gold.primary_error_type
        else False
    )

    # KC 匹配：gold 的 target_kc 在 diagnosis 的 weak_knowledge_concepts 中
    if gold.target_kc is not None:
        kc_match = gold.target_kc in diagnosis.weak_knowledge_concepts
    else:
        kc_match = None  # gold 中无 target_kc，无法评测

    # 步骤匹配
    if gold.first_error_step is not None:
        first_error_step_match = (diagnosis.first_error_step == gold.first_error_step)
    else:
        first_error_step_match = None

    # 人工复核匹配
    human_review_match = (
        diagnosis.needs_human_review == gold.needs_human_review
    )

    return EvaluationResult(
        case_id=case_id,
        error_type_match=error_type_match,
        predicted_error_type=diagnosis.error_type,
        gold_error_type=gold.primary_error_type,
        kc_match=kc_match,
        predicted_kc=diagnosis.weak_knowledge_concepts,
        gold_kc=gold.target_kc,
        first_error_step_match=first_error_step_match,
        predicted_step=diagnosis.first_error_step,
        gold_step=gold.first_error_step,
        human_review_match=human_review_match,
        predicted_human_review=diagnosis.needs_human_review,
        gold_human_review=gold.needs_human_review,
        evidence_sufficient=diagnosis.evidence_sufficient,
    )


def evaluate_batch(
    samples_dir: str | Path,
    diagnoses: dict[str, DiagnosisOutput],
) -> dict[str, Any]:
    """
    批量评测。

    Args:
        samples_dir: 样例目录路径
        diagnoses: {case_id: DiagnosisOutput} 映射

    Returns:
        评测汇总 dict
    """
    samples_dir = Path(samples_dir)
    results: list[EvaluationResult] = []

    # 遍历 samples 目录中的所有 JSON 文件
    for sample_file in sorted(samples_dir.glob("math_g*.json")):
        with open(sample_file, encoding="utf-8") as f:
            raw = json.load(f)

        case_id = raw.get("case_id", sample_file.stem)
        gold_data = load_gold_annotation(raw)

        if gold_data is None:
            logger.warning("no_gold_annotation", case_id=case_id)
            continue

        try:
            gold = GoldAnnotation.model_validate(gold_data)
        except ValidationError as e:
            logger.error("gold_validation_failed", case_id=case_id, error=str(e))
            continue

        if case_id not in diagnoses:
            logger.warning("no_diagnosis_for_case", case_id=case_id)
            continue

        result = evaluate_single(diagnoses[case_id], gold, case_id)
        results.append(result)

    # 计算汇总指标
    summary = _compute_summary(results)

    return {
        "per_case": [r.model_dump() for r in results],
        "summary": summary,
    }


def _compute_summary(results: list[EvaluationResult]) -> dict[str, Any]:
    """计算评测汇总指标。"""
    if not results:
        return {
            "total_cases": 0,
            "error_type_accuracy": 0.0,
            "error_type_correct": 0,
            "kc_accuracy": 0.0,
            "kc_evaluable": 0,
            "first_error_step_accuracy": 0.0,
            "step_evaluable": 0,
            "human_review_accuracy": 0.0,
            "human_review_correct": 0,
        }

    n = len(results)

    # 错误类型准确率
    error_type_correct = sum(1 for r in results if r.error_type_match)
    error_type_accuracy = error_type_correct / n

    # KC 准确率（排除 gold 中无 target_kc 的 case）
    kc_evaluable = [r for r in results if r.kc_match is not None]
    if kc_evaluable:
        kc_correct = sum(1 for r in kc_evaluable if r.kc_match)
        kc_accuracy = kc_correct / len(kc_evaluable)
    else:
        kc_accuracy = 0.0

    # 第一错误步骤准确率
    step_evaluable = [r for r in results if r.first_error_step_match is not None]
    if step_evaluable:
        step_correct = sum(1 for r in step_evaluable if r.first_error_step_match)
        step_accuracy = step_correct / len(step_evaluable)
    else:
        step_accuracy = 0.0

    # 人工复核准确率
    review_correct = sum(1 for r in results if r.human_review_match)
    review_accuracy = review_correct / n

    return {
        "total_cases": n,
        "error_type_accuracy": round(error_type_accuracy, 4),
        "error_type_correct": error_type_correct,
        "kc_accuracy": round(kc_accuracy, 4),
        "kc_evaluable": len(kc_evaluable),
        "first_error_step_accuracy": round(step_accuracy, 4),
        "step_evaluable": len(step_evaluable),
        "human_review_accuracy": round(review_accuracy, 4),
        "human_review_correct": review_correct,
    }
