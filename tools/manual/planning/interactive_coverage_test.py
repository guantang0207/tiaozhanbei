"""覆盖率保证 / 时间紧迫自动加时加量 —— 交互演示。

无需大模型 key 即可运行（用内置数电图谱做演示）。
演示要点：
  · 重点知识点（key_kp_ids）必须 100% 覆盖；
  · 非重点整体覆盖目标 90%；
  · 周期偏紧时自动提高每日学习时长（上限 6 小时/天），
    即「适当增加每日学习的知识点数量以及学习时间」。
"""

import os

from packages.planning_algo import generate_plan, load_default_graph
from packages.planning_algo.knowledge_graph import normalize_knowledge_graph


def _line(c):
    print("-" * c)


def main():
    os.environ.pop("LLM_API_KEY", None)
    kg = normalize_knowledge_graph(load_default_graph())
    all_ids = [n["kp_id"] for n in kg["nodes"]]
    key_ids = all_ids[:6]   # 模拟周建盛算法标记的前 6 个为「重点」

    print("知识点覆盖演示（内置数电图谱，共 %d 个知识点）" % len(all_ids))
    _line(60)
    print("重点知识点（key_kp_ids）:", key_ids)
    _line(60)

    # 场景一：时间紧迫（5 天 / 每天 60 分钟，要覆盖全部知识点）
    print("\n【场景一】周期紧迫：5 天 / 每天 60 分钟，目标覆盖全部知识点")
    plan = generate_plan({
        "goal": "学会数字电子技术基础全部内容",
        "current_level": "完全没学",
        "teaching_style": "先讲概念再练习",
        "session_minutes": 60,
        "period_days": 5,
        "target_score": 75,
        "key_kp_ids": key_ids,
    }, knowledge_graph=kg)
    cov = plan["coverage"]
    covered = set(t["kp_ids"][0] for t in plan["tasks"] if t["type"] != "复习")
    key_cov = [k for k in key_ids if k in covered]
    print("  用户设定每日: 60 分钟 -> 实际每日: %d 分钟（自动加时=%s）"
          % (plan["daily_minutes"], plan["escalated"]))
    print("  重点覆盖: %d/%d（须 100%%）" % (len(key_cov), len(key_ids)))
    print("  整体覆盖率: %.0f%% | 非重点率: %.0f%% | 质量: %s"
          % (cov["coverage_rate"] * 100, cov["nonkey_coverage_rate"] * 100,
             plan["quality_status"]))

    # 场景二：极端紧迫（2 天 / 每天 60 分钟）
    print("\n【场景二】极端紧迫：2 天 / 每天 60 分钟")
    plan2 = generate_plan({
        "goal": "学会数字电子技术基础全部内容",
        "current_level": "完全没学",
        "teaching_style": "先讲概念再练习",
        "session_minutes": 60,
        "period_days": 2,
        "target_score": 75,
        "key_kp_ids": key_ids,
    }, knowledge_graph=kg)
    cov2 = plan2["coverage"]
    covered2 = set(t["kp_ids"][0] for t in plan2["tasks"] if t["type"] != "复习")
    key_cov2 = [k for k in key_ids if k in covered2]
    print("  用户设定每日: 60 分钟 -> 实际每日: %d 分钟（自动加时=%s）"
          % (plan2["daily_minutes"], plan2["escalated"]))
    print("  重点覆盖: %d/%d（须 100%%）" % (len(key_cov2), len(key_ids)))
    print("  整体覆盖率: %.0f%% | 质量: %s"
          % (cov2["coverage_rate"] * 100, plan2["quality_status"]))
    if len(key_cov2) == len(key_ids):
        print("  ✓ 即使极端紧迫，重点知识点仍 100% 覆盖（必要时延长周期）。")

    # 场景三：宽松周期（无加时）
    print("\n【场景三】周期宽松：30 天 / 每天 120 分钟")
    plan3 = generate_plan({
        "goal": "学会数字电子技术基础全部内容",
        "current_level": "完全没学",
        "teaching_style": "先讲概念再练习",
        "session_minutes": 120,
        "period_days": 30,
        "target_score": 75,
        "key_kp_ids": key_ids,
    }, knowledge_graph=kg)
    cov3 = plan3["coverage"]
    print("  每日: %d 分钟（自动加时=%s）| 整体覆盖率: %.0f%% | 质量: %s"
          % (plan3["daily_minutes"], plan3["escalated"],
             cov3["coverage_rate"] * 100, plan3["quality_status"]))

    _line(60)
    print("演示结束。核心逻辑：时间越紧 -> 自动加时（上限6h/天）-> 重点100%覆盖；")
    print("非重点整体达到 90% 目标即视为计划可行（passed）。")


if __name__ == "__main__":
    main()
