"""
错误类型枚举（Error Type Enumeration）

锁定 10 类错误类型，模型只能从这些类型中选择，不允许自由发挥。
这是防止 LLM 幻觉的关键约束。
"""

from enum import Enum


class ErrorType(str, Enum):
    """
    错误类型枚举（共 10 类）

    分类说明：
    - concept_misunderstanding: 概念误解 —— 对数学概念、定义、性质理解错误
    - strategy_selection_error: 策略选择错误 —— 选择了解题策略/方法不当
    - procedure_error: 程序性错误 —— 执行步骤顺序或方法出错
    - calculation_error: 计算错误 —— 运算过程出错
    - condition_omission: 条件遗漏 —— 忽略题目中的关键条件
    - representation_error: 表征错误 —— 数学表征方式不当（如单位、图形、算式）
    - reading_comprehension_error: 阅读理解错误 —— 对题目文字理解有误
    - careless_error: 粗心错误 —— 非知识性失误（抄错数字等）
    - knowledge_transfer_failure: 知识迁移失败 —— 无法在新情境中应用已学知识
    - insufficient_evidence: 证据不足 —— 兜底类型，当前证据无法确诊
    """

    CONCEPT_MISUNDERSTANDING = "concept_misunderstanding"
    STRATEGY_SELECTION_ERROR = "strategy_selection_error"
    PROCEDURE_ERROR = "procedure_error"
    CALCULATION_ERROR = "calculation_error"
    CONDITION_OMISSION = "condition_omission"
    REPRESENTATION_ERROR = "representation_error"
    READING_COMPREHENSION_ERROR = "reading_comprehension_error"
    CARELESS_ERROR = "careless_error"
    KNOWLEDGE_TRANSFER_FAILURE = "knowledge_transfer_failure"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"

    @classmethod
    def all_values(cls) -> list[str]:
        """返回所有枚举值的字符串列表（用于 prompt 中列举）。"""
        return [e.value for e in cls]

    @classmethod
    def description_map(cls) -> dict[str, str]:
        """返回枚举值到中文说明的映射（用于 prompt 参考）。"""
        return {
            cls.CONCEPT_MISUNDERSTANDING.value: "概念误解：对数学概念、定义、性质理解错误",
            cls.STRATEGY_SELECTION_ERROR.value: "策略选择错误：选择了解题策略或方法不当",
            cls.PROCEDURE_ERROR.value: "程序性错误：执行步骤顺序或方法出错",
            cls.CALCULATION_ERROR.value: "计算错误：运算过程出错",
            cls.CONDITION_OMISSION.value: "条件遗漏：忽略题目中的关键条件",
            cls.REPRESENTATION_ERROR.value: "表征错误：数学表征方式不当（如单位、图形、算式）",
            cls.READING_COMPREHENSION_ERROR.value: "阅读理解错误：对题目文字理解有误",
            cls.CARELESS_ERROR.value: "粗心错误：非知识性失误（如抄错数字）",
            cls.KNOWLEDGE_TRANSFER_FAILURE.value: "知识迁移失败：无法在新情境中应用已学知识",
            cls.INSUFFICIENT_EVIDENCE.value: "证据不足：当前证据无法确诊（兜底类型）",
        }
