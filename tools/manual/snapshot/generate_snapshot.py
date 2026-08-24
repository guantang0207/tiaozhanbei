"""生成『练习规划算法』纯静态快照 HTML（不依赖后端，可双击打开）。

它调用真实算法 produce 两份数据：
  ① 目标熟练度(0~3)规划（需求1）
  ② 按前一天熟练度动态调整第二天（需求2）
并内嵌为 JSON，前端用内联 JS 渲染表格。
"""
import html
import os

from packages.planning_algo import generate_plan, adjust_plan_by_progress, load_default_graph
from packages.planning_algo.knowledge_graph import compute_compliance_rate

KG = load_default_graph()

# ---------- 需求1：目标熟练度规划 ----------
survey = {
    "goal": "学完数字电子技术基础",
    "current_level": "完全没学",
    "period_days": 30,
    "session_minutes": 120,
}
plan = generate_plan(survey, knowledge_graph=KG)
comp = compute_compliance_rate(plan, KG)

# ---------- 需求2：动态调整第二天 ----------
tp = plan["target_proficiency"]
# 取前 6 个目标点，其中 3 个低于目标模拟「前一天未达标」
items = list(tp.items())[:6]
progress = []
for i, (kp, tgt) in enumerate(items):
    v = max(0, tgt - 1) if i < 3 else tgt
    progress.append({"kp_id": kp, "proficiency": v})
adj_plan = adjust_plan_by_progress(plan, progress, previous_day=1, knowledge_graph=KG)
adj_comp = compute_compliance_rate(adj_plan, KG)

DATA = {
    "survey": survey,
    "plan": plan,
    "compliance": comp,
    "progress": progress,
    "adj_plan": adj_plan,
    "adj_compliance": adj_comp,
    "all_met_plan": adjust_plan_by_progress(plan, [{"kp_id": k, "proficiency": v} for k, v in tp.items()], previous_day=1, knowledge_graph=KG),
}


def esc(s):
    return html.escape(str(s))


def task_rows(tasks):
    rows = []
    for t in sorted(tasks, key=lambda x: x["day"]):
        tgt = f'{t.get("target_proficiency")}/3' if t.get("target_proficiency") is not None else "-"
        cur = f'{t.get("current_proficiency")}/3' if t.get("current_proficiency") is not None else "-"
        crit = esc(t.get("completion_criteria", "") or "")
        cls = "pill " + {
            "新学": "p-new",
            "薄弱巩固": "p-weak",
            "前置补齐": "p-pre",
        }.get(t.get("type", ""), "")
        done = ' style="opacity:.45"' if t.get("status") == "done" else ""
        rows.append(
            f'<tr{done}><td>{t["day"]}</td><td>{(esc(",".join(t.get("kp_ids", []))))}</td>'
            f'<td><span class="{cls}">{esc(t.get("type",""))}</span></td>'
            f'<td>{tgt}</td><td>{cur}</td><td style="font-size:11px;color:#556">{crit}</td></tr>'
        )
    return "\n".join(rows)


def metrics_card(p, c, extra=None):
    q = p.get("quality_status")
    qcls = "ok" if q == "passed" else ("warn" if q == "partial_success" else "bad")
    cq = c.get("compliance_rate")
    ccls = "ok" if (cq is not None and cq >= 100) else ("warn" if (cq is not None and cq >= 90) else "bad")
    cov = p.get("coverage", {})
    extra = extra or ""
    return f"""
    <div class="metrics">
      <div class="metric"><div class="k">质量状态</div><div class="v"><span class="badge {qcls}">{esc(q or '-')}</span></div></div>
      <div class="metric"><div class="k">前置合规率</div><div class="v"><span class="badge {ccls}">{cq if cq is not None else '-'}%</span></div></div>
      <div class="metric"><div class="k">知识点覆盖率</div><div class="v">{(cov.get('coverage_rate')*100 if cov.get('coverage_rate') is not None else '-'):.0f}%</div></div>
      <div class="metric"><div class="k">目标点数</div><div class="v">{len(p.get('target_proficiency',{}))}</div></div>
      <div class="metric"><div class="k">任务总数</div><div class="v">{len(p.get('tasks',[]))}</div></div>
      <div class="metric"><div class="k">每日时长</div><div class="v">{esc(p.get('daily_minutes') if p.get('daily_minutes') is not None else '已取消')}</div></div>
      {extra}
    </div>"""


# 目标熟练度矩阵（每个知识点 -> 目标 X/3）
matrix_chips = "".join(
    f'<span class="chip">{esc(k)} → <b>{v}/3</b></span>' for k, v in tp.items()
)

