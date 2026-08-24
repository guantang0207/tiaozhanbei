#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""练习规划算法 · 交互测试窗口

在浏览器里直接测试 generate_plan 的四类规划依据：
  ① 用户自己输入   ② 知识图谱（自动加载默认图谱）
  ③ 知识点熟练度   ④ 科目掌握度

运行：  python -m tools.manual.planning.interactive_test
然后浏览器打开 http://localhost:8123

仅用标准库（http.server / json），无需安装任何依赖。
"""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

from packages.planning_algo import generate_plan, load_default_graph, adjust_plan_by_progress
from packages.planning_algo.knowledge_graph import compute_compliance_rate

GRAPH = load_default_graph()
NODES = GRAPH.get("nodes", [])
NODE_PAYLOAD = [
    {"id": n.get("kp_id"), "name": n.get("name", n.get("kp_id"))}
    for n in NODES
]

PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>练习规划算法 · 交互测试窗口</title>
<style>
  :root{ --bg:#f5f7fa; --card:#fff; --line:#e3e8ef; --pri:#2f6fed; --pri2:#eaf1ff;
         --ok:#1a9d5a; --warn:#d9822b; --bad:#d64545; --txt:#1f2733; }
  *{box-sizing:border-box}
  body{margin:0;font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--txt)}
  header{background:var(--pri);color:#fff;padding:14px 22px;font-size:18px;font-weight:600;display:flex;align-items:center;gap:10px}
  header small{font-weight:400;opacity:.85;font-size:13px}
  .wrap{display:flex;gap:18px;padding:18px;align-items:flex-start}
  .left{width:380px;flex:0 0 380px;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;max-height:calc(100vh - 110px);overflow:auto}
  .right{flex:1;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;max-height:calc(100vh - 110px);overflow:auto}
  h3{margin:6px 0 12px;font-size:15px;border-left:4px solid var(--pri);padding-left:8px}
  label{display:block;font-size:13px;margin:10px 0 4px;color:#445}
  input[type=text],input[type=number],select,textarea{width:100%;padding:7px 9px;border:1px solid var(--line);border-radius:6px;font-size:13px}
  textarea{resize:vertical;min-height:48px}
  .row{display:flex;gap:10px}
  .row>div{flex:1}
  button{background:var(--pri);color:#fff;border:0;border-radius:7px;padding:11px 18px;font-size:14px;cursor:pointer;margin-top:14px;width:100%}
  button.sec{background:var(--pri2);color:var(--pri);margin-top:8px}
  button:hover{filter:brightness(1.05)}
  .prof{margin-top:10px;border:1px solid var(--line);border-radius:8px;padding:8px;max-height:230px;overflow:auto}
  .prof .item{display:flex;align-items:center;gap:8px;margin:5px 0;font-size:12px}
  .prof .item .nm{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .prof input[type=range]{width:120px}
  .badge{display:inline-block;padding:2px 8px;border-radius:10px;font-size:12px;font-weight:600}
  .b-ok{background:#e6f7ee;color:var(--ok)} .b-warn{background:#fdf0e2;color:var(--warn)} .b-bad{background:#fdeaea;color:var(--bad)}
  .matrix{display:flex;flex-wrap:wrap;gap:6px;margin:4px 0 6px}
  .chip{background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:3px 9px;font-size:12px}
  .chip b{color:var(--pri)}
  .wrap2{padding:0 18px 18px}
  .card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin-top:14px}
  .card.full{width:100%}
  .hint{font-size:12px;color:#667;margin:6px 0}
  .prev-in{width:72px}
  h2{font-size:16px;margin:0 0 6px;border-left:4px solid var(--warn);padding-left:8px}
  .metrics{display:flex;flex-wrap:wrap;gap:10px;margin:6px 0 14px}
  .metric{flex:1;min-width:120px;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:10px}
  .metric .k{font-size:12px;color:#667} .metric .v{font-size:20px;font-weight:700;margin-top:2px}
  pre{background:#0f172a;color:#e2e8f0;padding:12px;border-radius:8px;overflow:auto;font-size:12px;line-height:1.5;white-space:pre-wrap}
  table{border-collapse:collapse;width:100%;font-size:12px;margin-top:6px}
  th,td{border:1px solid var(--line);padding:6px 8px;text-align:left}
  th{background:var(--pri2);color:var(--pri)}
  tr:nth-child(even){background:#fafbfe}
  .pill{padding:1px 7px;border-radius:9px;font-size:11px}
  .t-new{background:#eaf1ff;color:#2f6fed} .t-rev{background:#eef7ee;color:#1a9d5a}
  .t-pre{background:#fdf0e2;color:#d9822b} .t-weak{background:#fdeaea;color:#d64545}
  #err{color:var(--bad);font-size:13px;margin-top:8px}
</style>
</head>
<body>
<header>📐 练习规划算法 · 交互测试窗口 <small>generate_plan 四类规划依据实时验证</small></header>
<div class="wrap">
  <div class="left">
    <h3>① 用户自己输入</h3>
    <label>学习目标 goal</label>
    <input type="text" id="goal" value="学完数字电子技术基础"/>
    <div class="row">
      <div><label>当前水平 current_level</label>
        <select id="current_level">
          <option>完全没学</option><option>听过课但不会做题</option>
          <option>有基础</option><option>良好</option><option>优秀</option>
        </select></div>
      <div><label>周期(天)</label><input type="number" id="period_days" value="30"/></div>
      <div><label>每日时长(分)</label><input type="number" id="session_minutes" value="120"/></div>
    </div>
    <label>薄弱点 weak_kp_ids（逗号分隔，可空）</label>
    <input type="text" id="weak" placeholder="例：de_comb,de_karnaugh"/>

    <h3>② 知识图谱（已自动加载默认图谱）</h3>
    <div style="font-size:12px;color:#667" id="kg_info">—</div>

    <h3>③ 知识点熟练度（0~3，后端提供）</h3>
    <div class="prof" id="prof"></div>

    <h3>④ 科目掌握度（0~100，后端提供）</h3>
    <div class="row"><div>
      <label>course_mastery（留空=不提供）</label>
      <input type="number" id="course_mastery" placeholder="例如 55" min="0" max="100"/>
    </div></div>

    <button onclick="gen()">▶ 生成计划</button>
    <button class="sec" onclick="randomFill()">🎲 填入随机示例</button>
    <button class="sec" onclick="resetAll()">↺ 重置</button>
    <div id="err"></div>
  </div>

  <div class="right">
    <div id="out">
      <p style="color:#667;font-size:13px">填写左侧参数后点击「生成计划」，结果将显示在这里。</p>
    </div>
  </div>
</div>

<div class="wrap2">
  <div class="card full">
    <h2>② 动态调整第二天（需求②：根据前一天完成熟练度）</h2>
    <p class="hint">先在上半部分点「▶ 生成计划」得到计划，这里会自动载入。然后填写「前一天各知识点实际熟练度(0~3)」，点「▶ 动态调整」——未达标点会作为「薄弱巩固」追加到第二天，<b>目标掌握度不变</b>；全部达标则第二天无需调整。</p>
    <div id="adjustEmpty" class="hint">⚠️ 请先在上方生成一份计划。</div>
    <div id="adjustBody" style="display:none">
      <div class="row">
        <div style="flex:0 0 200px"><label>前一天 day（D）</label>
          <input type="number" id="prev_day" value="1" min="1"/></div>
        <div><label>操作</label>
          <div>
            <button class="sec" onclick="simPrev()">🎲 随机模拟前一天</button>
            <button class="sec" onclick="resetPrev()">↺ 重置为达标</button>
          </div>
        </div>
      </div>
      <table id="adjustTbl" style="margin-top:8px">
        <thead><tr><th>知识点</th><th>目标熟练度</th><th>前一天实际熟练度(0~3)</th><th>判定</th></tr></thead>
        <tbody></tbody>
      </table>
      <button onclick="runAdjust()">▶ 动态调整（看第二天任务变化）</button>
      <div id="adjustOut"></div>
    </div>
  </div>
</div>

<script>
const NODES = __NODES_JSON__;
let lastPlan = null;
// 构建熟练度滑块
const profBox = document.getElementById('prof');
NODES.forEach(n=>{
  const item = document.createElement('div');
  item.className='item';
  item.innerHTML = `<span class="nm" title="${n.name}">${n.name}</span>
    <input class="prof-slider" type="range" min="0" max="3" step="1" value="1" data-kp="${n.id}"/>
    <span id="v_${n.id}">1</span>`;
  profBox.appendChild(item);
});
profBox.querySelectorAll('input').forEach(el=>{
  el.addEventListener('input',e=>{ document.getElementById('v_'+e.target.dataset.kp).textContent=e.target.value; });
});
document.getElementById('kg_info').textContent = `共 ${NODES.length} 个知识点（含前置依赖关系）`;

const TYPE_CLS = {'新学':'t-new','复习':'t-rev','前置补齐':'t-pre','薄弱巩固':'t-weak'};

async function gen(){
  document.getElementById('err').textContent='';
  const payload = {
    survey: {
      goal: document.getElementById('goal').value,
      current_level: document.getElementById('current_level').value,
      period_days: parseInt(document.getElementById('period_days').value)||30,
      session_minutes: parseInt(document.getElementById('session_minutes').value)||120,
      weak_kp_ids: document.getElementById('weak').value.split(',').map(s=>s.trim()).filter(Boolean)
    },
    proficiency: {},
    course_mastery: null
  };
  document.querySelectorAll('.prof-slider').forEach(el=>{ payload.proficiency[el.dataset.kp]=parseInt(el.value); });
  const cm = document.getElementById('course_mastery').value;
  if(cm!=='') payload.course_mastery = parseInt(cm);

  try{
    const res = await fetch('/api/plan',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const data = await res.json();
    if(data.error){ document.getElementById('err').textContent='⚠️ '+data.error; return; }
    render(data);
  }catch(e){ document.getElementById('err').textContent='⚠️ 请求失败：'+e; }
}

function badge(text,cls){ return `<span class="badge ${cls}">${text}</span>`; }

function render(d){
  const p = d.plan||{};
  const comp = d.compliance||{};
  const cov = p.coverage||{};
  const q = p.quality_status;
  const qCls = q==='passed'?'b-ok':(q==='partial_success'?'b-warn':'b-bad');
  const compRate = comp.compliance_rate!=null?comp.compliance_rate:0;
  const compCls = compRate>=100?'b-ok':(compRate>=90?'b-warn':'b-bad');
  const tp = p.target_proficiency||{};
  const tpCount = Object.keys(tp).length;

  let html = '';
  // 指标卡
  html += `<div class="metrics">
    <div class="metric"><div class="k">质量状态</div><div class="v">${badge(q||'-',qCls)}</div></div>
    <div class="metric"><div class="k">前置合规率</div><div class="v">${badge(compRate+'%',compCls)}</div></div>
    <div class="metric"><div class="k">知识点覆盖率</div><div class="v">${(cov.coverage_rate!=null?(cov.coverage_rate*100).toFixed(0):'-')}%</div></div>
    <div class="metric"><div class="k">目标知识点数</div><div class="v">${tpCount}</div></div>
    <div class="metric"><div class="k">周期(天)</div><div class="v">${p.period||'-'}</div></div>
    <div class="metric"><div class="k">任务总数</div><div class="v">${(p.tasks||[]).length}</div></div>
  </div>`;

  // 输入来源溯源
  const src = p.input_sources||{};
  html += `<div style="font-size:12px;color:#556;margin:4px 0">`+
    `📥 依据来源：`+
    `①用户自输入 ✅ ｜ ②知识图谱 ${src.knowledge_graph?badge('已接入','b-ok'):'—'} ｜ `+
    `③熟练度 ${src.proficiency&&src.proficiency.provided?badge('已接入 '+src.proficiency.node_count+'点','b-ok'):badge('未提供','b-warn')} ｜ `+
    `④科目掌握度 ${src.course_mastery&&src.course_mastery.provided?badge('已接入 '+src.course_mastery.value,'b-ok'):badge('未提供','b-warn')}`+
    `</div>`;

  // 目标熟练度矩阵
  const tpEntries = Object.entries(tp);
  if(tpEntries.length){
    html += `<h3>目标熟练度矩阵（知识点 → 目标熟练度/3）</h3><div class="matrix">`;
    tpEntries.forEach(([kp,tv])=>{ html += `<span class="chip">${kp} : <b>${tv}/3</b></span>`; });
    html += `</div>`;
  }

  // 摘要
  html += `<h3>规划摘要</h3><pre>${(p.summary_text||'(无)').replace(/</g,'&lt;')}</pre>`;

  // 动态调整摘要（若本计划是调整产物）
  if(p.adjustment_summary){
    html += `<h3>动态调整摘要</h3><pre>${(p.adjustment_summary||'').replace(/</g,'&lt;')}</pre>`;
  }

  // 任务表（新模型：展示目标/当前熟练度，不再规划题量/时长）
  html += taskTableHTML(p);

  // 合规明细（若有违规）
  if(comp.violation_count && comp.violation_count>0){
    html += `<h3 style="color:var(--bad)">⚠️ 前置违规明细（${comp.violation_count} 处）</h3><pre>${(comp.violations||[]).map(v=>JSON.stringify(v)).join('\n')}</pre>`;
  }
  document.getElementById('out').innerHTML = html;
  lastPlan = d.plan;
  populateAdjust(lastPlan);
}

function taskTableHTML(p){
  const tasks = (p.tasks||[]).slice().sort((a,b)=>a.day-b.day);
  let h = `<h3>每日任务（按天排序 · 目标熟练度/当前熟练度，单位 0~3）</h3><table>
    <thead><tr><th>天</th><th>知识点</th><th>类型</th><th>目标</th><th>当前</th><th>完成标准</th></tr></thead><tbody>`;
  tasks.forEach(t=>{
    const cls = TYPE_CLS[t.type]||'';
    const kps = (t.kp_ids||[]).join(',');
    const tgt = t.target_proficiency!=null? t.target_proficiency+'/3' : '-';
    const cur = t.current_proficiency!=null? t.current_proficiency+'/3' : '-';
    const crit = (t.completion_criteria||'').replace(/</g,'&lt;');
    const done = (t.status==='done') ? ' style="opacity:.5"' : '';
    h += `<tr${done}><td>${t.day}</td><td>${kps}</td><td><span class="pill ${cls}">${t.type||'-'}</span></td>
      <td>${tgt}</td><td>${cur}</td><td style="font-size:11px;color:#556">${crit}</td></tr>`;
  });
  h += `</tbody></table>`;
  return h;
}

// ---- 动态调整第二天（需求②）----
function populateAdjust(plan){
  document.getElementById('adjustEmpty').style.display='none';
  document.getElementById('adjustBody').style.display='block';
  const tp = plan.target_proficiency||{};
  const tbody = document.querySelector('#adjustTbl tbody');
  tbody.innerHTML='';
  Object.keys(tp).forEach(kp=>{
    const tr=document.createElement('tr');
    tr.innerHTML = `<td>${kp}</td><td>${tp[kp]}/3</td>
      <td><input type="number" min="0" max="3" step="1" value="${tp[kp]}" data-kp="${kp}" class="prev-in" oninput="updateJudge()"/></td>
      <td class="judge"></td>`;
    tbody.appendChild(tr);
  });
  updateJudge();
}
function updateJudge(){
  document.querySelectorAll('#adjustTbl tbody tr').forEach(tr=>{
    const inp=tr.querySelector('.prev-in'); const kp=inp.dataset.kp;
    const tp=lastPlan.target_proficiency[kp]; const v=parseInt(inp.value)||0;
    const j=tr.querySelector('.judge');
    if(v<tp){ j.innerHTML='<span class="badge b-bad">未达标→加练</span>'; }
    else { j.innerHTML='<span class="badge b-ok">已达标</span>'; }
  });
}
function simPrev(){
  if(!lastPlan) return;
  document.querySelectorAll('#adjustTbl tbody tr .prev-in').forEach(inp=>{
    const kp=inp.dataset.kp; const tp=lastPlan.target_proficiency[kp];
    // 约一半概率低于目标，便于演示“未达标→第二天加练”
    let v = (Math.random()<0.5) ? Math.max(0, tp-1) : tp;
    inp.value = v;
  });
  updateJudge();
}
function resetPrev(){
  if(!lastPlan) return;
  document.querySelectorAll('#adjustTbl tbody tr .prev-in').forEach(inp=>{
    const kp=inp.dataset.kp; inp.value=lastPlan.target_proficiency[kp];
  });
  updateJudge();
}
async function runAdjust(){
  if(!lastPlan){ alert('请先在上方生成一份计划'); return; }
  const D = parseInt(document.getElementById('prev_day').value)||1;
  const progress=[];
  document.querySelectorAll('#adjustTbl tbody tr .prev-in').forEach(inp=>{
    progress.push({kp_id:inp.dataset.kp, proficiency:parseInt(inp.value)||0});
  });
  try{
    const res = await fetch('/api/adjust',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({plan:lastPlan, progress:progress, previous_day:D})});
    const data = await res.json();
    if(data.error){ document.getElementById('adjustOut').innerHTML='<div id="err">⚠️ '+data.error+'</div>'; return; }
    renderAdjust(data);
  }catch(e){ document.getElementById('adjustOut').innerHTML='<div id="err">⚠️ 请求失败：'+e+'</div>'; }
}
function renderAdjust(d){
  const p=d.plan||{};
  const adj=p.adjustments||[];
  const isAdj=p.is_adjusted;
  let html='';
  html += `<h3>动态调整结果</h3><div class="metrics">
    <div class="metric"><div class="k">是否调整</div><div class="v">${badge(isAdj?'已调整':'无需调整', isAdj?'b-warn':'b-ok')}</div></div>
    <div class="metric"><div class="k">追加任务数</div><div class="v">${adj.length}</div></div>
    <div class="metric"><div class="k">新周期(天)</div><div class="v">${p.period||'-'}</div></div>
    <div class="metric"><div class="k">前置合规率</div><div class="v">${(d.compliance&&d.compliance.compliance_rate!=null?d.compliance.compliance_rate:'-')}%</div></div>
  </div>`;
  if(p.adjustment_summary) html += `<pre>${p.adjustment_summary.replace(/</g,'&lt;')}</pre>`;
  if(adj.length){
    html += `<h3>调整明细（目标掌握度不变）</h3><table>
      <thead><tr><th>知识点</th><th>前一天实际</th><th>目标</th><th>加入第几天</th></tr></thead><tbody>`;
    adj.forEach(a=>{ html+=`<tr><td>${a.kp_id}</td><td>${a.previous_proficiency}/3</td><td>${a.target_proficiency}/3</td><td>第${a.day}天</td></tr>`; });
    html += `</tbody></table>`;
  }
  html += taskTableHTML(p);
  document.getElementById('adjustOut').innerHTML = html;
}

function randomFill(){
  document.getElementById('goal').value='学会综合电路设计';
  document.getElementById('current_level').value='完全没学';
  document.getElementById('period_days').value=30; document.getElementById('session_minutes').value=90;
  document.getElementById('course_mastery').value=Math.floor(Math.random()*100);
  document.querySelectorAll('.prof-slider').forEach(el=>{ const v=Math.floor(Math.random()*4); el.value=v; document.getElementById('v_'+el.dataset.kp).textContent=v; });
}
function resetAll(){
  document.getElementById('goal').value='学完数字电子技术基础';
  document.getElementById('current_level').value='完全没学';
  document.getElementById('period_days').value=30; document.getElementById('session_minutes').value=120;
  document.getElementById('weak').value=''; document.getElementById('course_mastery').value='';
  document.querySelectorAll('.prof-slider').forEach(el=>{ el.value=1; document.getElementById('v_'+el.dataset.kp).textContent=1; });
}
</script>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if urlparse(self.path).path in ("/", "/index.html"):
            html = PAGE.replace("__NODES_JSON__", json.dumps(NODE_PAYLOAD, ensure_ascii=False))
            self._send(200, html, "text/html; charset=utf-8")
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/api/plan", "/api/adjust"):
            self._send(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) if length else b"{}"
            req = json.loads(raw.decode("utf-8") or "{}")
        except Exception as e:
            self._send(400, {"error": "JSON 解析失败: %s" % e})
            return
        try:
            if path == "/api/plan":
                survey = req.get("survey", {})
                proficiency = req.get("proficiency")
                course_mastery = req.get("course_mastery")
                plan = generate_plan(
                    survey,
                    knowledge_graph=GRAPH,
                    proficiency=proficiency,
                    course_mastery=course_mastery,
                )
                compliance = compute_compliance_rate(plan, GRAPH)
                self._send(200, {"plan": plan, "compliance": compliance})
            else:  # /api/adjust
                plan = req.get("plan", {})
                progress = req.get("progress", [])
                previous_day = req.get("previous_day")
                new_plan = adjust_plan_by_progress(
                    plan,
                    progress,
                    previous_day=previous_day,
                    knowledge_graph=GRAPH,
                )
                compliance = compute_compliance_rate(new_plan, GRAPH)
                self._send(200, {"plan": new_plan, "compliance": compliance})
        except Exception as e:
            import traceback
            self._send(500, {"error": "%s\n%s" % (e, traceback.format_exc())})

    def log_message(self, *a):
        pass


def main():
    port = int(os.environ.get("PORT", "8123"))
    srv = HTTPServer(("0.0.0.0", port), Handler)
    print("交互测试窗口已启动 → http://localhost:%d  (Ctrl+C 退出)" % port)
    srv.serve_forever()


if __name__ == "__main__":
    main()
