"""
生成控制 Schema（Generation Control Schema）

定义规则引擎的输出格式，作为"诊断"与"生成"之间的桥梁。
生成模型（如微调后的 Qwen 8B）将以此 JSON 作为条件输入。
"""

from pydantic import BaseModel, Field


class DifficultyAdjustments(BaseModel):
    """
    5 维难度调整（相对值）

    每维取值范围 [-1, 0, +1]：
    - -1: 降低该维度难度
    -  0: 保持原难度
    - +1: 提高该维度难度
    """

    concept: int = Field(
        default=0,
        ge=-1,
        le=1,
        description="概念难度调整",
    )
    calculation: int = Field(
        default=0,
        ge=-1,
        le=1,
        description="计算复杂度调整",
    )
    reading_load: int = Field(
        default=0,
        ge=-1,
        le=1,
        description="阅读负担调整",
    )
    reasoning_steps: int = Field(
        default=0,
        ge=-1,
        le=1,
        description="推理步骤数调整",
    )
    distractors: int = Field(
        default=0,
        ge=-1,
        le=1,
        description="干扰信息调整",
    )


class GenerationConstraints(BaseModel):
    """
    生成硬约束

    生成模型必须遵守的硬性要求。
    """

    number_range: tuple[int, int] | None = Field(
        default=None,
        description="数字范围约束（min, max），如 (1, 100)",
    )
    max_steps: int | None = Field(
        default=None,
        ge=1,
        description="最大解题步骤数",
    )
    require_context_change: bool = Field(
        default=True,
        description="是否必须更换题目情境（避免与原事情境雷同）",
    )
    preserve_structure: bool = Field(
        default=True,
        description="是否保留原题的知识结构（如运算类型、条件关系）",
    )


class ErrorContext(BaseModel):
    """
    给生成模型参考的错误上下文（软信息）

    帮助生成模型理解要针对什么错误进行训练。
    """

    error_type: str = Field(
        ...,
        description="错误类型（来自 ErrorType 枚举）",
    )
    error_description: str = Field(
        ...,
        description="错因描述",
    )
    supporting_evidence: list[str] = Field(
        default_factory=list,
        description="支持证据列表",
    )
    training_focus: str = Field(
        ...,
        description="一句话训练目标（给生成模型的指引）",
    )


class GenerationControl(BaseModel):
    """
    规则引擎最终输出：生成控制 JSON

    作为生成模型的条件输入，包含：
    - 训练目标 KC
    - 5 维难度调整
    - 生成硬约束
    - 错误上下文（软指导）
    """

    problem_id: str = Field(
        ...,
        description="原题 ID（溯源用）",
    )
    target_kc: str = Field(
        ...,
        description="训练目标 KC（生成模型应考察的知识点）",
    )
    original_kc: list[str] = Field(
        ...,
        description="原题 KC 列表（参考）",
    )
    original_difficulty: int = Field(
        ...,
        ge=1,
        le=5,
        description="原题难度（1-5）",
    )

    # 难度调整
    difficulty_adjustments: DifficultyAdjustments = Field(
        default_factory=DifficultyAdjustments,
        description="5 维难度调整",
    )

    # 生成约束
    constraints: GenerationConstraints = Field(
        default_factory=GenerationConstraints,
        description="生成硬约束",
    )

    # 错误上下文
    error_context: ErrorContext = Field(
        ...,
        description="给生成模型参考的错误上下文",
    )
