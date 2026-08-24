"""规则规划引擎（练习规划算法的心脏）—— 熟练度(0~3)目标规划版本。

设计变更（对应最新需求，两处修改）：
    1) 取消「规划题量」与「规划学习时长」。算法只负责为每个【目标知识点】规划一个
       **目标知识点熟练度（0~3）**：
           · 由「知识点难易程度」+「用户目标」共同决定（见 TARGET_PROFICIENCY_MATRIX）。
           · 知识点划分由周建盛的算法完成；知识图谱由后端生成（含 difficulty 字段），
             算法只负责调用/消费，不负责生成图谱。
           · 若图谱节点缺 difficulty，算法可调用大模型「初步判定」难度（见 _ensure_difficulty）。
    2) 根据「前一天的知识点完成情况」动态调整「第二天」的学习任务：
           见 adjust_plan_by_progress —— 前一天某知识点熟练度未达目标 → 加入第二天任务
           （目标掌握度不变）；前一天全部达标/超额 → 第二天不调整。

输入（对齐 PRD 10.3，精简为与熟练度模型一致）：
    survey        : { goal, current_level, weak_points_text, teaching_style,
                      period_days, target_score?, target_kp_ids?, weak_kp_ids?, user_id? }
    knowledge_graph: 课程图谱（缺省用内置数电图谱）。节点含 difficulty(1~5) 与 prereqs。
    user_state    : { proficiency: { kp_id: 0~3 } }  可选，后端 learner state 提供的当前熟练度
    understanding : LLM/规则理解结果；若缺省则内部调用 understand_goal 生成
    llm_config    : 传给 understand_goal / 难度判定的大模型配置（api_key/base_url/model）
    proficiency   : 与 user_state.proficiency 等价的「当前熟练度」直传（后端喂入，0~3）
    course_mastery: 科目掌握度(0~100)，作为规划依据之一被记录（不影响目标熟练度本身）

输出（对齐 PRD 数据对象 PracticePlan + PlanTask，字段精简）：
    { plan_id, user_id, goal, period, daily_minutes(null), status, quality_status,
      quality_label, source, understanding, tasks[], notes, overload, coverage,
      target_proficiency, summary_text, input_sources, _input }
    其中每个 task 形如：
    { task_id, plan_id, day, kp_ids:[kp_id], type(新学/薄弱巩固/前置补齐),
      target_proficiency(0~3), current_proficiency(0~3), action, completion_criteria,
      jump_target, status }
"""

import math
import uuid

from .knowledge_graph import (
    index_nodes, get_ancestors, topo_sort, load_default_graph,
    normalize_knowledge_graph, compute_compliance_rate,
)
from .understand import understand_goal
from .algorithms import is_ready_to_learn, validate_plan_prereqs
from .understand import _call_llm, _extract_json  # 复用大模型调用原语（用于难度初步判定）

# ─────────────────────────────────────────────────────────────────────────────
# 目标熟练度(0~3) 规划模型
# ─────────────────────────────────────────────────────────────────────────────
# ① 用户目标 → 目标熟练度基线（goal_proficiency，1~3）
#    目标越高（目标分越高、depth 越深）→ 整体期望达到的熟练度越高。
def _goal_proficiency_level(survey: dict, understanding: dict) -> int:
    depth = int((understanding.get("intensity") or {}).get("depth", 2) or 2)
    ts = survey.get("target_score")
    if ts is None:
        ts = (understanding.get("intensity") or {}).get("target_score")
    if ts is None:
        # 无目标分：由规划深度直接映射
        return max(1, min(3, {1: 1, 2: 2, 3: 3}.get(depth, 2)))
    try:
        ts = int(ts)
    except (TypeError, ValueError):
        ts = 75
    # 目标分 → 基线：<60→1，60~84→2，>=85→3
    lvl = 1 if ts < 60 else (2 if ts < 85 else 3)
    # 规划深度作为修正：深度3 时下限提到至少 2、上限顶到 3；深度1 时整体压低一档
    if depth >= 3 and lvl < 3:
        lvl += 1
    if depth <= 1 and lvl > 1:
        lvl -= 1
    return max(1, min(3, lvl))


# ② 知识点难度 → 1~3 桶（图谱 difficulty 可能是 1~5，统一到矩阵列）
def _diff_bucket(d) -> int:
    try:
        d = int(d)
    except (TypeError, ValueError):
        return 2
    if d <= 1:
        return 1
    if d <= 3:
        return 2
    return 3


