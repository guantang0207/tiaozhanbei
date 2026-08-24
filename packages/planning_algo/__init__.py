"""练习规划算法包（ALG2-O 负责）。

对外暴露核心入口：
    generate_plan       : 生成练习计划（目标 → 每日任务清单）
    adjust_plan_by_progress : 根据做题正确率动态微调（对薄弱知识点追加题量与时长）
    rearrange_plan      : 根据完成度反馈重排计划（含遗忘曲线触发）
    understand_goal     : （可选）大模型理解层，把自然语言目标解析为结构化结果
    ask_followups       : 根据目标动态生成调研问卷（问题由大模型针对目标定制）
    plan_from_free_text : 单文本框入口——前端只传用户自由文本 + 后端图谱，
                          算法用大模型一次性解析字段，只关键缺失才返回澄清问题
    algorithms          : 调研报告中的经典算法原语（KST就绪/FSRS间隔/IRT/背包贪心）

以及图谱工具函数，供后端自行构造/校验知识图谱。
"""

from .planner import generate_plan, adjust_plan_by_progress
from .rearrange import rearrange_plan
from .understand import understand_goal, ask_followups, plan_from_free_text
from .knowledge_graph import (
    load_default_graph, index_nodes, get_ancestors, topo_sort, edges_from_graph,
    normalize_knowledge_graph,
)
from . import algorithms

__all__ = [
    "generate_plan",
    "adjust_plan_by_progress",
    "rearrange_plan",
    "understand_goal",
    "ask_followups",
    "plan_from_free_text",
    "algorithms",
    "load_default_graph",
    "index_nodes",
    "get_ancestors",
    "topo_sort",
    "edges_from_graph",
    "normalize_knowledge_graph",
]
