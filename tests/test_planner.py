"""练习规划算法单元测试。

无需任何第三方依赖，使用 Python 标准库 unittest 运行。
重点验证：无 LLM key 时规则兜底可用、输出字段对齐 PRD、
目标覆盖、每日不超时、前置缺口自动补齐、重排原因生成。

运行：
    cd exercise-planning
    python -m unittest tests.test_planner -v
或：
    python tests/test_planner.py
"""

import os
import sys
import unittest

# 让 tests 能导入 packages.planning_algo 包
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from packages.planning_algo import (
    generate_plan, rearrange_plan, understand_goal, load_default_graph,
    plan_from_free_text, adjust_plan_by_progress,
)
from packages.planning_algo.understand import _match_in_text

# 确保测试在无大模型 key 的环境下运行（验证规则兜底）
os.environ.pop("LLM_API_KEY", None)


def _base_survey(**over):
    s = {
        "goal": "两周复习数电，理解电路设计",
        "current_level": "完全没学",
        "weak_points_text": "时序电路分析总搞混",
        "teaching_style": "例子驱动",
        "session_minutes": 90,
        "period_days": 14,
    }
    s.update(over)
    return s


class TestPlanning(unittest.TestCase):

    def setUp(self):
        os.environ.pop("LLM_API_KEY", None)
        self.kg = load_default_graph()

    def test_rule_fallback_no_key(self):
        u = understand_goal(_base_survey(), knowledge_graph=self.kg)
        self.assertEqual(u["source"], "rule")
        self.assertGreater(len(u["target_kp_ids"]), 0)

    def test_practice_plan_fields(self):
        plan = generate_plan(_base_survey(), knowledge_graph=self.kg)
        for f in ["plan_id", "user_id", "goal", "period", "daily_minutes",
                  "status", "quality_status", "tasks", "notes", "summary_text",
                  "coverage", "target_proficiency", "input_sources"]:
            self.assertIn(f, plan)
        self.assertGreater(len(plan["tasks"]), 0)
        t = plan["tasks"][0]
        # 新模型（需求1）：不再有 question_count / estimated_minutes，
        # 取而代之的是「目标熟练度 / 当前熟练度」。
        for f in ["task_id", "plan_id", "day", "kp_ids", "type", "action",
                  "target_proficiency", "current_proficiency",
                  "completion_criteria", "jump_target", "status"]:
            self.assertIn(f, t)
        self.assertNotIn("question_count", t)
        self.assertNotIn("estimated_minutes", t)
        self.assertIsNone(plan["daily_minutes"])  # 需求1：不再规划学习时长
        # plan_id 已回填到每个 task
        self.assertTrue(all(t["plan_id"] == plan["plan_id"] for t in plan["tasks"]))

    def test_target_coverage(self):
        plan = generate_plan(
            _base_survey(current_level="完全没学", period_days=30, session_minutes=120),
            knowledge_graph=self.kg,
        )
        target = set(plan["understanding"]["target_kp_ids"])
        covered = {t["kp_ids"][0] for t in plan["tasks"]}
        if plan["quality_status"] != "overload":
            for tid in target:
                self.assertIn(tid, covered, f"目标知识点 {tid} 未被覆盖")

    def test_prereq_remediation(self):
        # 目标只在综合电路设计（完全没学）→ 应自动补齐大量前置
        plan = generate_plan(
            _base_survey(goal="学会综合电路设计", period_days=30, session_minutes=90),
            knowledge_graph=self.kg,
        )
        types = [t["type"] for t in plan["tasks"]]
        self.assertIn("前置补齐", types)

    def test_prereq_day_order_enforced(self):
        """前置缺口回归（修复前会失败）：所做题目不可包含未学到的知识。
        断言——每个非复习任务的知识点，其全部前置在计划内的排期日期
        必须 ≤ 该任务自身的日期（依赖点永远排在其全部前置之后）。
        覆盖三种场景：仅学深层节点(前置多为 remediation)、泛目标全量、另一深层节点。"""
        kg = self.kg
        idx = {n["kp_id"]: n for n in kg["nodes"]}
        scenarios = [
            _base_survey(goal="学会综合电路设计", period_days=30, session_minutes=90),
            _base_survey(goal="学完数字电子技术基础", period_days=30, session_minutes=120),
            _base_survey(goal="学会时序逻辑电路设计", period_days=20, session_minutes=60),
        ]
        for sv in scenarios:
            plan = generate_plan(sv, knowledge_graph=kg)
            # 每个知识点的最早日（仅非复习任务计入）
            kp_day = {}
            for t in plan["tasks"]:
                if t["type"] == "复习":
                    continue
                kp = (t["kp_ids"] or [None])[0]
                if kp is None:
                    continue
                d = t["day"]
                kp_day[kp] = min(kp_day.get(kp, d), d)
            # 逐任务校验：前置 day ≤ 自身 day
            for t in plan["tasks"]:
                if t["type"] == "复习":
                    continue
                kp = (t["kp_ids"] or [None])[0]
                if kp is None or kp not in idx:
                    continue
                d = t["day"]
                for p in idx[kp].get("prereqs", []):
                    if p in kp_day:
                        self.assertLessEqual(
                            kp_day[p], d,
                            f"[{sv.get('goal')}] 前置『{p}』(day={kp_day[p]}) "
                            f"晚于依赖点『{kp}』(day={d})，违反前置约束",
                        )

    def test_no_time_fields_in_tasks(self):
        """需求1：新模型不再规划题量与学习时长。

        plan.daily_minutes 应为 None；task 不应包含 question_count /
        estimated_minutes，而应包含 target_proficiency / current_proficiency。
        """
        plan = generate_plan(
            _base_survey(current_level="会基础门电路和卡诺图等",
                         teaching_style="边做边讲",
                         session_minutes=60, period_days=14),
            knowledge_graph=self.kg,
        )
        self.assertIsNone(plan["daily_minutes"])
        for t in plan["tasks"]:
            self.assertNotIn("question_count", t)
            self.assertNotIn("estimated_minutes", t)
            self.assertIn("target_proficiency", t)
            self.assertIn("current_proficiency", t)

    def test_rearrange_reasons(self):
        plan = generate_plan(
            _base_survey(period_days=30, session_minutes=90), knowledge_graph=self.kg,
        )
        fb = {
            "accuracy_by_kp": {"de_comb_design": 50},
            "actual_minutes_by_day": {"1": 200},
        }
        new_plan = rearrange_plan(plan, feedback=fb, knowledge_graph=self.kg)
        self.assertTrue(new_plan.get("is_rearranged"))
        reasons = new_plan.get("rearrange_reasons", [])
        self.assertGreaterEqual(len(reasons), 1)
        # 低正确率知识点应出现在重排原因中（命中别名或标题）
        hit = any(("de_comb_design" in r) or ("组合逻辑电路设计" in r) for r in reasons)
        self.assertTrue(hit, f"重排原因未提及低正确率知识点: {reasons}")

    def test_pass_understanding_skips_llm(self):
        # 后端已用 LLM 解析好 understanding，传入后不应再触发解析
        understanding = {
            "target_kp_ids": ["de_ff", "de_seq"],
            "weak_kp_ids": ["de_seq"],
            "intensity": {"depth": 2},
            "style_notes": "后端预解析",
            "summary": "后端理解结果",
            "source": "llm",
        }
        plan = generate_plan(
            _base_survey(), knowledge_graph=self.kg, understanding=understanding,
        )
        self.assertEqual(plan["source"], "llm")
        self.assertEqual(set(plan["understanding"]["target_kp_ids"]),
                         {"de_ff", "de_seq"})

    def test_dynamic_any_subject(self):
        """算法学科无关：喂一份『数据结构』图谱，应能正常规划（不依赖数电）。"""
        ds_kg = {
            "course": "数据结构",
            "nodes": [
                {"kp_id": "ds_basic", "title": "线性表与复杂度",
                 "aliases": ["线性表", "复杂度"], "prereqs": [], "difficulty": 2,
                 "study_min": 40, "q_count": 8, "cognitive": "理解", "desc": "顺序表链表。"},
                {"kp_id": "ds_tree", "title": "树与二叉树",
                 "aliases": ["树", "二叉树", "遍历"], "prereqs": ["ds_basic"], "difficulty": 4,
                 "study_min": 60, "q_count": 12, "cognitive": "应用", "desc": "二叉树遍历。"},
                {"kp_id": "ds_graph", "title": "图",
                 "aliases": ["图", "最短路径", "拓扑排序"], "prereqs": ["ds_tree"], "difficulty": 4,
                 "study_min": 55, "q_count": 10, "cognitive": "分析", "desc": "图的遍历。"},
            ],
        }
        plan = generate_plan(
            _base_survey(goal="搞懂图和二叉树", weak_points_text="图的最短路径和拓扑排序总记混",
                         period_days=21, session_minutes=60),
            knowledge_graph=ds_kg,
        )
        self.assertGreater(len(plan["tasks"]), 0)
        # 目标应锁定在图/二叉树，而非数电节点
        covered = {t["kp_ids"][0] for t in plan["tasks"]}
        self.assertIn("ds_graph", covered)
        self.assertNotIn("de_ff", covered)  # 绝不能出现数电知识点

    def test_boundary_matcher_no_false_positive(self):
        """中文边界匹配：『拓扑排序』里的『排序』不应误判为排序算法别名。"""
        # “排序” 是 ds_sort 的别名；“拓扑排序” 出现在用户文本中
        self.assertTrue(_match_in_text("拓扑排序", "图的最短路径和拓扑排序总记混"))
        self.assertFalse(_match_in_text("排序", "图的最短路径和拓扑排序总记混"))
        # 用户直说“排序算法”时，应正常命中
        self.assertTrue(_match_in_text("排序", "排序算法搞不懂"))

    def test_no_duplicate_review_same_day(self):
        """回归测试：同一知识点不应在同一天出现多条复习任务。

        修复前，因复习顺延只检查『当日总时长』未限制『同知识点同日唯一』，
        两条小复习会挤进同一天（如 de_gate day13 x2）。
        """
        from collections import Counter
        kg = load_default_graph()
        plan = generate_plan(_base_survey(period_days=30), knowledge_graph=kg)
        cnt = Counter((t["kp_ids"][0], t["day"], t["type"]) for t in plan["tasks"])
        dups = {k: v for k, v in cnt.items() if v > 1}
        self.assertEqual(dups, {}, f"存在同(知识点,天,类型)重复任务: {dups}")


