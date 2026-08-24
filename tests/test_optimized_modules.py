"""优化后三大核心模块的单元测试。

覆盖截图红线前的三个算法模块：
  模块1 KST+DAG        : detect_cycles / validate_dag / compute_compliance_rate /
                         topo_sort / get_ancestors / normalize_knowledge_graph
  模块2 蕴含可学筛选    : is_ready_to_learn（统一阈值+可选自适应）/ validate_plan_prereqs /
                         DIFFICULTY_THRESHOLDS / _threshold_for
  模块3 贝叶斯学情矫正  : bayesian_update_mastery / bayesian_update_for_kp /
                         prune_impossible_nodes / batch_bayesian_update /
                         mastery_prob_to_percentile

另含「生成计划 → 合规率100%」与「rearrange → 贝叶斯重排原因」两条集成测试。

运行：
    cd exercise-planning
    python -m unittest tests.test_optimized_modules -v
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

os.environ.pop("LLM_API_KEY", None)  # 强制走规则兜底，隔离大模型随机性

from packages.planning_algo import algorithms as A
from packages.planning_algo import knowledge_graph as KG
from packages.planning_algo import planner as P
from packages.planning_algo import rearrange_plan, generate_plan, load_default_graph, understand_goal


# ─────────────────────────────────────────────────────────────────────────────
# 共享夹具
# ─────────────────────────────────────────────────────────────────────────────
# 最小 DAG：a → b → c（c 依赖 b，b 依赖 a）
_KG_CHAIN = {
    "course": "链测试",
    "nodes": [
        {"kp_id": "a", "title": "A", "prereqs": [], "difficulty": 2},
        {"kp_id": "b", "title": "B", "prereqs": ["a"], "difficulty": 3},
        {"kp_id": "c", "title": "C", "prereqs": ["b"], "difficulty": 4},
    ],
}

# 带分支的 DAG：a→b, a→c, b→d, c→d （d 有两个前置）
_KG_FORK = {
    "course": "分叉测试",
    "nodes": [
        {"kp_id": "a", "title": "A", "prereqs": [], "difficulty": 1},
        {"kp_id": "b", "title": "B", "prereqs": ["a"], "difficulty": 2},
        {"kp_id": "c", "title": "C", "prereqs": ["a"], "difficulty": 2},
        {"kp_id": "d", "title": "D", "prereqs": ["b", "c"], "difficulty": 3},
    ],
}


# ═════════════════════════════════════════════════════════════════════════════
# 模块1：KST + DAG
# ═════════════════════════════════════════════════════════════════════════════
class TestDAGCycleDetection(unittest.TestCase):
    """DAG 约束：有向无环，不存在循环依赖逻辑（截图模块1核心要求）。"""

    def test_acyclic_graph_has_no_cycle(self):
        self.assertEqual(KG.detect_cycles(_KG_CHAIN), [])
        self.assertEqual(KG.detect_cycles(_KG_FORK), [])

    def test_real_default_graph_is_acyclic(self):
        kg = KG.normalize_knowledge_graph(load_default_graph())
        self.assertEqual(KG.detect_cycles(kg), [], "内置数电图谱不应有环")

    def test_detects_two_node_cycle(self):
        cyc = {"nodes": [
            {"kp_id": "x", "title": "X", "prereqs": ["y"]},
            {"kp_id": "y", "title": "Y", "prereqs": ["x"]},
        ]}
        cycles = KG.detect_cycles(cyc)
        self.assertEqual(len(cycles), 1)
        self.assertIn("x", cycles[0])
        self.assertIn("y", cycles[0])

    def test_detects_self_loop(self):
        self_loop = {"nodes": [
            {"kp_id": "s", "title": "S", "prereqs": ["s"]},
        ]}
        self.assertEqual(len(KG.detect_cycles(self_loop)), 1)


class TestDAGValidation(unittest.TestCase):
    """validate_dag：完整健康检查（环 / 自环 / 悬挂边 / 孤立节点）。"""

    def test_valid_graph(self):
        diag = KG.validate_dag(_KG_FORK)
        self.assertTrue(diag["valid"])
        self.assertEqual(diag["errors"], [])
        self.assertEqual(diag["stats"]["total_nodes"], 4)
        self.assertEqual(diag["stats"]["total_edges"], 4)  # a-b,a-c,b-d,c-d
        self.assertEqual(diag["stats"]["root_nodes"], 1)    # 只有 a 入度为0

    def test_self_loop_is_error(self):
        g = {"nodes": [{"kp_id": "s", "title": "S", "prereqs": ["s"]}]}
        diag = KG.validate_dag(g)
        self.assertFalse(diag["valid"])
        self.assertTrue(any("自环" in e for e in diag["errors"]))

    def test_dangling_edge_is_error(self):
        g = {"nodes": [{"kp_id": "a", "title": "A", "prereqs": ["ghost"]}]}
        diag = KG.validate_dag(g)
        self.assertFalse(diag["valid"])
        self.assertTrue(any("悬挂边" in e for e in diag["errors"]))

    def test_isolated_node_is_warning(self):
        g = {"nodes": [{"kp_id": "a", "title": "A", "prereqs": []},
                       {"kp_id": "lonely", "title": "孤立", "prereqs": []}]}
        diag = KG.validate_dag(g)
        # 孤立节点只是 warning，不致命
        self.assertTrue(diag["valid"])
        self.assertTrue(any("孤立" in w for w in diag["warnings"]))


class TestTopoAndAncestors(unittest.TestCase):
    """拓扑排序与祖先闭包：保证学习顺序前置在前。"""

    def test_topo_orders_prereqs_first(self):
        order = KG.topo_sort(["c", "b", "a"], _KG_CHAIN)
        self.assertEqual(order.index("a"), 0)
        self.assertLess(order.index("a"), order.index("b"))
        self.assertLess(order.index("b"), order.index("c"))

    def test_topo_length_preserved_when_acyclic(self):
        order = KG.topo_sort(["a", "b", "c", "d"], _KG_FORK)
        self.assertEqual(len(order), 4)

    def test_get_ancestors_transitive(self):
        anc = KG.get_ancestors("d", _KG_FORK)
        self.assertEqual(anc, {"a", "b", "c"})

    def test_get_ancestors_chain(self):
        self.assertEqual(KG.get_ancestors("c", _KG_CHAIN), {"a", "b"})


class TestNormalizeGraph(unittest.TestCase):
    """normalize_knowledge_graph：后端5段式 → 算法内部格式，prereqs 由边反推。"""

    def test_backend_5segment_derives_prereqs(self):
        raw = {
            "knowledge_points": [
                {"kp_id": "k1", "title": "K1", "source_chunk_ids": []},
                {"kp_id": "k2", "title": "K2", "source_chunk_ids": []},
            ],
            "knowledge_edges": [
                {"source_kp_id": "k1", "target_kp_id": "k2",
                 "relation_type": "prerequisite"},
            ],
            "question_blueprints": [
                {"kp_id": "k1", "difficulty": 2, "target_ability": "memory",
                 "must_cover": ["重点X"]},
            ],
        }
        out = KG.normalize_knowledge_graph(raw)
        by_id = {n["kp_id"]: n for n in out["nodes"]}
        self.assertEqual(by_id["k2"]["prereqs"], ["k1"])
        self.assertEqual(by_id["k1"]["prereqs"], [])
        # blueprint 推导字段
        self.assertEqual(by_id["k1"]["difficulty"], 2)
        self.assertEqual(by_id["k1"]["cognitive"], "记忆")  # memory → 记忆
        self.assertIn("重点X", by_id["k1"]["desc"])

    def test_rich_format_is_idempotent(self):
        kg = KG.normalize_knowledge_graph(load_default_graph())
        again = KG.normalize_knowledge_graph(kg)
        self.assertEqual(len(again["nodes"]), len(kg["nodes"]))
        self.assertEqual(again["nodes"][0]["prereqs"], kg["nodes"][0]["prereqs"])


class TestComplianceRate(unittest.TestCase):
    """compute_compliance_rate：前置约束合规率（截图模块2核心指标公式）。"""

    def _small_plan(self, tasks, level="完全没学"):
        return {
            "tasks": tasks,
            "_input": {"survey": {"current_level": level}},
        }

    def test_compliant_plan_100pct(self):
        # 只排 a（无前置），基线不论多低都不违规
        plan = self._small_plan([{"kp_ids": ["a"], "type": "新学"}])
        res = KG.compute_compliance_rate(plan, _KG_CHAIN)
        self.assertTrue(res["is_compliant"])
        self.assertEqual(res["compliance_rate"], 100.0)
        self.assertEqual(res["violation_count"], 0)

    def test_violation_lowers_rate(self):
        # 排 b 但基线"完全没学"(10分)，b 的前置 a 未掌握 → 违规
        plan = self._small_plan([{"kp_ids": ["b"], "type": "新学"}])
        res = KG.compute_compliance_rate(plan, _KG_CHAIN)
        self.assertFalse(res["is_compliant"])
        self.assertLess(res["compliance_rate"], 100.0)
        self.assertEqual(res["violation_count"], 1)
        self.assertEqual(res["violations"][0]["kp_id"], "b")

    def test_mastery_override_clears_violation(self):
        # 显式传入掌握度：a=80，则 b 前置满足
        plan = self._small_plan([{"kp_ids": ["b"], "type": "新学"}])
        res = KG.compute_compliance_rate(plan, _KG_CHAIN, mastery={"a": 80, "b": 80})
        self.assertTrue(res["is_compliant"])


# ═════════════════════════════════════════════════════════════════════════════
# 模块2：蕴含可学筛选
# ═════════════════════════════════════════════════════════════════════════════
class TestReadyToLearnUniform(unittest.TestCase):
    """统一阈值下的"唯一布尔规则"：全部前置 mastered 才就绪。"""

    def test_root_always_ready(self):
        self.assertTrue(A.is_ready_to_learn("a", {}, _KG_CHAIN))

    def test_blocked_by_any_unmastered(self):
        self.assertFalse(A.is_ready_to_learn("b", {"a": 10}, _KG_CHAIN))
        self.assertFalse(A.is_ready_to_learn("c", {"a": 80, "b": 10}, _KG_CHAIN))

    def test_ready_when_all_prereqs_mastered(self):
        # 统一阈值 60：a、b 都 >=60 → c 就绪
        self.assertTrue(A.is_ready_to_learn("c", {"a": 60, "b": 60}, _KG_CHAIN))

    def test_threshold_param_override(self):
        # 用更严格的显式阈值 80：b(a=70) 不就绪
        self.assertFalse(A.is_ready_to_learn("b", {"a": 70}, _KG_CHAIN, threshold=80))
        self.assertTrue(A.is_ready_to_learn("b", {"a": 90}, _KG_CHAIN, threshold=80))

    def test_unknown_node_not_ready(self):
        self.assertFalse(A.is_ready_to_learn("zzz", {}, _KG_CHAIN))


class TestAdaptiveThresholdOverride(unittest.TestCase):
    """难度自适应阈值（DIFFICULTY_THRESHOLDS）仅作可选覆盖，默认不启用。"""

    def test_difficulty_thresholds_mapping(self):
        self.assertEqual(A.DIFFICULTY_THRESHOLDS[1], 50)
        self.assertEqual(A.DIFFICULTY_THRESHOLDS[3], 60)
        self.assertEqual(A.DIFFICULTY_THRESHOLDS[5], 75)

    def test_threshold_for_returns_difficulty_based(self):
        # _KG_CHAIN: a=diff2 →55, c=diff4 →68, 未知→60
        self.assertEqual(A._threshold_for("a", _KG_CHAIN), 55)
        self.assertEqual(A._threshold_for("c", _KG_CHAIN), 68)
        self.assertEqual(A._threshold_for("unknown", _KG_CHAIN), 60)  # 缺省

    def test_adaptive_only_when_explicit(self):
        # 默认（不传 threshold）用统一 60；c 难度4 需要 60 即可（而非 75）
        self.assertTrue(A.is_ready_to_learn("c", {"a": 60, "b": 60}, _KG_CHAIN))
        # 显式传 _threshold_for 结果 → 用难度阈值
        th = A._threshold_for("c", _KG_CHAIN)
        self.assertFalse(A.is_ready_to_learn("c", {"a": 60, "b": 60}, _KG_CHAIN,
                                             threshold=th))


class TestValidatePlanPrereqs(unittest.TestCase):
    """validate_plan_prereqs：计划级前置违规扫描，与 compute_compliance_rate 口径一致。"""

    def _plan(self, tasks, level="完全没学"):
        return {"tasks": tasks, "_input": {"survey": {"current_level": level}}}

    def test_valid_plan(self):
        plan = self._plan([{"kp_ids": ["a"], "type": "新学"}])
        res = A.validate_plan_prereqs(plan, _KG_CHAIN)
        self.assertTrue(res["valid"])
        self.assertEqual(res["violations"], [])

    def test_invalid_plan_reports_violation(self):
        plan = self._plan([{"kp_ids": ["b"], "type": "新学"}])
        res = A.validate_plan_prereqs(plan, _KG_CHAIN)
        self.assertFalse(res["valid"])
        self.assertEqual(res["violations"][0]["kp_title"], "B")

    def test_uses_same_uniform_threshold_as_compliance(self):
        # 与 compute_compliance_rate 一样用 MASTERED_THRESHOLD(60)
        plan = self._plan([{"kp_ids": ["b"], "type": "新学"}])
        vp = A.validate_plan_prereqs(plan, _KG_CHAIN)
        cr = KG.compute_compliance_rate(plan, _KG_CHAIN)
        self.assertEqual(vp["valid"], cr["is_compliant"])

    def test_review_tasks_skipped(self):
        # 复习任务不应触发前置违规
        plan = self._plan([{"kp_ids": ["b"], "type": "复习"}])
        res = A.validate_plan_prereqs(plan, _KG_CHAIN)
        self.assertTrue(res["valid"])


# ═════════════════════════════════════════════════════════════════════════════
# 模块3：贝叶斯学情矫正
# ═════════════════════════════════════════════════════════════════════════════
class TestBayesianUpdate(unittest.TestCase):
    """Beta-Binomial 共轭后验：公开公式、零依赖、可复现。"""

    def test_no_data_returns_prior(self):
        r = A.bayesian_update_mastery(2, 9, 0, 0)
        self.assertAlmostEqual(r["mastery_prob"], 2 / 11, places=4)
        self.assertEqual(r["post_alpha"], 2)
        self.assertEqual(r["post_beta"], 9)
        self.assertFalse(r["is_mastered"])
        self.assertEqual(r["confidence"], 0.0)

    def test_conjugate_formula(self):
        # 先验(2,9) + 7/10 正确 → 后验(9,12)，均值 9/21
        r = A.bayesian_update_mastery(2, 9, 7, 10)
        self.assertEqual(r["post_alpha"], 9)
        self.assertEqual(r["post_beta"], 12)
        self.assertAlmostEqual(r["mastery_prob"], 9 / 21, places=4)
        self.assertAlmostEqual(r["posterior_mean"], r["mastery_prob"], places=6)

    def test_is_mastered_flag(self):
        # 后验均值 >= 0.5 才算掌握
        low = A.bayesian_update_mastery(2, 9, 5, 10)    # (7,14)→0.333
        high = A.bayesian_update_mastery(2, 5, 10, 10)  # (12,5)→0.706
        self.assertFalse(low["is_mastered"])
        self.assertTrue(high["is_mastered"])

    def test_confidence_grows_with_data(self):
        few = A.bayesian_update_mastery(2, 9, 2, 2)
        many = A.bayesian_update_mastery(2, 9, 10, 10)
        self.assertLess(few["confidence"], many["confidence"])

    def test_correct_count_clamped(self):
        # correct 超过 total 应被夹到 total；prior(2,9) + 10/10 → 后验(12,9)
        r = A.bayesian_update_mastery(2, 9, 15, 10)
        self.assertEqual(r["post_alpha"], 12)  # 2+10
        self.assertEqual(r["post_beta"], 9)    # 9+(10-10)=9
        self.assertAlmostEqual(r["mastery_prob"], 12 / 21, places=4)


class TestBayesianForKp(unittest.TestCase):
    """bayesian_update_for_kp：按难度选先验。"""

    def test_prior_by_difficulty_monotonic(self):
        # 难度越高先验越保守（均值越低），无数据时即体现
        easy = A.bayesian_update_for_kp(0, 0, difficulty=1)   # 先验(3,7)→0.30
        hard = A.bayesian_update_for_kp(0, 0, difficulty=5)   # 先验(2,10)→0.167
        self.assertGreater(easy["prior_mean"], hard["prior_mean"])

    def test_default_difficulty_is_3(self):
        r = A.bayesian_update_for_kp(5, 10)  # 不传难度 → 3 → BETA_PRIOR[3]=(2,8)
        self.assertEqual(r["post_alpha"], 2 + 5)
        self.assertEqual(r["post_beta"], 8 + 5)

    def test_returns_full_state(self):
        r = A.bayesian_update_for_kp(9, 10, difficulty=3)
        for k in ("mastery_prob", "post_alpha", "post_beta",
                  "is_mastered", "confidence", "prior_mean", "posterior_mean"):
            self.assertIn(k, r)


class TestPruneAndBatch(unittest.TestCase):
    """prune_impossible_nodes + batch_bayesian_update。"""

    def test_prune_below_threshold(self):
        probs = {"a": 0.5, "b": 0.2, "c": 0.1}
        retained, pruned = A.prune_impossible_nodes(probs, threshold=0.3)
        self.assertEqual(retained, {"a"})
        self.assertEqual(pruned, {"b", "c"})

    def test_prune_default_threshold(self):
        probs = {"x": 0.29, "y": 0.31}
        retained, pruned = A.prune_impossible_nodes(probs)  # 默认 0.30
        self.assertEqual(retained, {"y"})
        self.assertEqual(pruned, {"x"})

    def test_batch_update(self):
        results = {
            "kp1": {"correct": 9, "total": 10},
            "kp2": {"correct": 2, "total": 10},
        }
        diff = {"kp1": 1, "kp2": 5}
        out = A.batch_bayesian_update(results, diff)
        self.assertIn("kp1", out)
        self.assertIn("kp2", out)
        self.assertGreater(out["kp1"]["mastery_prob"], out["kp2"]["mastery_prob"])

    def test_mastery_prob_to_percentile(self):
        self.assertEqual(A.mastery_prob_to_percentile(0.0), 0)
        self.assertEqual(A.mastery_prob_to_percentile(0.65), 65)
        self.assertEqual(A.mastery_prob_to_percentile(1.0), 100)
        self.assertEqual(A.mastery_prob_to_percentile(2.0), 100)  # 上限夹断


class TestBayesianCalibration(unittest.TestCase):
    """校准验证（调参后期望行为，作为回归基线）。

    设计目标：难度相关先验(更保守) + 掌握阈值 0.5（"更可能已掌握"）。
    期望：
      - 任意难度 10/10 全对应判定为"已掌握"（修复此前保守先验导致全对不达标的问题）
      - 0 正确（无论题量）被判为"未掌握"且后验低于剔除阈值
      - 约 50% 正确为边界：中等难度 7/10 未达掌握、8/10 恰好掌握(=0.5)
    """

    def test_perfect_mastered_all_difficulties(self):
        for d in (1, 2, 3, 4, 5):
            r = A.bayesian_update_for_kp(10, 10, difficulty=d)
            self.assertTrue(r["is_mastered"], f"diff{d} 10/10 应判定已掌握")

    def test_zero_correct_is_unmastered_and_pruned(self):
        r = A.bayesian_update_for_kp(0, 10, difficulty=3)
        self.assertFalse(r["is_mastered"])
        self.assertLess(r["mastery_prob"], A.BAYESIAN_PRUNE_THRESHOLD)
        retained, pruned = A.prune_impossible_nodes({"k": r["mastery_prob"]})
        self.assertIn("k", pruned)

    def test_moderate_accuracy_borderline(self):
        # 中等难度 7/10 → 未掌握；8/10 → 恰好掌握(=0.5)
        low = A.bayesian_update_for_kp(7, 10, difficulty=3)
        high = A.bayesian_update_for_kp(8, 10, difficulty=3)
        self.assertFalse(low["is_mastered"])
        self.assertTrue(high["is_mastered"])


# ═════════════════════════════════════════════════════════════════════════════
# 集成测试：算法端到端
# ═════════════════════════════════════════════════════════════════════════════
class TestPlanIntegration(unittest.TestCase):
    """生成计划 → 三大模块协同，输出可校验。"""

    def setUp(self):
        os.environ.pop("LLM_API_KEY", None)
        self.kg = KG.normalize_knowledge_graph(load_default_graph())

    def _survey(self, **over):
        s = {"goal": "复习数电", "current_level": "完全没学",
             "teaching_style": "例子驱动", "session_minutes": 90,
             "period_days": 30}
        s.update(over)
        return s

    def test_generated_plan_compliance_100(self):
        # 传真实 understanding（明确高阶目标），真正测「真实计划」的合规率，
        # 防止回归到「基线低学情 → 合规率仅 11%」的指标语义缺陷。
        plan = generate_plan(
            self._survey(), knowledge_graph=self.kg,
            understanding={
                "summary": "", "target_kp_ids": ["de_comb_design"],
                "weak_kp_ids": [], "depth": 2, "source": "rule",
                "intensity": {"depth": 2}, "mismatch": False,
            })
        self.assertEqual(plan["notes"]["compliance_rate"], 100.0)
        self.assertEqual(plan["notes"]["compliance_violations"], 0)

    def test_generated_plan_valid_prereqs(self):
        plan = generate_plan(self._survey(), knowledge_graph=self.kg)
        res = A.validate_plan_prereqs(plan, self.kg)
        self.assertTrue(res["valid"], f"违规: {res['violations']}")

    def test_dag_healthy_in_default_graph(self):
        diag = KG.validate_dag(self.kg)
        self.assertTrue(diag["valid"], f"DAG 问题: {diag['errors']}")


class TestRearrangeBayesian(unittest.TestCase):
    """rearrange_plan 应触发模块3贝叶斯重排原因。"""

    def setUp(self):
        os.environ.pop("LLM_API_KEY", None)
        self.kg = KG.normalize_knowledge_graph(load_default_graph())

    def test_bayesian_reason_generated(self):
        plan = generate_plan(
            {"goal": "复习数电", "current_level": "听过课但不会做题",
             "teaching_style": "先讲概念再练习", "session_minutes": 90,
             "period_days": 30},
            knowledge_graph=self.kg,
        )
        # 找一个真实存在的 kp_id
        kp = self.kg["nodes"][-1]["kp_id"]
        fb = {"accuracy_by_kp": {kp: 40}}  # 40% 正确 → 贝叶斯判定未掌握
        new_plan = rearrange_plan(plan, feedback=fb, knowledge_graph=self.kg)
        reasons = new_plan.get("rearrange_reasons", [])
        self.assertTrue(any("贝叶斯" in r for r in reasons),
                        f"重排原因应含贝叶斯判定: {reasons}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
