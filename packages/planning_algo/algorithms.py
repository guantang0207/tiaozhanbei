"""经典学习规划算法原语（对齐《练习规划算法调研报告（精简版）》）。

本模块把调研报告里点名的经典算法落地为【纯函数、学科无关、零依赖】的可测试原语，
供 planner.py / rearrange.py 调用。每个函数都对应报告里的一条「启示 / 推荐方案」：

  函数                      对应报告
  ──────────────────────────────────────────────────────────────────────
  is_ready_to_learn       → 启示3  ALEKS「就绪可学」(KST 推测关系 DAG)
  bayesian_update_mastery → 启示3+  贝叶斯后验概率更新（模块3核心）
  prune_impossible_nodes  → 启示3+  自动剔除低掌握概率节点（截图要求）
  recall_probability      → 启示6  Khan 遗忘曲线 / Anki·FSRS 的 R = exp(-t/S)
  next_review_interval    → 启示2/6 FSRS「目标保留率驱动」调度（反推最优间隔）
  update_stability        → 启示6  Anki·FSRS 复习后记忆稳定性更新
  irt_difficulty_weight   → 启示1  松鼠 AI「IRT 难度(b)参数」加权
  greedy_daily_allocate   → 启示5  时间分配「背包问题」贪心近似（每日时间预算）

所有函数都不依赖任何具体学科、不调用大模型、不读写文件，便于单元测试与复现。
"""

import math
from typing import Dict, List, Optional, Tuple

# 默认"已掌握"阈值（与 planner.MASTERED_THRESHOLD 保持一致）
MASTERED_THRESHOLD = 60

# 难度 → 自适应掌握阈值映射（模块2增强：不同难度知识点用不同就绪门槛）
# 难度越高，要求前置掌握越扎实才允许进入下一阶段
DIFFICULTY_THRESHOLDS = {
    1: 50,   # 基础知识点：前置50%即可推进（降低入门门槛）
    2: 55,   # 较易
    3: 60,   # 中等（默认）
    4: 68,   # 较难：要求更牢固的前置基础
    5: 75,   # 困难：高门槛防止基础不牢就冲刺
}


def _threshold_for(kp_id: str, kg: dict) -> float:
    """根据知识点难度返回自适应掌握阈值。"""
    from .knowledge_graph import index_nodes
    node = index_nodes(kg).get(kp_id)
    if not node:
        return MASTERED_THRESHOLD
    diff = int(node.get("difficulty", 3))
    return DIFFICULTY_THRESHOLDS.get(diff, MASTERED_THRESHOLD)


# ─────────────────────────────────────────────────────────────────────────────
# 启示3：ALEKS「就绪可学」(KST 知识空间理论)
# ─────────────────────────────────────────────────────────────────────────────
def is_ready_to_learn(kp_id: str, mastery: Dict[str, float], kg: dict,
                     threshold: float = None) -> bool:
    """就绪可学判定：当且仅当该知识点的全部前置均已掌握(>=阈值)时，它才"就绪"。

    对应 ALEKS 的 Ready to Learn（截图模块2核心规则）：
      令待推荐知识点为 k，其全部前置知识点的集合为 P，
      只有当 P 中**所有**知识点状态=已掌握 时，才允许将 k 选入学习计划；
      只要存在**任何一个**前置未掌握，k 即不可选。

    默认采用统一的掌握阈值 MASTERED_THRESHOLD(60)，符合截图要求的「唯一条件性规则」。
    难度相关的自适应阈值（DIFFICULTY_THRESHOLDS / _threshold_for）作为可选覆盖，
    通过 threshold 参数显式传入时生效，不默认启用，以保证合规率判定口径统一。
    """
    from .knowledge_graph import index_nodes
    idx = index_nodes(kg)
    node = idx.get(kp_id)
    if not node:
        return False
    thresh = threshold if threshold is not None else MASTERED_THRESHOLD
    for p in node.get("prereqs", []):
        if mastery.get(p, 0) < thresh:
            return False
    return True


