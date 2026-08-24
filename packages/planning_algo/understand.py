"""目标理解层（自然语言目标 → 结构化理解结果）。

设计原则（对应你要的「动态算法」）：
    ★ 本模块【不假设任何学科】。它吃的是「后端从用户上传的资料里拆出的动态知识图谱」，
      算法只负责把"学生目标 + 5 问调研"映射到这张图谱上的知识点，
      因此换一门课、换一份资料，只要把图谱传进来即可，无需改算法代码。

职责（对应调研报告「启示4：目标拆解——LLM 解析 + 知识映射」）：
    把「自然语言目标 + 5 问调研」解析为结构化理解结果：
        target_kp_ids : 与目标相关的知识点 id 列表（按优先级，最多 6 个）
        weak_kp_ids   : 从「最担心/易卡住的部分」识别出的薄弱知识点
        intensity     : { depth: 1~3 }  1 基础巩固 / 2 标准 / 3 冲高分
        style_notes   : 讲解方式适配建议
        summary       : 给学生的自然语言总结
        source        : "llm" | "rule"

两条路径：
    1. 有 LLM key：调用大模型，把图谱里所有知识点作为候选上下文，让模型挑出目标/薄弱点。
       —— 天然学科无关，因为上下文来自传入的图谱。
    2. 无 key / 调用失败：回退「通用规则兜底」——只依赖节点自带的 aliases/title 做子串匹配，
       不写死任何学科关键词，保证系统始终可用、不阻塞主流程。

LLM key 来源（优先级从高到低）：
    1. 调用 understand_goal(llm_config={...}) 显式传入
    2. 环境变量 LLM_API_KEY / LLM_BASE_URL / LLM_MODEL
    3. 都没有 → 规则兜底
"""

import os
import json
import re
import urllib.request
import urllib.error

from .knowledge_graph import load_default_graph, normalize_knowledge_graph

# 「当前水平」→ 规划深度（与 5 问调研一一对应，与学科无关）
DEPTH_MAP = {
    "完全没学": 1,
    "听过课但不会做题": 2,
    "掌握基础概念": 3,
    "比较熟练，想冲高分": 3,
    # 兼容旧示例值
    "会基础门电路和卡诺图等": 3,
}


def _node_match_strings(n: dict):
    """返回节点用于「子串匹配」的字符串列表（小写）。

    优先级：节点自带的 aliases（资料/后端提供）> 标题。
    注意：别名属于【知识数据】，由后端在拆知识点时写入，算法本身不写死学科词。
    不取说明里的片段做匹配，避免噪声（如别名「排序」被「拓扑排序」误带出）。
    """
    strs = []
    for a in (n.get("aliases") or []):
        if a:
            strs.append(a.lower())
    if n.get("title"):
        strs.append(n["title"].lower())
    # 去重
    seen, out = set(), []
    for s in strs:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


_CJK = re.compile(r"[\u4e00-\u9fff]")


def _match_in_text(alias: str, text: str) -> bool:
    """中文安全的子串匹配。

    规则：别名长度 ≥ 3 时任意子串命中即可（如「拓扑排序」「最短路径」足够特异）；
          别名长度 ≤ 2 时，要求命中位置至少一侧不是中文字符边界，
          避免被更长的中文词包含（如「拓扑排序」里的「排序」不应误判为排序算法）。
    """
    if not alias:
        return False
    start = 0
    while True:
        i = text.find(alias, start)
        if i == -1:
            return False
        before = text[i - 1] if i > 0 else ""
        after = text[i + len(alias)] if i + len(alias) < len(text) else ""
        b_cjk = bool(before) and bool(_CJK.match(before))
        a_cjk = bool(after) and bool(_CJK.match(after))
        if len(alias) >= 3:
            return True
        # ≤2 字：两侧都是中文 → 它是更长词的一部分，跳过
        if not (b_cjk and a_cjk):
            return True
        start = i + 1


def _qa_text(survey: dict) -> str:
    """把动态问卷的回答拼成一个文本片段，供规则匹配 / LLM 理解复用。"""
    parts = []
    for qa in (survey.get("qa") or []):
        a = (qa.get("answer") or "").strip()
        if a:
            parts.append(a)
    return " ".join(parts)


def _rule_fallback(survey: dict, kg: dict) -> dict:
    """通用规则兜底：不依赖任何学科硬编码，仅基于传入图谱的节点自带 aliases/title。

    同时消费动态问卷 qa 里的用户回答（弱匹配信号来源）。
    """
    goal = (survey.get("goal") or "").lower()
    weak_text = (survey.get("weak_points_text") or "").lower()
    qa = _qa_text(survey).lower()
    weak = f"{weak_text} {qa}"
    text = f"{goal} {weak_text} {qa}"
    target: set = set()
    weak_set: set = set()

    # 1) 遍历图谱每个节点，用其自带别名/标题做（中文安全的）子串匹配
    for n in kg.get("nodes", []):
        strs = _node_match_strings(n)
        if any(_match_in_text(s, goal) for s in strs):
            target.add(n["kp_id"])
        if any(_match_in_text(s, weak) for s in strs):
            weak_set.add(n["kp_id"])
            target.add(n["kp_id"])

    # 2) 通用意图启发（学科无关）：根据"目标强度词"调整深度、决定是否补基础
    depth = DEPTH_MAP.get(survey.get("current_level"), 2)
    if any(k in text for k in ["高分", "期末", "冲刺", "考试"]):
        depth = max(depth, 3)
    if any(k in text for k in ["补基础", "基础差", "零基础", "从头"]):
        # 把"入度为 0 的根知识点"也纳入目标，作为打地基
        for n in kg.get("nodes", []):
            if not n.get("prereqs"):
                target.add(n["kp_id"])

    # 3) 仍未命中 → 默认取图谱中最基础的根节点（无前置依赖者）作为起点
    if not target:
        roots = [n["kp_id"] for n in kg.get("nodes", []) if not n.get("prereqs")]
        target = set(roots[:3]) or {(kg.get("nodes") or [{"kp_id": ""}])[0]["kp_id"]}

    return {
        "target_kp_ids": list(target)[:6],
        "weak_kp_ids": list(weak_set),
        "intensity": {"depth": depth},
        "style_notes": "未启用大模型，已按规则解析（节点别名/标题匹配 + 意图启发）。",
        "summary": f"（规则兜底）识别到目标知识点 {len(target)} 个"
                   f"{f'，薄弱点 {len(weak_set)} 个' if weak_set else ''}。",
        "source": "rule",
    }


