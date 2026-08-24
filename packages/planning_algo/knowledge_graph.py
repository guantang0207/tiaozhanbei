"""知识图谱（DAG）工具 —— 算法与后端之间的契约层。

【后端真实返回格式】（见「知识点返回要求.docx」，算法直接消费）：
    course              : str  课程名（可选；用于学科匹配，强烈建议后端带上）
    chunks              : [{chunk_id, page_start, page_end, content_type, clean_text}]
    knowledge_points   : [{kp_id, title, source_chunk_ids}]
    knowledge_point_chunks : 知识点↔chunk 关联表（与 source_chunk_ids 冗余，算法以后者为准）
    knowledge_edges    : [{source_kp_id, target_kp_id, relation_type: "prerequisite"}]
    question_blueprints: [{kp_id, source_chunk_ids, question_type, difficulty,
                           target_ability, must_cover, avoid}]

注意：后端**不返回**规划所需的 study_min / q_count / difficulty / cognitive / prereqs，
这些由 normalize_knowledge_graph() 依据 difficulty 与 target_ability 推导补全。

【算法内部使用格式】（normalize 后的统一格式）：
    { course, nodes:[{kp_id,title,prereqs,difficulty,study_min,q_count,cognitive,
                      desc,aliases,source_chunk_ids}], edges, chunks, question_blueprints }

本模块与具体课程无关：既可用内置数电图谱演示/兜底，也可由后端传入任意课程图谱。
"""

import json
import os
from typing import Dict, List, Set

_DEFAULT_PATH = os.path.join(os.path.dirname(__file__), "default_graph.json")


def load_default_graph() -> dict:
    """加载内置的数字电子技术基础图谱（用于演示、单测与缺省兜底）。"""
    with open(_DEFAULT_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def index_nodes(kg: dict) -> Dict[str, dict]:
    """建立 kp_id -> 节点 的索引。"""
    return {n["kp_id"]: n for n in kg.get("nodes", [])}


def edges_from_graph(kg: dict) -> List[dict]:
    """把节点的 prereqs 展开成 knowledge_edges 形式（对齐后端结构）。"""
    edges = []
    for n in kg.get("nodes", []):
        for p in n.get("prereqs", []):
            edges.append({
                "source_kp_id": p,
                "target_kp_id": n["kp_id"],
                "relation_type": "prerequisite",
            })
    return edges


def get_ancestors(kp_id: str, kg: dict) -> Set[str]:
    """取某知识点的全部祖先（传递闭包），用于前置补齐。"""
    idx = index_nodes(kg)
    result: Set[str] = set()
    stack = list(idx.get(kp_id, {}).get("prereqs", []))
    while stack:
        cur = stack.pop()
        if cur in result:
            continue
        result.add(cur)
        node = idx.get(cur)
        if node:
            stack.extend(node.get("prereqs", []))
    return result


def topo_sort(kp_ids: List[str], kg: dict) -> List[str]:
    """Kahn 拓扑排序：仅对给定子集排序，保证所有前置出现在依赖之前。

    返回顺序列表；若长度不足说明存在环（本图谱无环）。
    """
    idx = index_nodes(kg)
    sub = set(kp_ids)
    indeg = {i: 0 for i in kp_ids}
    adj = {i: [] for i in kp_ids}
    for i in kp_ids:
        node = idx.get(i)
        if not node:
            continue
        for p in node.get("prereqs", []):
            if p in sub:
                adj[p].append(i)
                indeg[i] += 1
    from collections import deque
    queue = deque([i for i in kp_ids if indeg[i] == 0])
    order: List[str] = []
    while queue:
        i = queue.popleft()
        order.append(i)
        for nxt in adj[i]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)
    return order


# ─────────────────────────────────────────────────────────────────────────────
# DAG 完整性校验（模块1增强：可程序化验证图谱健康度）
# ─────────────────────────────────────────────────────────────────────────────

def detect_cycles(kg: dict) -> List[List[str]]:
    """检测知识图谱中的环路，返回所有环的节点列表（DFS 三色标记法）。

    对应截图要求「有向无环图DAG约束，不存在循环依赖逻辑」。
    正常图谱应返回空列表；非空结果说明图谱构建有误。

    返回示例：[["A", "B", "C"]] 表示 A→B→C→A 形成环。
    """
    idx = index_nodes(kg)
    nodes = [n["kp_id"] for n in kg.get("nodes", [])]
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {n: WHITE for n in nodes}
    cycles: List[List[str]] = []
    path: List[str] = []

    def dfs(u: str):
        color[u] = GRAY
        path.append(u)
        node = idx.get(u)
        if node:
            for v in node.get("prereqs", []):
                if v not in color:
                    continue
                if color[v] == GRAY:
                    # 找到环：从 v 到当前 u 构成回路
                    cycle_start = path.index(v) if v in path else len(path)
                    cycles.append(list(path[cycle_start:]))
                elif color[v] == WHITE:
                    dfs(v)
        path.pop()
        color[u] = BLACK

    for n in nodes:
        if color.get(n, WHITE) == WHITE:
            dfs(n)
    return cycles


