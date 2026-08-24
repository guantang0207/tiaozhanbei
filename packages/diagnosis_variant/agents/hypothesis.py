"""
Agent 2：错因假设 Agent

职责：
- 基于对齐结果生成候选错因假设
- 每个假设从 10 类固定错误类型中选择
- 必须同时列出支持证据和缺失证据
"""

import json

import structlog

from agents.llm_client import LLMClient, load_prompt
from schemas.enums import ErrorType
from schemas.input import InputProblem
from schemas.intermediate import AlignmentResult, HypothesisList

logger = structlog.get_logger(__name__)


class HypothesisAgent:
    """
    错因假设 Agent

    用法：
        agent = HypothesisAgent(llm_client)
        result = agent.run(input_problem, alignment_result)
    """

    def __init__(self, llm_client: LLMClient, temperature: float = 0.3):
        self.llm_client = llm_client
        self.system_prompt = load_prompt("hypothesis.txt")
        self.temperature = temperature

    def run(
        self,
        problem: InputProblem,
        alignment_result: AlignmentResult,
    ) -> HypothesisList:
        """
        生成候选错因假设。

        Args:
            problem: 学生错题输入数据
            alignment_result: Agent 1 的对齐结果

        Returns:
            HypothesisList: 候选错因假设列表
        """
        user_message = self._build_user_message(problem, alignment_result)

        logger.info(
            "hypothesis_agent_start",
            problem_id=problem.problem_id,
            first_deviation_step=alignment_result.first_deviation_step,
        )

        result = self.llm_client.structured_call(
            system_prompt=self.system_prompt,
            user_message=user_message,
            output_schema=HypothesisList,
            temperature=self.temperature,
        )

        # 强制透传 problem_id，防止模型编造
        result.problem_id = problem.problem_id

        logger.info(
            "hypothesis_agent_done",
            problem_id=result.problem_id,
            hypothesis_count=len(result.hypotheses),
            top_hypothesis=(
                result.hypotheses[0].error_type.value if result.hypotheses else None
            ),
        )

        return result

    def _build_user_message(
        self,
        problem: InputProblem,
        alignment_result: AlignmentResult,
    ) -> str:
        """构造给 LLM 的用户消息。"""

        # 对齐结果格式化
        alignment_text = self._format_alignment(alignment_result)

        # 错误类型枚举说明
        enum_descriptions = ErrorType.description_map()
        enum_text = "\n".join(f"- {k}: {v}" for k, v in enum_descriptions.items())

        return f"""请基于以下对齐结果生成候选错因假设。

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
{alignment_text}

## 错误类型枚举（必须从这些中选择）
{enum_text}

---

请按照 system prompt 中的要求，生成 2-4 个候选错因假设并输出 HypothesisList JSON。"""

    def _format_alignment(self, alignment: AlignmentResult) -> str:
        """将对齐结果格式化为可读文本。"""
        lines = []
        lines.append(f"总体摘要：{alignment.overall_summary}")
        lines.append(f"第一处偏离步骤：{alignment.first_deviation_step}")
        lines.append("")
        lines.append("逐步对齐：")

        for step in alignment.step_alignments:
            status_emoji = {
                "matched": "✅",
                "deviated": "❌",
                "extra": "➕",
                "missing": "⬜",
            }.get(step.alignment_status.value, "?")

            lines.append(f"  {status_emoji} 步骤 {step.step_index}:")
            lines.append(f"    学生: {step.student_action}")
            if step.standard_action:
                lines.append(f"    标准: {step.standard_action}")
            lines.append(f"    状态: {step.alignment_status.value}")
            if step.deviation_description:
                lines.append(f"    偏离: {step.deviation_description}")

        return "\n".join(lines)