# 需求2 调整明细
adj = adj_plan.get("adjustments", [])
adj_rows = "\n".join(
    f'<tr><td>{esc(a["kp_id"])}</td><td>{a["previous_proficiency"]}/3</td>'
    f'<td>{a["target_proficiency"]}/3</td><td>第{a["day"]}天</td></tr>'
    for a in adj
)
adj_met = adj_plan.get("is_adjusted")
adj_summary = esc(adj_plan.get("adjustment_summary", "") or "").replace("\n", "<br>")

allmet = DATA["all_met_plan"].get("is_adjusted")
allmet_adj = DATA["all_met_plan"].get("adjustments", [])

# 需求2 输入进度表行（提前算好，避免 f-string 内嵌复杂表达式）
_progress_rows = []
for p in progress:
    kp = p["kp_id"]
    tgt = tp[kp]
    if p["proficiency"] < tgt:
        judge = '<span class="badge bad">未达标→加练</span>'
    else:
        judge = '<span class="badge ok">已达标</span>'
    _progress_rows.append(
        f'<tr><td>{esc(kp)}</td><td>{p["proficiency"]}/3</td>'
        f'<td>{tgt}/3</td><td>{judge}</td></tr>'
    )
progress_rows = "\n".join(_progress_rows)

# 需求2 结果指标卡里的「是否调整 / 追加任务数」额外卡
_adj_extra = (
    '<div class="metric"><div class="k">是否调整</div><div class="v">'
    f'<span class="badge {"warn" if adj_met else "ok"}">{"已调整" if adj_met else "无需调整"}</span>'
    '</div></div>'
    '<div class="metric"><div class="k">追加任务数</div><div class="v">'
    f'{len(adj)}</div></div>'
)