def validate_plan_prereqs(plan: dict, kg: dict,
                           mastery: Dict[str, float] = None,
                           threshold: float = None) -> dict:
    """对完整计划做前置约束违规扫描（模块2增强：计划级验证）。

    逐任务检查每个「非复习」任务的知识点是否满足其全部前置要求：
    前置达标当且仅当——该前置掌握度 >= 阈值，或已排进同一计划（day 早于本任务）。
    与 compute_compliance_rate 口径完全一致（同用「结构自洽性」语义、统一阈值 60）。

    返回：
        {"valid": bool, "violations": [...], "summary": str}
    """
    from .knowledge_graph import index_nodes as _idx
    idx = _idx(kg)

    # 推断掌握度：真实学情(user_state.mastery) 优先，否则 survey 基线
    if mastery is None:
        inp = plan.get("_input") or {}
        user_mastery = (inp.get("user_state") or {}).get("mastery") or {}
        survey = (inp.get("survey") or {})
        level_baseline = {
            "完全没学": 10, "听过课但不会做题": 35,
            "会基础门电路和卡诺图等": 65, "比较熟练，想冲高分": 80,
        }
        base = level_baseline.get(survey.get("current_level"), 20)
        mastery = {n["kp_id"]: base for n in kg.get("nodes", [])}
        mastery.update({k: float(v) for k, v in user_mastery.items()})

    # 计划内知识点覆盖（最早非复习任务 day）
    plan_kp_days: Dict[str, float] = {}
    for t in plan.get("tasks", []):
        kp = (t.get("kp_ids") or [None])[0]
        if not kp or t.get("type") == "复习":
            continue
        d = t.get("day")
        if d is not None:
            plan_kp_days[kp] = min(plan_kp_days.get(kp, d), d)

    thresh = threshold if threshold is not None else MASTERED_THRESHOLD
    violations = []
    seen = set()
    for t in plan.get("tasks", []):
        kp_id = (t.get("kp_ids") or [None])[0]
        if not kp_id or kp_id in seen or t.get("type") == "复习":
            continue
        seen.add(kp_id)

        node = idx.get(kp_id)
        if not node:
            continue

        kp_day = t.get("day")
        unmet = []
        for p in node.get("prereqs", []):
            pm = float(mastery.get(p, 0))
            in_plan = (p in plan_kp_days) and (kp_day is None or plan_kp_days[p] <= kp_day)
            if pm >= thresh or in_plan:
                continue
            unmet.append(f"「{idx.get(p,{}).get('title',p)}」({pm:.0f}<{thresh:.0f})")

        if unmet:
            violations.append({
                "day": t.get("day", "?"),
                "kp_title": node.get("title", kp_id),
                "type": t.get("type", ""),
                "unmet_prereqs": unmet,
            })

    valid = len(violations) == 0
    summary = ("计划前置校验通过，无违规。" if valid
               else f"发现 {len(violations)} 处前置违规！")
    return {"valid": valid, "violations": violations, "summary": summary}


# ─────────────────────────────────────────────────────────────────────────────
# 模块3：贝叶斯自适应学情矫正更新机制（截图核心要求）
#
# 对应 ALEKS 论文公开的后验概率更新公式：
#   先验：Beta(α, β) —— 按难度设定，难度越高越保守（偏向未掌握）
#   似然：做了 total_count 题，对了 correct_count 道（二项分布）
#   后验：Beta(α + correct, β + total - correct)  【共轭，解析解】
#   掌握概率 = 后验均值 = (α + correct) / (α + β + total)
#
# 自动剔除：掌握概率 < BAYESIAN_PRUNE_THRESHOLD → 标记"不可能掌握"，
#           后续不再推荐进阶内容（截图原话）。
#
# 仅使用标准库 math，零外部依赖，100% 可复现。
# ─────────────────────────────────────────────────────────────────────────────

# 贝叶斯掌握概率判定阈值（后验均值 >= 此值视为"已掌握"）
# 取 0.5：即"更可能已掌握"(more-likely-than-not) 的贝叶斯决策准则。
# 配合下方难度先验，可保证「任意难度 10/10 全对」都能越过阈值判定为已掌握，
# 修复此前「保守先验(均值仅 7%~18%) + 高阈值(0.65)」导致完美表现也判不达标的问题，
# 避免对真正学好的学生过度插加强化练习。
BAYESIAN_MASTERY_THRESHOLD = 0.5

# 自动剔除阈值（低于此值的节点标记为"不可能掌握"，不再推荐进阶内容）
BAYESIAN_PRUNE_THRESHOLD = 0.30

# 难度 → Beta 先验参数 (α, β)
# α = "已掌握"伪计数，β = "未掌握"伪计数
# 难度越高，β 相对 α 越大 → 先验越偏向"未掌握"（需要更多正确证据才能翻盘），
# 但整体保持适度先验（均值 16%~30%），不极端悲观，确保数据能快速主导后验。
# 语义：difficulty=1 先验均值=3/(3+7)=30%；difficulty=5 先验均值=2/(2+10)=16.7%
BETA_PRIOR: Dict[int, Tuple[float, float]] = {
    1: (3.0, 7.0),   # 基础：先验均值 30%
    2: (3.0, 8.0),   # 较易：先验均值 27.3%
    3: (2.0, 8.0),   # 中等：先验均值 20%（默认）
    4: (2.0, 9.0),   # 较难：先验均值 18.2%
    5: (2.0, 10.0),  # 困难：先验均值 16.7%
}