# ③ 目标熟练度映射矩阵：行=用户目标基线(goal_level 1/2/3)，列=知识点难度桶(1/2/3)
#    直觉：目标越高，全部知识点期望越精通；同一目标下，难点（桶3）要求不低于易点。
#      · 低目标(1)：易/中知识点了解即可(1)，难点至少熟悉(2)
#      · 中目标(2)：易/中熟练(2)，难点精通(3)
#      · 高目标(3)：全部精通(3)
#    该矩阵是「根据难易程度 + 用户目标 规划目标熟练度」的唯一权威配置，便于调参。
TARGET_PROFICIENCY_MATRIX = {
    1: {1: 1, 2: 1, 3: 2},
    2: {1: 2, 2: 2, 3: 3},
    3: {1: 3, 2: 3, 3: 3},
}


def target_proficiency_for(goal_level: int, difficulty) -> int:
    """给定用户目标基线(1~3) 与 知识点难度(任意整数)，返回目标熟练度(0~3)。"""
    gl = max(1, min(3, int(goal_level)))
    return TARGET_PROFICIENCY_MATRIX[gl][_diff_bucket(difficulty)]


# 当前水平 → 起始熟练度（后端未提供 proficiency 时的兜底，0~3）
LEVEL_START_PROFICIENCY = {
    "完全没学": 0,
    "听过课但不会做题": 1,
    "会基础门电路和卡诺图等": 2,
    "掌握基础概念": 2,
    "比较熟练，想冲高分": 3,
}

# 规划粒度 / 质量状态的中文显示标签（接口字段 quality_status 仍保留英文代码）
QUALITY_LABEL = {"passed": "计划可行", "partial_success": "部分覆盖", "overload": "超出负荷",
                 "mismatch": "目标不匹配"}


def _title_of(kp_id: str, kg: dict) -> str:
    return index_nodes(kg).get(kp_id, {}).get("title", kp_id)


def _clamp_prof(v) -> int:
    try:
        v = int(v)
    except (TypeError, ValueError):
        v = 0
    return max(0, min(3, v))


def _describe_action(title: str, utype: str, target: int, current: int) -> str:
    if utype == "前置补齐":
        return (f"补齐前置「{title}」：先巩固基础概念，"
                f"使熟练度从 {current}/3 提升到目标 {target}/3。")
    if utype == "薄弱巩固":
        return (f"针对薄弱点「{title}」加练，"
                f"使其熟练度从 {current}/3 提升到目标 {target}/3。")
    # 新学
    return f"学习「{title}」，目标是把熟练度提升到 {target}/3（当前 {current}/3）。"


def _build_summary_text(ctx: dict) -> str:
    survey = ctx["survey"]
    understanding = ctx["understanding"]
    target_set = ctx["target_set"]
    weak_set = ctx["weak_set"]
    remediation = ctx["remediation"]
    period_days = ctx["period_days"]
    goal_level = ctx["goal_level"]
    tp = ctx["target_proficiency"]
    broad_expanded = ctx.get("broad_expanded", False)
    all_count = ctx.get("all_node_count", 0)

    lines = [
        f"🎯 目标：「{survey.get('goal', '')}」",
        f"📊 大模型/规则理解：{understanding.get('summary', '（默认）')}",
        f"🧩 识别目标知识点 {len(target_set)} 个"
        f"{f'，薄弱点 {len(weak_set)} 个' if weak_set else ''}；"
        f"自动补齐前置知识点 {len(remediation)} 个。",
        f"🎚️ 目标熟练度基线：{goal_level}/3（由「用户目标分/深度」决定）；"
        f"每个知识点的目标熟练度(0~3) = f(难度, 目标)，见下方明细。",
        f"⏱️ 周期 {period_days} 天，按拓扑顺序把需练习的知识点均匀排入各天"
        f"（本算法不再规划题量与学习时长，仅规划目标熟练度）。",
    ]
    if broad_expanded:
        lines.append(f"🗂️ 泛目标自动扩展至全部 {all_count} 个图谱节点。")
    # 各知识点目标熟练度明细（紧凑展示）
    if tp:
        detail = "；".join(f"{_title_of(k, ctx['kg'])}→{v}/3" for k, v in tp.items())
        lines.append(f"🎯 目标熟练度明细：{detail}")
    # 后端提供的规划依据（需求：四类来源一条都不能少，仅作记录与追溯）
    if ctx.get("proficiency_provided"):
        lines.append(
            f"🧠 已接入后端「知识点熟练度」（覆盖 {ctx.get('proficiency_count', 0)} 个知识点，"
            f"作为各知识点起始熟练度）。")
    if ctx.get("course_mastery_provided"):
        lines.append(
            f"📈 已接入后端「科目掌握度」{ctx.get('course_mastery_value', 0):.0f}%（已记录，不直接影响目标熟练度）。")
    return "\n".join(lines)


