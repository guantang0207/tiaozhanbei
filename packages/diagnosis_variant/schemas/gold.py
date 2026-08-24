"""
人工标注 Schema（Gold Annotation）

对应输入样例中的 gold_annotation 字段，用于评测诊断结果与人工标注的一致性。
"""

from pydantic import BaseModel, Field


class GoldAnnotation(BaseModel):
    """
    人工标注的诊断结果（ground truth）

    字段说明：
    - first_error_step: 第一处错误步骤（可为 null，表示无法判断）
    - primary_error_type: 主要错误类型（来自 ErrorType 枚举）
    - target_kc: 目标薄弱知识点（可为 null）
    - description: 错因描述
    - confidence: 标注置信度（0-1）
    - evidence: 支持证据列表
    - needs_human_review: 是否需要人工复核
    """

    first_error_step: int | None = Field(
        default=None,
        description="第一处错误步骤序号（null 表示无法判断）",
    )
    primary_error_type: str = Field(
        ...,
        description="主要错误类型（来自 ErrorType 枚举）",
    )
    target_kc: str | None = Field(
        default=None,
        description="目标薄弱知识点 KC ID（null 表示无法判断）",
    )
    description: str = Field(
        ...,
        description="错因描述",
    )
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="标注置信度",
    )
    evidence: list[str] = Field(
        default_factory=list,
        description="支持证据列表",
    )
    needs_human_review: bool = Field(
        default=False,
        description="是否需要人工复核",
    )