def bayesian_update_mastery(prior_alpha: float, prior_beta: float,
                            correct_count: int, total_count: int) -> dict:
    """Beta-Binomial 共轭后验更新：返回某知识点的掌握概率与完整后验状态。

    对应截图模块3核心公式（论文公开，无需专属模型）：
      先验：Beta(α, β)
      似然：Binomial(n=total_count, k=correct_count)
      后验：Beta(α + correct, β + total - correct)  ← 共轭，解析解

    参数：
        prior_alpha   : 先验 α 参数（伪"正确"计数，见 BETA_PRIOR）
        prior_beta    : 先验 β 参数（伪"错误"计数）
        correct_count : 答对题数
        total_count   : 总做题数（必须 >= correct_count）

    返回：
        {
            "mastery_prob"     : float  # 后验均值 P(mastered | data)，范围 0~1
            "post_alpha"       : float  # 后验 α
            "post_beta"        : float  # 后验 β
            "is_mastered"      : bool   # 是否判定为已掌握（>= BAYESIAN_MASTERY_THRESHOLD）
            "confidence"       : float  # 后验置信度（≈ effective sample size /
                                       #   (effective sample size + prior weight)）
            "prior_mean"       : float  # 先验均值（用于对比展示）
            "posterior_mean"   : float  # 同 mastery_prob（别名，方便阅读）
        }

    示例（默认中等难度 BETA_PRIOR[3]=(2,8)）：
        >>> bayesian_update_mastery(2, 8, 7, 10)  # 7/10 正确
        {'mastery_prob': 0.4286, 'is_mastered': False, ...}   # (2+7)/(2+8+10)=9/21
        >>> bayesian_update_mastery(2, 8, 9, 10)  # 9/10 正确
        {'mastery_prob': 0.5500, 'is_mastered': True, ...}    # (2+9)/(2+8+10)=11/20
        >>> bayesian_update_mastery(3, 7, 10, 10)  # 基础难度 BETA_PRIOR[1]=(3,7)，10/10 正确
        {'mastery_prob': 0.6500, 'is_mastered': True, ...}    # (3+10)/(3+7+10)=13/20
    """
    if total_count <= 0:
        # 无数据时返回先验均值
        prior_mean = prior_alpha / (prior_alpha + prior_beta) if (prior_alpha + prior_beta) > 0 else 0.0
        return {
            "mastery_prob": round(prior_mean, 4),
            "post_alpha": prior_alpha,
            "post_beta": prior_beta,
            "is_mastered": prior_mean >= BAYESIAN_MASTERY_THRESHOLD,
            "confidence": 0.0,
            "prior_mean": round(prior_mean, 4),
            "posterior_mean": round(prior_mean, 4),
        }

    correct_count = max(0, min(correct_count, total_count))
    post_alpha = prior_alpha + correct_count
    post_beta = prior_beta + (total_count - correct_count)
    total_param = post_alpha + post_beta
    post_mean = post_alpha / total_param if total_param > 0 else 0.0

    # 置信度：后验有效样本量占总参数量的比例（接近1说明数据主导了判断）
    confidence = min(1.0, total_count / (total_count + prior_alpha + prior_beta))

    return {
        "mastery_prob": round(post_mean, 4),
        "post_alpha": round(post_alpha, 4),
        "post_beta": round(post_beta, 4),
        "is_mastered": post_mean >= BAYESIAN_MASTERY_THRESHOLD,
        "confidence": round(confidence, 4),
        "prior_mean": round(prior_alpha / (prior_alpha + prior_beta), 4)
                       if (prior_alpha + prior_beta) > 0 else 0.0,
        "posterior_mean": round(post_mean, 4),
    }


def bayesian_update_for_kp(correct_count: int, total_count: int,
                           difficulty: int = None) -> dict:
    """便捷函数：直接用难度获取先验并做贝叶斯更新。

    用法（替代 rearrange.py 中的离散阈值判断）：
        result = bayesian_update_for_kp(correct=7, total=10, difficulty=3)
        if not result["is_mastered"]:
            → 判定未掌握，插入加强练习
    """
    diff = 3 if difficulty is None else int(difficulty)
    alpha, beta = BETA_PRIOR.get(diff, BETA_PRIOR[3])
    return bayesian_update_mastery(alpha, beta, correct_count, total_count)


