"""
软评分验证器

使用 LLM 对变式题进行软评分：
1. 是否针对错误原因（0-1）
2. 难度是否匹配（0-1）
3. 是否只是数字替换（0-1）
4. 题目是否自然（0-1）
"""

import json
from dataclasses import dataclass
from typing import Dict, Optional

from agents.llm_client import LLMClient


@dataclass
class SoftScoreResult:
    """软评分结果"""
    score: float  # 0-1
    message: str
    details: dict = None

    def __post_init__(self):
        if self.details is None:
            self.details = {}


class SoftValidator:
    """软评分验证器"""

    def __init__(self, llm_client: LLMClient):
        self.llm_client = llm_client
        self.system_prompt = """你是一位小学数学教育专家，负责评估变式题的质量。

请对给定的变式题进行评分（0-1分），评分维度包括：
1. 针对性（0-1）：变式题是否针对学生的错误原因进行了训练
2. 难度匹配（0-1）：变式题的难度是否符合要求
3. 结构性（0-1）：变式题是否不仅仅是数字替换，而是有结构性的变化
4. 自然度（0-1）：变式题的表述是否自然流畅

请严格按照以下 JSON 格式输出：
{
    "targeting": {"score": 0-1, "reason": "评分理由"},
    "difficulty_match": {"score": 0-1, "reason": "评分理由"},
    "structural_change": {"score": 0-1, "reason": "评分理由"},
    "naturalness": {"score": 0-1, "reason": "评分理由"}
}"""

    def validate_targeting(
        self,
        original_problem: str,
        original_answer: str,
        student_answer: str,
        error_description: str,
        variant_problem: str,
        variant_answer: str,
        training_focus: str
    ) -> SoftScoreResult:
        """
        评估变式题是否针对错误原因

        Args:
            original_problem: 原题
            original_answer: 原正确答案
            student_answer: 学生错误答案
            error_description: 错误原因描述
            variant_problem: 变式题
            variant_answer: 变式题答案
            training_focus: 训练重点

        Returns:
            SoftScoreResult
        """
        user_message = f"""请评估以下变式题的针对性（是否针对学生的错误原因进行训练）：

原题：{original_problem}
正确答案：{original_answer}
学生答案：{student_answer}
错误原因：{error_description}

变式题：{variant_problem}
变式题答案：{variant_answer}
训练重点：{training_focus}

请只输出针对性评分的 JSON：
{{"score": 0-1, "reason": "评分理由"}}"""

        try:
            # 动态创建 Pydantic schema
            from pydantic import BaseModel, Field

            class ScoreSchema(BaseModel):
                score: float = Field(..., ge=0, le=1, description="评分，0-1之间")
                reason: str = Field(..., description="评分理由")

            response = self.llm_client.structured_call(
                system_prompt=self.system_prompt,
                user_message=user_message,
                output_schema=ScoreSchema,
                temperature=0.3
            )

            # 转换为 dict
            response_dict = response.model_dump()

            return SoftScoreResult(
                score=response_dict['score'],
                message=response_dict['reason'],
                details=response_dict
            )
        except Exception as e:
            return SoftScoreResult(
                score=0.5,  # 默认中等分数
                message=f"评分失败，使用默认分数：{str(e)}",
                details={'error': str(e)}
            )

    def validate_difficulty_match(
        self,
        original_difficulty: int,
        target_difficulty_adjustments: Dict[str, int],
        variant_problem: str,
        variant_difficulty: int
    ) -> SoftScoreResult:
        """
        评估变式题难度是否匹配
        """
        user_message = f"""请评估以下变式题的难度是否符合要求：

原题难度：{original_difficulty}（1-5）
目标难度调整：{target_difficulty_adjustments}
变式题：{variant_problem}
变式题难度：{variant_difficulty}（1-5）

请只输出难度匹配评分的 JSON：
{{"score": 0-1, "reason": "评分理由"}}"""

        try:
            # 动态创建 Pydantic schema
            from pydantic import BaseModel, Field

            class ScoreSchema(BaseModel):
                score: float = Field(..., ge=0, le=1, description="评分，0-1之间")
                reason: str = Field(..., description="评分理由")

            response = self.llm_client.structured_call(
                system_prompt=self.system_prompt,
                user_message=user_message,
                output_schema=ScoreSchema,
                temperature=0.3
            )

            # 转换为 dict
            response_dict = response.model_dump()

            return SoftScoreResult(
                score=response_dict['score'],
                message=response_dict['reason'],
                details=response_dict
            )
        except Exception as e:
            return SoftScoreResult(
                score=0.5,
                message=f"评分失败，使用默认分数：{str(e)}",
                details={'error': str(e)}
            )

    def validate_structural_change(
        self,
        original_problem: str,
        variant_problem: str
    ) -> SoftScoreResult:
        """
        评估变式题是否仅仅是数字替换
        """
        user_message = f"""请评估以下变式题是否仅仅是数字替换，还是有结构性的变化：

原题：{original_problem}
变式题：{variant_problem}

请只输出结构性评分的 JSON（1分表示完全结构性变化，0分表示只是数字替换）：
{{"score": 0-1, "reason": "评分理由"}}"""

        try:
            # 动态创建 Pydantic schema
            from pydantic import BaseModel, Field

            class ScoreSchema(BaseModel):
                score: float = Field(..., ge=0, le=1, description="评分，0-1之间")
                reason: str = Field(..., description="评分理由")

            response = self.llm_client.structured_call(
                system_prompt=self.system_prompt,
                user_message=user_message,
                output_schema=ScoreSchema,
                temperature=0.3
            )

            # 转换为 dict
            response_dict = response.model_dump()

            return SoftScoreResult(
                score=response_dict['score'],
                message=response_dict['reason'],
                details=response_dict
            )
        except Exception as e:
            return SoftScoreResult(
                score=0.5,
                message=f"评分失败，使用默认分数：{str(e)}",
                details={'error': str(e)}
            )

    def validate_naturalness(self, variant_problem: str) -> SoftScoreResult:
        """
        评估变式题的表述是否自然流畅
        """
        user_message = f"""请评估以下变式题的表述是否自然流畅：

变式题：{variant_problem}

请只输出自然度评分的 JSON：
{{"score": 0-1, "reason": "评分理由"}}"""

        try:
            # 动态创建 Pydantic schema
            from pydantic import BaseModel, Field

            class ScoreSchema(BaseModel):
                score: float = Field(..., ge=0, le=1, description="评分，0-1之间")
                reason: str = Field(..., description="评分理由")

            response = self.llm_client.structured_call(
                system_prompt=self.system_prompt,
                user_message=user_message,
                output_schema=ScoreSchema,
                temperature=0.3
            )

            # 转换为 dict
            response_dict = response.model_dump()

            return SoftScoreResult(
                score=response_dict['score'],
                message=response_dict['reason'],
                details=response_dict
            )
        except Exception as e:
            return SoftScoreResult(
                score=0.5,
                message=f"评分失败，使用默认分数：{str(e)}",
                details={'error': str(e)}
            )

    def validate_all(
        self,
        original_problem: str,
        original_answer: str,
        student_answer: str,
        error_description: str,
        original_difficulty: int,
        target_difficulty_adjustments: Dict[str, int],
        training_focus: str,
        variant_problem: str,
        variant_answer: str,
        variant_difficulty: int
    ) -> dict:
        """
        执行所有软评分验证

        Returns:
            {
                'average_score': float,
                'results': {
                    'targeting': SoftScoreResult,
                    'difficulty_match': SoftScoreResult,
                    'structural_change': SoftScoreResult,
                    'naturalness': SoftScoreResult,
                }
            }
        """
        results = {
            'targeting': self.validate_targeting(
                original_problem, original_answer, student_answer,
                error_description, variant_problem, variant_answer,
                training_focus
            ),
            'difficulty_match': self.validate_difficulty_match(
                original_difficulty, target_difficulty_adjustments,
                variant_problem, variant_difficulty
            ),
            'structural_change': self.validate_structural_change(
                original_problem, variant_problem
            ),
            'naturalness': self.validate_naturalness(variant_problem),
        }

        # 计算平均分
        scores = [r.score for r in results.values()]
        average_score = sum(scores) / len(scores) if scores else 0.0

        return {
            'average_score': average_score,
            'results': results
        }