def _ensure_difficulty(kg: dict, llm_config: dict = None) -> dict:
    """返回 {kp_id: difficulty(1~5 原值)}。

    若图谱节点自带 difficulty 则直接采用；对【缺失 difficulty】的节点，
    在「有 LLM key」时调用大模型「初步判定」难度（批量一次调用），否则按默认 2 兜底。
    这样知识点难易程度可调用大模型判定，又不影响无 key 环境的确定性。
    """
    nodes = kg.get("nodes", [])
    diff = {}
    missing = []
    for n in nodes:
        d = n.get("difficulty")
        if isinstance(d, int) and 1 <= d <= 5:
            diff[n["kp_id"]] = d
        else:
            missing.append(n)

    if missing and llm_config:
        api_key = (llm_config or {}).get("api_key") or __import__("os").environ.get("LLM_API_KEY")
        if api_key:
            judged = _judge_difficulty_with_llm(missing, llm_config)
            for n in missing:
                diff[n["kp_id"]] = judged.get(n["kp_id"], 2)
    # 仍未覆盖（无 key 或调用失败）→ 默认 2
    for n in missing:
        diff.setdefault(n["kp_id"], 2)
    return diff


def _judge_difficulty_with_llm(nodes: list, llm_config: dict) -> dict:
    """调用大模型批量评估知识点难度(1~3)，返回 {kp_id: int}。失败返回空字典。"""
    titles = "\n".join(f"- {n['kp_id']} | {n.get('title', '')}" for n in nodes)
    prompt = (
        "你是【知识点难度评估器】。请评估下面每个知识点的学习难度，"
        "仅依据知识点本身（不依赖学生水平）。\n"
        "难度分级（整数）：1=容易（记忆/基础），2=中等（需理解与应用），3=较难（需分析/综合）。\n"
        "只输出 JSON（不要 markdown 代码块）：\n"
        '{"difficulties": {"kp_id": 1~3的整数, ...}}\n\n'
        f"知识点列表（kp_id | 标题）：\n{titles}"
    )
    try:
        content = _call_llm(prompt, llm_config, timeout=60, retries=1)
        parsed = _extract_json(content)
        raw = parsed.get("difficulties", {}) or {}
        out = {}
        for n in nodes:
            v = raw.get(n["kp_id"])
            if isinstance(v, int) and 1 <= v <= 3:
                out[n["kp_id"]] = v
        return out
    except Exception:
        return {}