HTML = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>练习规划算法 · 静态快照（目标熟练度 0~3 规划 + 动态调第二天）</title>
<style>
  :root{{--pri:#3b5bdb;--ok:#1f9d55;--warn:#d9822b;--bad:#d64545;--bg:#f7f8fb;--card:#fff;--line:#e3e7ef;--ink:#1f2533;--mut:#6b7488}}
  *{{box-sizing:border-box}}
  body{{margin:0;font-family:-apple-system,"PingFang SC","Microsoft YaHei",Segoe UI,sans-serif;background:var(--bg);color:var(--ink)}}
  .wrap{{max-width:1080px;margin:0 auto;padding:24px 18px 60px}}
  h1{{font-size:22px;margin:0 0 4px}} h2{{font-size:17px;margin:34px 0 10px;border-left:4px solid var(--pri);padding-left:10px}}
  .sub{{color:var(--mut);font-size:13px;margin-bottom:14px}}
  .card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin:12px 0;box-shadow:0 1px 2px rgba(20,30,60,.04)}}
  .metrics{{display:flex;flex-wrap:wrap;gap:10px;margin:8px 0}}
  .metric{{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:8px 12px;min-width:120px}}
  .metric .k{{font-size:12px;color:var(--mut)}} .metric .v{{font-size:17px;font-weight:700;margin-top:3px}}
  table{{border-collapse:collapse;width:100%;font-size:13px;margin-top:6px}}
  th,td{{border:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}}
  th{{background:var(--bg);color:var(--mut);font-weight:600}}
  pre{{white-space:pre-wrap;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:10px;font-size:12.5px;line-height:1.6}}
  .badge{{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:600;color:#fff}}
  .badge.ok{{background:var(--ok)}} .badge.warn{{background:var(--warn)}} .badge.bad{{background:var(--bad)}}
  .pill{{display:inline-block;padding:1px 8px;border-radius:6px;font-size:12px}}
  .p-new{{background:#e7eefe;color:#2b4fc4}} .p-weak{{background:#fdeaea;color:#c0392b}} .p-pre{{background:#e6f7ee;color:#1f7a4d}}
  .chip{{background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:3px 9px;font-size:12px;margin:3px 4px 0 0;display:inline-block}}
  .chip b{{color:var(--pri)}}
  .matrix{{margin-top:6px}}
  .note{{font-size:12.5px;color:var(--mut);margin:6px 0 2px}}
</style></head>
<body><div class="wrap">
  <h1>练习规划算法 · 静态快照</h1>
  <div class="sub">本页为<b>离线快照</b>，所有数据均由真实算法 <code>generate_plan</code> / <code>adjust_plan_by_progress</code> 在生成时产出，嵌于页面内，<b>无需后端</b>即可打开查看。展示两大需求：① 只规划目标知识点熟练度(0~3)，取消题量/时长；② 依据前一天熟练度动态调整第二天（未达标→第二天加练，目标不变；全部达标→不调整）。</div>

  <h2>需求①：目标熟练度(0~3)规划</h2>
  <div class="card">
    <div class="note">输入：目标「{esc(survey['goal'])}」 · 当前水平「{esc(survey['current_level'])}」 · 周期 {survey['period_days']} 天 · 知识图谱=默认数电图谱（13 节点）</div>
    {metrics_card(plan, comp)}
    <div class="note">📈 目标熟练度矩阵（每个知识点 → 目标 X/3，由「知识点难度×用户目标」映射得出）：</div>
    <div class="matrix">{matrix_chips}</div>
    <div class="note">📥 依据来源：①用户自输入 ✅ ｜ ②知识图谱 ✅ ｜ ③熟练度 未提供 ｜ ④科目掌握度 未提供</div>
    <div class="note">📋 规划摘要：</div>
    <pre>{esc(plan.get('summary_text','') or '')}</pre>
    <div class="note">📅 每日任务表（目标/当前熟练度，单位 0~3；<b>无题量、无时长</b>）：</div>
    <table><thead><tr><th>天</th><th>知识点</th><th>类型</th><th>目标</th><th>当前</th><th>完成标准</th></tr></thead>
    <tbody>{task_rows(plan['tasks'])}</tbody></table>
  </div>

  <h2>需求②：根据前一天完成情况动态调整第二天</h2>
  <div class="card">
    <div class="note">模拟「第 1 天」完成后的熟练度反馈（前 3 个目标点<b>未达标</b>，其余达标）：</div>
    <table><thead><tr><th>知识点</th><th>前一天实际</th><th>目标</th><th>判定</th></tr></thead><tbody>
    {progress_rows}
    </tbody></table>
  </div>

  <div class="card">
    <div class="note">📈 动态调整结果（调用 <code>adjust_plan_by_progress</code>）：</div>
    {metrics_card(adj_plan, adj_comp, extra=_adj_extra)}
    <div class="note">📋 调整摘要：</div>
    <pre>{adj_summary}</pre>
    <div class="note">📌 调整明细（<b>目标掌握度保持不变</b>，未达标点以「薄弱巩固」追加到第二天）：</div>
    <table><thead><tr><th>知识点</th><th>前一天实际</th><th>目标</th><th>加入第几天</th></tr></thead>
    <tbody>{adj_rows}</tbody></table>
    <div class="note">📅 调整后每日任务表（第 1 天已标记完成，新任务出现在第 2 天）：</div>
    <table><thead><tr><th>天</th><th>知识点</th><th>类型</th><th>目标</th><th>当前</th><th>完成标准</th></tr></thead>
    <tbody>{task_rows(adj_plan['tasks'])}</tbody></table>
  </div>

  <div class="card">
    <div class="note">对照：若第 1 天<b>全部达标</b>（实际 ≥ 目标）→ <code>is_adjusted = {str(allmet)}</code>，调整任务数 = {len(allmet_adj)}（应为 0，无需调整第二天）。</div>
  </div>

  <h2>说明</h2>
  <div class="card">
    <ul style="font-size:13px;line-height:1.8;margin:0">
      <li><b>需求①</b>：算法不再规划题量与学习时长，只依据「知识点难度（可经大模型预判）+ 用户目标等级」映射出每个知识点的<strong>目标熟练度 0~3</strong>。难度分桶 1~5→{{易,中,难}}，目标等级由 target_score 与 intensity.depth 推导，矩阵 <code>TARGET_PROFICIENCY_MATRIX[goal_level][diff_bucket]</code>。</li>
      <li><b>需求②</b>：<code>adjust_plan_by_progress(plan, progress_reports, previous_day, knowledge_graph)</code> 比较前一天各点实际熟练度与目标；<strong>未达标</strong> → 以「薄弱巩固」追加到 <code>previous_day+1</code> 天，<strong>目标掌握度不变</strong>；<strong>全部达标</strong> → 不调整。</li>
      <li>本快照为离线演示；实时交互版（可改滑块/目标、实时出计划与动态调）见运行中的交互窗口 <code>http://localhost:8123/</code>。</li>
    </ul>
  </div>
</div></body></html>"""

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static_snapshot.html")
with open(out, "w", encoding="utf-8") as f:
    f.write(HTML)
print("written:", out, "bytes:", len(HTML))
print("plan tasks:", len(plan["tasks"]), "| tp:", len(tp), "| adj is_adjusted:", adj_met, "| adj count:", len(adj), "| allmet is_adjusted:", allmet)