def validate_dag(kg: dict) -> dict:
    """对知识图谱做完整 DAG 健康检查，返回结构化诊断报告。

    检查项：
      - 环路检测（detect_cycles）
      - 孤立节点（无前置也无人依赖）
      - 悬挂边（引用了不存在的节点）
      - 自环（某知识点的前置包含自身）

    返回 {"valid": bool, "errors": [str], "warnings": [str], "stats": dict}
    """
    idx = index_nodes(kg)
    node_ids = set(idx.keys())
    errors: List[str] = []
    warnings: List[str] = []

    # 1) 环路
    cycles = detect_cycles(kg)
    for cyc in cycles:
        titles = [idx.get(c, {}).get("title", c) for c in cyc]
        errors.append(f"检测到环路: {' → '.join(titles)} → {titles[0]}")

    # 2) 自环
    for nid, node in idx.items():
        if nid in node.get("prereqs", []):
            errors.append(f"自环: 「{node.get('title', nid)}」的前置包含自身")

    # 3) 悬挂边（prereq 引用不存在的节点）
    for nid, node in idx.items():
        for p in node.get("prereqs", []):
            if p not in node_ids:
                errors.append(f"悬挂边: 「{node.get('title', nid)}」的前置引用了不存在的节点「{p}」")

    # 4) 孤立节点统计
    has_prereq = set()
    is_prereq_of = set()
    for nid, node in idx.items():
        for p in node.get("prereqs", []):
            has_prereq.add(nid)
            is_prereq_of.add(p)
    isolated = node_ids - has_prereq - is_prereq_of
    if isolated:
        titles = [idx.get(i, {}).get("title", i) for i in isolated]
        warnings.append(f"孤立节点(无前置也无人依赖): {', '.join(titles[:5])}{'...' if len(isolated)>5 else ''}")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "total_nodes": len(node_ids),
            "total_edges": sum(len(n.get("prereqs", [])) for n in idx.values()),
            "cycles_found": len(cycles),
            "isolated_nodes": len(isolated),
            "root_nodes": len(node_ids - has_prereq),  # 入度为0的根节点
        },
    }


