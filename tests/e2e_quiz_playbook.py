#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端集成测验剧本 —— 练习规划算法（优化后三大模块闭环验证）。

模拟一名考研学生使用练习规划系统的完整闭环：
  阶段0  模块1 · KST+DAG 图谱健康检查（无环 / 拓扑序 / 合规率基线）
  阶段1  模块2 · 蕴含可学筛选 + 生成初始计划（前置约束合规率 == 100%）
  阶段2  模块3 · 模拟测验作答 → 贝叶斯学情矫正（学霸 / 学渣 / 极差 三档 + 自动剔除）
  阶段3  闭环   · 重排计划（rearrange_plan 用贝叶斯后验插入「薄弱巩固」加强练习）

运行方式：
  cd exercise-planning
  python tests/e2e_quiz_playbook.py              # 打印完整报告（推荐）
  python -m pytest tests/e2e_quiz_playbook.py -q # 仅跑断言（pytest 可选）
"""
import os
import sys

# 把项目根(exercise-planning)加入路径，保证 `import packages.planning_algo` 可用
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from packages.planning_algo import planner, algorithms as A
from packages.planning_algo import knowledge_graph as KG
from packages.planning_algo.rearrange import rearrange_plan


# ── 带断言的段落检查工具 ────────────────────────────────────────────────────
_PASSED = 0
_FAILED = 0


def check(name, cond, detail=""):
    global _PASSED, _FAILED
    status = "PASS" if cond else "FAIL"
    if cond:
        _PASSED += 1
    else:
        _FAILED += 1
    line = "  [%-4s] %s" % (status, name)
    if detail:
        line += "  -> %s" % detail
    print(line)
    if not cond:
        raise AssertionError("检查未通过: %s | %s" % (name, detail))


def section(title):
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


# 选取真实图谱 + 构造确定性 understanding（绕过 LLM，使测验完全可复现）
GRAPH = KG.load_default_graph()
# 目标：组合逻辑电路设计 + 时序逻辑电路设计（高阶，依赖链长，最能检验前置约束）
TARGETS = ["de_comb_design", "de_seq_design"]


def make_understanding():
    return {
        "summary": "（规则指定）目标：组合/时序逻辑电路设计",
        "style_notes": "",
        "target_kp_ids": TARGETS,
        "weak_kp_ids": [],
        "depth": 2,
        "subject": "数字电子技术基础",
        "mismatch": False,
        "source": "rule",
        "intensity": {"depth": 2},
    }


def make_survey():
    return {
        "goal": "掌握组合逻辑与时序逻辑电路设计",
        "current_level": "完全没学",
        "teaching_style": "先讲概念再练习",
        "session_minutes": 120,
        "period_days": 30,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 阶段0 · 模块1 KST+DAG 图谱健康检查
# ─────────────────────────────────────────────────────────────────────────────
def stage0_dag_health():
    section("阶段0 · 模块1 KST+DAG 图谱健康检查（要求：有向无环图，无循环依赖）")
    dag = KG.validate_dag(GRAPH)
    check("图谱无环 (valid=True)", dag["valid"], "errors=%s" % dag["errors"])
    check("环路检测为空", len(KG.detect_cycles(GRAPH)) == 0)

    # 拓扑序：每个知识点的全部前置都必须排在它之前
    all_ids = [n["kp_id"] for n in GRAPH["nodes"]]
    topo = KG.topo_sort(all_ids, GRAPH)
    pos = {k: i for i, k in enumerate(topo)}
    idx = KG.index_nodes(GRAPH)
    ok_topo = True
    for n in GRAPH["nodes"]:
        for p in n.get("prereqs", []):
            if p in pos and pos[p] > pos[n["kp_id"]]:
                ok_topo = False
    check("拓扑排序：每个知识点的前置都排在它之前", ok_topo)
    check("拓扑序长度 == 节点数（无环则全量排序）", len(topo) == len(all_ids))
    print("  · 图谱规模：%d 节点 / %d 边；根节点 %d 个，孤立节点 %d 个"
          % (dag["stats"]["total_nodes"], dag["stats"]["total_edges"],
             dag["stats"]["root_nodes"], dag["stats"]["isolated_nodes"]))


# ─────────────────────────────────────────────────────────────────────────────
# 阶段1 · 模块2 蕴含可学筛选 + 生成初始计划
# ─────────────────────────────────────────────────────────────────────────────
def stage1_plan_and_prereq():
    section("阶段1 · 模块2 蕴含可学筛选 + 生成初始计划")
    understanding = make_understanding()
    survey = make_survey()
    plan = planner.generate_plan(survey, knowledge_graph=GRAPH, understanding=understanding)
    check("计划生成成功 (status=active)", plan.get("status") == "active",
          "status=%s" % plan.get("status"))

    # 前置约束合规率必须 100%（截图模块2核心指标）
    comp = plan["notes"].get("compliance_rate")
    check("前置约束合规率 == 100%", comp == 100.0, "compliance_rate=%s%%" % comp)

    # validate_plan_prereqs 独立校验通过
    vp = A.validate_plan_prereqs(plan, GRAPH)
    check("validate_plan_prereqs 校验通过", vp["valid"], vp["summary"])

    # 蕴含可学筛选：基线极弱(完全没学=10%)时，高阶目标「未就绪」
    baseline = {n["kp_id"]: 10 for n in GRAPH["nodes"]}
    ready_weak = A.is_ready_to_learn("de_comb_design", baseline, GRAPH)
    check("蕴含可学：基线10%%时「组合逻辑电路设计」未就绪(应 False)",
          ready_weak is False, "is_ready=%s" % ready_weak)

    # 当全部前置掌握(>=60)后，该知识点即就绪（可学）
    full_master = {n["kp_id"]: 95 for n in GRAPH["nodes"]}
    ready_full = A.is_ready_to_learn("de_comb_design", full_master, GRAPH)
    check("蕴含可学：前置全掌握(95%%)时「组合逻辑电路设计」就绪(应 True)",
          ready_full is True, "is_ready=%s" % ready_full)

    # 计划任务顺序必须满足前置约束：每个知识点的「学习日」晚于其全部前置的「学习日」
    # （复习任务属于巩固环节，不参与前置顺序判定）
    tasks = plan["tasks"]
    learn_day = {}
    for t in tasks:
        if t.get("type") == "复习":
            continue
        kp = (t.get("kp_ids") or [None])[0]
        if not kp:
            continue
        d = t.get("day")
        if d is not None:
            learn_day[kp] = min(learn_day.get(kp, d), d)
    idx = KG.index_nodes(GRAPH)
    order_ok = True
    bad = []
    for t in tasks:
        if t.get("type") == "复习":
            continue
        kp = (t.get("kp_ids") or [None])[0]
        if not kp:
            continue
        for p in idx.get(kp, {}).get("prereqs", []):
            if p in learn_day and learn_day.get(kp) < learn_day.get(p):
                order_ok = False
                bad.append("%s(%d)<-%s(%d)" % (kp, learn_day[kp], p, learn_day[p]))
    check("计划任务顺序满足前置约束（高阶目标晚于其前置）", order_ok,
          "错乱对: %s" % bad)

    # 反向验证：构造一个违规计划（未就绪却先学高阶），validate 必须能检出
    bad_plan = {"tasks": [
        {"kp_ids": ["de_comb_design"], "type": "新学", "day": 1},
        {"kp_ids": ["de_num"], "type": "新学", "day": 5},
    ]}
    bad_vp = A.validate_plan_prereqs(bad_plan, GRAPH)
    check("模块2校验：能检出违规计划（未就绪却先学高阶）", bad_vp["valid"] is False,
          "violations=%d" % len(bad_vp["violations"]))
    return plan


# ─────────────────────────────────────────────────────────────────────────────
# 阶段2 · 模块3 贝叶斯学情矫正（模拟单次测验作答）
# ─────────────────────────────────────────────────────────────────────────────
def stage2_bayesian():
    section("阶段2 · 模块3 贝叶斯学情矫正（模拟测验作答：学霸/学渣/极差 三档）")
    # 小明学完前段知识点后的测验正确率（百分制）
    feedback_acc = {
        "de_num": 100,       # 学霸：数制与码制
        "de_bool": 95,       # 良好：逻辑代数基础
        "de_gate": 90,       # 良好：逻辑门电路
        "de_karnaugh": 30,   # 学渣：卡诺图化简（没懂）
        "de_comb": 0,        # 极差：组合逻辑电路分析（完全没理解）
    }
    diff_map = {kp: KG.index_nodes(GRAPH).get(kp, {}).get("difficulty", 3)
                for kp in feedback_acc}

    # 学霸：de_num 100% -> 10/10，diff2
    r_num = A.bayesian_update_for_kp(10, 10, difficulty=diff_map["de_num"])
    check("学霸 de_num 10/10(diff%d) 后验>=0.5 判已掌握" % diff_map["de_num"],
          r_num["is_mastered"] and r_num["mastery_prob"] >= 0.5,
          "prob=%.3f" % r_num["mastery_prob"])

    # 学渣：de_karnaugh 30% -> 3/10，diff3
    r_kar = A.bayesian_update_for_kp(3, 10, difficulty=diff_map["de_karnaugh"])
    check("学渣 de_karnaugh 3/10(diff%d) 后验<0.5 判未掌握" % diff_map["de_karnaugh"],
          (not r_kar["is_mastered"]) and r_kar["mastery_prob"] < 0.5,
          "prob=%.3f" % r_kar["mastery_prob"])

    # 极差：de_comb 0% -> 0/10，diff3，后验应 < 0.30 触发自动剔除
    r_comb = A.bayesian_update_for_kp(0, 10, difficulty=diff_map["de_comb"])
    check("极差 de_comb 0/10(diff%d) 后验<0.30 应被自动剔除" % diff_map["de_comb"],
          r_comb["mastery_prob"] < A.BAYESIAN_PRUNE_THRESHOLD,
          "prob=%.3f < %.2f" % (r_comb["mastery_prob"], A.BAYESIAN_PRUNE_THRESHOLD))

    # 批量后验 + 自动剔除集合
    results = A.batch_bayesian_update(
        {kp: {"correct": round(feedback_acc[kp] / 10.0), "total": 10} for kp in feedback_acc},
        diff_map)
    probs = {kp: results[kp]["mastery_prob"] for kp in feedback_acc}
    retained, pruned = A.prune_impossible_nodes(probs)
    check("prune_impossible_nodes 剔除「不可能掌握」的 de_comb", "de_comb" in pruned,
          "pruned=%s" % sorted(pruned))
    check("prune_impossible_nodes 保留已掌握的 de_num", "de_num" in retained)

    # 展示后验对照表，便于人工审阅算法行为
    print("  知识点           正确率  难度  后验概率  判定")
    print("  ------------------------------------------------")
    for kp in feedback_acc:
        r = results[kp]
        tag = "已掌握" if r["is_mastered"] else ("剔除" if r["mastery_prob"] < A.BAYESIAN_PRUNE_THRESHOLD else "未掌握")
        print("  %-14s %5d%%   %d   %6.1f%%   %s"
              % (KG.index_nodes(GRAPH).get(kp, {}).get("title", kp)[:14],
                 feedback_acc[kp], diff_map[kp], r["mastery_prob"] * 100, tag))
    return feedback_acc, results


# ─────────────────────────────────────────────────────────────────────────────
# 阶段3 · 闭环重排（rearrange_plan 用贝叶斯后验插入加强练习）
# ─────────────────────────────────────────────────────────────────────────────
def stage3_rearrange(plan, feedback_acc):
    section("阶段3 · 闭环重排（rearrange_plan 用贝叶斯后验矫正学情并重排）")
    feedback = {"accuracy_by_kp": feedback_acc}
    new_plan = rearrange_plan(plan, feedback=feedback, knowledge_graph=GRAPH,
                              understanding=make_understanding())
    check("重排计划生成成功 (is_rearranged=True)", new_plan.get("is_rearranged") is True)
    reasons = new_plan.get("rearrange_reasons", [])
    check("重排产生原因说明（学情发生变化）", len(reasons) > 0, "%d 条原因" % len(reasons))

    weak_tasks = [t for t in new_plan["tasks"] if t.get("type") == "薄弱巩固"]
    weak_kps = {t["kp_ids"][0] for t in weak_tasks}
    check("重排后插入了「薄弱巩固」加强任务", len(weak_tasks) > 0,
          "薄弱巩固任务数=%d" % len(weak_tasks))
    check("de_comb(极差) 被标记薄弱并加练", "de_comb" in weak_kps, "weak=%s" % sorted(weak_kps))
    check("de_karnaugh(学渣) 被标记薄弱并加练", "de_karnaugh" in weak_kps)
    check("de_num(学霸) 未被标记薄弱", "de_num" not in weak_kps)
    check("重排后前置合规率仍 == 100%", new_plan["notes"].get("compliance_rate") == 100.0)

    # 打印重排原因，便于人工审阅
    print("  重排原因（前 3 条）：")
    for r in reasons[:3]:
        print("    - " + r)
    if len(reasons) > 3:
        print("    ... 共 %d 条" % len(reasons))
    return new_plan, reasons


# ─────────────────────────────────────────────────────────────────────────────
# 入口
# ─────────────────────────────────────────────────────────────────────────────
def run_playbook():
    global _PASSED, _FAILED
    print("\n" + "#" * 72)
    print("# 练习规划算法 · 端到端集成测验剧本（优化后三大模块闭环）")
    print("#" * 72)
    try:
        stage0_dag_health()
        plan = stage1_plan_and_prereq()
        feedback_acc, _ = stage2_bayesian()
        stage3_rearrange(plan, feedback_acc)
    except AssertionError as e:
        print("\n测验中断：%s" % e)
        return 1

    print("\n" + "#" * 72)
    print("# 集成测验完成：%d 项 PASS，%d 项 FAIL" % (_PASSED, _FAILED))
    print("#" * 72)
    if _FAILED == 0:
        print("三大模块（KST+DAG / 蕴含可学筛选 / 贝叶斯学情矫正）")
        print("在真实学习闭环中协同正确，全部检查通过。")
        return 0
    return 1


# 供 pytest 调用（pytest 只收集 test_*，不会执行 __main__ 块）
def test_full_playbook():
    global _PASSED, _FAILED
    _PASSED = _FAILED = 0
    assert run_playbook() == 0


if __name__ == "__main__":
    sys.exit(run_playbook())
