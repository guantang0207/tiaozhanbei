"""
数据加载器（Case Loader）

负责将用户的嵌套 JSON 格式转换为内部的扁平格式（InputProblem）。

用户格式（嵌套）：
{
    "case_id": "math_g001",
    "question": {
        "text": "...",
        "standard_answer": "...",
        "standard_solution": ["步骤1", "步骤2"],
        "knowledge_points": ["KC_A"]
    },
    "student_response": {
        "answer": "...",
        "steps": ["步骤1"]
    },
    "gold_annotation": {...}
}

内部格式（扁平）：
{
    "problem_id": "math_g001",
    "problem_text": "...",
    "standard_answer": "...",
    "standard_solution": "步骤1\n步骤2",
    "knowledge_concepts": ["KC_A"],
    "difficulty": 3,
    "student_answer": "...",
    "student_solution_steps": ["步骤1"]
}
"""

import json
from pathlib import Path
from typing import Any

from schemas.input import InputProblem


# 默认难度（用户格式中没有此字段，统一设为 3）
DEFAULT_DIFFICULTY = 3


def load_case(raw: dict[str, Any]) -> dict[str, Any]:
    """
    将用户的嵌套格式 case 转换为扁平格式 InputProblem dict。

    Args:
        raw: 用户原始 JSON dict（含 case_id, question, student_response 等）

    Returns:
        扁平格式的 dict，可直接传给 InputProblem.model_validate()

    Raises:
        KeyError: 必要字段缺失
    """
    case_id = raw["case_id"]
    question = raw["question"]
    student_response = raw["student_response"]

    # 标准解析：数组 → 换行分隔的字符串
    standard_solution = question.get("standard_solution", [])
    if isinstance(standard_solution, list):
        standard_solution_text = "\n".join(
            f"步骤 {i + 1}: {step}" for i, step in enumerate(standard_solution)
        )
    else:
        standard_solution_text = str(standard_solution)

    # 学生步骤：可能为 null/空数组
    student_steps = student_response.get("steps") or []

    return {
        "problem_id": case_id,
        "problem_text": question["text"],
        "standard_answer": question["standard_answer"],
        "standard_solution": standard_solution_text,
        "knowledge_concepts": question["knowledge_points"],
        "difficulty": question.get("difficulty", DEFAULT_DIFFICULTY),
        "student_answer": student_response["answer"],
        "student_solution_steps": student_steps if student_steps else None,
    }


def load_case_file(file_path: str | Path) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """
    从文件加载 case，同时返回扁平格式和原始 gold_annotation。

    Args:
        file_path: JSON 文件路径

    Returns:
        (flat_input_dict, gold_annotation_dict_or_None)
    """
    with open(file_path, encoding="utf-8") as f:
        raw = json.load(f)

    flat_input = load_case(raw)
    gold_annotation = raw.get("gold_annotation")

    return flat_input, gold_annotation


def load_gold_annotation(raw: dict[str, Any]) -> dict[str, Any] | None:
    """
    从原始 case dict 中提取 gold_annotation。

    Args:
        raw: 用户原始 JSON dict

    Returns:
        gold_annotation dict（如果存在），否则 None
    """
    return raw.get("gold_annotation")


def detect_format(data: dict[str, Any]) -> str:
    """
    检测输入数据格式。

    Returns:
        "nested" 表示用户嵌套格式
        "flat" 表示内部扁平格式
        "unknown" 表示无法识别
    """
    if "case_id" in data and "question" in data:
        return "nested"
    elif "problem_id" in data and "problem_text" in data:
        return "flat"
    else:
        return "unknown"