def generate_plan(survey: dict, knowledge_graph: dict = None, user_state: dict = None,
                  understanding: dict = None, llm_config: dict = None, user_id=None,
                  proficiency: dict = None, course_mastery: float = None,
                  judge_difficulty: bool = True) -> dict:
    """生成练习计划（对齐 PRD PracticePlan / PlanTask）。详见模块 docstring。

    核心输出：每个目标知识点一个「目标熟练度(0~3)」，按拓扑顺序均匀排入周期内的各天。
    """
    kg = normalize_knowledge_graph(knowledge_graph or load_default_graph())
    nodes = kg.get("nodes", [])
    idx = index_nodes(kg)
    style = (survey.get("teaching_style") or "先讲概念再练习")  # 仅用于 action 文案风格，不影响规划

    # 0) 目标理解（LLM 或规则兜底）
    if understanding is None:
        understanding = understand_goal(survey, llm_config=llm_config, knowledge_graph=kg)
    understanding.setdefault("intensity", {})
    depth = int((understanding.get("intensity") or {}).get("depth", 2) or 2)

    # 0.1) 用户目标 → 目标熟练度基线（1~3）
    goal_level = _goal_proficiency_level(survey, understanding)

    # 0.2) 周期（仅用于把知识点均匀排入各天，不再规划每日时长）
    period_days = max(1, int(survey.get("period_days") or 14))

    # 0.5) 检测目标与图谱是否不匹配（LLM 判定或规则兜底无匹配）
    if understanding.get("mismatch"):
        subject = understanding.get("subject", "") or "未知学科"
        goal_text = survey.get("goal", "")
        graph_course = kg.get("course", "未知")
        plan_id = f"plan_{uuid.uuid4().hex[:12]}"
        return {
            "plan_id": plan_id,
            "user_id": user_id or survey.get("user_id"),
            "goal": goal_text,
            "period": max(1, int(survey.get("period_days") or 14)),
            "daily_minutes": None,
            "status": "error_mismatch",
            "quality_status": "mismatch",
            "quality_label": QUALITY_LABEL["mismatch"],
            "source": understanding.get("source", "rule"),
            "understanding": {
                "summary": (understanding.get("summary", "")
                            or f"检测到学习目标「{goal_text}」（{subject}）"
                               f"与当前知识图谱「{graph_course}」不匹配，无法生成计划。"),
                "style_notes": understanding.get("style_notes", ""),
                "target_kp_ids": [],
                "weak_kp_ids": [],
                "depth": depth,
                "subject": subject,
                "mismatch": True,
            },
            "tasks": [],
            "notes": {"reason": f"目标({subject})与图谱({graph_course})不匹配",
                      "hint": "真实场景中后端会根据用户上传资料生成对应学科的图谱"},
            "overload": False,
            "coverage": None,
            "target_proficiency": {},
            "summary_text": (
                f"⚠️ 无法生成练习计划：\n"
                f"   你的目标是「{goal_text}」（大模型识别为：{subject}），\n"
                f"   但当前加载的知识图谱是「{graph_course}」，两者不匹配。\n\n"
                f"   真实使用时，后端会根据你上传的学习资料自动生成对应学科的图谱，\n"
                f"   算法即可正常生成「{subject}」的练习计划。"
            ),
            "_input": {"survey": survey, "user_state": user_state or {}, "understanding": understanding},
        }

    # 1) 知识点难度（图谱自带，缺失则大模型初步判定；judge_difficulty=False 时跳过 LLM）
    diff_map = _ensure_difficulty(kg, llm_config if judge_difficulty else None)

    # 2) 当前熟练度（后端 learner state，0~3）解析：proficiency 参数 > user_state.proficiency
    start_prof = {}
    if isinstance(proficiency, dict):
        for k, v in proficiency.items():
            start_prof[k] = _clamp_prof(v)
    us_prof = (user_state or {}).get("proficiency")
    if isinstance(us_prof, dict):
        for k, v in us_prof.items():
            start_prof.setdefault(k, _clamp_prof(v))
    # 其余节点用「当前水平」映射出的起始熟练度兜底
    for n in nodes:
        start_prof.setdefault(n["kp_id"], LEVEL_START_PROFICIENCY.get(survey.get("current_level"), 0))

    # ④ 后端「科目掌握度」(0~100)：作为规划依据记录（不影响目标熟练度本身）
    course_mastery_provided = course_mastery is not None
    course_mastery_value = float(course_mastery) if course_mastery_provided else 0.0

    # 3) 计算每个目标知识点的「目标熟练度」(0~3)
    #    目标知识点集合 = 理解层 target_kp_ids ∪ weak_kp_ids，外加其前置（remediation）
    target_set = set((survey.get("target_kp_ids") or [])
                     + (understanding.get("target_kp_ids") or []))
    weak_set = set((survey.get("weak_kp_ids") or [])
                   + (understanding.get("weak_kp_ids") or []))
    if not target_set:
        # 兜底：取图谱最后一个节点（保持与旧行为一致，避免空计划）
        target_set.add(nodes[-1]["kp_id"])
    original_target_set = set(target_set)

    all_node_ids = set(n["kp_id"] for n in nodes)

    # 泛目标判定（"学会XX"/"全部"/"掌握" 等宽泛表述，或目标集不足图谱一半）
    goal_text = (survey.get("goal") or "").strip()
    _broad_keywords = ["学会", "全部", "掌握", "学完", "复习", "过一遍",
                       "从头", "整体", "系统", "完整"]
    is_broad_goal = any(kw in goal_text for kw in _broad_keywords)

    # 4) 前置补齐：对涉及知识点的祖先做 BFS，未掌握（起始熟练度低于目标）且非直接目标/薄弱 → 补救。
    #    注意：必须在「泛目标全量扩展」之前、基于用户的【原始目标集】计算，
    #    否则泛目标把 target_set 扩成全图后，所有祖先都被并入 target_set，remediation 会变空、
    #    丢失「前置补齐」语义（与旧实现保持一致：旧实现也是先算 remediation 再扩展 scope）。
    target_set_orig = set(target_set)
    involved = set(target_set_orig) | weak_set
    remediation = set()
    for iid in involved:
        for a in get_ancestors(iid, kg):
            if a in target_set_orig or a in weak_set:
                continue
            if start_prof.get(a, 0) < TARGET_PROFICIENCY_MATRIX[goal_level][_diff_bucket(diff_map.get(a, 2))]:
                remediation.add(a)
    broad_expanded = False
    if is_broad_goal or len(target_set) < len(all_node_ids) * 0.5:
        target_set = set(all_node_ids)
        broad_expanded = True

    # 计算目标熟练度映射（仅对 目标∪薄弱∪前置 范围）
    scope_kps = set(target_set) | weak_set | remediation
    target_proficiency = {}
    for kp in scope_kps:
        target_proficiency[kp] = target_proficiency_for(goal_level, diff_map.get(kp, 2))

    # 5) 拓扑排序整张图谱，保证任意前置必在其依赖之前（用于排期与合规）
    topo = topo_sort(list(all_node_ids), kg)

    # 6) 仅规划「起始熟练度 < 目标熟练度」的知识点（已达/超目标者无需再练）
    planned = [kp for kp in topo if kp in scope_kps and start_prof.get(kp, 0) < target_proficiency.get(kp, 0)]

    # 每日知识点容量：把待练习知识点按拓扑序均匀铺进周期（不再使用时间预算）
    kps_per_day = max(1, math.ceil(len(planned) / period_days)) if planned else 1

    # 7) 构建任务
    tasks = []
    seq = 0
    for i, kp in enumerate(planned):
        node = idx[kp]
        utype = ("薄弱巩固" if kp in weak_set
                 else ("前置补齐" if kp in remediation else "新学"))
        target = target_proficiency[kp]
        cur = start_prof.get(kp, 0)
        day = 1 + i // kps_per_day
        seq += 1
        tasks.append(_make_task(
            seq, day, kp, utype, target, cur, node["title"], style, plan_id=""))

    # 8) 覆盖率 / 合规率 / 质量
    covered_kps = set(t["kp_ids"][0] for t in tasks)
    plan_coverage = {
        "total_kp_count": len(all_node_ids),
        "planned_kp_count": len(planned),
        "covered_kp_count": len(covered_kps),
        "coverage_rate": round(len(covered_kps) / max(1, len(scope_kps)), 3),
        "target_kp_count": len(original_target_set),
        "target_covered": len(original_target_set & covered_kps),
    }

    quality = "passed"
    notes = {"uncovered_targets": [], "day_est": {}, "rearrange": []}
    for tid in original_target_set:
        if tid not in covered_kps and tid in scope_kps:
            notes["uncovered_targets"].append(tid)
    if notes["uncovered_targets"]:
        quality = "partial_success"

    # 前置约束合规率（复用模块2口径；本模型排期由拓扑序保证，理论恒为 100%）
    mastery_for_compliance = {kp: round(p / 3.0 * 100) for kp, p in start_prof.items()}
    compliance = compute_compliance_rate(
        {"tasks": tasks, "_input": {"survey": survey,
                                    "user_state": {"mastery": mastery_for_compliance}}},
        kg)
    notes["compliance_rate"] = compliance["compliance_rate"]
    notes["compliance_violations"] = compliance["violation_count"]

    overload = False
    needed_days = period_days  # 本模型无时长过载概念；按容量铺排即可容纳

    plan_id = f"plan_{uuid.uuid4().hex[:12]}"
    for _t in tasks:
        _t["plan_id"] = plan_id

    # 内部字段：保留原始输入，供 adjust_plan_by_progress / rearrange_plan 使用
    _input = {"survey": survey, "user_state": user_state or {},
              "understanding": understanding, "proficiency": start_prof}

    plan = {
        "plan_id": plan_id,
        "user_id": user_id or survey.get("user_id"),
        "goal": survey.get("goal", ""),
        "period": period_days,
        "daily_minutes": None,   # 本算法不再规划学习时长
        "status": "active",
        "quality_status": quality,
        "quality_label": QUALITY_LABEL.get(quality, quality),
        "source": understanding.get("source", "rule"),
        "understanding": {
            "summary": understanding.get("summary", ""),
            "style_notes": understanding.get("style_notes", ""),
            "target_kp_ids": list(original_target_set),
            "weak_kp_ids": list(weak_set),
            "depth": depth,
        },
        "tasks": tasks,
        "notes": notes,
        "overload": overload,
        "coverage": plan_coverage,
        "target_proficiency": target_proficiency,
        "goal_proficiency_level": goal_level,
        "input_sources": {
            "user_input": True,
            "knowledge_graph": {"course": kg.get("course"), "node_count": len(nodes)},
            "proficiency": {
                "provided": bool(proficiency) or bool(us_prof),
                "count": len(proficiency) if isinstance(proficiency, dict) else 0,
            },
            "course_mastery": {
                "provided": course_mastery_provided,
                "value": course_mastery_value,
            },
        },
        "summary_text": _build_summary_text({
            "survey": survey, "understanding": understanding, "target_set": original_target_set,
            "weak_set": weak_set, "remediation": remediation, "tasks": tasks,
            "period_days": period_days, "goal_level": goal_level,
            "target_proficiency": target_proficiency, "kg": kg,
            "broad_expanded": broad_expanded,
            "all_node_count": len(all_node_ids),
            "proficiency_provided": bool(proficiency) or bool(us_prof),
            "proficiency_count": len(proficiency) if isinstance(proficiency, dict) else 0,
            "course_mastery_provided": course_mastery_provided,
            "course_mastery_value": course_mastery_value,
        }),
        "_input": _input,
    }
    return plan