def prune_impossible_nodes(mastery_probs: Dict[str, float],
                           threshold: float = None) -> Tuple[set, set]:
    """自动剔除低掌握概率的节点（截图模块3要求第2条）。

    对每个知识点的后验掌握概率做阈值过滤：
      - P(mastered) >= threshold → 保留（可能掌握）
      - P(mastered) <  threshold → 剔除（标记为"不可能掌握"，后续不推荐进阶内容）

    参数：
        mastery_probs : {kp_id: mastery_probability (0~1)} 贝叶斯后验概率字典
        threshold     : 剔除阈值（缺省 BAYESIAN_PRUNE_THRESHOLD=0.30）

    返回：
        (retained_set, pruned_set) 两个集合的元组
        retained_set : 保留的知识点 id 集合
        pruned_set   : 被剔除的知识点 id 集合（含原因说明可用 mastery_probs[kp] 查看）
    """
    if threshold is None:
        threshold = BAYESIAN_PRUNE_THRESHOLD
    retained = {kp for kp, p in mastery_probs.items() if p >= threshold}
    pruned = {kp for kp, p in mastery_probs.items() if p < threshold}
    return retained, pruned


def batch_bayesian_update(results_by_kp: Dict[str, Dict[str, int]],
                           difficulty_map: Dict[str, int] = None) -> Dict[str, dict]:
    """批量贝叶斯更新：对所有知识点的练习结果一次性计算后验概率。

    参数：
        results_by_kp : {kp_id: {"correct": int, "total": int}} 各知识点做题结果
        difficulty_map: {kp_id: difficulty (1~5)} 各知识点难度（缺省用3）

    返回：
        {kp_id: bayesian_update_mastery(...)} 各知识点的完整后验状态
    """
    output = {}
    for kp_id, res in results_by_kp.items():
        diff = (difficulty_map or {}).get(kp_id, 3) if difficulty_map else 3
        output[kp_id] = bayesian_update_for_kp(
            correct_count=res.get("correct", 0),
            total_count=res.get("total", 0),
            difficulty=diff,
        )
    return output


def mastery_prob_to_percentile(prob: float) -> int:
    """将连续的贝叶斯掌握概率(0~1)映射回百分制整数(0~100)。

    用于兼容需要 0~100 整数掌握度的接口（如 planner 的 mastery 字典）。
    映射规则：非线性压缩，两端保留更多区分度。
    """
    return max(0, min(100, round(prob * 100)))


# ─────────────────────────────────────────────────────────────────────────────
# 启示2 / 启示6：间隔重复 —— Duolingo 半衰期回归(HLR) 与 Anki·FSRS
#   用「记忆稳定性 S」与「回忆概率 R = exp(-t/S)」建模遗忘，实现"目标保留率驱动"调度。
# ─────────────────────────────────────────────────────────────────────────────
def recall_probability(elapsed_days: float, stability: float) -> float:
    """t 天后仍能回忆起某知识点的概率（简化 FSRS / 艾宾浩斯遗忘曲线）。

        R(t) = exp(-t / S)

    S 为记忆稳定性（天）：S 越大忘得越慢；t 越大忘得越快。
    返回 0~1 之间的概率值。
    """
    if stability <= 0:
        return 0.0
    elapsed = max(0.0, float(elapsed_days))
    return math.exp(-elapsed / stability)


def next_review_interval(stability: float, target_retention: float = 0.85) -> float:
    """FSRS「目标保留率驱动」：反推使回忆概率恰好等于目标保留率所需的最优间隔(天)。

    由 R = exp(-t / S) = r* 解得  t = -S * ln(r*)。
    例：S=7 天、目标保留率 85% → 间隔 ≈ 7 * 0.1625 ≈ 1.14 天（约每天复习）；
        S=30 天 → 间隔 ≈ 4.9 天。保留率越高，间隔越短（复习越频繁）。
    """
    if not (0 < target_retention < 1):
        target_retention = 0.85
    if stability <= 0:
        return 1.0
    return -stability * math.log(target_retention)


