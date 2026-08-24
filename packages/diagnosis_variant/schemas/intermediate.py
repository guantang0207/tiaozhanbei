"""
中间产物数据模型（Intermediate Schemas）

定义 Agent 1（作答对齐）和 Agent 2（错因假设）的输出 schema。
这些中间产物是模块间通信的契约，必须显式定义、严格校验。
"""

from enum import Enum

from pydantic import BaseModel, Field

from schemas.enums import ErrorType


class AlignmentStatus(str, Enum):
    """
    步骤对齐状态

    - MATCHED: 学生步骤与标准解析一致
    - DEVIATED: 学生步骤与标准解析有实质性偏离
    - EXTRA: 学生做了标准解析中没有的步骤
    - MISSING: 标准解析中有但学生没做的步骤
    """

    MATCHED = "matched"
    DEVIATED = "deviated"
    EXTRA = "extra"
    MISSING = "missing"


class StepAlignment(BaseModel):
    """
    单步对齐结果

    关键约束：
    - student_action: 必须纯行为描述，禁止推断认知
    - deviation_description: 仅描述偏离的行为事实，禁止说"学生不理解 X"
    """

    step_index: int = Field(
        ...,
        ge=0,
        description="步骤序号（从 0 开始）",
    )
    student_action: str = Field(
        ...,
        description="学生实际做了什么（纯行为描述，禁止推断认知）",
    )
    standard_action: str | None = Field(
        default=None,
        description="标准解析中对应的步骤（如果存在）",
    )
    alignment_status: AlignmentStatus = Field(
        ...,
        description="对齐状态",
    )
    deviation_description: str | None = Field(
        default=None,
        description="偏离描述（仅行为层面）。仅当 alignment_status=DEVIATED 时必填",
    )


class AlignmentResult(BaseModel):
    """
    Agent 1 输出：作答对齐结果

    职责：
    - 逐步比对学生解题步骤与标准解析
    - 识别第一处实质性偏离
    - 仅描述行为差异，不推断认知状态
    """

    problem_id: str = Field(
        ...,
        description="题目 ID（与输入一致）",
    )
    step_alignments: list[StepAlignment] = Field(
        ...,
        description="每一步的对齐结果",
    )
    first_deviation_step: int | None = Field(
        default=None,
        description="第一个出现实质性偏离的步骤序号（如全部匹配则为 None）",
    )
    overall_summary: str = Field(
        ...,
        description="简要概括对齐结论（纯事实描述）",
    )


class ErrorHypothesis(BaseModel):
    """
    单个错因假设

    关键约束：
    - error_type 必须来自 ErrorType 枚举（10 类）
    - 必须同时提供 supporting_evidence 和 missing_evidence
    - confidence 范围 0.0 - 1.0
    """

    hypothesis_id: int = Field(
        ...,
        ge=0,
        description="假设 ID（在 HypothesisList 中唯一）",
    )
    error_type: ErrorType = Field(
        ...,
        description="错误类型（必须从 10 类枚举中选择）",
    )
    description: str = Field(
        ...,
        description="错因描述（允许推测，但必须通过 missing_evidence 标明）",
    )
    supporting_evidence: list[str] = Field(
        ...,
        description="支持该假设的证据列表（来自学生作答行为）",
    )
    missing_evidence: list[str] = Field(
        ...,
        description="还缺什么证据才能确认该假设（防幻觉关键字段）",
    )
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="置信度（0.0 - 1.0）",
    )


class HypothesisList(BaseModel):
    """
    Agent 2 输出：候选错因假设列表

    关键约束：
    - 至少 1 个假设
    - 鼓励多个候选（多假设并存，由 Agent 3 裁决）
    """

    problem_id: str = Field(
        ...,
        description="题目 ID（与输入一致）",
    )
    hypotheses: list[ErrorHypothesis] = Field(
        ...,
        min_length=1,
        description="候选错因假设列表（至少 1 个）",
    )
