"""
变式题生成器（Variant Generator）

根据 GenerationControl + 原题，用 LLM 生成变式题。
"""

import json
from datetime import datetime

import structlog

from agents.llm_client import LLMClient, load_prompt
from schemas.generation import GenerationControl
from schemas.input import InputProblem
from schemas.variant import VariantQuestion

logger = structlog.get_logger(__name__)


class VariantGenerator:
    """
    变式题生成器

    用法：
        generator = VariantGenerator(llm_client)
        variant = generator.generate(
            problem=original_problem,
            control=generation_control,
            variant_index=1,
        )
    """

    def __init__(self, llm_client: LLMClient, temperature: float = 0.7):
        """
        初始化生成器。

        Args:
            llm_client: LLM 客户端
            temperature: 采样温度（生成任务通常用 0.7 以增加多样性）
        """
        self.llm_client = llm_client
        self.system_prompt = load_prompt("variant_generation.txt")
        self.temperature = temperature

    def generate(
        self,
        problem: InputProblem,
        control: GenerationControl,
        variant_index: int = 1,
    ) -> VariantQuestion:
        """
        生成单个变式题。

        Args:
            problem: 原题输入数据
            control: 生成控制 JSON（来自 Phase 2）
            variant_index: 变式题序号（用于生成唯一 ID）

        Returns:
            VariantQuestion: 生成的变式题
        """
        user_message = self._build_user_message(problem, control)

        logger.info(
            "variant_generation_start",
            source_problem_id=problem.problem_id,
            target_kc=control.target_kc,
            variant_index=variant_index,
        )

        # 调用 LLM 生成
        result = self.llm_client.structured_call(
            system_prompt=self.system_prompt,
            user_message=user_message,
            output_schema=VariantQuestion,
            temperature=self.temperature,
        )

        # 注入溯源信息
        result.problem_id = f"var_{problem.problem_id}_{variant_index:03d}"
        result.source_problem_id = problem.problem_id
        result.generated_at = datetime.now().isoformat()
        result.generation_config = control.model_dump()

        logger.info(
            "variant_generation_done",
            variant_id=result.problem_id,
            difficulty=result.difficulty,
            knowledge_points=result.knowledge_points,
        )

        return result

    def generate_batch(
        self,
        problem: InputProblem,
        control: GenerationControl,
        count: int = 1,
    ) -> list[VariantQuestion]:
        """
        批量生成多个变式题。

        Args:
            problem: 原题输入数据
            control: 生成控制 JSON
            count: 生成数量

        Returns:
            变式题列表
        """
        variants = []
        for i in range(1, count + 1):
            try:
                variant = self.generate(problem, control, variant_index=i)
                variants.append(variant)
            except Exception as e:
                logger.error(
                    "variant_generation_failed",
                    variant_index=i,
                    error=str(e),
                )
                continue

        logger.info(
            "variant_batch_done",
            source_problem_id=problem.problem_id,
            total_count=count,
            success_count=len(variants),
        )

        return variants

    def _build_user_message(
        self,
        problem: InputProblem,
        control: GenerationControl,
    ) -> str:
        """构造给 LLM 的用户消息。"""

        # 生成控制条件的可读格式
        control_summary = self._format_control(control)

        return f"""请根据以下信息生成一道变式题。

=== 生成控制条件 ===
{control_summary}

=== 原题参考 ===
题目：{problem.problem_text}
标准答案：{problem.standard_answer}
标准解析：
{problem.standard_solution}

原题知识点：{', '.join(problem.knowledge_concepts)}
原题难度：{problem.difficulty} / 5

请严格按照 system prompt 中的要求和 JSON Schema 格式输出生成的变式题。"""

    def _format_control(self, control: GenerationControl) -> str:
        """将 GenerationControl 格式化为可读文本。"""
        lines = []
        lines.append(f"目标知识点（target_kc）：{control.target_kc}")
        lines.append(f"原题知识点：{', '.join(control.original_kc)}")
        lines.append(f"原题难度：{control.original_difficulty}")
        lines.append("")

        # 难度调整
        adj = control.difficulty_adjustments
        lines.append("5 维难度调整（-1 降低 / 0 保持 / +1 提高）：")
        lines.append(f"  - 概念难度：{adj.concept:+d}")
        lines.append(f"  - 计算复杂度：{adj.calculation:+d}")
        lines.append(f"  - 阅读负担：{adj.reading_load:+d}")
        lines.append(f"  - 推理步骤数：{adj.reasoning_steps:+d}")
        lines.append(f"  - 干扰信息：{adj.distractors:+d}")
        lines.append("")

        # 约束
        cons = control.constraints
        lines.append("生成约束：")
        if cons.number_range:
            lines.append(f"  - 数字范围：{cons.number_range[0]} 到 {cons.number_range[1]}")
        if cons.max_steps:
            lines.append(f"  - 最大步骤数：{cons.max_steps}")
        lines.append(f"  - 必须换情境：{'是' if cons.require_context_change else '否'}")
        lines.append(f"  - 保留知识结构：{'是' if cons.preserve_structure else '否'}")
        lines.append("")

        # 错误上下文
        ctx = control.error_context
        lines.append("学生错误上下文：")
        lines.append(f"  - 错误类型：{ctx.error_type}")
        lines.append(f"  - 错因描述：{ctx.error_description}")
        lines.append(f"  - 训练重点：{ctx.training_focus}")
        if ctx.supporting_evidence:
            lines.append(f"  - 证据：")
            for e in ctx.supporting_evidence:
                lines.append(f"    * {e}")

        return "\n".join(lines)