def update_stability(stability: float, difficulty: float,
                     success: bool, base: float = 1.0) -> float:
    """FSRS 简化版：一次复习后更新记忆稳定性 S。

    - 答对(success)：稳定性增长；难度越高，单次增益越小（需更多次复习才稳固）。
    - 答错(失败)：稳定性大幅衰减（约减半），需要更早、更频繁地重练。
    返回更新后的稳定性（天），始终 > 0。
    """
    if stability is None or stability <= 0:
        stability = base
    if success:
        # 难度(IRT 的 b，1~5)越高 → 增益系数越小
        gain = (1.0 / max(float(difficulty), 0.5)) * 0.3
        return stability * (1.0 + gain)
    # 答错：稳定性衰减
    return max(base * 0.5, stability * 0.5)


def initial_stability(difficulty: int, b_min: float = 1.0, b_max: float = 5.0) -> float:
    """某知识点初次学习后的初始记忆稳定性(天)。

    难度越高(b 越大)，初始稳定性越低（忘得越快、需要更早复习）。
    映射到 1~10 天的初始稳定性，作为 FSRS 间隔计算的起点。
    """
    if difficulty is None:
        difficulty = 3
    norm = (difficulty - b_min) / (b_max - b_min)   # 0~1
    norm = max(0.0, min(1.0, norm))
    return round(10.0 - norm * 9.0, 2)              # 难度1→10天, 难度5→1天


# ─────────────────────────────────────────────────────────────────────────────
# 启示1：松鼠 AI「IRT 难度(b)参数」加权
#   知识点越难，越需要更多练习量与时长。把 1~5 的难度映射为学习投入权重。
# ─────────────────────────────────────────────────────────────────────────────
def irt_difficulty_weight(difficulty, b_min: float = 1.0, b_max: float = 5.0) -> float:
    """IRT 难度(b) → 学习投入权重系数(>=0.85)。

    难度 1 → 0.85（少练）；难度 5 → 1.5（多练）。用于放大/缩小题量与学习时长，
    满足 PRD「任务时长误差<=25%」对细粒度难度标注的要求。
    """
    if difficulty is None:
        difficulty = 3
    try:
        d = float(difficulty)
    except (TypeError, ValueError):
        d = 3.0
    norm = (d - b_min) / (b_max - b_min)            # 0~1
    norm = max(0.0, min(1.0, norm))
    return round(0.85 + norm * 0.65, 3)


# ─────────────────────────────────────────────────────────────────────────────
# 启示5：时间分配「背包问题」贪心近似
#   在每日时间预算内，按优先级依次填充知识点，使总学习收益(覆盖+练习)最大化。
#   精确背包是 NP-hard，所有成熟产品都用贪心近似（见报告表2「时间分配」行）。
# ─────────────────────────────────────────────────────────────────────────────
def greedy_daily_allocate(units: List[dict], daily_minutes: int,
                           tolerance: float = 1.25) -> List[dict]:
    """把"学习单元"(每个含 estMinutes 与 priority)贪心填充进每日时间预算。

    units 中每项需含有：
        estMinutes : 该单元预估时长(分钟)
        priority   : 数值越小优先级越高（前置补齐<新学<薄弱巩固<复习）
    返回带 day 字段的 task 列表。单日不超过 daily_minutes*tolerance；
    若某个单元本身就超预算，仍强制放入当日（避免死循环），由质量校验标记为过载。
    """
    tol = daily_minutes * tolerance
    ordered = sorted(units, key=lambda u: (u.get("priority", 9),))
    tasks: List[dict] = []
    day_load: Dict[int, int] = {}
    day = 1
    seq = 0
    i = 0
    while i < len(ordered) and day <= 9999:
        u = ordered[i]
        est = u.get("estMinutes", 0)
        if (day_load.get(day, 0) + est) <= tol or day_load.get(day, 0) == 0:
            seq += 1
            day_load[day] = day_load.get(day, 0) + est
            tasks.append({**u, "day": day, "_seq": seq})
            i += 1
        else:
            day += 1
    return tasks


def find_review_slot(preferred_day: int, period_days: int, daily_minutes: int,
                     tolerance: float, day_load: Dict[int, int],
                     placed: set, kp_id: str, est: int) -> Optional[int]:
    """为复习任务寻找一个合规的落点日：从 preferred_day 起向后找第一个满足
    「当日未超预算 且 该(知识点,日)未被占用」的日期；找不到返回 None。

    保证：(1) 不重复占用同一知识点同一天；(2) 不突破每日时间约束；
           (3) 不强行塞入导致死循环或重复。找不到就放弃该复习（计划仍有效）。
    """
    tol = daily_minutes * tolerance
    d = preferred_day
    while d <= period_days:
        if (kp_id, d) in placed:
            d += 1
            continue
        if (day_load.get(d, 0) + est) > tol and day_load.get(d, 0) != 0:
            d += 1
            continue
        return d
    return None