class TestDynamicFollowups(unittest.TestCase):
    """动态问卷：问题应由 LLM 针对目标定制，且规则兜底不写死学科词。"""

    def test_rule_followups_no_hardcoded_subject(self):
        from packages.planning_algo.understand import _rule_followups
        q = _rule_followups("复习计算机网络")
        dims = {x["dimension"] for x in q["questions"]}
        self.assertEqual(dims, {"level", "weak", "expectation", "style", "time_minutes", "period_days"})
        joined = " ".join(x["text"] for x in q["questions"])
        # 规则兜底不应出现数电专属词
        self.assertNotIn("门电路", joined)
        self.assertNotIn("卡诺图", joined)
        # expectation 应为开放填空、且有引导示例（不出选项）
        exp = [x for x in q["questions"] if x["dimension"] == "expectation"][0]
        self.assertEqual(exp["type"], "open")
        self.assertIn("90", exp["text"])  # 引导示例提到『考到 90 分』

    def test_ask_followups_parses_llm_json(self):
        from packages.planning_algo import understand as U
        fake = ('{"subject":"计算机网络","questions":['
                '{"id":"q1","dimension":"level","text":"你对 TCP/IP 熟悉吗","type":"single",'
                '"options":["完全没学","听过课但不会做题","掌握基础概念","比较熟练想冲高分"]},'
                '{"id":"q2","dimension":"weak","text":"路由协议和子网划分你怕哪块","type":"open"},'
                '{"id":"q3","dimension":"expectation","text":"你的期望是什么","type":"open"},'
                '{"id":"q4","dimension":"style","text":"喜欢怎么学","type":"single",'
                '"options":["例子驱动","题目驱动","先讲概念再练习","边做边讲"]},'
                '{"id":"q5","dimension":"time_minutes","text":"每天几分钟","type":"open"},'
                '{"id":"q6","dimension":"period_days","text":"几天完成","type":"open"}]}')
        U._call_llm = lambda prompt, cfg, *a, **k: fake  # mock 智谱返回
        res = U.ask_followups("复习计算机网络",
                              knowledge_graph=load_default_graph(),
                              llm_config={"api_key": "x"})
        self.assertEqual(res["source"], "llm")
        self.assertEqual(res["subject"], "计算机网络")
        dims = [q["dimension"] for q in res["questions"]]
        self.assertIn("expectation", dims)  # 必须包含期望维度
        self.assertEqual(len(res["questions"]), 6)
        self.assertIn("TCP/IP", res["questions"][0]["text"])

    def test_parse_goal_hints(self):
        """目标文本里的周期/时长应被解析出来。"""
        from packages.planning_algo.understand import _parse_goal_hints
        self.assertEqual(_parse_goal_hints("两周内学完高数"), {"period_days": 14})
        self.assertEqual(_parse_goal_hints("一周学完计网"), {"period_days": 7})
        self.assertEqual(_parse_goal_hints("一个月复习数据结构"), {"period_days": 30})
        self.assertEqual(_parse_goal_hints("半个月冲刺马原"), {"period_days": 15})
        self.assertEqual(_parse_goal_hints("7天速成"), {"period_days": 7})
        # 不应把「90分」误判为时长/周期，但应识别为目标分
        self.assertEqual(_parse_goal_hints("学到90分"), {"target_score": 90})
        self.assertEqual(_parse_goal_hints("刷100道题"), {})
        # 每次时长 + 周期同时给出
        r = _parse_goal_hints("每天2小时复习高数，两周内学完")
        self.assertEqual(r, {"period_days": 14, "session_minutes": 120})

    def test_followups_drop_period_when_given_in_goal(self):
        """目标已含周期 → 问卷不再重复问『几天内完成』，且 resolved 透出天数。"""
        from packages.planning_algo.understand import ask_followups
        # 无 key → 走规则兜底（原本 6 问），但周期已在目标里给出应被移除
        res = ask_followups("两周内学完高数", llm_config={})
        dims = [q["dimension"] for q in res["questions"]]
        self.assertNotIn("period_days", dims)  # 不再重复问周期
        self.assertEqual(res["resolved"].get("period_days"), 14)
        # 目标没给周期时，period_days 问题应保留
        res2 = ask_followups("复习高数，理解核心概念", llm_config={})
        dims2 = [q["dimension"] for q in res2["questions"]]
        self.assertIn("period_days", dims2)
        self.assertEqual(res2["resolved"], {})

    def test_qa_feeds_understanding(self):
        """动态问卷答案应被理解层消费（weak 命中知识点）。"""
        survey = {
            "goal": "复习数电，理解电路设计",
            "current_level": "听过课但不会做题",
            "weak_points_text": "",  # 故意留空，证明 qa 也有效
            "teaching_style": "例子驱动",
            "session_minutes": 90,
            "period_days": 30,
            "qa": [{"dimension": "weak",
                    "question": "时序逻辑里你怕什么",
                    "answer": "触发器时序分析总搞混"}],
        }
        plan = generate_plan(survey, knowledge_graph=load_default_graph())
        weak = plan["understanding"]["weak_kp_ids"]
        self.assertTrue(weak, "动态问卷的 weak 回答应被识别为薄弱点")

    def test_mismatch_goal_returns_error_not_garbage(self):
        """不匹配目标（算法设计 vs 数电图谱）应返回错误计划，而非生成垃圾任务。"""
        survey = {
            "goal": "一周学完算法设计与分析",
            "current_level": "听过课但不会做题",
            "weak_points_text": "",
            "teaching_style": "例子驱动",
            "session_minutes": 90,
            "period_days": 7,
        }
        # 传入一个标记为 mismatch 的 understanding（模拟 LLM 判定不匹配）
        fake_understanding = {
            "source": "llm",
            "subject": "算法设计与分析",
            "mismatch": True,
            "target_kp_ids": [],
            "weak_kp_ids": [],
            "intensity": {"depth": 2},
            "summary": "目标是算法，但图谱是数电",
            "style_notes": "",
        }
        plan = generate_plan(
            survey,
            knowledge_graph=load_default_graph(),
            understanding=fake_understanding,
        )
        # 必须返回 error 状态，不能有任务
        self.assertEqual(plan["quality_status"], "mismatch")
        self.assertEqual(plan["tasks"], [])
        self.assertIn("无法生成", plan["summary_text"])
        self.assertTrue(plan["understanding"]["mismatch"])


