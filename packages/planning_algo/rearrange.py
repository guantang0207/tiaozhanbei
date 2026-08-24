"""计划重排（PRD-PLAN-004：可根据完成情况手动重排，并展示重排原因）。

本模块在「目标熟练度(0~3)」新模型下工作：
    feedback = {
        accuracy_by_kp      : { kp_id: 正确率% }       # 某知识点练习正确率（用于贝叶斯学情矫正）
        actual_minutes_by_day: { day: 实际分钟 }        # （仅作原因提示，不再参与时间顺延）
    }
    current_day : 可选，当前所处"学习天数"，用于触发遗忘曲线提示（报告启示6）

逻辑：
    1) 低正确率 → 贝叶斯后验更新掌握概率（模块3），判定未掌握者作为「薄弱巩固」重新生成计划；
    2) 超时 → 仅作为原因提示（新模型不再规划时长，故不触发任务顺延）；
    3) 遗忘曲线（current_day 给定）→ 仅作为原因提示；
    4) 重新生成计划：把未掌握知识点并入 weak_kp_ids，并以 learner state 熟练度(0~3) 喂入，
       使其获得「薄弱巩固」任务、目标熟练度不变。
"""

from .knowledge_graph import index_nodes
from .planner import generate_plan
from .algorithms import (
    bayesian_update_for_kp, BAYESIAN_MASTERY_THRESHOLD,
)


def rearrange_plan(plan: dict, feedback: dict = None, survey: dict = None,
                   knowledge_graph: dict = None, llm_config: dict = None,
                   understanding: dict = None, user_id=None,
                   current_day: int = None) -> dict:
    """根据完成度反馈重排计划，返回新 plan（带 rearrange_reasons）。

    新模型下：未掌握知识点作为薄弱巩固重新生成；不再做基于时长的任务顺延。
    """
    from .knowledge_graph import load_default_graph, normalize_knowledge_graph
    kg = normalize_knowledge_graph(knowledge_graph or load_default_graph())
    feedback = feedback or {}
    reasons = []

    # 1) 贝叶斯后验更新（模块3增强）：低正确率 → 判定未掌握 → 标记为薄弱
    low_acc = {}  # {kp_id: bayesian_result}
    for kp, acc in (feedback.get("accuracy_by_kp") or {}).items():
        title = index_nodes(kg).get(kp, {}).get("title", kp)
        node = index_nodes(kg).get(kp, {})
        diff = int(node.get("difficulty", 3)) if node else 3

        # 将正确率百分比转化为 (correct, total) —— 假设每知识点约10道题
        total = max(5, round(acc / 10 * 10)) if acc > 0 else 5
        correct = round(total * acc / 100) if acc > 0 else 0

        result = bayesian_update_for_kp(correct_count=correct, total_count=total,
                                        difficulty=diff)
        if not result["is_mastered"]:
            low_acc[kp] = result
            reasons.append(
                f"知识点「{title}」贝叶斯后验掌握概率仅 {result['mastery_prob']*100:.1f}%"
                f"（<阈值{BAYESIAN_MASTERY_THRESHOLD*100:.0f}%），"
                f"判定未掌握（基于{correct}/{total}题正确），已加入「薄弱巩固」任务。")
        elif result["mastery_prob"] < 0.80:
            reasons.append(
                f"知识点「{title}」掌握概率 {result['mastery_prob']*100:.1f}%，"
                f"不够稳固（建议巩固）。")

    # 2) 超时 → 仅作原因提示（新模型不再规划时长，故不触发任务顺延）
    over_days = set()
    for d_str, m in (feedback.get("actual_minutes_by_day") or {}).items():
        try:
            over_days.add(int(d_str))
        except (TypeError, ValueError):
            pass
    for d in sorted(over_days):
        reasons.append(f"第 {d} 天实际用时较长，请留意节奏（本算法已不再规划学习时长）。")

    # 3) 遗忘曲线提示（报告启示6：Khan 衰减 / FSRS R=exp(-t/S)）
    if current_day is not None:
        from .algorithms import recall_probability, initial_stability
        learn_day_by_kp = {}
        for t in plan.get("tasks", []):
            kp = (t.get("kp_ids") or [None])[0]
            if kp and t.get("type") != "复习":
                learn_day_by_kp[kp] = min(learn_day_by_kp.get(kp, 999), t["day"])
        for kp_id, ld in learn_day_by_kp.items():
            elapsed = current_day - ld
            if elapsed <= 0:
                continue
            node = index_nodes(kg).get(kp_id, {})
            S0 = initial_stability(node.get("difficulty", 3))
            R = recall_probability(elapsed, S0)
            if R < 0.8:
                title = node.get("title", kp_id)
                reasons.append(
                    f"知识点「{title}」距上次学习已 {elapsed} 天，回忆概率降至 {R * 100:.0f}%"
                    f"（<80%），建议近期复习巩固。")

    # 4) 重新生成：未掌握知识点的「学习者状态熟练度(0~3)」压低，并并入薄弱点
    new_state = {"proficiency": {}}
    for kp, result in low_acc.items():
        # 后验概率 → 0~3 熟练度（作为起始熟练度，使该知识点被重新规划为薄弱巩固）
        new_state["proficiency"][kp] = max(0, min(3, round(result["mastery_prob"] * 3)))

    # 取原始 survey（优先参数，否则从 plan._input 回取）
    orig = (plan.get("_input") or {}).get("survey") or {}
    base_survey = survey or orig
    new_survey = {**base_survey, "period_days": int(base_survey.get("period_days", 14))}

    # 把低正确率知识点并入薄弱点，重排后生成「薄弱巩固」加强任务
    full_und = (plan.get("_input") or {}).get("understanding") or plan.get("understanding") or {}
    und = dict(understanding or full_und or {})
    und_weak = list(und.get("weak_kp_ids", []))
    for kp in list(low_acc):
        if kp not in und_weak:
            und_weak.append(kp)
    und["weak_kp_ids"] = und_weak

    new_plan = generate_plan(
        new_survey,
        knowledge_graph=kg,
        user_state=new_state,
        proficiency=new_state.get("proficiency"),
        understanding=und,
        llm_config=llm_config,
        user_id=user_id or plan.get("user_id"),
    )
    new_plan["is_rearranged"] = True
    new_plan["rearrange_reasons"] = reasons
    new_plan["original_plan_id"] = plan.get("plan_id")
    return new_plan