def _build_prompt(survey: dict, kg: dict, stated_subject: str = "") -> str:
    """构建大模型提示词（学科无关，图谱来自用户上传资料，由后端动态拆出）。

    关键设计：让 LLM 先判断「目标与图谱是否相关」，不相关则不强行匹配，
    避免出现"目标是算法设计但输出组合逻辑电路"的荒谬结果。
    stated_subject：用户在目标中明确声明的学科（由上游解析得到），
        传入后会让大模型据此做"是否为同一门课"的显式判定，进一步发挥大模型作用。
    """
    kp_list = "\n".join(
        f"- {n['kp_id']} | {n['title']} | {n.get('desc', '')}"
        f"{(' | 别名:' + '/'.join(n['aliases'])) if n.get('aliases') else ''}"
        for n in kg.get("nodes", [])
    )
    qa_block = ""
    if survey.get("qa"):
        qa_block = "\n学生额外回答的调研问题：\n" + "\n".join(
            f"- 问题：{q.get('question', '')}\n  回答：{q.get('answer', '')}"
            for q in survey["qa"]
        )
    return (
        "你是一个【学习规划算法】的理解层。你的职责是分析学生目标与调研回答，\n"
        "为后续的学习规划算法提供结构化输入。\n\n"
        "【重要前提判断】\n"
        "请先判断：学生的【学习目标】与下面的【知识点列表】是否属于同一学科/课程？\n"
        + (f"  - 学生已在目标中明确想学的是『{stated_subject}』。若下面知识点列表所属课程"
           f"与『{stated_subject}』并非【同一门具体课程】（即便同属一个领域，"
           f"例如模拟电子技术与数字电子技术），请将 target_kp_ids 和 weak_kp_ids "
           f"都设为空数组 []，并在 summary 中说明不匹配。\n" if stated_subject else "")
        + ("  - 如果【明显不相关】（例如目标说『算法设计与分析』，但知识点全是『门电路/触发器』），\n"
           "    请将 target_kp_ids 和 weak_kp_ids 都设为空数组 []，并在 summary 中说明不匹配。\n"
           "  - 如果【相关或无法确定】，则从列表中挑选最相关的知识点。\n\n")
        + "下面是一份由【用户上传的学习资料】中抽取出的知识点列表"
        "（kp_id | 标题 | 说明 | 别名）：\n\n"
        f"{kp_list}\n\n"
        "学生填写的调研信息如下（JSON）：\n"
        f"{json.dumps(survey, ensure_ascii=False, indent=2)}"
        f"{qa_block}\n\n"
        "【关于 depth 的推断】\n"
        "请综合『当前水平 current_level』与『期望 expectation_text』来定 depth（1基础巩固/2标准/3冲高分）：\n"
        "  - expectation_text 中的『考到 90 分 / 高分 / 学得很扎实 / 能讲给别人 / 精通』→ 偏向 depth=3；\n"
        "  - 『能应付考试 / 及格就行 / 差不多就行』→ 偏向 depth=1~2；\n"
        "  - 期望与当前水平差距越大，越需要 depth=3（投入更多练习量）。\n"
        "  - 若 expectation_text 为空，则仅依据 current_level 推断。\n\n"
        "请据这些信息推断学生的学习规划要素，并只输出如下 JSON"
        "（不要任何多余文字、不要 markdown 代码块）：\n"
        "{\n"
        '  "subject": "你识别出的学科名称（如：算法设计与分析/数电/马原等）",\n'
        '  "target_kp_ids": ["与目标最相关的知识点 kp_id，按优先级从高到低，最多6个；若目标与图谱不匹配则为空数组"],\n'
        '  "weak_kp_ids": ["从‘最担心/易卡住的部分’识别出的薄弱知识点 kp_id，可空数组"],\n'
        '  "intensity": { "depth": 1到3的整数（1基础巩固/2标准/3冲高分） },\n'
        '  "style_notes": "一句话说明如何根据讲解偏好调整学习节奏",\n'
        '  "summary": "用一句中文总结你对学生情况与目标的理解"\n'
        "}"
    )


def _extract_json(text: str) -> dict:
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    raw = m.group(1) if m else text
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no json found in LLM response")
    return json.loads(raw[start:end + 1])


def _call_llm(prompt: str, llm_config: dict, timeout: int = 60, retries: int = 1) -> str:
    body = json.dumps({
        "model": llm_config.get("model", "gpt-4o-mini"),
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{llm_config.get('base_url', 'https://api.openai.com/v1')}/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {llm_config.get('api_key', '')}",
        },
        method="POST",
    )
    last_err = None
    for _ in range(max(1, retries)):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"] or ""
        except Exception as e:  # 超时 / 网络抖动 → 重试
            last_err = e
    if last_err:
        raise last_err
    return ""


def understand_goal(survey: dict, llm_config: dict = None, knowledge_graph: dict = None) -> dict:
    """理解学生目标，返回结构化理解结果（含 source 字段标明 llm / rule）。

    参数：
        survey          : 学生 5 问调研 + 自由目标（见 README 输入契约）
        llm_config      : 可选 { api_key, base_url, model }，缺省读环境变量
        knowledge_graph : 动态知识图谱（来自用户上传资料、由后端拆出）。
                          不传则回退内置数电图谱做演示/兜底。
    返回：
        { target_kp_ids, weak_kp_ids, intensity, style_notes, summary, source, ... }
    """
    kg = normalize_knowledge_graph(knowledge_graph or load_default_graph())
    # 上游（plan_from_free_text）解析出的用户声明学科，用于让大模型做"是否为同一门课"的判定
    stated_subject = (survey or {}).get("_subject", "") or ""

    # 解析 LLM 配置来源
    cfg = llm_config or {}
    api_key = cfg.get("api_key") or os.environ.get("LLM_API_KEY")
    if not api_key:
        return _rule_fallback(survey, kg)

    config = {
        "api_key": api_key,
        "base_url": cfg.get("base_url") or os.environ.get("LLM_BASE_URL")
                    or "https://api.openai.com/v1",
        "model": cfg.get("model") or os.environ.get("LLM_MODEL") or "gpt-4o-mini",
    }

    try:
        content = _call_llm(_build_prompt(survey, kg, stated_subject=stated_subject), config)
        parsed = _extract_json(content)
        valid = {n["kp_id"] for n in kg.get("nodes", [])}
        parsed["target_kp_ids"] = [i for i in parsed.get("target_kp_ids", []) if i in valid][:6]
        parsed["weak_kp_ids"] = [i for i in parsed.get("weak_kp_ids", []) if i in valid]

        # 检测大模型是否判定「目标与图谱不匹配」（返回空目标列表）
        is_mismatch = len(parsed.get("target_kp_ids", [])) == 0
        if is_mismatch:
            # 不回退 rule_fallback（它也会从错误图谱里强行匹配出错误节点），
            # 而是保留大模型的判断，让调用方（generate_plan / interactive_test）
            # 根据 mismatch 标志决定如何处理。
            parsed["mismatch"] = True
            parsed["source"] = "llm"
            # 补充 subject 字段：优先用用户明确说出的学科
            if "subject" not in parsed or not parsed.get("subject"):
                parsed["subject"] = stated_subject
            return parsed

        parsed["intensity"] = parsed.get("intensity") or {"depth": 2}
        parsed["source"] = "llm"
        parsed["subject"] = parsed.get("subject", "")
        return parsed
    except Exception as e:  # 大模型失败不阻塞主流程，回退规则
        fb = _rule_fallback(survey, kg)
        fb["llm_error"] = str(e)
        return fb