def compute_compliance_rate(plan: dict, kg: dict, mastery: Dict[str, float] = None,
                             threshold: float = None) -> dict:
    """计算练习计划的前置约束合规率（对应截图模块2核心指标）。

    语义（结构自洽性，而非学情匹配率）：
        一个被推荐学习/练习的知识点 k，其「前置约束达标」当且仅当——
        对 k 的每一个前置 p：
          (a) p 的掌握度已 >= 阈值，
          或 (b) p 已被排进同一计划（非复习任务，且 day 早于 k），
          或 (c) 新模型：p 的当前熟练度已达目标熟练度（planner 因「已达标」未排任务）。
        三者都不满足才计为「前置错乱」。

    这样「合规率」衡量的是【计划本身的结构质量】（前置是否妥善排布在学习之前），
    而不是「学生当前已掌握多少」。

    参数：
        plan     : generate_plan 输出的计划字典
        kg       : 知识图谱
        mastery  : 各知识点掌握度（缺省则从 plan._input 推断；支持新模型 proficiency 0~3）
        threshold: 掌握阈值（缺省用 MASTERED_THRESHOLD=60）

    返回：
        {"compliance_rate": float (0~100),
         "total_samples": int,
         "violations": [{"kp_id", "kp_title", "unmet_prereqs": [{id, title, mastery}]}],
         "is_compliant": bool}
    """
    from .algorithms import MASTERED_THRESHOLD as _DEF_THRESH
    if threshold is None:
        threshold = _DEF_THRESH

    # proficiency(0~3) → mastery(0~100) 映射表
    _PROF_TO_MAST = {0: 10, 1: 35, 2: 65, 3: 92}

    tasks = plan.get("tasks", [])
    idx = index_nodes(kg)

    # 1) 推断掌握度：优先用新模型 proficiency(0~3)，其次旧 mastery(0~100)，最后 survey 基线
    if mastery is None:
        inp = plan.get("_input") or {}

        # ---- 新模型：提取 proficiency(0~3) 并映射到 mastery ----
        prof_data = (inp.get("user_state") or {}).get("proficiency") or {}
        if not prof_data:
            prof_data = inp.get("proficiency") or {}

        survey = (inp.get("survey") or {})
        level_baseline = {
            "完全没学": 10, "听过课但不会做题": 35,
            "会基础门电路和卡诺图等": 65, "比较熟练，想冲高分": 80,
        }
        base = level_baseline.get(survey.get("current_level"), 20)
        mastery = {n["kp_id"]: base for n in kg.get("nodes", [])}

        # 用 proficiency 覆盖默认基线（新模型优先）
        for kp, pv in prof_data.items():
            try:
                piv = int(pv)
                mastery[kp] = _PROF_TO_MAST.get(piv, base)
            except (TypeError, ValueError):
                pass

        # 旧模型 user_state.mastery 仍兼容（可覆盖 proficiency 映射）
        user_mastery = (inp.get("user_state") or {}).get("mastery") or {}
        mastery.update({k: float(v) for k, v in user_mastery.items()})

        weak_set = set(
            (survey.get("weak_kp_ids") or []) +
            (plan.get("understanding", {}).get("weak_kp_ids") or []) +
            ((inp.get("understanding") or {}).get("weak_kp_ids") or [])
        )
        for w in weak_set:
            if w in mastery:
                mastery[w] = min(mastery[w], 35.0)

    # 提取目标熟练度矩阵（用于条件 c 判断：已达标→无需排任务→不算违规）
    target_proficiency = plan.get("target_proficiency", {})

    # 2) 计划内知识点覆盖：每个知识点的「最早非复习任务 day」
    plan_kp_days: Dict[str, float] = {}
    for t in tasks:
        kp = (t.get("kp_ids") or [None])[0]
        if not kp or t.get("type") == "复习":
            continue
        d = t.get("day")
        if d is not None:
            plan_kp_days[kp] = min(plan_kp_days.get(kp, d), d)

    # 3) 逐任务检查前置约束（结构自洽性）
    violations = []
    seen_kps = set()  # 同一知识点只算一次（复习不算新违规）
    for t in tasks:
        kp_id = (t.get("kp_ids") or [None])[0]
        if not kp_id or kp_id in seen_kps or t.get("type") == "复习":
            continue
        seen_kps.add(kp_id)

        node = idx.get(kp_id)
        if not node:
            continue

        kp_day = t.get("day")
        unmet = []
        for p in node.get("prereqs", []):
            pm = float(mastery.get(p, 0))
            # 前置达标条件：
            #   (a) 掌握度 >= 阈值（已学会）
            #   (b) 已排进计划且排在学习该点之前（计划会按序学会）
            #   (c) 新模型：当前熟练度已达目标（planner 因「已达标」未生成任务）
            in_plan = (p in plan_kp_days) and (kp_day is None or plan_kp_days[p] <= kp_day)
            prof_met = False
            if p in target_proficiency:
                # 从 _input.proficiency 或 mastery 反推当前熟练度
                inp_prof = ((plan.get("_input") or {}).get("proficiency") or
                            ((plan.get("_input") or {}).get("user_state") or {}).get("proficiency") or {})
                cur_prof = inp_prof.get(p)
                if cur_prof is not None:
                    try:
                        prof_met = int(cur_prof) >= int(target_proficiency[p])
                    except (TypeError, ValueError):
                        pass
            if pm >= threshold or in_plan or prof_met:
                continue
            unmet.append({
                "id": p, "title": idx.get(p, {}).get("title", p), "mastery": round(pm, 1),
            })

        if unmet:
            violations.append({
                "kp_id": kp_id,
                "kp_title": node.get("title", kp_id),
                "unmet_prereqs": unmet,
            })

    total = max(len(seen_kps), 1)
    rate = round((total - len(violations)) / total * 100, 1)
    return {
        "compliance_rate": rate,
        "total_samples": total,
        "violation_count": len(violations),
        "violations": violations,
        "is_compliant": len(violations) == 0,
    }


# ---------------------------------------------------------------------------
# 后端格式 → 算法内部格式 的归一化（适配器）
# 对应「知识点返回要求.docx」：后端只返回知识点/边/出题边界，不返回规划字段，
# 这里负责把缺的字段用规则推导补全，使 planner / understand 无需感知后端差异。
# ---------------------------------------------------------------------------

# 由 difficulty(1~5) 推导的学习时长（分钟）：diff1→35 … diff5→95
def _derive_study_min(difficulty: int) -> int:
    return 20 + int(difficulty) * 15


# 由 difficulty(1~5) 推导的建议题量：diff1→5 … diff5→13
def _derive_q_count(difficulty: int) -> int:
    return 3 + int(difficulty) * 2


