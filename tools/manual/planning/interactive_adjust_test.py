"""动态调整交互演示：模拟"按做题正确率追加薄弱知识点的练习与时长"。

无需大模型 key 即可运行（用内置数电图谱做演示）。

演示流程：
  1) 生成一份基础计划；
  2) 把前若干天任务标记为"已完成"（模拟用户已学到某天）；
  3) 模拟用户回报：某知识点正确率偏低（如 35%）；
  4) 调用 adjust_plan_by_progress 做动态微调；
  5) 对比调整前后该知识点的题量 / 学习时长，并打印调整后的剩余日程。

运行：
  方式 A：双击 run_adjust_test.bat
  方式 B：PowerShell
      python -m tools.manual.planning.interactive_adjust_test
"""

import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from packages.planning_algo import generate_plan, adjust_plan_by_progress, load_default_graph


def _print_schedule(plan, title):
    from collections import defaultdict
    by_day = defaultdict(list)
    for t in plan["tasks"]:
        by_day[t["day"]].append(t)
    print(f"\n  ── {title}（共 {len(plan['tasks'])} 个任务）──")
    for day in sorted(by_day):
        total = sum(t["estimated_minutes"] for t in by_day[day])
        print(f"  第 {day} 天（约 {total} 分钟）:")
        for t in by_day[day]:
            tag = "" if t.get("status") == "todo" else f"[{t['status']}]"
            kp = t["kp_ids"][0] if t["kp_ids"] else "?"
            print(f"      {tag}[{t['type']}] {kp} | {t['question_count']}题 | "
                  f"{t['estimated_minutes']}分")


def _kp_summary(plan, kp):
    ts = [t for t in plan["tasks"] if t["kp_ids"][0] == kp]
    q = sum(t["question_count"] for t in ts)
    m = sum(t["estimated_minutes"] for t in ts)
    return len(ts), q, m


def main():
    kg = load_default_graph()
    print("=" * 60)
    print("  练习规划 · 动态调整演示（按正确率追加薄弱点练习）")
    print(f"  示例图谱：{kg.get('course', '未知')}（{len(kg.get('nodes', []))} 个知识点）")
    print("=" * 60)

    # 1) 基础计划
    survey = {
        "goal": "学会组合逻辑电路设计",
        "current_level": "完全没学",
        "teaching_style": "例子驱动",
        "session_minutes": 90,
        "period_days": 20,
    }
    plan = generate_plan(survey, knowledge_graph=kg)
    print(f"\n【基础计划】质量={plan['quality_label']}，"
          f"总题量={sum(t['question_count'] for t in plan['tasks'])}")
    _print_schedule(plan, "基础计划（节选前 6 天）")

    target = "de_comb_design"
    before = _kp_summary(plan, target)
    print(f"\n  调整前「{target}」：任务 {before[0]} 个 / 题量 {before[1]} / 时长 {before[2]} 分")

    # 2) 模拟用户已学完前 5 天（标记 done），剩余为 todo
    done_days = set(range(1, 6))
    for t in plan["tasks"]:
        if t["day"] in done_days:
            t["status"] = "done"
    print(f"  模拟：用户已完成第 1~5 天，共 "
          f"{sum(1 for t in plan['tasks'] if t['status']=='done')} 个任务标记为已完成。")

    # 3) 用户回报做题情况（正确率偏低）
    reports = [
        {"kp_id": target, "correct": 3, "total": 10},   # 30% → 重点强化
        {"kp_id": "de_seq", "accuracy": 72},             # 72% → 轻度强化
    ]
    print(f"\n  用户做题回报：{target} 正确率 30%，de_seq 正确率 72%")

    # 4) 动态微调
    new_plan = adjust_plan_by_progress(plan, reports, knowledge_graph=kg)
    after = _kp_summary(new_plan, target)
    print(f"\n  调整后「{target}」：任务 {after[0]} 个 / 题量 {after[1]} / 时长 {after[2]} 分")
    print(f"  （题量 {before[1]}→{after[1]}，时长 {before[2]}→{after[2]} 分钟）")
    print(f"  计划周期：{plan['period']} 天 → {new_plan['period']} 天")

    print("\n【动态调整摘要】")
    print(new_plan["adjustment_summary"])

    # 5) 打印调整后剩余日程（已完成任务不变，仅看剩余）
    _print_schedule(new_plan, "调整后计划（已完成任务保持原样，仅剩余任务被追加）")

    print("\n" + "=" * 60)
    print("  演示结束。核心逻辑：正确率越低 → 追加越多题量与时长；")
    print("  已完成的任务完全不动，加练被排进后续天数。")
    print("=" * 60)


if __name__ == "__main__":
    main()
