"""
Agent 3：诊断裁决 Agent

职责：
- 基于对齐结果和候选假设做出最终诊断
- 遵守五条硬原则
- 输出 DiagnosisOutput
"""

import structlog

from agents.llm_client import LLMClient, load_prompt
from schemas.enums import ErrorType
from schemas.input import InputProblem
from schemas.intermediate import AlignmentResult, HypothesisList
from schemas.output import DiagnosisOutput

logger = structlog.get_logger(__name__)


class VerdictAgent:
    """
    诊断裁决 Agent

    用法：
        agent = VerdictAgent(llm_client)
        result = agent.run(
            problem=input_problem,
            alignment_result=alignment,
            hypothesis_list=hypotheses,
        )
    """

    def __init__(self, llm_client: LLMClient, temperature: float = 0.0, model: str | None = None):
        self.llm_client = llm_client
        self.system_prompt = load_prompt("verdict.txt")
        self.temperature = temperature
        self.model = model  # 裁决可使用更强模型

    def run(
        self,
        problem: InputProblem,
        alignment_result: AlignmentResult,
        hypothesis_list: HypothesisList,
    ) -> DiagnosisOutput:
        """
        执行最终诊断裁决。

        Args:
            problem: 学生错题输入数据
            alignment_result: Agent 1 的对齐结果
            hypothesis_list: Agent 2 的候选假设列表

        Returns:
            DiagnosisOutput: 最终诊断结果
        """
        user_message = self._build_user_message(problem, alignment_result, hypothesis_list)

        logger.info(
            "verdict_agent_start",
            problem_id=problem.problem_id,
            hypothesis_count=len(hypothesis_list.hypotheses),
        )

        # 构造 validation context（KC 白名单）
        validation_context = {
            "allowed_kcs": set(problem.knowledge_concepts),
        }

        result = self.llm_client.structured_call(
            system_prompt=self.system_prompt,
            user_message=user_message,
            output_schema=DiagnosisOutput,
            temperature=self.temperature,
            model=self.model,
            validation_context=validation_context,
        )

        # 强制透传 problem_id，防止模型编造
        result.problem_id = problem.problem_id

        logger.info(
            "verdict_agent_done",
            problem_id=result.problem_id,
            error_type=result.error_type,
            evidence_sufficient=result.evidence_sufficient,
            needs_human_review=result.needs_human_review,
        )

        return result

    def _build_user_message(
        self,
        problem: InputProblem,
        alignment_result: AlignmentResult,
        hypothesis_list: HypothesisList,
    ) -> str:
        """构造给 LLM 的用户消息。"""

        # 对齐结果摘要
        alignment_summary = (
            f"总体摘要：{alignment_result.overall_summary}\n"
            f"第一处偏离步骤：{alignment_result.first_deviation_step}\n"
            f"总步骤数：{len(alignment_result.step_alignments)}"
        )

        # 假设列表格式化
        hypotheses_text = self._format_hypotheses(hypothesis_list)

        # 错误类型枚举
        enum_descriptions = ErrorType.description_map()
        enum_text = "\n".join(f"- {k}: {v}" for k, v in enum_descriptions.items())

        # KC 白名单（明确告知模型）
        kc_whitelist_text = ", ".join(problem.knowledge_concepts)

        return f"""请基于以下信息进行最终诊断裁决。

## 原始题目
{problem.problem_text}

## 标准答案
{problem.standard_answer}

## 标准解析
{problem.standard_solution}

## 题目知识点（KC）
{', '.join(problem.knowledge_concepts)}

## 学生答案
{problem.student_answer}

## 作答对齐结果
{alignment_summary}

## 候选错因假设
{hypotheses_text}

## 错误类型枚举
{enum_text}

## ⚠️ KC 白名单约束
你的 weak_knowledge_concepts 列表只能包含以下 KC ID，不允许编造：
[{kc_whitelist_text}]

---

请严格遵守五条硬原则，完成裁决并输出 DiagnosisOutput JSON。"""

    def _format_hypotheses(self, hypothesis_list: HypothesisList) -> str:
        """将假设列表格式化为可读文本。"""
        lines = []
        for h in hypothesis_list.hypotheses:
            lines.append(f"假设 {h.hypothesis_id}：")
            lines.append(f"  错误类型: {h.error_type.value}")
            lines.append(f"  描述: {h.description}")
            lines.append(f"  置信度: {h.confidence}")
            lines.append(f"  支持证据:")
            for e in h.supporting_evidence:
                lines.append(f"    - {e}")
            lines.append(f"  缺失证据:")
            for e in h.missing_evidence:
                lines.append(f"    - {e}")
            lines.append("")
        return "\n".join(lines)