# 由出题目标能力推导认知层级（默认「理解」）
_TARGET_ABILITY_MAP = {
    "memory": "记忆",
    "concept_understanding": "理解",
    "application": "应用",
    "analysis": "分析",
    "synthesis": "综合",
    "evaluate": "评价",
}


def _derive_cognitive(target_ability: str) -> str:
    return _TARGET_ABILITY_MAP.get((target_ability or "").strip().lower(), "理解")


def normalize_knowledge_graph(raw: dict) -> dict:
    """把后端返回的原始图谱（5 段式）或内置富格式图谱，统一成算法内部格式。

    后端真实返回的图谱不含规划字段（study_min/q_count/difficulty/cognitive/prereqs），
    本函数按以下规则推导补全：
        prereqs   : 由 knowledge_edges(relation_type=="prerequisite") 反推
        difficulty: 取该知识点 question_blueprints 的难度均值（1~5），无则默认 2
        study_min : _derive_study_min(difficulty)
        q_count   : _derive_q_count(difficulty)
        cognitive : 由 blueprint.target_ability 映射，无则默认「理解」
        desc      : title + 该知识点 blueprint.must_cover 重点
        aliases   : 后端不返回别名 → []（匹配靠 title）
    已含这些字段的富格式图谱会原样保留并补齐缺失项（幂等）。
    chunks / question_blueprints 原样透传，供后续出题/溯源使用。
    """
    if not raw:
        return raw

    # 已是富格式（含 nodes）：补齐可能缺失的规划字段
    raw_nodes = raw.get("nodes")
    if raw_nodes is not None:
        nodes = []
        for n in raw_nodes:
            nn = dict(n)
            nn.setdefault("prereqs", [])
            diff = int(nn.get("difficulty", 2))
            nn.setdefault("difficulty", diff)
            nn.setdefault("study_min", _derive_study_min(diff))
            nn.setdefault("q_count", _derive_q_count(diff))
            nn.setdefault("cognitive", "理解")
            nn.setdefault("aliases", [])
            nn.setdefault("desc", nn.get("title", ""))
            # 重点知识点标记：由蓝图 must_cover 推导（周建盛算法 / 上游图谱写入），
            # 归一化后保留为 is_key 布尔，供规划算法保证「重点 100% 覆盖」。
            nn.setdefault("is_key", bool(nn.get("must_cover")))
            nodes.append(nn)
        return {
            "course": raw.get("course", ""),
            "nodes": nodes,
            "edges": raw.get("edges", edges_from_graph({"nodes": nodes})),
            "chunks": raw.get("chunks", []),
            "question_blueprints": raw.get("question_blueprints", []),
        }

    # 后端 5 段式
    kps = raw.get("knowledge_points", [])
    edges = raw.get("knowledge_edges", [])
    blueprints = raw.get("question_blueprints", [])

    bp_by_kp: Dict[str, list] = {}
    for bp in blueprints:
        bp_by_kp.setdefault(bp.get("kp_id"), []).append(bp)

    prereqs_map = {kp["kp_id"]: [] for kp in kps}
    norm_edges = []
    for e in edges:
        s = e.get("source_kp_id")
        t = e.get("target_kp_id")
        r = e.get("relation_type", "prerequisite")
        norm_edges.append({"source_kp_id": s, "target_kp_id": t, "relation_type": r})
        if r == "prerequisite" and s in prereqs_map and t in prereqs_map:
            prereqs_map[t].append(s)

    nodes = []
    for kp in kps:
        kid = kp["kp_id"]
        bps = bp_by_kp.get(kid, [])
        diff = 2
        if bps:
            diff = round(sum(int(b.get("difficulty", 2)) for b in bps) / len(bps))
        cognitive = _derive_cognitive(bps[0].get("target_ability")) if bps else "理解"
        must = []
        for b in bps:
            must.extend(b.get("must_cover", []) or [])
        desc = kp.get("title", "")
        if must:
            desc = f"{desc}（重点：{'; '.join(must)}）"
        nodes.append({
            "kp_id": kid,
            "title": kp.get("title", kid),
            "prereqs": prereqs_map.get(kid, []),
            "difficulty": diff,
            "study_min": _derive_study_min(diff),
            "q_count": _derive_q_count(diff),
            "cognitive": cognitive,
            "aliases": [],
            "desc": desc,
            # 重点知识点标记：蓝图 must_cover 非空即视为重点（周建盛算法 / 上游图谱写入）
            "is_key": bool(must),
            "source_chunk_ids": kp.get("source_chunk_ids", []),
        })

    return {
        "course": raw.get("course", ""),
        "nodes": nodes,
        "edges": norm_edges,
        "chunks": raw.get("chunks", []),
        "question_blueprints": blueprints,
    }