class TestFreeTextBox(unittest.TestCase):
    """单文本框入口 plan_from_free_text 的行为测试（无 key 走规则兜底）。"""

    def test_free_text_rule_parses_period_and_time(self):
        """无大模型时，也能从自由文本解析出周期/时长并直接出计划。"""
        os.environ.pop("LLM_API_KEY", None)
        r = plan_from_free_text(
            "两周内学完数电，完全没基础，最怕卡诺图，考到90分，每天2小时",
            knowledge_graph=load_default_graph(),
        )
        self.assertEqual(r["status"], "ok")
        s = r["survey"]
        self.assertEqual(s["period_days"], 14)        # “两周内” → 14 天
        self.assertEqual(s["session_minutes"], 120)   # “每天2小时” → 120 分钟
        self.assertIn("卡诺图", s["weak_points_text"])
        self.assertIn("90", s["expectation_text"])
        self.assertTrue(r["plan"]["tasks"], "应产出练习任务")

    def test_free_text_vague_input_needs_clarification(self):
        """目标说不清时才澄清，且澄清问题同页返回（不跳页）。"""
        os.environ.pop("LLM_API_KEY", None)
        r = plan_from_free_text("随便看看", knowledge_graph=load_default_graph())
        self.assertEqual(r["status"], "need_clarification")
        self.assertEqual(r["missing"], ["goal"])
        self.assertTrue(r["questions"], "应返回澄清问题")
        dims = {q["dimension"] for q in r["questions"]}
        self.assertTrue(dims & {"level", "weak", "expectation", "period_days"})

    def test_free_text_llm_extract_then_plan(self):
        """有 key 时：大模型解析字段 + 识别学科，再出计划（mock LLM 与 generate_plan）。"""
        fake_json = (
            '{"subject":"高等数学","goal":"学高数考到90分","current_level":"完全没学",'
            '"weak_points_text":"积分","expectation_text":"考到90分",'
            '"teaching_style":"先讲概念再练习","session_minutes":null,'
            '"period_days":null,"summary":"学生零基础冲高数90分"}'
        )
        import unittest.mock as mock
        with mock.patch("packages.planning_algo.understand._call_llm", return_value=fake_json), \
             mock.patch("packages.planning_algo.planner.generate_plan",
                        lambda survey, **kwargs:
                            {"plan_id": "p_test", "status": "active", "tasks": [{"day": 1}],
                             "quality_status": "passed", "summary_text": "ok"}):
            r = plan_from_free_text("我想学高数考到90分", llm_config={"api_key": "x"})
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["subject"], "高等数学")
        self.assertEqual(r["survey"]["current_level"], "完全没学")
        self.assertEqual(r["survey"]["weak_points_text"], "积分")
        self.assertEqual(r["plan"]["plan_id"], "p_test")

    def test_no_fabricate_missing_fields(self):
        """用户没提的字段，算法不能编造默认值（如 level/style/minutes）。

        复现场景：用户输入『一个月学会大学物理，希望能考上九十分』，
        只提了目标+期望+周期，但 current_level / teaching_style / session_minutes
        必须为空（不能编成『听过课但不会做题』/『先讲概念再练习』/ 90）。
        """
        from packages.planning_algo.understand import (
            _extract_survey_from_text, _DEFAULT_SURVEY,
        )
        import packages.planning_algo.understand as U
        # 先确认 _DEFAULT_SURVEY 本身不包含编造值
        self.assertEqual(_DEFAULT_SURVEY["current_level"], "",
                         "_DEFAULT_SURVEY.current_level 不应为编造值")
        self.assertEqual(_DEFAULT_SURVEY["teaching_style"], "",
                         "_DEFAULT_SURVEY.teaching_style 不应为编造值")
        self.assertIsNone(_DEFAULT_SURVEY["session_minutes"],
                          "_DEFAULT_SURVEY.session_minutes 不应为编造值")

        # Mock LLM：用户只说了目标、期望、周期 → 其他字段返回 null
        fake_llm_json = (
            '{"subject":"大学物理",'
            '"goal":"一个月学会大学物理",'
            '"current_level":null,'
            '"weak_points_text":"",'
            '"expectation_text":"希望能考上九十分",'
            '"teaching_style":null,'
            '"session_minutes":null,'
            '"period_days":30,'
            '"summary":"用户想用30天学完大物，目标高分"}'
        )
        U._call_llm = lambda prompt, cfg, *a, **k: fake_llm_json

        survey, subject = _extract_survey_from_text(
            "一个月学会大学物理，希望能考上九十分",
            kg=load_default_graph(),
            llm_config={"api_key": "fake_key_for_test"},
        )
        # 核心断言：没提的字段必须是空的/null，不能有编造值
        self.assertEqual(survey["current_level"], "",
                         "用户未提水平，current_level 应为空字符串")
        self.assertEqual(survey["teaching_style"], "",
                         "用户未提风格，teaching_style 应为空字符串")
        self.assertIsNone(survey["session_minutes"],
                          "用户未提时长，session_minutes 应为 None")
        # 用户明确说过的字段必须保留
        self.assertEqual(survey["expectation_text"], "希望能考上九十分")
        self.assertEqual(survey["period_days"], 30)
        self.assertEqual(subject, "大学物理")

    def test_fallback_graph_on_mismatch(self):
        """图谱不匹配时（如目标是 Java 但图谱是数电），应自动生成临时图谱并出计划。"""
        import packages.planning_algo.understand as U

        # Mock LLM：解析阶段返回正常 + 识别学科为 Java
        extract_json = (
            '{"subject":"Java编程",'
            '"goal":"20天学完Java",'
            '"current_level":null,'
            '"weak_points_text":"",'
            '"expectation_text":"",'
            '"teaching_style":null,'
            '"session_minutes":null,'
            '"period_days":20,'
            '"summary":"用户想用20天学完Java"}'
        )
        # 临时图谱阶段返回 Java 知识点
        graph_json = (
            '{"course":"Java编程",'
            '"nodes":['
            '{"kp_id":"java_syntax","title":"Java基础语法","aliases":["语法","变量"],'
            '"prereqs":[],"difficulty":1,"study_min":40,"q_count":8,'
            '"cognitive":"记忆","desc":"Java基本语法"},'
            '{"kp_id":"java_oop","title":"面向对象编程","aliases":["OOP","类","对象"],'
            '"prereqs":["java_syntax"],"difficulty":2,"study_min":60,"q_count":10,'
            '"cognitive":"理解","desc":"类与对象"},'
            '{"kp_id":"java_collection","title":"集合框架","aliases":["List","Map","集合"],'
            '"prereqs":["java_oop"],"difficulty":2,"study_min":50,"q_count":8,'
            '"cognitive":"应用","desc":"集合使用"}]}'
        )

        understand_valid_json = (
            '{"target_kp_ids":["java_syntax","java_oop","java_collection"],'
            '"weak_kp_ids":[],'
            '"intensity":{"depth":2},"style_notes":"例子驱动",'
            '"summary":"20天学完Java，基础到进阶","source":"llm"}'
        )

        # 按 prompt 内容分支（与新的额外 LLM 调用顺序无关）：
        #   1) 字段提取 → extract_json
        #   2) 课程匹配判定（Java ≠ 数字电子技术基础 → 不匹配）→ "不匹配"
        #   3) 临时图谱生成 → graph_json
        #   4) understand_goal（用 Java 临时图谱）→ 有效结果
        def mock_llm(prompt, cfg, *a, **k):
            if "解析层" in prompt or "一次性把这段话解析" in prompt:
                return extract_json
            if "课程匹配器" in prompt:
                return "不匹配"
            if "知识图谱构建器" in prompt:
                return graph_json
            return understand_valid_json

        U._call_llm = mock_llm

        r = plan_from_free_text(
            "20天学完Java",
            knowledge_graph=load_default_graph(),  # 数电图谱 → 不匹配！
            llm_config={"api_key": "test_key"},
        )
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["subject"], "Java编程")
        # 应该使用了临时图谱
        self.assertTrue(r["plan"].get("fallback_graph"), "应标记使用了临时图谱")
        # 应该有任务（不再是空任务）
        self.assertTrue(len(r["plan"]["tasks"]) > 0, "临时图谱应能生成计划任务")


