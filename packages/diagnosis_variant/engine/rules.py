"""
教学决策规则引擎（Rule Engine）

负责将诊断结果（DiagnosisOutput）转化为生成控制 JSON（GenerationControl）。

核心职责：
1. KC 选择：薄弱 KC 优先，证据不足回退原题 KC
2. 5 维难度调整：根据错误类型从配置读取
3. 生成约束计算：根据原始难度和调整计算数字范围
4. 错误上下文构造：给生成模型的软指导

设计原则：
- 规则外置 TOML 配置，改规则不改代码
- 纯确定性逻辑，不依赖 LLM
- 所有输出可追溯（每步决策都可回溯到配置）
"""

import sys
from pathlib import Path
from typing import Any

import structlog

from schemas.generation import (
    DifficultyAdjustments,
    ErrorContext,
    GenerationConstraints,
    GenerationControl,
)
from schemas.input import InputProblem
from schemas.output import DiagnosisOutput

if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ImportError:
        raise ImportError("Python < 3.11 需要安装 tomli: pip install tomli")


logger = structlog.get_logger(__name__)

# 默认规则配置文件路径
DEFAULT_RULES_PATH = Path(__file__).parent.parent / "config" / "rules.toml"

# 错误类型 → 训练目标映射
TRAINING_FOCUS_MAP = {
    "concept_misunderstanding": "巩固相关数学概念",
    "strategy_selection_error": "训练识别正确的解题策略",
    "procedure_error": "强化正确的解题步骤",
    "calculation_error": "强化计算准确性",
    "condition_omission": "训练识别并使用所有题目条件",
    "representation_error": "训练正确的数学表征（如单位、图形）",
    "reading_comprehension_error": "训练准确理解题目语义",
    "careless_error": "培养检查习惯",
    "knowledge_transfer_failure": "训练在新情境中应用已学知识",
    "insufficient_evidence": "巩固基础知识",
}


