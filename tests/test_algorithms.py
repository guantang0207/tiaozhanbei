"""经典算法原语单元测试（对齐《练习规划算法调研报告》）。

验证 packages.planning_algo/algorithms.py 中落地的经典算法：
  - ALEKS KST 就绪可学        (启示3)
  - 遗忘曲线 / FSRS 间隔      (启示2/6)
  - FSRS 稳定性更新           (启示6)
  - IRT 难度加权              (启示1)
  - 背包贪心时间分配          (启示5)

纯标准库，运行：python -m unittest tests.test_algorithms -v
"""

import math
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from packages.planning_algo import algorithms as A
from packages.planning_algo.understand import _match_in_text  # 顺带验证中文边界匹配仍在

# 一个最小知识图谱（带前置关系 DAG），用于就绪可学测试
_KG = {
    "course": "测试课",
    "nodes": [
        {"kp_id": "a", "title": "A", "prereqs": [], "difficulty": 2},
        {"kp_id": "b", "title": "B", "prereqs": ["a"], "difficulty": 3},
        {"kp_id": "c", "title": "C", "prereqs": ["b"], "difficulty": 4},
    ],
}


class TestKSTReadiness(unittest.TestCase):
    """启示3：ALEKS 就绪可学 —— 只有前置全部掌握才就绪。"""

    def test_root_always_ready(self):
        self.assertTrue(A.is_ready_to_learn("a", {}, _KG))

    def test_blocked_by_unmastered_prereq(self):
        # b 的前置 a 未掌握(0) → 不就绪
        self.assertFalse(A.is_ready_to_learn("b", {"a": 10}, _KG))
        # c 的前置链 a→b 未掌握 → 不就绪
        self.assertFalse(A.is_ready_to_learn("c", {"a": 80, "b": 10}, _KG))

    def test_ready_when_prereqs_mastered(self):
        # 阈值 60：a、b 都 >=60 → c 就绪
        self.assertTrue(A.is_ready_to_learn("c", {"a": 60, "b": 60}, _KG))

    def test_unknown_node_not_ready(self):
        self.assertFalse(A.is_ready_to_learn("zzz", {}, _KG))


class TestForgettingCurveFSRS(unittest.TestCase):
    """启示2/6：遗忘曲线 R=exp(-t/S) 与 FSRS 目标保留率间隔。"""

    def test_recall_at_zero_is_one(self):
        self.assertAlmostEqual(A.recall_probability(0, 7), 1.0)

    def test_recall_monotonic_decreasing(self):
        r1 = A.recall_probability(2, 7)
        r2 = A.recall_probability(10, 7)
        self.assertGreater(r1, r2)
        self.assertGreater(r2, 0)

    def test_recall_formula(self):
        # R = exp(-t/S)
        self.assertAlmostEqual(A.recall_probability(7, 7), math.exp(-1), places=6)

    def test_interval_formula(self):
        # t = -S * ln(r*)
        S, r = 7.0, 0.85
        self.assertAlmostEqual(A.next_review_interval(S, r), -S * math.log(r), places=6)

    def test_interval_increases_with_stability(self):
        self.assertLess(
            A.next_review_interval(3, 0.85),
            A.next_review_interval(10, 0.85),
        )

    def test_higher_retention_shorter_interval(self):
        self.assertLess(
            A.next_review_interval(7, 0.95),
            A.next_review_interval(7, 0.80),
        )

    def test_clamped_target_retention(self):
        # 非法保留率应回退到 0.85
        self.assertAlmostEqual(A.next_review_interval(7, 1.5), -7 * math.log(0.85), places=6)


class TestFSRSStabilityUpdate(unittest.TestCase):
    """启示6：FSRS 复习后稳定性更新。"""

    def test_success_increases_stability(self):
        s = A.update_stability(5.0, 3, success=True)
        self.assertGreater(s, 5.0)

    def test_failure_decreases_stability(self):
        s = A.update_stability(5.0, 3, success=False)
        self.assertLess(s, 5.0)

    def test_harder_difficulty_smaller_gain(self):
        gain_easy = A.update_stability(5.0, 1, success=True) - 5.0
        gain_hard = A.update_stability(5.0, 5, success=True) - 5.0
        self.assertGreater(gain_easy, gain_hard)

    def test_never_zero(self):
        self.assertGreater(A.update_stability(0, 5, success=False), 0)