class TestSubjectMatch(unittest.TestCase):
    """学科匹配改由大模型判定（不再写死『模电≠数电』字符串对）。

    以下测试用 mock 验证：大模型确实被用于判定匹配，且解析逻辑正确。
    """

    def setUp(self):
        import packages.planning_algo.understand as U
        self._U = U
        self._orig = U._call_llm

    def tearDown(self):
        self._U._call_llm = self._orig

    def _mock_decision(self, decision):
        def f(prompt, cfg, *a, **k):
            if "课程匹配器" in prompt:
                return decision
            return '{"target_kp_ids":[],"weak_kp_ids":[],"intensity":{"depth":2}}'
        self._U._call_llm = f

    def test_modian_vs_shudian_mismatch(self):
        from packages.planning_algo.understand import check_subject_match
        self._mock_decision("不匹配")
        # 核心回归：用户输入"模电"，图谱是"数电"→ 大模型必须判定不匹配
        self.assertFalse(check_subject_match("模拟电子技术", "数字电子技术基础", {"api_key": "k"}))
        self.assertFalse(check_subject_match("模电", "数电", {"api_key": "k"}))
        # 即便大模型把学科识别成更宽泛的"电子技术"，也应判为不匹配
        self.assertFalse(check_subject_match("电子技术", "数字电子技术基础", {"api_key": "k"}))

    def test_same_subject_matches(self):
        from packages.planning_algo.understand import check_subject_match
        self._mock_decision("匹配")
        self.assertTrue(check_subject_match("数字电子技术", "数字电子技术基础", {"api_key": "k"}))
        self.assertTrue(check_subject_match("模拟电子技术", "模拟电子技术基础", {"api_key": "k"}))

    def test_cross_subject_mismatches(self):
        from packages.planning_algo.understand import check_subject_match
        self._mock_decision("不匹配")
        self.assertFalse(check_subject_match("马克思主义基本原理", "数字电子技术基础", {"api_key": "k"}))
        self.assertFalse(check_subject_match("大学物理", "数字电子技术基础", {"api_key": "k"}))
        self.assertFalse(check_subject_match("Java编程", "数字电子技术基础", {"api_key": "k"}))

    def test_prompt_includes_graph_nodes_when_kg_given(self):
        captured = {}
        def f(prompt, cfg, *a, **k):
            captured["prompt"] = prompt
            return "不匹配"
        self._U._call_llm = f
        from packages.planning_algo.understand import check_subject_match
        kg = {"course": "数字电子技术基础",
              "nodes": [{"title": "门电路"}, {"title": "触发器"}]}
        check_subject_match("模拟电子技术", "数字电子技术基础", {"api_key": "k"}, kg=kg)
        p = captured["prompt"]
        # 图谱的实际知识点必须被放进提示词，让大模型按实质内容判断
        self.assertIn("门电路", p)
        self.assertIn("触发器", p)

    def test_parse_decision_ambiguous_defaults_mismatch(self):
        from packages.planning_algo.understand import _parse_match_decision
        # 含糊不清（既无肯定也无否定）→ 安全优先判不匹配
        self.assertFalse(_parse_match_decision("这个问题比较复杂"))
        self.assertFalse(_parse_match_decision(""))
        # 明确否定 → 不匹配；明确肯定 → 匹配
        self.assertFalse(_parse_match_decision("不匹配，这是两门不同的课"))
        self.assertTrue(_parse_match_decision("匹配"))

    def test_no_key_passes_through(self):
        from packages.planning_algo.understand import check_subject_match
        # 无 key 时不应调用大模型，保守放行（匹配），不阻塞主流程
        self.assertTrue(check_subject_match("模拟电子技术", "数字电子技术基础", {}))


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestDynamicAdjust(unittest.TestCase):
    """动态调整（需求2）：根据「前一天」各知识点实际熟练度(0~3)，把未达标者加入第二天任务。

    目标掌握度不变；已完成任务（day<=前一天）保持不变。
    """

    def setUp(self):
        os.environ.pop("LLM_API_KEY", None)
        self.kg = load_default_graph()

    def _make_plan(self):
        # 用明确目标，确保至少包含一个可定位的知识点
        return generate_plan(
            _base_survey(goal="学会组合逻辑电路设计", period_days=20, session_minutes=90,
                         current_level="完全没学"),
            knowledge_graph=self.kg,
        )

    def _pick_target_kp(self, plan):
        """选一个在 target_proficiency 里、且目标>=1 的知识点，供动态调整测试用。"""
        tp = plan["target_proficiency"]
        for kp, tgt in tp.items():
            if tgt >= 1:
                return kp, tgt
        raise AssertionError("计划未包含任何可测试的目标知识点")

    def test_unmet_proficiency_triggers_adjustment(self):
        """前一天熟练度 < 目标 → 第二天加入该知识点（目标掌握度不变）。"""
        plan = self._make_plan()
        kp, target = self._pick_target_kp(plan)
        prev = max(0, target - 1)
        new_plan = adjust_plan_by_progress(
            plan, [{"kp_id": kp, "proficiency": prev}],
            previous_day=1, knowledge_graph=self.kg,
        )
        self.assertTrue(new_plan["is_adjusted"])
        # 至少有一条该知识点的调整记录
        adj = [a for a in new_plan["adjustments"] if a["kp_id"] == kp]
        self.assertTrue(adj, "应生成针对该知识点的调整记录")
        a = adj[0]
        self.assertEqual(a["previous_proficiency"], prev)
        self.assertEqual(a["target_proficiency"], target)  # 目标掌握度不变
        self.assertEqual(a["day"], 2)  # 加入第二天
        # 新任务类型应为「薄弱巩固」
        weak = [t for t in new_plan["tasks"]
                if t["kp_ids"][0] == kp and t["type"] == "薄弱巩固"]
        self.assertTrue(weak, "应新增一条薄弱巩固任务")
        self.assertEqual(weak[0]["target_proficiency"], target)
        self.assertEqual(weak[0]["current_proficiency"], prev)

    def test_met_proficiency_no_change(self):
        """前一天熟练度 == 目标（刚好达标）→ 不调整。"""
        plan = self._make_plan()
        kp, target = self._pick_target_kp(plan)
        new_plan = adjust_plan_by_progress(
            plan, [{"kp_id": kp, "proficiency": target}],
            previous_day=1, knowledge_graph=self.kg,
        )
        self.assertFalse(new_plan["is_adjusted"])
        self.assertEqual(new_plan["adjustments"], [], "达标不应调整")

    def test_all_met_no_adjustment(self):
        """所有报告知识点均达标 → 第二天不调整。"""
        plan = self._make_plan()
        tp = plan["target_proficiency"]
        reports = [{"kp_id": kp, "proficiency": t} for kp, t in tp.items()]
        new_plan = adjust_plan_by_progress(
            plan, reports, previous_day=1, knowledge_graph=self.kg,
        )
        self.assertFalse(new_plan["is_adjusted"])
        self.assertEqual(new_plan["adjustments"], [])

    def test_accuracy_compatibility(self):
        """兼容 accuracy / correct+total 形式的前一天完成记录。"""
        plan = self._make_plan()
        kp, target = self._pick_target_kp(plan)
        # accuracy 0.35 → 熟练度 round(0.35*3)=1；若 < target 则应调整
        new_plan = adjust_plan_by_progress(
            plan, [{"kp_id": kp, "accuracy": 35}],
            previous_day=1, knowledge_graph=self.kg,
        )
        adj = [a for a in new_plan["adjustments"] if a["kp_id"] == kp]
        if target > 1:
            self.assertTrue(adj, "accuracy<目标时应触发调整")
            self.assertEqual(adj[0]["previous_proficiency"], 1)

    def test_done_tasks_untouched(self):
        """已完成任务（day<=前一天）保持不变：day/知识点/类型/熟练度均不动。"""
        plan = self._make_plan()
        # 把前两个任务标记为已完成
        done_ids = [t["task_id"] for t in plan["tasks"][:2]]
        for t in plan["tasks"]:
            if t["task_id"] in done_ids:
                t["status"] = "done"
        snap = {t["task_id"]: (t["day"], t["kp_ids"][0], t["type"],
                               t["target_proficiency"], t["current_proficiency"])
                for t in plan["tasks"] if t["task_id"] in done_ids}

        new_plan = adjust_plan_by_progress(
            plan, [{"kp_id": "de_comb_design", "accuracy": 0.35}],
            previous_day=1, knowledge_graph=self.kg,
        )
        for t in new_plan["tasks"]:
            if t["task_id"] in snap:
                self.assertEqual((t["day"], t["kp_ids"][0], t["type"],
                                  t["target_proficiency"], t["current_proficiency"]),
                                 snap[t["task_id"]],
                                 f"已完成任务 {t['task_id']} 不应被改动")

    def test_redo_inserts_weakness_task_next_day(self):
        """未达标知识点（无论原本有无薄弱巩固任务）应追加到第二天（前一天的次日）。"""
        plan = self._make_plan()
        kp, _ = self._pick_target_kp(plan)
        new_plan = adjust_plan_by_progress(
            plan, [{"kp_id": kp, "proficiency": 0}],
            previous_day=3, knowledge_graph=self.kg,
        )
        weak = [t for t in new_plan["tasks"]
                if t["kp_ids"][0] == kp and t["type"] == "薄弱巩固" and t["day"] == 4]
        self.assertTrue(weak, "应把未达标知识点加入第 4 天（前一天的次日）")

    def test_adjustment_summary_chinese(self):
        """调整摘要应为中文，且包含被强化的知识点信息，无英文状态残留。"""
        plan = self._make_plan()
        kp, _ = self._pick_target_kp(plan)
        new_plan = adjust_plan_by_progress(
            plan, [{"kp_id": kp, "proficiency": 0}],
            previous_day=1, knowledge_graph=self.kg,
        )
        self.assertIn("动态调整", new_plan["adjustment_summary"])
        # 不应出现英文状态残留
        self.assertNotIn("passed", new_plan["adjustment_summary"])
        self.assertNotIn("overload", new_plan["adjustment_summary"])