# ─────────────────────────────────────────────────────────────────────────────
# 动态问卷生成（针对用户目标，由大模型量身提问，而非固定的 6 问）
# ─────────────────────────────────────────────────────────────────────────────

# 调研维度 → 最终映射回 survey 的标准字段
# （expectation = 自由描述的「学习期望」，无选项，由大模型自行解读成规划深度）
DIM_TO_SURVEY = {
    "level": "current_level",
    "weak": "weak_points_text",
    "expectation": "expectation_text",
    "style": "teaching_style",
    "time_minutes": "session_minutes",
    "period_days": "period_days",
}

_LEVEL_OPTIONS = ["完全没学", "听过课但不会做题", "掌握基础概念", "比较熟练想冲高分"]
_STYLE_OPTIONS = ["例子驱动", "题目驱动", "先讲概念再练习", "边做边讲"]

# ── 从目标文本中解析用户已经明确给出的信息（避免后续问卷重复提问）──
_CN_DIGIT = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
             "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_to_num(s: str):
    """把中文/阿拉伯数字词转成数值，支持 1-99、'半'、'十X'、'X十'、'X十Y'。"""
    s = s.strip()
    if not s:
        return None
    if "半" in s:
        return 0.5
    if s.isdigit():
        return int(s)
    if "十" in s:
        parts = s.split("十")
        tens = _CN_DIGIT.get(parts[0], 1) if parts[0] else 1
        ones = _CN_DIGIT.get(parts[1], 0) if len(parts) > 1 and parts[1] else 0
        return tens * 10 + ones
    return _CN_DIGIT.get(s, None)


def _num_before(text: str, unit_pattern: str):
    """在 text 中找 '数字 + 单位'，数字支持阿拉伯与中文两种写法。"""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:" + unit_pattern + ")", text)
    if m:
        return float(m.group(1))
    m = re.search(r"([零一二两三四五六七八九十半]+)\s*(?:" + unit_pattern + ")", text)
    if m:
        return _cn_to_num(m.group(1))
    return None


def _extract_target_score(text: str):
    """从目标文本抽取百分制目标分（如『考90分』『冲九十分』『85%』→ 90/85）。

    返回 int(0,150] 或 None。同时支持阿拉伯数字与中文数字。
    """
    g = text or ""
    # 1) 阿拉伯数字 + 分/%
    m = re.search(r"(\d{1,3})\s*(?:分|%)", g)
    if m:
        v = int(m.group(1))
    else:
        # 2) 中文数字 + 分（如『九十分』）
        m2 = re.search(r"([零一二两三四五六七八九十百]+)\s*分", g)
        v = _cn_to_num(m2.group(1)) if m2 else None
    if v is not None and 0 < v <= 150:
        return v
    return None


def _parse_goal_hints(goal: str) -> dict:
    """从学习目标文本中解析用户【已经明确给出】的规划参数。

    目的：若用户目标里已经说了「两周内学完」，就不必再在问卷里重复问
    「你希望几天内完成」。返回的键与 survey 字段对齐。

    返回示例：{"period_days": 14}  或  {"period_days": 14, "session_minutes": 120}
    """
    hints = {}
    g = goal or ""

    # 计划周期：天 / 周(星期/礼拜) / 月
    days = _num_before(g, r"天")
    weeks = _num_before(g, r"周|星期|礼拜")
    months = _num_before(g, r"个?月")
    period = None
    if days is not None:
        period = days
    elif weeks is not None:
        period = weeks * 7
    elif months is not None:
        period = months * 30
    if period is not None and period >= 1:
        hints["period_days"] = int(round(period))

    # 每次学习时长：需带「每次/每天/每日」等明确的“单次”语境，避免误判
    m = re.search(r"每(?:次|天|日|节)[^，。；、,.\s]{0,8}?(\d+(?:\.\d+)?)\s*(小时|分钟|分|min|h)", g, re.I)
    if not m:
        cm = re.search(r"每(?:次|天|日|节)[^，。；、,.\s]{0,8}?([零一二两三四五六七八九十半]+)\s*(小时|分钟|分)", g)
        if cm:
            val = _cn_to_num(cm.group(1))
            if val is not None:
                minutes = val * 60 if cm.group(2) == "小时" else val
                hints["session_minutes"] = int(round(minutes))
    else:
        val = float(m.group(1))
        unit = m.group(2).lower()
        minutes = val * 60 if unit in ("小时", "h") else val
        hints["session_minutes"] = int(round(minutes))

    # 目标分（百分制）：『考90分』『冲九十分』『85%』等
    ts = _extract_target_score(g)
    if ts is not None:
        hints["target_score"] = ts

    return hints


