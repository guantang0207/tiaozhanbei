"""
变式题 Schema（Variant Question Schema）

定义生成的变式题数据结构。
包含溯源信息（源题 ID、生成配置快照）便于调试和审计。
"""

from datetime import datetime

from pydantic import BaseModel, Field, model_validator


class VariantQuestion(BaseModel):
    """
    生成的变式题

    字段说明：
    - problem_id: 新题唯一 ID（格式如 "var_{source_problem_id}_{seq}"）
    - source_problem_id: 来源原题 ID（溯源用）
    - problem_text: 新题目文本
    - standard_answer: 标准答案
    - standard_solution: 标准解析（分步）
    - knowledge_points: 知识点列表（必须包含 target_kc）
    - difficulty: 难度 1-5
    - generated_at: 生成时间戳（ISO 格式）
    - generation_config: 生成控制条件快照（用于溯源）
    """

    problem_id: str = Field(
        ...,
        description="新题唯一 ID",
    )
    source_problem_id: str = Field(
        ...,
        description="来源原题 ID",
    )
    problem_text: str = Field(
        ...,
        description="新题目文本",
    )
    standard_answer: str = Field(
        ...,
        description="标准答案",
    )
    standard_solution: str = Field(
        ...,
        description="标准解析（分步）",
    )
    knowledge_points: list[str] = Field(
        ...,
        description="知识点列表",
        min_length=1,
    )
    difficulty: int = Field(
        ...,
        ge=1,
        le=5,
        description="难度 1-5",
    )
    generated_at: str = Field(
        default_factory=lambda: datetime.now().isoformat(),
        description="生成时间戳（ISO 格式）",
    )
    generation_config: dict = Field(
        default_factory=dict,
        description="生成控制条件快照（用于溯源）",
    )

    @model_validator(mode="after")
    def validate_problem_id_format(self) -> "VariantQuestion":
        """
        校验 problem_id 格式：应以 "var_" 开头。
        （软约束：仅警告，不强制）
        """
        if not self.problem_id.startswith("var_"):
            # 不抛错，但后续可加日志
            pass
        return self