class TestCoverageGuarantee(unittest.TestCase):
    """覆盖率（新模型）：覆盖对象为「目标知识点 ∪ 薄弱点 ∪ 前置补齐」。

    coverage 字段：total_kp_count / planned_kp_count / covered_kp_count /
    coverage_rate / target_kp_count / target_covered。
    本模型不再规划题量/时长，「时间紧迫自动加时」概念已移除；
    泛目标（含"学会/学完/掌握"等）自动扩展至全图。
    """

    def setUp(self):
        os.environ.pop("LLM_API_KEY", None)
        self.kg = load_default_graph()
        self.all_ids = [n["kp_id"] for n in self.kg["nodes"]]

    def _cover(self, survey, understanding=None):
        return generate_plan(survey, knowledge_graph=self.kg,
                             understanding=understanding)

    def test_coverage_fields_present(self):
        plan = self._cover(_base_survey(goal="学完数字电子技术基础",
                                        period_days=20, session_minutes=90))
        cov = plan["coverage"]
        for f in ("total_kp_count", "planned_kp_count", "covered_kp_count",
                  "coverage_rate", "target_kp_count", "target_covered"):
            self.assertIn(f, cov)
        self.assertIn("coverage", plan)
        self.assertIn("target_proficiency", plan)

    def test_target_kp_100pct_covered(self):
        """显式给定 target_kp_ids（后端提供）且当前水平低 → 全部目标 100% 覆盖。"""
        target_ids = self.all_ids[:6]
        understanding = {"target_kp_ids": list(target_ids), "weak_kp_ids": [],
                         "intensity": {"depth": 2}, "source": "test", "summary": ""}
        survey = _base_survey(current_level="完全没学", period_days=30,
                              session_minutes=120)
        plan = self._cover(survey, understanding=understanding)
        cov = plan["coverage"]
        self.assertEqual(cov["target_kp_count"], len(target_ids))
        self.assertEqual(cov["target_covered"], len(target_ids),
                         "目标知识点应 100% 覆盖")
        self.assertAlmostEqual(cov["coverage_rate"], 1.0, places=3)
        self.assertEqual(plan["quality_status"], "passed")

    def test_broad_goal_covers_all_graph_nodes(self):
        """泛目标（如'学会数电'）应覆盖全部图谱节点，而非仅 target_set 的少量KP。"""
        all_ids = self.all_ids
        plan = self._cover(_base_survey(goal="学会数字电子技术基础",
                                        period_days=20, session_minutes=90))
        cov = plan["coverage"]
        self.assertGreaterEqual(cov["coverage_rate"], 0.9,
                                f"泛目标覆盖率应≥90%，实际 {cov['coverage_rate']:.1%}")
        self.assertEqual(cov["total_kp_count"], len(all_ids),
                         "覆盖率分母应为全部图谱节点数")
        # 质量状态应与真实覆盖率一致
        if cov["coverage_rate"] >= 0.9:
            self.assertEqual(plan["quality_status"], "passed")
        else:
            self.assertEqual(plan["quality_status"], "partial_success")

    def test_uncovered_target_downgrades_quality(self):
        """某目标知识点已达/超目标熟练度 → 不再排任务 → 该目标未覆盖 → 质量降级。"""
        target_ids = [self.all_ids[0], self.all_ids[1]]
        understanding = {"target_kp_ids": list(target_ids), "weak_kp_ids": [],
                         "intensity": {"depth": 2}, "source": "test", "summary": ""}
        survey = _base_survey(current_level="完全没学", period_days=30,
                              session_minutes=120)
        # 让第一个目标知识点已熟练掌握（3/3），其余低起点
        plan = generate_plan(survey, knowledge_graph=self.kg,
                             understanding=understanding,
                             proficiency={target_ids[0]: 3})
        cov = plan["coverage"]
        self.assertEqual(cov["target_kp_count"], len(target_ids))
        self.assertLess(cov["target_covered"], cov["target_kp_count"],
                        "已掌握的目标不应被排任务，应记为未覆盖")
        self.assertEqual(plan["quality_status"], "partial_success",
                         "存在未覆盖目标时质量必须降级")
        self.assertIn("部分覆盖", plan.get("quality_label", ""))

    def test_broad_goal_short_period_full_coverage(self):
        """回归测试：用户截图场景——'一周学完XX'类泛目标+短周期。

        泛目标自动全量纳入 → 周期按拓扑序铺排（本模型无时长限制，必然容纳）→
        覆盖率 100% → quality='计划可行'，摘要提示『自动扩展至全部节点』。
        """
        all_ids = self.all_ids
        # 模拟"一周学完XX"：goal含"学完"+ period_days=7
        plan = self._cover(_base_survey(goal="一周学完数字电子技术",
                                        period_days=7, session_minutes=90))
        cov = plan["coverage"]
        # 全部图谱节点都应被覆盖（周期可能延长）
        self.assertEqual(cov["total_kp_count"], len(all_ids),
                         "覆盖率分母应为全部图谱节点数")
        self.assertEqual(cov["covered_kp_count"], len(all_ids),
                         f"泛目标应覆盖全部{len(all_ids)}个节点，实际{cov['covered_kp_count']}个")
        self.assertAlmostEqual(cov["coverage_rate"], 1.0, places=3,
                               msg="泛目标全覆盖后覆盖率应为100%")
        # 质量状态：全覆盖 → passed
        self.assertEqual(plan["quality_status"], "passed",
                         "全覆盖时质量应为 passed")
        self.assertIn("计划可行", plan.get("quality_label", ""))
        # 摘要应包含扩展提示
        self.assertIn("自动扩展", plan["summary_text"],
                      "摘要应提示泛目标自动扩展至全部节点")
        # 周期可能已延长（原定7天不够用时）
        self.assertGreaterEqual(plan["period"], 7,
                                "周期不应短于用户请求的7天")