def _build_followup_prompt(goal: str, kg: dict, resolved: dict = None) -> str:
    """构建「动态问卷」提示词。

    设计定位（与用户负责「学习规划算法」一致）：
        大模型【先识别目标所属学科】，再基于学科常识，提出【有利于学习规划算法
        做计划】的问题——而不是考用户学科内容。

        例：与其问「你理解唯物辩证法吗」（这是考察内容），
        不如问「马原通常分哲学/政经/科社三块，规划时你希望重点突破哪一块」
        （这帮算法把时间分配到正确知识块）。

        问题的答案最终会喂给规划算法（决定深度、重点、排期、讲解形式），
        所以问题要服务于「如何排计划」，而非「测你会不会」。
    """
    kp_titles = "\n".join(
        f"- {n['kp_id']} | {n['title']}" + (f"（别名：{'/'.join(n['aliases'])}）" if n.get("aliases") else "")
        for n in kg.get("nodes", [])
    )
    resolved = resolved or {}
    skip_lines = ""
    if resolved:
        got = []
        if "period_days" in resolved:
            got.append(f"计划完成天数（period_days = {resolved['period_days']} 天）")
        if "session_minutes" in resolved:
            got.append(f"每次学习时长（time_minutes = {resolved['session_minutes']} 分钟）")
        if got:
            skip_lines = (
                "\n【★ 已从目标中获取的信息，禁止再重复提问 ★】\n"
                "用户在目标里已经明确说明了：" + "、".join(got) + "。\n"
                "因此【绝对不要】再生成这些维度的问题（不要再问『你希望几天内完成』"
                "或『每次能投入多少分钟』），只需针对【尚未获取】的其他维度提问。\n"
            )
    return (
        "你是一个【学习规划助手】。你的任务不是考察用户对学科内容的掌握，\n"
        "而是为【学习规划算法】收集制定每日练习计划所需的输入信息。\n\n"
        "用户的学习目标是：「" + goal + "」\n"
        + skip_lines + "\n"
        "【第一步：识别学科】\n"
        "请先判断该目标对应的学科/课程（如：马克思主义基本原理、计算机网络、高等数学、"
        "数据结构、英语、操作系统等），并在输出中返回你识别出的学科名称。\n\n"
        "【第二步：设计规划问题】\n"
        "基于你对这门学科的常识，提出 6 个【有助于学习规划】的追问。\n"
        "注意：你的问题是用来帮助规划算法安排练习的，不是用来考用户学科内容的。\n"
        "  - 好的问法（服务于排计划）：「马原一般分哲学/政经/科社三块，规划时你希望重点突破哪一块？」\n"
        "    （这帮算法决定时间分配到哪个知识块）\n"
        "  - 差的问法（考察内容，禁止）：「你理解唯物辩证法吗？」\n\n"
        "必须覆盖以下 6 个维度（每维度恰好一个，它们正是规划算法的输入字段）：\n"
        "  - level        : 用户当前基础水平 → 决定规划深度。单选，给 4 个选项。\n"
        "  - weak         : 用户最担心/易卡住的点 → 帮助算法确定重点投入的知识块。开放填空。\n"
        "  - expectation  : 用户对『学好这门课』的【期望/目标达成度】，让用户自由描述"
        "（如『考到 90 分』『学得很扎实能讲给别人』『能应付期末考试就行』）。"
        "这是开放填空、不出选项，且必须由规划算法的大模型自行解读其含义。\n"
        "  - style        : 偏好讲解与练习方式 → 影响算法组织的练习形式。单选，给 4 个选项。\n"
        "  - time_minutes : 每次可投入分钟数 → 算法的时间预算。开放填空（数字）。\n"
        "  - period_days  : 计划完成天数 → 算法排期的天数。开放填空（数字）。\n\n"
        "下面是一份【可选】的知识点列表（来自用户上传资料，kp_id | 标题）：\n\n"
        f"{kp_titles}\n\n"
        "使用规则：\n"
        "  - 若知识点与目标【明显相关】，可引用其中概念让问题更贴合；\n"
        "  - 若【不相关或为空】，请完全基于你对该学科的常识来设计，\n"
        "    不要出现无关学科的专有名词（如目标是『马原』，绝不能出现"
        "『数字逻辑』『门电路』『卡诺图』）。\n"
        "  - level / style 的 4 个选项固定为：\n"
        f"    level: {json.dumps(_LEVEL_OPTIONS, ensure_ascii=False)}\n"
        f"    style: {json.dumps(_STYLE_OPTIONS, ensure_ascii=False)}\n"
        "  - 禁止出考察学科具体内容的题目，问题要服务于「如何排计划」。\n\n"
        "只输出 JSON（不要 markdown 代码块）：\n"
        "{\n"
        '  "subject": "你识别出的学科名称",\n'
        '  "questions": [\n'
        '    {"id":"q1","dimension":"level","text":"...","type":"single","options":' + json.dumps(_LEVEL_OPTIONS, ensure_ascii=False) + '},\n'
        '    {"id":"q2","dimension":"weak","text":"...","type":"open"},\n'
        '    {"id":"q3","dimension":"expectation","text":"...","type":"open"},\n'
        '    {"id":"q4","dimension":"style","text":"...","type":"single","options":' + json.dumps(_STYLE_OPTIONS, ensure_ascii=False) + '},\n'
        '    {"id":"q5","dimension":"time_minutes","text":"...","type":"open"},\n'
        '    {"id":"q6","dimension":"period_days","text":"...","type":"open"}\n'
        "  ]\n"
        "}"
    )


def _rule_followups(goal: str) -> dict:
    """无大模型时，生成不写死学科词的通用追问。"""
    return {
        "source": "rule",
        "subject": "",
        "questions": [
            {"id": "q1", "dimension": "level", "text": "你现在这门课的基础大概是？",
             "type": "single", "options": _LEVEL_OPTIONS},
            {"id": "q2", "dimension": "weak",
             "text": f"针对「{goal}」，你最担心或最容易卡住的是哪部分？", "type": "open"},
            {"id": "q3", "dimension": "expectation",
             "text": f"你对「{goal}」的期望是什么？自由描述，例如：考到 90 分 / 学得很扎实能讲给别人 / 能应付期末考试就行。",
             "type": "open"},
            {"id": "q4", "dimension": "style", "text": "你更喜欢哪种讲解方式？",
             "type": "single", "options": _STYLE_OPTIONS},
            {"id": "q5", "dimension": "time_minutes", "text": "你每次大概能投入多少分钟学习？",
             "type": "open"},
            {"id": "q6", "dimension": "period_days", "text": "你希望在多少天内完成这个目标？",
             "type": "open"},
        ],
    }


def ask_followups(goal: str, knowledge_graph: dict = None, llm_config: dict = None) -> dict:
    """根据学习目标 + 知识图谱，生成【动态问卷】。

    返回：
        { "source": "llm" | "rule",
          "subject": "大模型识别出的学科名称（rule 回退时为空）",
          "resolved": {"period_days"?: int, "session_minutes"?: int},
              # 从目标文本里已解析出的信息；对应维度的问题会被自动移除，避免重复提问
          "questions": [
             {"id","dimension","text","type","options?"}, ...
          ] }
    维度固定为 level/weak/style/time_minutes/period_days，供调用方映射回 survey 标准字段。
    问题定位：为「学习规划算法」收集排计划所需的输入，而非考察学科内容。
    无 key 或调用失败 → 自动回退通用追问，不阻塞流程。
    """
    # 先解析目标里【已明确给出】的信息，用于跳过重复提问
    resolved = _parse_goal_hints(goal)

    result = _generate_followups(goal, knowledge_graph, llm_config, resolved)

    # 确定性过滤：已从目标解析到的维度，不再重复提问（双保险，不依赖大模型是否听话）
    drop_dims = set()
    if "period_days" in resolved:
        drop_dims.add("period_days")
    if "session_minutes" in resolved:
        drop_dims.add("time_minutes")
    if drop_dims:
        result["questions"] = [
            q for q in result["questions"] if q.get("dimension") not in drop_dims
        ]
    result["resolved"] = resolved
    return result


def _generate_followups(goal: str, knowledge_graph=None, llm_config=None,
                        resolved: dict = None) -> dict:
    """内部：实际生成问卷（LLM 优先，失败回退规则）。不做 resolved 过滤。"""
    kg = normalize_knowledge_graph(knowledge_graph or load_default_graph())
    cfg = llm_config or {}
    api_key = cfg.get("api_key") or os.environ.get("LLM_API_KEY")
    if not api_key:
        return _rule_followups(goal)

    config = {
        "api_key": api_key,
        "base_url": cfg.get("base_url") or os.environ.get("LLM_BASE_URL")
                    or "https://api.openai.com/v1",
        "model": cfg.get("model") or os.environ.get("LLM_MODEL") or "gpt-4o-mini",
    }
    try:
        content = _call_llm(_build_followup_prompt(goal, kg, resolved), config)
        parsed = _extract_json(content)
        qs = parsed.get("questions", [])
        # 容错：补全缺省字段、过滤非法维度
        valid = []
        for i, q in enumerate(qs):
            dim = q.get("dimension")
            if dim not in DIM_TO_SURVEY:
                continue
            q.setdefault("id", f"q{i + 1}")
            q.setdefault("type", "open")
            valid.append(q)
        if not valid:
            return _rule_followups(goal)
        return {"source": "llm", "subject": parsed.get("subject", ""), "questions": valid}
    except Exception:
        return _rule_followups(goal)