def _make_task(task_seq, day, kp_id, utype, target, current, title, style, plan_id) -> dict:
    return {
        "task_id": f"t{task_seq}",
        "plan_id": plan_id,
        "day": day,
        "kp_ids": [kp_id],
        "type": utype,
        "target_proficiency": target,
        "current_proficiency": current,
        "action": _describe_action(title, utype, target, current),
        "completion_criteria": f"熟练度达到 {target}/3（当前 {current}/3）",
        "jump_target": "practice",
        "status": "todo",
    }


# ─────────────────────────────────────────────────────────────────────────────
# 动态调整（需求 2）：根据「前一天」各知识点达成熟练度，调整「第二天」学习任务。
#
#   规则：
#     · 前一天某知识点熟练度 < 其目标熟练度 → 把它加入第二天任务（目标掌握度不变），
#       类型记为「薄弱巩固」，起始熟练度记为前一天实际值。
#     · 前一天全部知识点熟练度均 >= 目标 → 不调整（返回 is_adjusted=False）。
#     · 已完成的任务（day <= 前一天）保持不变（标记为 done）。
# ─────────────────────────────────────────────────────────────────────────────

def _normalize_proficiency(rep: dict):
    """从一条完成记录取出熟练度(0~3)。兼容 proficiency / accuracy(0~1或0~100) / correct+total。"""
    if "proficiency" in rep and rep["proficiency"] is not None:
        return _clamp_prof(rep["proficiency"])
    if "accuracy" in rep and rep["accuracy"] is not None:
        acc = rep["accuracy"]
        if acc > 1:
            acc = acc / 100.0
        return _clamp_prof(round(max(0.0, min(1.0, acc)) * 3))
    if "correct" in rep and "total" in rep and rep["total"]:
        return _clamp_prof(round(rep["correct"] / rep["total"] * 3))
    return None