class TestPlanningSources(unittest.TestCase):
    """需求：规划依据必须包含 ①用户自己输入 ②知识图谱 ③知识点熟练度 ④科目掌握度，
    且 ③④ 由后端提供。验证四类来源都被真正消费（一条都不能少）。"""

    def setUp(self):
        os.environ.pop("LLM_API_KEY", None)
        self.kg = load_default_graph()
        self.all_ids = [n["kp_id"] for n in self.kg["nodes"]]
        self.kp_a = self.all_ids[0]
        self.kp_b = self.all_ids[1]

    def _gen(self, **over):
        survey = _base_survey(goal="学完数字电子技术基础",
                              period_days=30, session_minutes=120)
        proficiency = over.pop("proficiency", None)
        course_mastery = over.pop("course_mastery", None)
        survey.update(over)
        return generate_plan(survey, knowledge_graph=self.kg,
                             proficiency=proficiency, course_mastery=course_mastery)

    def test_all_four_sources_recorded(self):
        """四类来源都应在 input_sources 中如实记录。"""
        prof = {self.kp_a: 0, self.kp_b: 3}
        plan = self._gen(proficiency=prof, course_mastery=40)
        src = plan["input_sources"]
        self.assertTrue(src["user_input"])
        self.assertEqual(src["knowledge_graph"]["node_count"], len(self.all_ids))
        self.assertTrue(src["proficiency"]["provided"])
        self.assertEqual(src["proficiency"]["count"], 2)
        self.assertTrue(src["course_mastery"]["provided"])
        self.assertEqual(src["course_mastery"]["value"], 40)

    def test_proficiency_influences_planned_tasks(self):
        """③ 初始熟练度高 → 需练习的知识点更少（已达标的不再排任务）。

        需求1：本模型只规划『目标熟练度』，不规划题量；
        因此用『任务数』而非『题量』来度量熟练度的影响。
        """
        prof_low = {kp: 0 for kp in self.all_ids}
        prof_high = {kp: 3 for kp in self.all_ids}
        plan_low = self._gen(proficiency=prof_low)
        plan_high = self._gen(proficiency=prof_high)
        n_low = len(plan_low["tasks"])
        n_high = len(plan_high["tasks"])
        self.assertGreater(n_low, n_high,
                           "整体熟练度高时，达标知识点无需再排，任务数应更少")

    def test_course_mastery_recorded_not_planned(self):
        """④ 科目掌握度仅被记录，不直接影响目标熟练度/任务数。

        需求：科目掌握度(0~100)是规划依据之一，但『不影响目标熟练度本身』，
        因此低/高掌握度下生成的计划应完全一致。
        """
        plan_low = self._gen(course_mastery=20)
        plan_high = self._gen(course_mastery=95)
        self.assertEqual(len(plan_low["tasks"]), len(plan_high["tasks"]),
                         "科目掌握度不应改变任务数")
        self.assertEqual(plan_low["input_sources"]["course_mastery"]["value"], 20)
        self.assertEqual(plan_high["input_sources"]["course_mastery"]["value"], 95)
        self.assertTrue(plan_low["input_sources"]["course_mastery"]["provided"])

    def test_free_text_passthrough(self):
        """plan_from_free_text 能透传后端 proficiency / course_mastery 给 generate_plan。"""
        prof = {self.kp_a: 1}
        fake_json = (
            '{"subject":"数字电路","goal":"学数电","current_level":null,'
            '"weak_points_text":"","expectation_text":"","teaching_style":null,'
            '"session_minutes":null,"period_days":null,"summary":"学数电"}'
        )
        captured = {}

        def _spy(survey, **kwargs):
            captured["proficiency"] = kwargs.get("proficiency")
            captured["course_mastery"] = kwargs.get("course_mastery")
            return {"plan_id": "p", "status": "active", "tasks": [],
                    "quality_status": "passed", "summary_text": "ok",
                    "input_sources": {
                        "proficiency": {"provided": kwargs.get("proficiency") is not None},
                        "course_mastery": {"provided": kwargs.get("course_mastery") is not None}}}

        import unittest.mock as mock
        with mock.patch("packages.planning_algo.understand._call_llm", return_value=fake_json), \
             mock.patch("packages.planning_algo.planner.generate_plan", side_effect=_spy):
            r = plan_from_free_text("我想学数电", knowledge_graph=self.kg,
                                    llm_config={"api_key": "x"},
                                    proficiency=prof, course_mastery=55)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(captured.get("proficiency"), prof)
        self.assertEqual(captured.get("course_mastery"), 55)
