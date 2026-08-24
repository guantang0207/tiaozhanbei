"""
输入数据模型（Input Problem Schema）

定义学生错题数据的 JSON Schema。
所有字段均为强类型，确保输入数据质量。
"""

from pydantic import BaseModel, Field


class InputProblem(BaseModel):
    """
    学生错题输入数据

    字段说明：
    - problem_id: 题目唯一标识符
    - problem_text: 原始题目文本
    - standard_answer: 标准答案
    - standard_solution: 标准解析（文本形式，通常包含分步说明）
    - knowledge_concepts: 题目对应的知识点（KC）ID 列表，必须来自预设体系
    - difficulty: 题目难度（1-5 整数）
    - student_answer: 学生给出的答案
    - student_solution_steps: 学生的解题步骤列表（可选，可能为空）
    """

    problem_id: str = Field(
        ...,
        description="题目唯一标识符",
        examples=["math_g3_001"],
    )
    problem_text: str = Field(
        ...,
        description="原始题目文本",
    )
    standard_answer: str = Field(
        ...,
        description="标准答案",
    )
    standard_solution: str = Field(
        ...,
        description="标准解析（文本形式，通常包含分步说明）",
    )
    knowledge_concepts: list[str] = Field(
        ...,
        description="题目对应的知识点（KC）ID 列表，必须来自预设体系",
        min_length=1,
    )
    difficulty: int = Field(
        ...,
        ge=1,
        le=5,
        description="题目难度（1-5 整数）",
    )
    student_answer: str = Field(
        ...,
        description="学生给出的答案",
    )
    student_solution_steps: list[str] | None = Field(
        default=None,
        description="学生的解题步骤列表（可选，可能为空）",
    )

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "problem_id": "math_g3_001",
                    "problem_text": "小明有 12 个苹果，分给 3 个小朋友，每人分几个？",
                    "standard_answer": "4 个",
                    "standard_solution": "第一步：识别这是平均分问题。\n第二步：用除法计算 12 ÷ 3。\n第三步：得出结果 4。",
                    "knowledge_concepts": ["KC_MATH_G3_DIVISION"],
                    "difficulty": 2,
                    "student_answer": "9 个",
                    "student_solution_steps": [
                        "用减法计算：12 - 3 = 9",
                    ],
                }
            ]
        }
    }
