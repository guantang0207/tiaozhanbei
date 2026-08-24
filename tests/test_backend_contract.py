"""后端「知识点返回要求.docx」格式的接入测试。

验证：算法能直接消费后端返回的真实 5 段式图谱（不返回规划字段），
经 normalize_knowledge_graph 推导补全后，generate_plan 离线（不调 LLM）也能正常出计划。
"""

import unittest

from packages.planning_algo import normalize_knowledge_graph, generate_plan, load_default_graph


# 直接取自「知识点返回要求.docx」的示例结构（函数极限 / 函数连续性）
BACKEND_GRAPH = {
    "chunks": [
        {"chunk_id": "c1", "page_start": 3, "page_end": 3,
         "content_type": "definition", "clean_text": "函数极限表示函数值的变化趋势。"},
        {"chunk_id": "c2", "page_start": 4, "page_end": 4,
         "content_type": "example", "clean_text": "根据图像判断函数极限是否存在。"},
        {"chunk_id": "c3", "page_start": 5, "page_end": 5,
         "content_type": "definition", "clean_text": "函数在某一点连续需要满足三个条件。"},
    ],
    "knowledge_points": [
        {"kp_id": "k1", "title": "函数极限", "source_chunk_ids": ["c1", "c2"]},
        {"kp_id": "k2", "title": "函数连续性", "source_chunk_ids": ["c3"]},
    ],
    "knowledge_point_chunks": [
        {"knowledge_point_id": "k1", "chunk_id": "c1"},
        {"knowledge_point_id": "k1", "chunk_id": "c2"},
        {"knowledge_point_id": "k2", "chunk_id": "c3"},
    ],
    "knowledge_edges": [
        {"source_kp_id": "k1", "target_kp_id": "k2", "relation_type": "prerequisite"},
    ],
    "question_blueprints": [
        {"kp_id": "k1", "source_chunk_ids": ["c1", "c2"], "question_type": "choice",
         "difficulty": 2, "target_ability": "concept_understanding",
         "must_cover": ["极限的含义"], "avoid": ["不要涉及导数"]},
    ],
}


class TestNormalizeBackendGraph(unittest.TestCase):
    """normalize 把后端 5 段式 → 算法内部格式（缺字段推导补全）。"""

    def setUp(self):
        self.g = normalize_knowledge_graph(BACKEND_GRAPH)

    def test_nodes_count(self):
        self.assertEqual(len(self.g["nodes"]), 2)

    def test_prereqs_derived_from_edges(self):
        by_id = {n["kp_id"]: n for n in self.g["nodes"]}
        # k2 的前置应是 k1（由 knowledge_edges 反推）
        self.assertEqual(by_id["k2"]["prereqs"], ["k1"])
        self.assertEqual(by_id["k1"]["prereqs"], [])

    def test_difficulty_from_blueprint(self):
        by_id = {n["kp_id"]: n for n in self.g["nodes"]}
        self.assertEqual(by_id["k1"]["difficulty"], 2)

    def test_study_min_and_q_count_derived(self):
        by_id = {n["kp_id"]: n for n in self.g["nodes"]}
        # difficulty=2 → study_min=20+2*15=50, q_count=3+2*2=7
        self.assertEqual(by_id["k1"]["study_min"], 50)
        self.assertEqual(by_id["k1"]["q_count"], 7)

    def test_cognitive_from_target_ability(self):
        by_id = {n["kp_id"]: n for n in self.g["nodes"]}
        self.assertEqual(by_id["k1"]["cognitive"], "理解")

    def test_desc_includes_must_cover(self):
        by_id = {n["kp_id"]: n for n in self.g["nodes"]}
        self.assertIn("极限的含义", by_id["k1"]["desc"])

    def test_edges_passthrough(self):
        self.assertEqual(len(self.g["edges"]), 1)
        self.assertEqual(self.g["edges"][0]["relation_type"], "prerequisite")

    def test_chunks_and_blueprints_passthrough(self):
        self.assertEqual(len(self.g["chunks"]), 3)
        self.assertEqual(len(self.g["question_blueprints"]), 1)

    def test_course_default_empty(self):
        # 后端示例未带 course → 默认空串（算法仍能正常用图谱，学科匹配靠后端传 course）
        self.assertEqual(self.g.get("course", ""), "")

    def test_idempotent_on_rich_format(self):
        rich = load_default_graph()
        out = normalize_knowledge_graph(rich)
        # 富格式原字段不丢失
        self.assertGreater(len(out["nodes"]), 0)
        self.assertTrue(all("study_min" in n for n in out["nodes"]))


class TestGeneratePlanWithBackendGraph(unittest.TestCase):
    """后端格式图谱直接传入 generate_plan（离线、不调 LLM）应正常出计划。"""

    def test_offline_plan_from_backend_graph(self):
        survey = {
            "goal": "学完函数极限和函数连续性",
            "current_level": "完全没学",
            "teaching_style": "先讲概念再练习",
            "session_minutes": 60,
            "period_days": 7,
        }
        understanding = {
            "target_kp_ids": ["k1", "k2"],
            "weak_kp_ids": [],
            "intensity": {"depth": 2},
            "style_notes": "",
            "summary": "函数极限与连续性基础",
            "source": "test",
        }
        plan = generate_plan(
            survey,
            knowledge_graph=BACKEND_GRAPH,  # 直接传后端原始格式
            understanding=understanding,
        )
        self.assertNotEqual(plan["quality_status"], "mismatch")
        self.assertTrue(len(plan["tasks"]) > 0)
        # 所有任务引用的 kp_id 必须真实存在于后端图谱
        valid = {"k1", "k2"}
        for t in plan["tasks"]:
            for kp in t["kp_ids"]:
                self.assertIn(kp, valid)
        # 前置约束：k2 的任意学习/练习任务不得排在 k1 之前
        day_of = {t["kp_ids"][0]: t["day"] for t in plan["tasks"]
                  if t["type"] != "复习"}
        self.assertLessEqual(day_of["k1"], day_of["k2"])

    def test_raw_backend_format_no_keyerror(self):
        # 不传 understanding → 走规则兜底；后端格式不应触发 study_min/q_count KeyError
        survey = {
            "goal": "函数极限 函数连续性",
            "current_level": "完全没学",
            "session_minutes": 60,
            "period_days": 7,
        }
        plan = generate_plan(survey, knowledge_graph=BACKEND_GRAPH)
        self.assertTrue(len(plan["tasks"]) > 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