# ─────────────────────────────────────────────────────────────────────────────
# 单文本框入口（前端只给一个文本框：用户自由写要求，后端传图谱）
# ─────────────────────────────────────────────────────────────────────────────

# 信息不全时的默认值，保证算法始终能产出计划（除非连目标都说不清）
_DEFAULT_SURVEY = {
    # 注意：以下字段用户【未提及】时必须为空/null，绝对不能编造默认值！
    # 规划引擎（planner）会在运行时用合理的默认值兜底（如 period_days→14, session_minutes→90）。
    # 这里留空是为了让展示层能区分"用户说了"和"算法自己填的"。
    "current_level": "",           # 用户未提水平 → 空字符串（非"听过课但不会做题"）
    "weak_points_text": "",
    "expectation_text": "",
    "teaching_style": "",          # 用户未提风格 → 空字符串（非"先讲概念再练习"）
    "session_minutes": None,       # 用户未提时长 → None（非 90）
    "period_days": None,            # 用户未提周期 → None（非 14）
}


def _build_extract_prompt(user_text: str, kg: dict) -> str:
    """让大模型从用户的【自由文本】一次性解析出规划所需的所有字段。

    与 ask_followups 的区别：
        - ask_followups 是『算法问、用户分步答』的多步问卷（需要一个问卷页承载）；
        - 本函数是『用户在【一个文本框】里已经写了一段话』，大模型直接抽取结构化字段，
          不再反向提问。这正是前端只有单文本框时的中和方案：靠大模型理解，不靠死代码问卷。
    """
    kp_titles = "\n".join(
        f"- {n['kp_id']} | {n['title']}" + (f"（别名：{'/'.join(n['aliases'])}）" if n.get("aliases") else "")
        for n in kg.get("nodes", [])
    )
    return (
        "你是一个【学习规划算法】的解析层。用户在【一个文本框】里自由写下自己的学习要求"
        "（可能包含：想学的科目/目标、当前基础、薄弱点、期望达成度、可投入时间、计划周期等）。\n"
        "请一次性把这段话解析成结构化字段，不要反问、不要 markdown 代码块。\n\n"
        "用户原文：「" + user_text + "」\n\n"
        "下面是一份【可选】的知识点列表（来自用户上传资料，kp_id | 标题）：\n\n"
        f"{kp_titles}\n\n"
        "【第一步：识别学科】先在输出 subject 里给出你识别出的学科/课程名"
        "（如：高等数学、计算机网络、算法设计与分析、马克思主义基本原理等）。\n\n"
        "【第二步：解析字段】\n"
        "【★ 关键原则 ★】用户原文中【没有明确提到】的字段，必须给 null 或空字符串。\n"
        "绝对不要凭空编造默认值！例如用户没说水平，不能填『听过课但不会做题』；\n"
        "没说时长，不能编一个数字。宁可给 null 让算法自行兜底，也不要替用户瞎猜。\n\n"
        "  - goal              : 规范化的学习目标（一句话，保留用户原意，如『两周内学完高数』）。\n"
        "  - current_level     : 仅当文本明确提到基础/水平时，从四选一提取；"
        "没提则给 null（不要编造）。\n"
        "    选项：完全没学 / 听过课但不会做题 / 掌握基础概念 / 比较熟练想冲高分\n"
        "  - weak_points_text  : 用户提到的薄弱/易卡点，原样提取；没有则空字符串。\n"
        "  - expectation_text  : 用户对『学好』的期望/达成度，原样提取（如『考到90分』『学得很扎实』）；没有则空字符串。\n"
        "  - teaching_style    : 仅当文本明确提到偏好时，从四选一提取；"
        "没提则给 null（不要编造）。\n"
        "    选项：例子驱动 / 题目驱动 / 先讲概念再练习 / 边做边讲\n"
        "  - session_minutes   : 每次可投入分钟数（整数）；文本没提则给 null。\n"
        "  - period_days       : 计划完成天数（整数，『两周』=14、『一个月』=30）；文本没提则给 null。\n"
        "  - summary           : 用一句中文总结你对学生情况与目标的理解。\n\n"
        "【关于 expectation 的解读】expectation_text 只需原样提取用户的描述，"
        "不要替用户下结论（depth 由后续规划层推断）。\n\n"
        "只输出 JSON：\n"
        "{\n"
        '  "subject": "学科名",\n'
        '  "goal": "...",\n'
        '  "current_level": "...",\n'
        '  "weak_points_text": "...",\n'
        '  "expectation_text": "...",\n'
        '  "teaching_style": "...",\n'
        '  "session_minutes": 整数或null,\n'
        '  "period_days": 整数或null,\n'
        '  "summary": "..."\n'
        "}"
    )


def _rule_pick(text: str, keywords) -> str:
    """规则兜底：从自由文本里抓第一个关键词之后的短片段（薄弱点/期望描述）。"""
    for kw in keywords:
        i = text.find(kw)
        if i >= 0:
            rest = text[i + len(kw):]
            m = re.search(r"^\s*([^，。；、,.\n]{1,20})", rest)
            if m:
                return m.group(1).strip()
    return ""


def _extract_survey_from_text(user_text: str, kg: dict, llm_config: dict) -> tuple:
    """调用大模型把自由文本解析成标准 survey dict（含确定性兜底）。

    返回 (survey, subject)。无 key / 调用失败 → 规则解析（不阻塞主流程）。
    """
    api_key = (llm_config or {}).get("api_key") or os.environ.get("LLM_API_KEY")
    survey = dict(_DEFAULT_SURVEY)
    survey["goal"] = user_text.strip()

    if not api_key:
        hints = _parse_goal_hints(user_text)
        survey.update(hints)
        weak = _rule_pick(user_text, ["最怕", "怕", "卡在", "薄弱", "不会", "搞不懂", "总搞混", "容易错", "卡壳"])
        if weak:
            survey["weak_points_text"] = weak
        exp = _rule_pick(user_text, ["考到", "学到", "目标", "期望", "想达到", "希望"])
        if exp:
            survey["expectation_text"] = exp
        survey["summary"] = "（规则兜底）未启用大模型，已按关键词解析。"
        return survey, ""

    config = {
        "api_key": api_key,
        "base_url": (llm_config or {}).get("base_url") or os.environ.get("LLM_BASE_URL")
                    or "https://api.openai.com/v1",
        "model": (llm_config or {}).get("model") or os.environ.get("LLM_MODEL") or "gpt-4o-mini",
    }
    try:
        content = _call_llm(_build_extract_prompt(user_text, kg), config)
        parsed = _extract_json(content)
        subject = (parsed.get("subject") or "").strip()
        lvl = parsed.get("current_level")
        if lvl in _LEVEL_OPTIONS:
            survey["current_level"] = lvl
        sty = parsed.get("teaching_style")
        if sty in _STYLE_OPTIONS:
            survey["teaching_style"] = sty
        if parsed.get("weak_points_text"):
            survey["weak_points_text"] = parsed["weak_points_text"]
        if parsed.get("expectation_text"):
            survey["expectation_text"] = parsed["expectation_text"]
        if isinstance(parsed.get("session_minutes"), int) and parsed["session_minutes"] > 0:
            survey["session_minutes"] = parsed["session_minutes"]
        if isinstance(parsed.get("period_days"), int) and parsed["period_days"] > 0:
            survey["period_days"] = parsed["period_days"]
        if parsed.get("goal"):
            survey["goal"] = parsed["goal"]
        # 确定性兜底：大模型可能漏掉的 period/time，用规则从原文补回（与去重提问同源保障）
        hints = _parse_goal_hints(user_text)
        for k in ("period_days", "session_minutes"):
            if k in hints and (not isinstance(survey.get(k), int) or survey.get(k) in (None, 0)):
                survey[k] = hints[k]
        survey["summary"] = parsed.get("summary", "")
        return survey, subject
    except Exception:
        hints = _parse_goal_hints(user_text)
        survey.update(hints)
        survey["summary"] = "（大模型解析失败，已回退规则解析）"
        return survey, ""