class RuleEngine:
    """
    教学决策规则引擎

    用法：
        engine = RuleEngine()  # 使用默认配置
        # 或
        engine = RuleEngine(config_path="path/to/rules.toml")

        control = engine.generate_control(problem, diagnosis)
    """

    def __init__(self, config_path: str | Path | None = None):
        """
        初始化规则引擎。

        Args:
            config_path: 规则配置文件路径。None 则使用默认路径。
        """
        self.config_path = Path(config_path) if config_path else DEFAULT_RULES_PATH
        self.config = self._load_config()
        logger.info("rule_engine_initialized", config_path=str(self.config_path))

    def generate_control(
        self,
        problem: InputProblem,
        diagnosis: DiagnosisOutput,
    ) -> GenerationControl:
        """
        主入口：从诊断结果生成控制 JSON。

        Args:
            problem: 原题输入数据
            diagnosis: 诊断结果

        Returns:
            GenerationControl: 生成控制 JSON
        """
        logger.info(
            "generate_control_start",
            problem_id=problem.problem_id,
            error_type=diagnosis.error_type,
        )

        # 1. 选择目标 KC
        target_kc = self._select_kc(diagnosis, problem)
        logger.info("kc_selected", target_kc=target_kc)

        # 2. 计算 5 维难度调整
        adjustments = self._compute_adjustments(diagnosis)
        logger.info("adjustments_computed", **adjustments.model_dump())

        # 3. 计算生成约束
        constraints = self._compute_constraints(problem, adjustments)
        logger.info("constraints_computed", number_range=constraints.number_range)

        # 4. 构造错误上下文
        error_context = self._build_error_context(diagnosis)

        # 5. 组装最终输出
        control = GenerationControl(
            problem_id=problem.problem_id,
            target_kc=target_kc,
            original_kc=problem.knowledge_concepts,
            original_difficulty=problem.difficulty,
            difficulty_adjustments=adjustments,
            constraints=constraints,
            error_context=error_context,
        )

        logger.info("generate_control_done", problem_id=control.problem_id)
        return control

    def _load_config(self) -> dict[str, Any]:
        """加载 TOML 配置文件。"""
        if not self.config_path.exists():
            logger.warning(
                "rules_config_not_found",
                path=str(self.config_path),
                message="使用默认规则",
            )
            return {}

        with open(self.config_path, "rb") as f:
            config = tomllib.load(f)

        logger.info("rules_config_loaded", keys=list(config.keys()))
        return config

    def _select_kc(self, diagnosis: DiagnosisOutput, problem: InputProblem) -> str:
        """
        KC 选择（薄弱 KC 优先）。

        优先级：
        1. 如果 evidence_sufficient=False，回退到原题 KC
        2. 如果有 weak_knowledge_concepts，取第一个
        3. 否则回退到原题 KC
        """
        # 证据不足：诊断不可信，回退到原题 KC
        if not diagnosis.evidence_sufficient:
            fallback_strategy = self.config.get("kc_selection", {}).get(
                "fallback_on_insufficient_evidence", "original_kc"
            )
            if fallback_strategy == "original_kc":
                return problem.knowledge_concepts[0]

        # 有薄弱 KC：优先使用
        if diagnosis.weak_knowledge_concepts:
            return diagnosis.weak_knowledge_concepts[0]

        # 回退到原题 KC
        return problem.knowledge_concepts[0]

    def _compute_adjustments(self, diagnosis: DiagnosisOutput) -> DifficultyAdjustments:
        """从配置读取错误类型对应的 5 维调整。"""
        error_type = diagnosis.error_type
        adjustment_config = self.config.get("difficulty_adjustment", {}).get(error_type, {})

        # 如果配置中没有该错误类型，使用默认值（全部为 0）
        if not adjustment_config:
            logger.warning(
                "error_type_not_in_config",
                error_type=error_type,
                message="使用默认难度调整（全部保持）",
            )

        return DifficultyAdjustments(
            concept=adjustment_config.get("concept", 0),
            calculation=adjustment_config.get("calculation", 0),
            reading_load=adjustment_config.get("reading_load", 0),
            reasoning_steps=adjustment_config.get("reasoning_steps", 0),
            distractors=adjustment_config.get("distractors", 0),
        )

    def _compute_constraints(
        self,
        problem: InputProblem,
        adjustments: DifficultyAdjustments,
    ) -> GenerationConstraints:
        """根据难度调整计算生成约束。"""
        # 根据原始难度获取默认数字范围
        original_range = self._get_number_range(problem.difficulty)

        # 根据计算难度调整缩放范围
        adjusted_range = self._scale_range(original_range, adjustments.calculation)

        return GenerationConstraints(
            number_range=adjusted_range,
            max_steps=None,  # MVP 暂不约束
            require_context_change=True,
            preserve_structure=True,
        )

    def _get_number_range(self, difficulty: int) -> tuple[int, int]:
        """根据难度等级获取默认数字范围。"""
        range_config = self.config.get("number_range_by_difficulty", {})
        level_key = f"level_{difficulty}"

        if level_key in range_config:
            range_list = range_config[level_key]
            return (range_list[0], range_list[1])

        # 默认范围（按难度指数增长）
        default_ranges = {
            1: (1, 10),
            2: (1, 20),
            3: (1, 100),
            4: (1, 1000),
            5: (1, 10000),
        }
        return default_ranges.get(difficulty, (1, 100))

    def _scale_range(
        self,
        original_range: tuple[int, int],
        calculation_adjustment: int,
    ) -> tuple[int, int]:
        """根据计算难度调整缩放数字范围。"""
        if calculation_adjustment == 0:
            return original_range

        scaling_config = self.config.get("difficulty_scaling", {})
        min_val, max_val = original_range

        if calculation_adjustment == -1:
            # 降低：范围缩小
            factor = scaling_config.get("calculation_decrease", 0.5)
            new_max = max(1, int(max_val * factor))
            new_min = max(1, int(min_val * factor))
            return (new_min, new_max)
        elif calculation_adjustment == 1:
            # 提高：范围扩大
            factor = scaling_config.get("calculation_increase", 2.0)
            new_max = int(max_val * factor)
            new_min = min_val  # 最小值不变
            return (new_min, new_max)

        return original_range

    def _build_error_context(self, diagnosis: DiagnosisOutput) -> ErrorContext:
        """构造给生成模型参考的错误上下文。"""
        training_focus = self._generate_training_focus(diagnosis.error_type)

        return ErrorContext(
            error_type=diagnosis.error_type,
            error_description=diagnosis.error_description,
            supporting_evidence=diagnosis.supporting_evidence,
            training_focus=training_focus,
        )

    def _generate_training_focus(self, error_type: str) -> str:
        """根据错误类型生成训练目标描述。"""
        return TRAINING_FOCUS_MAP.get(error_type, "巩固相关知识点")
