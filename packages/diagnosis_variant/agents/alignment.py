"""
Agent 1：作答对齐 Agent

职责：
- 比对学生解题步骤与标准解析
- 识别第一处实质性偏离
- 仅描述行为差异，不推断认知状态
"""

import structlog
from pydantic import BaseModel

from agents.llm_client import LLMClient, load_prompt
from schemas.input import InputProblem
from schemas.intermediate import AlignmentResult

logger = structlog.get_logger(__name__)


class AlignmentAgent:
    """
    作答对齐 Agent

    用法：
        agent = AlignmentAgent(llm_client)
        result = agent.run(input_problem)
    """

    def __init__(self, llm_client: LLMClient, temperature: float = 0.0):
        self.llm_client = llm_client
        self.system_prompt = load_prompt("alignment.txt")
        self.temperature = temperature

    def run(self, problem: InputProblem) -> AlignmentResult:
        """
        执行对齐任务。

        Args:
            problem: 学生错题输入数据

        Returns:
            AlignmentResult: 对齐结果
        """
        user_message = self._build_user_message(problem)

        logger.info(
            "alignment_agent_start",
            problem_id=problem.problem_id,
            student_steps_count=len(problem.student_solution_steps or []),
        )

        result = self.llm_client.structured_call(
            system_prompt=self.system_prompt,
            user_message=user_message,
            output_schema=AlignmentResult,
            temperature=self.temperature,
        )

        # 强制透传 problem_id，防止模型编造
        result.problem_id = problem.problem_id

        logger.info(
            "alignment_agent_done",
            problem_id=result.problem_id,
            first_deviation_step=result.first_deviation_step,
            step_count=len(result.step_alignments),
        )

        return result

    def _build_user_message(self, problem: InputProblem) -> str:
        """构造给 LLM 的用户消息（包含输入数据）。"""

        # 学生步骤格式化
        if problem.student_solution_steps:
            student_steps_text = "\n".join(
                f"步骤 {i}: {step}"
                for i, step in enumerate(problem.student_solution_steps)
            )
        else:
            student_steps_text = "（学生未提供解题步骤）"

        return f"""请对以下学生错题进行作答对齐分析。

## 原始题目
{problem.problem_text}

## 标准答案
{problem.standard_answer}

## 标准解析
{problem.standard_solution}

## 题目知识点（KC）
{', '.join(problem.knowledge_concepts)}

## 题目难度
{problem.difficulty} / 5

## 学生答案
{problem.student_answer}

## 学生解题步骤
{student_steps_text}

---

请按照 system prompt 中的要求，逐步对齐并输出 AlignmentResult JSON。"""
