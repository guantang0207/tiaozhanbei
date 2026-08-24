"""
输出数据模型（Diagnosis Output Schema）

定义 Agent 3（诊断裁决）的最终输出 schema。
包含强约束：
- weak_knowledge_concepts 必须来自输入 KC 列表（通过 context 注入白名单）
- evidence_sufficient=False 时 error_type 必须为 INSUFFICIENT_EVIDENCE
"""

from pydantic import BaseModel, Field, ValidationInfo, model_validator


class DiagnosisOutput(BaseModel):
    """
    Agent 3 输出：最终诊断结果

    使用方式：
        output = DiagnosisOutput.model_validate(
            data,
            context={"allowed_kcs": {"KC_A", "KC_B"}}
        )

    关键约束（通过 model_validator 强制）：
    1. weak_knowledge_concepts 必须来自 context 中的 allowed_kcs
    2. evidence_sufficient=False 时，error_type 必须为 INSUFFICIENT_EVIDENCE
    3. evidence_sufficient=True 时，error_type 不能为 INSUFFICIENT_EVIDENCE
    """

    problem_id: str = Field(
        ...,
        description="题目 ID（与输入一致）",
    )

    # 主诊断结论
    error_type: str = Field(
        ...,
        description="错误类型（必须是 ErrorType 枚举值之一）",
    )
    error_description: str = Field(
        ...,
        description="错因描述",
    )

    # 关键定位
    first_error_step: int | None = Field(
        default=None,
        ge=0,
        description="学生第一处实质性错误在第几步（来自对齐结果）",
    )
    weak_knowledge_concepts: list[str] = Field(
        default_factory=list,
        description="薄弱知识点列表（必须来自输入 knowledge_concepts，不允许模型编造）",
    )

    # 证据评估
    supporting_evidence: list[str] = Field(
        ...,
        description="支持诊断的证据列表",
    )
    missing_evidence: list[str] = Field(
        ...,
        description="缺失的证据列表",
    )
    evidence_sufficient: bool = Field(
        ...,
        description="证据是否充分",
    )
    needs_human_review: bool = Field(
        ...,
        description="是否需要人工复核",
    )

    # 溯源
    selected_hypothesis_id: int | None = Field(
        default=None,
        description="选中的假设 ID（指向 Agent 2 的某个假设）。证据不足时可为 None",
    )
    reasoning_trace: str = Field(
        ...,
        description="裁决推理过程（用于可解释性和审计）",
    )

    @model_validator(mode="after")
    def validate_weak_kc_in_allowed(self, info: ValidationInfo) -> "DiagnosisOutput":
        """
        约束 1：weak_knowledge_concepts 必须来自允许的 KC 白名单。

        通过 ValidationInfo.context["allowed_kcs"] 注入白名单。
        如果模型编造了不在白名单中的 KC，抛出 ValidationError。
        """
        context = info.context or {}
        allowed = context.get("allowed_kcs")

        # 如果没有提供白名单，跳过此校验（兼容无 context 的场景）
        if allowed is None:
            return self

        allowed_set = set(allowed)
        weak_kcs = self.weak_knowledge_concepts

        if weak_kcs:
            invalid = [kc for kc in weak_kcs if kc not in allowed_set]
            if invalid:
                raise ValueError(
                    f"weak_knowledge_concepts 包含非法 KC（不在输入 knowledge_concepts 中）: "
                    f"{invalid}。允许的 KC: {sorted(allowed_set)}"
                )
        return self

    @model_validator(mode="after")
    def validate_evidence_consistency(self) -> "DiagnosisOutput":
        """
        约束 2 & 3：evidence_sufficient 与 error_type 的一致性。

        - evidence_sufficient=False 时，error_type 必须为 insufficient_evidence
        - evidence_sufficient=True 时，error_type 不能为 insufficient_evidence
        """
        from schemas.enums import ErrorType

        insufficient_value = ErrorType.INSUFFICIENT_EVIDENCE.value
        is_insufficient = self.error_type == insufficient_value

        if not self.evidence_sufficient and not is_insufficient:
            raise ValueError(
                f"证据不充分 (evidence_sufficient=False) 时，error_type 必须为 "
                f"'{insufficient_value}'，实际为 '{self.error_type}'"
            )

        if self.evidence_sufficient and is_insufficient:
            raise ValueError(
                f"证据充分 (evidence_sufficient=True) 时，error_type 不能为 "
                f"'{insufficient_value}'"
            )

        return self