def _build_match_prompt(subject: str, graph_course: str, node_titles=None) -> str:
    """让大模型判断『用户想学的学科』与『知识图谱所属课程』是否为同一门课。

    设计要点（对应你的要求——让大模型发挥作用，而非写死的字符串匹配）：
        把"课程名 + 图谱里实际有哪些知识点"一起交给大模型，由它基于实质内容判断。
        只给抽象课程名时，模型容易按大类（"都叫电子技术"）误判为匹配；
        把图谱知识点（如"门电路/触发器/卡诺图"）摆出来，模型就能看出这明显是数电，
        与"模拟电子技术"是两门不同的课 → 不匹配。无需硬编码任何学科词。
    """
    titles_text = ""
    if node_titles:
        shown = "、".join(t for t in node_titles if t)
        if shown:
            titles_text = f"\n系统图谱包含的知识点（节选）：{shown}\n"
    return (
        "你是一个【课程匹配器】。请判断：学生想学的学科，与系统当前知识图谱是否属于"
        "【同一门具体课程】（图谱内容能否直接用于该学生的学习目标）。\n\n"
        f"学生想学的学科：{subject}\n"
        f"系统图谱课程名：{graph_course}\n"
        f"{titles_text}\n"
        "判断规则：\n"
        "  1. 只有两门课程指向【同一门具体课程】才算匹配。\n"
        "  2. 即使同属一个大领域，只要是两门不同的课，就判为【不匹配】。\n"
        "     例：『模拟电子技术』和『数字电子技术』都属“电子技术”大类，但内容完全不同 → 不匹配。\n"
        "     例：『数字电子技术基础』和『数字电子技术』是同一门课的不同叫法 → 匹配。\n"
        "  3. 重点对比“学生学科”与“图谱知识点内容”是否一致：\n"
        "     若图谱知识点明显属于另一门课（例如图谱全是门电路/触发器/卡诺图，而学生想学的是模拟电子），判【不匹配】。\n"
        "  4. 若学生说的是大类（如“电子技术”）而图谱是其中某一门具体课，通常判【不匹配】。\n\n"
        "只输出一个词：匹配 / 不匹配。"
    )


def _parse_match_decision(content: str) -> bool:
    """从大模型的回答里解析匹配结论。True=匹配，False=不匹配。

    安全优先：只要含否定词就判不匹配；含糊不清（既无肯定也无否定）也判不匹配——
    因为"把错误学科的内容塞给用户"的代价，远大于"多调用一次大模型生成临时图谱"。
    """
    c = (content or "").strip()
    if not c:
        return False
    if any(k in c for k in ("不匹配", "不是同一", "不同课程", "不一致",
                              "不是同一门", "不相关", "无关", "另一门", "不是一门")):
        return False
    if any(k in c for k in ("匹配", "同一门", "一致", "是同一", "相关")):
        return True
    return False  # 含糊不清 → 保守判不匹配


def check_subject_match(subject: str, graph_course: str, llm_config: dict = None,
                        kg: dict = None) -> bool:
    """用智谱大模型判断学科是否匹配（替代写死的字符串匹配）。

    返回 True=匹配（直接用现有图谱规划）；False=不匹配（调用方应改用对应学科的临时图谱）。
    无 key / 调用失败 → 保守返回 True（不拦截；无 key 时也无法生成临时图谱）。
    """
    if not subject or not graph_course:
        return True  # 信息不足，不拦截，交由后续流程处理
    api_key = (llm_config or {}).get("api_key") or os.environ.get("LLM_API_KEY")
    if not api_key:
        return True  # 无 LLM 时无法智能判别，也不强行生成图谱（无 key 本就不能生成）
    config = {
        "api_key": api_key,
        "base_url": (llm_config or {}).get("base_url") or os.environ.get("LLM_BASE_URL")
                    or "https://api.openai.com/v1",
        "model": (llm_config or {}).get("model") or os.environ.get("LLM_MODEL") or "gpt-4o-mini",
    }
    # 取图谱知识点标题，作为给大模型的实质判断依据（避免只凭课程名按大类误判）
    node_titles = []
    if kg:
        node_titles = [n.get("title", "") for n in kg.get("nodes", [])][:15]
    try:
        content = _call_llm(_build_match_prompt(subject, graph_course, node_titles), config)
        return _parse_match_decision(content)
    except Exception:
        return True  # 大模型失败不阻塞，保守放行


def _is_goal_clear(subject: str, user_text: str) -> bool:
    """判断用户是否说清了『想学什么』。说清则无需澄清，直接规划。

    仅当连『学科/目标』都识别不出时才需要澄清——这正是混合式『只关键缺失才问』的边界。
    """
    if subject:
        return True
    # 无 subject 时：若至少解析出了周期/时长，说明文本信息量足够、只是 LLM 没回 subject，放行
    if _parse_goal_hints(user_text):
        return True
    return False


# ─────────────────────────────────────────────────────────────────────────────
# 性能优化：合并「解析自由文本」+「理解知识点」为单次 LLM 调用
# （原流程：extract 1次 + generate_plan 内部 understand_goal 第2次，两次往返；
#  现合并为1次，并把 understanding 透传给 generate_plan，避免其内部再调 LLM）
# ─────────────────────────────────────────────────────────────────────────────