def adjust_plan_by_progress(plan: dict, progress_reports: list,
                            previous_day: int = None, knowledge_graph: dict = None,
                            user_id=None) -> dict:
    """根据前一天的知识点完成熟练度，动态调整第二天的学习任务。

    参数：
        plan             : generate_plan 产出的计划（须含 target_proficiency 映射）
        progress_reports : 前一天各知识点完成情况，每条形如
                           {"kp_id": "...", "proficiency": 0~3}
                           兼容 {"kp_id", "accuracy": 0~1} 或 {"kp_id", "correct", "total"}
                           可选带 "day" 字段指明该记录属于哪一天。
        previous_day    : 显式指定「已完成的那一天」(D)；缺省时由 reports 的 day 或计划最大天推断。
        knowledge_graph : 可选，用于取知识点标题。
    返回：
        新计划（含 is_adjusted / adjustment_summary / adjustments 字段）。
    """
    kg = normalize_knowledge_graph(knowledge_graph) if knowledge_graph else None
    idx = index_nodes(kg) if kg else {}
    tp = plan.get("target_proficiency") or {}

    # 1) 解析前一天实际熟练度
    achieved = {}
    report_days = set()
    for rep in progress_reports:
        kp = rep.get("kp_id")
        if not kp:
            continue
        prof = _normalize_proficiency(rep)
        if prof is None:
            continue
        achieved[kp] = prof
        if rep.get("day") is not None:
            report_days.add(int(rep["day"]))

    if not achieved:
        new_plan = dict(plan)
        new_plan["is_adjusted"] = False
        new_plan["adjustments"] = []
        new_plan["adjustment_summary"] = "📈 动态调整：未收到有效的前一天完成记录，计划保持不变。"
        return new_plan

    # 2) 推断「已完成的那一天」D（即前一天）
    if previous_day is not None:
        D = int(previous_day)
    elif report_days:
        D = max(report_days)
    else:
        D = max((t.get("day", 0) for t in plan.get("tasks", [])), default=1)
    next_day = D + 1

    # 3) 判定哪些知识点未达目标（需要加入第二天），哪些已达标
    redo = {}        # kp -> 前一天实际熟练度
    met = set()      # kp -> 已达标/超额
    all_met = True
    for kp, ach in achieved.items():
        target = tp.get(kp)
        if target is None:
            continue
        if ach < target:
            redo[kp] = ach
            all_met = False
        else:
            met.add(kp)

    # 全部达标/超额 → 第二天不调整
    if all_met:
        new_plan = dict(plan)
        new_plan["is_adjusted"] = False
        new_plan["adjustments"] = []
        new_plan["adjustment_summary"] = (
            "📈 动态调整：前一天各知识点熟练度均已达标/超额完成，"
            "第二天的学习任务无需调整。")
        return new_plan

    # 4) 重建任务：保留 day<=D 为已完成；移除 redo/met 在 D 之后的残留任务
    tasks = [dict(t) for t in plan.get("tasks", [])]
    keep = []
    for t in tasks:
        kp = (t.get("kp_ids") or [None])[0]
        d = t.get("day", 0)
        if d > D and (kp in redo or kp in met):
            continue  # 该知识点将在第二天重新安排/已达标，丢弃后续残留
        if d <= D:
            t["status"] = "done"  # 前一天及之前：标记完成
        keep.append(t)
    tasks = keep

    # 5) 把未达标知识点加入第二天任务（目标掌握度不变）
    seq = max((int(t["task_id"][1:]) for t in tasks
               if isinstance(t.get("task_id"), str) and t["task_id"].startswith("t")),
              default=0)
    adjustments = []
    for kp, ach in redo.items():
        target = tp.get(kp, 3)
        seq += 1
        title = idx.get(kp, {}).get("title", kp)
        task = _make_task(seq, next_day, kp, "薄弱巩固", target, ach, title,
                          "先讲概念再练习", plan.get("plan_id", ""))
        adjustments.append({
            "kp_id": kp, "title": title,
            "previous_proficiency": ach, "target_proficiency": target,
            "day": next_day,
        })
        tasks.append(task)

    # 6) 周期可能顺延（若第二天超出原周期）
    new_period = max(plan.get("period", next_day), next_day)

    notes = dict(plan.get("notes", {}))
    notes["adjustment_notes"] = {
        "previous_day": D,
        "next_day": next_day,
        "reports_count": len(progress_reports),
        "redo_kps": list(redo.keys()),
    }

    adj_lines = []
    for kp, ach in redo.items():
        title = idx.get(kp, {}).get("title", kp)
        adj_lines.append(
            f"    · [{title}] 前一天熟练度 {ach}/3 未达目标 {tp.get(kp)}/3，"
            f"已加入第 {next_day} 天任务（目标掌握度不变）。")
    summary = ("📈 动态调整（根据前一天完成情况）：\n"
               + "\n".join(adj_lines)
               + "\n已完成的任务保持不变，仅把未达标知识点追加到第二天。")

    new_plan = dict(plan)
    new_plan["tasks"] = tasks
    new_plan["period"] = new_period
    new_plan["notes"] = notes
    new_plan["overload"] = False
    new_plan["is_adjusted"] = True
    new_plan["adjustments"] = adjustments
    new_plan["adjustment_summary"] = summary
    new_plan["_input"] = dict(plan.get("_input", {}))
    if user_id:
        new_plan["user_id"] = user_id
    return new_plan