class TestIRTWeight(unittest.TestCase):
    """启示1：松鼠AI IRT 难度(b)加权。"""

    def test_min_difficulty_weight(self):
        self.assertAlmostEqual(A.irt_difficulty_weight(1), 0.85, places=3)

    def test_max_difficulty_weight(self):
        self.assertAlmostEqual(A.irt_difficulty_weight(5), 1.5, places=3)

    def test_monotonic(self):
        self.assertLess(A.irt_difficulty_weight(2), A.irt_difficulty_weight(4))

    def test_clamped(self):
        self.assertEqual(A.irt_difficulty_weight(99), A.irt_difficulty_weight(5))

    def test_default_when_none(self):
        self.assertGreater(A.irt_difficulty_weight(None), 0)


class TestInitialStability(unittest.TestCase):
    """启示2：难度越高初始稳定性越低（忘得越快）。"""

    def test_easy_high_stability(self):
        self.assertAlmostEqual(A.initial_stability(1), 10.0, places=2)

    def test_hard_low_stability(self):
        self.assertAlmostEqual(A.initial_stability(5), 1.0, places=2)

    def test_hard_loses_faster(self):
        self.assertLess(A.initial_stability(5), A.initial_stability(1))


class TestGreedyAllocate(unittest.TestCase):
    """启示5：背包贪心每日时间分配。"""

    def _units(self, ests, prio=1):
        return [{"name": f"u{i}", "estMinutes": e, "priority": prio}
                for i, e in enumerate(ests)]

    def test_single_day_fits(self):
        units = self._units([30, 40, 20])
        tasks = A.greedy_daily_allocate(units, daily_minutes=100)
        days = {t["day"] for t in tasks}
        self.assertEqual(days, {1})
        self.assertEqual(len(tasks), 3)

    def test_split_across_days(self):
        units = self._units([60, 60, 60])
        tasks = A.greedy_daily_allocate(units, daily_minutes=100, tolerance=1.0)
        self.assertIn(2, {t["day"] for t in tasks})

    def test_priority_order_first(self):
        units = [
            {"name": "low", "estMinutes": 20, "priority": 9},
            {"name": "high", "estMinutes": 20, "priority": 1},
        ]
        tasks = A.greedy_daily_allocate(units, daily_minutes=100)
        # high 优先级应在前面（seq 更小）
        seq = {t["name"]: t["_seq"] for t in tasks}
        self.assertLess(seq["high"], seq["low"])

    def test_overbudget_unit_forced(self):
        # 单单元超预算也应被放入（避免死循环）
        units = self._units([200])
        tasks = A.greedy_daily_allocate(units, daily_minutes=60, tolerance=1.0)
        self.assertEqual(len(tasks), 1)


class TestFindReviewSlot(unittest.TestCase):
    """启示2/6：复习落点需满足预算 + 同知识点不同日。"""

    def test_finds_preferred_when_free(self):
        day_load = {1: 30}
        placed = set()
        d = A.find_review_slot(2, 10, 60, 1.25, day_load, placed, "kp", 20)
        self.assertEqual(d, 2)

    def test_advances_when_over_budget(self):
        day_load = {2: 70}  # 加 20 超 75 容差(60*1.25) → 顺延
        placed = set()
        d = A.find_review_slot(2, 10, 60, 1.25, day_load, placed, "kp", 20)
        self.assertNotEqual(d, 2)
        self.assertGreater(d, 2)

    def test_avoids_same_kp_same_day(self):
        day_load = {2: 0}
        placed = {("kp", 2)}
        d = A.find_review_slot(2, 10, 60, 1.25, day_load, placed, "kp", 20)
        self.assertNotEqual(d, 2)

    def test_returns_none_when_no_slot(self):
        day_load = {i: 70 for i in range(1, 11)}
        placed = set()
        d = A.find_review_slot(2, 5, 60, 1.25, day_load, placed, "kp", 20)
        self.assertIsNone(d)


class TestChineseBoundary(unittest.TestCase):
    """回归：中文边界匹配仍正确（不依赖算法模块改动）。"""

    def test_no_false_positive(self):
        self.assertFalse(_match_in_text("排序", "图的最短路径和拓扑排序总记混"))

    def test_positive(self):
        self.assertTrue(_match_in_text("排序", "排序算法搞不懂"))


if __name__ == "__main__":
    unittest.main()