def _build_extract_and_understand_prompt(user_text: str, kg: dict) -> str:
    """让大模型在同一次调用里完成：①解析结构化字段 ②从图谱挑目标/薄弱知识点。"""
    kp_list = "\n".join(
        f"- {n['kp_id']} | {n['title']} | {n.get('desc', '')}"
        f"{(' | 别名:' + '/'.join(n['aliases'])) if n.get('aliases') else ''}"
        for n in kg.get("nodes", [])
    )
    return (
        "你是一个【学习规划算法】的解析层（同时承担理解职责）。用户在【一个文本框】里自由写下学习要求。\n"
        "请一次性完成两件事：(1) 解析结构化字段；(2) 从下方知识点列表中挑选与目标相关的知识点。\n\n"
        "用户原文：「" + user_text + "」\n\n"
        "知识点列表（kp_id | 标题 | 说明 | 别名）：\n" + kp_list + "\n\n"
        "【第一步：识别学科】在 subject 字段给出识别出的学科/课程名。\n\n"
        "【第二步：解析字段】用户未明确提及的字段必须给 null 或空字符串，绝不编造默认值。\n"
        "  - goal              : 规范化学习目标（一句话，保留原意）。\n"
        "  - current_level     : 仅当文本明确提到基础/水平时从四选一提取"
        "（完全没学/听过课但不会做题/掌握基础概念/比较熟练想冲高分），否则 null。\n"
        "  - weak_points_text  : 用户提到的薄弱/易卡点原样提取；无则空字符串。\n"
        "  - expectation_text  : 期望/达成度原样提取；无则空字符串。\n"
        "  - teaching_style    : 仅当文本明确提到偏好时从四选一提取"
        "（例子驱动/题目驱动/先讲概念再练习/边做边讲），否则 null。\n"
        "  - session_minutes   : 每次可投入分钟数整数；无则 null。\n"
        "  - period_days       : 计划完成天数整数（两周=14、一个月=30）；无则 null。\n"
        "  - summary           : 一句中文总结对学生情况与目标的理解。\n\n"
        "【第三步：挑选知识点】从上方知识点列表中挑选与目标最相关的 kp_id"
        "（最多6个，按优先级从高到低；若用户目标与列表明显不属于同一学科/课程，"
        "则 target_kp_ids 与 weak_kp_ids 都设为空数组 []）。\n"
        "  - target_kp_ids : 与目标最相关的知识点 kp_id 列表。\n"
        "  - weak_kp_ids   : 从『最担心/易卡住的部分』识别出的薄弱知识点 kp_id，可空。\n"
        "  - intensity     : {depth: 1基础巩固/2标准/3冲高分}，综合 current_level 与 expectation_text 推断。\n"
        "  - style_notes   : 一句话说明如何根据讲解偏好调整学习节奏。\n\n"
        "只输出 JSON（不要 markdown 代码块）：\n"
        "{\n"
        '  "subject": "学科名",\n'
        '  "goal": "...",\n'
        '  "current_level": "..."|null,\n'
        '  "weak_points_text": "...",\n'
        '  "expectation_text": "...",\n'
        '  "teaching_style": "..."|null,\n'
        '  "session_minutes": 整数|null,\n'
        '  "period_days": 整数|null,\n'
        '  "target_score": 整数|null（百分制目标分，如『考90分』→90；没提则 null），\n'
        '  "summary": "...",\n'
        '  "target_kp_ids": [...],\n'
        '  "weak_kp_ids": [...],\n'
        '  "intensity": {"depth": 1到3},\n'
        '  "style_notes": "..."\n'
        "}"
    )


def _extract_and_understand(user_text: str, kg: dict, llm_config: dict) -> tuple:
    """合并调用：一次 LLM 同时解析 survey 字段 + 理解出知识点，返回 (survey, understanding, subject)。

    无 key / 调用失败 → 回退规则解析（不阻塞主流程）。逻辑与原有的
    _extract_survey_from_text + understand_goal 两函数保持一致。
    """
    api_key = (llm_config or {}).get("api_key") or os.environ.get("LLM_API_KEY")
    survey = dict(_DEFAULT_SURVEY)
    survey["goal"] = user_text.strip()

    if not api_key:
        hints = _parse_goal_hints(user_text)
        survey.update(hints)
        weak = _rule_pick(user_text, ["最怕", "怕", "卡在", "薄弱", "不会", "搞不懂", "总搞混", "容易错", "卡壳"])
        if weak:
            survey["weak_points_text"] = weak
        exp = _rule_pick(user_text, ["考到", "学到", "目标", "期望", "想达到", "希望"])
        if exp:
            survey["expectation_text"] = exp
        survey["summary"] = "（规则兜底）未启用大模型，已按关键词解析。"
        understanding = _rule_fallback(survey, kg)
        return survey, understanding, ""

    config = {
        "api_key": api_key,
        "base_url": (llm_config or {}).get("base_url") or os.environ.get("LLM_BASE_URL")
                    or "https://api.openai.com/v1",
        "model": (llm_config or {}).get("model") or os.environ.get("LLM_MODEL") or "gpt-4o-mini",
    }
    try:
        content = _call_llm(_build_extract_and_understand_prompt(user_text, kg), config)
        parsed = _extract_json(content)
        subject = (parsed.get("subject") or "").strip()

        # --- 解析 survey 字段（与原 _extract_survey_from_text 的 LLM 分支一致）---
        lvl = parsed.get("current_level")
        if lvl in _LEVEL_OPTIONS:
            survey["current_level"] = lvl
        sty = parsed.get("teaching_style")
        if sty in _STYLE_OPTIONS:
            survey["teaching_style"] = sty
        if parsed.get("weak_points_text"):
            survey["weak_points_text"] = parsed["weak_points_text"]
        if parsed.get("expectation_text"):
            survey["expectation_text"] = parsed["expectation_text"]
        if isinstance(parsed.get("session_minutes"), int) and parsed["session_minutes"] > 0:
            survey["session_minutes"] = parsed["session_minutes"]
        if isinstance(parsed.get("period_days"), int) and parsed["period_days"] > 0:
            survey["period_days"] = parsed["period_days"]
        if isinstance(parsed.get("target_score"), int) and 0 < parsed["target_score"] <= 150:
            survey["target_score"] = parsed["target_score"]
        if parsed.get("goal"):
            survey["goal"] = parsed["goal"]
        hints = _parse_goal_hints(user_text)
        for k in ("period_days", "session_minutes", "target_score"):
            if k in hints and (not isinstance(survey.get(k), int) or survey.get(k) in (None, 0)):
                survey[k] = hints[k]
        survey["summary"] = parsed.get("summary", "")

        # --- 构建 understanding（与原 understand_goal 的 LLM 分支一致）---
        valid = {n["kp_id"] for n in kg.get("nodes", [])}
        target = [i for i in parsed.get("target_kp_ids", []) if i in valid][:6]
        weak = [i for i in parsed.get("weak_kp_ids", []) if i in valid]
        understanding = {
            "target_kp_ids": target,
            "weak_kp_ids": weak,
            "intensity": parsed.get("intensity") or {"depth": 2},
            "style_notes": parsed.get("style_notes", ""),
            "summary": parsed.get("summary", ""),
            "source": "llm",
            "subject": subject,
        }
        if len(target) == 0:
            understanding["mismatch"] = True
        return survey, understanding, subject
    except Exception:
        hints = _parse_goal_hints(user_text)
        survey.update(hints)
        survey["summary"] = "（大模型解析失败，已回退规则解析）"
        understanding = _rule_fallback(survey, kg)
        return survey, understanding, ""


# 临时图谱缓存：学科→图谱，避免同一学科重复调用大模型生成（最慢的一步，可达 60s+）
_FALLBACK_GRAPH_CACHE: dict = {}


def _get_fallback_graph(subject: str, goal: str, llm_config: dict) -> dict:
    """带缓存的临时图谱生成。相同学科第二次起直接命中缓存，省去数十秒 LLM 生成。"""
    key = (subject or "").strip()
    if key and key in _FALLBACK_GRAPH_CACHE:
        cached = _FALLBACK_GRAPH_CACHE[key]
        if cached.get("nodes"):
            return cached
    g = _generate_fallback_graph(subject, goal, llm_config)
    if key:
        _FALLBACK_GRAPH_CACHE[key] = g
    return g


def plan_from_free_text(user_text: str, knowledge_graph: dict = None,
                       llm_config: dict = None, user_id=None,
                       proficiency: dict = None, course_mastery: float = None) -> dict:
    """单文本框入口（前端只给一个文本框的场景）。

    前端传：user_text（文本框里用户自由写的要求）+ knowledge_graph（后端解析好的图谱）。
    算法内部：
        1) 大模型一次性解析出所有规划字段（当前水平/薄弱点/期望/讲解方式/时长/周期）；
        2) 只有关键信息（学科/目标）说不清时，才返回澄清问题
           （status='need_clarification'），供前端【同页文本框下方】展示，
           用户继续在同一文本框补充后再次调用即可，不跳独立问卷页；
        3) 信息足够则直接调用 generate_plan 出计划（status='ok'）。

    返回：
        status='ok'                → 含 subject / survey / plan（完整练习计划）
        status='need_clarification'→ 含 subject / missing / questions（规划导向澄清问题）/ survey（已解析部分）
    """
    kg = normalize_knowledge_graph(knowledge_graph or load_default_graph())

    # ★ 性能优化：合并「解析文本 + 理解知识点」为单次 LLM 调用，
    #   并把 understanding 透传给 generate_plan，避免其内部再调一次 understand_goal。
    survey, understanding, subject = _extract_and_understand(user_text, kg, llm_config or {})
    survey["_subject"] = subject

    # 只有关键信息（想学什么）说不清才澄清；其余字段缺失用默认值兜底，直接出计划
    if not _is_goal_clear(subject, user_text):
        followups = ask_followups(user_text, knowledge_graph=kg, llm_config=llm_config)
        # 澄清聚焦在『目标/学科』相关维度，避免一上来甩一堆题
        questions = [q for q in followups.get("questions", [])
                     if q.get("dimension") in ("level", "weak", "expectation", "period_days")]
        if not questions:
            questions = followups.get("questions", [])
        return {
            "status": "need_clarification",
            "subject": subject,
            "missing": ["goal"],
            "questions": questions,
            "survey": survey,
        }

    from .planner import generate_plan

    # 用大模型判定"用户学科"与"图谱课程"是否匹配（替代写死的字符串对）
    graph_course = (kg.get("course") or "").strip()
    active_kg = kg  # 实际用于规划的图谱（可能被替换为临时图谱）
    used_fallback = False

    if subject and graph_course and not check_subject_match(subject, graph_course, llm_config, kg):
        # 学科不匹配 → 取（带缓存的）对应学科临时图谱；命中缓存时省去数十秒 LLM 生成
        fallback_kg = _get_fallback_graph(subject, user_text, llm_config or {})
        if fallback_kg.get("nodes"):
            active_kg = fallback_kg
            used_fallback = True
            # 用临时图谱重新理解（基于已解析的 survey 挑该学科知识点）
            understanding = understand_goal(survey, llm_config=llm_config, knowledge_graph=active_kg)

    plan = generate_plan(survey, knowledge_graph=active_kg, understanding=understanding,
                        llm_config=llm_config, user_id=user_id,
                        proficiency=proficiency, course_mastery=course_mastery)

    if used_fallback:
        plan["fallback_graph"] = True

    return {
        "status": "ok",
        "subject": subject,
        "survey": survey,
        "plan": plan,
    }


# ── 临时图谱生成（图谱不匹配时的 LLM 兜底）────────────────────────────────

def _build_fallback_graph_prompt(subject: str, goal: str) -> str:
    """让大模型根据识别出的学科，生成一份简化的知识图谱 JSON。"""
    return (
        "你是一个学习规划系统的知识图谱构建器。\n\n"
        f"用户想学习「{subject}」，具体目标：「{goal}」。\n\n"
        "请为这门课程生成一份【简化知识图谱】（JSON），包含 6~10 个核心知识点节点，"
        "按学习顺序排列（有前置依赖关系）。\n\n"
        "输出格式（严格 JSON，不要 markdown）：\n"
        "{\n"
        '  "course": "' + subject + '",\n'
        '  "nodes": [\n'
        '    {\n'
        '      "kp_id": "短英文标识（如 java_syntax）",\n'
        '      "title": "中文名称",\n'
        '      "aliases": ["别名1","别名2"],\n'
        '      "prereqs": ["前置知识点的kp_id列表，无前置则空数组"],\n'
        '      "difficulty": 1~3的整数（1基础/2中等/3较难）,\n'
        '      "study_min": 建议学习分钟数（30~90）,\n'
        '      "q_count": 建议练习题数（5~15）,\n'
        '      "cognitive": "记忆/理解/应用/分析"之一,\n'
        '      "desc": "一句话描述"\n'
        "    }\n"
        "  ]\n"
        "}\n\n"
        "要求：\n"
        "  - 知识点必须是该学科的核心内容，不要泛泛而谈。\n"
        "  - 生成的知识点必须【严格属于「" + subject + "」这一门课】，"
        "不要混入其他课程（尤其是名称相近但不同的课）的内容。\n"
        "  - prereqs 要合理：后面的知识点依赖前面的。\n"
        "  - difficulty / study_min / q_count 要符合实际学习量。"
    )


def _generate_fallback_graph(subject: str, goal: str, llm_config: dict) -> dict:
    """调用大模型生成指定学科的临时知识图谱。失败时返回空图谱。"""
    api_key = (llm_config or {}).get("api_key") or os.environ.get("LLM_API_KEY")
    if not api_key:
        return {"course": subject, "nodes": []}
    config = {
        "api_key": api_key,
        "base_url": (llm_config or {}).get("base_url") or os.environ.get("LLM_BASE_URL")
                    or "https://api.openai.com/v1",
        "model": (llm_config or {}).get("model") or os.environ.get("LLM_MODEL") or "gpt-4o-mini",
    }
    try:
        # 生成完整图谱 JSON 输出量大，给足超时并允许重试（glm-4-flash 生成较慢）
        content = _call_llm(_build_fallback_graph_prompt(subject, goal), config,
                            timeout=60, retries=1)
        parsed = _extract_json(content)
        nodes = parsed.get("nodes", [])
        if nodes and isinstance(nodes, list) and len(nodes) >= 3:
            return {
                "course": parsed.get("course") or subject,
                "nodes": nodes,
            }
    except Exception:
        pass
    return {"course": subject, "nodes": []}
