# 练习规划算法 · 接入 API 契约（草案 v0.1 · ALG2-O）

> 本文档描述「练习规划算法」如何以 HTTP 服务形式对外提供能力，供前端（鲁欣悦）或后端（华姚东）联调调用。
> 当前实现见 `server.py`（标准库，无第三方依赖，可独立运行）。
> **这是算法侧提案，请与前端对齐后再定稿——凡标注「待对齐」的字段都可能需要按前端既有结构裁剪/重命名。**

---

## 1. 端点总览

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/plan` | 核心：传入用户自由文本（+ 可选图谱），返回练习计划 |
| GET  | `/api/health` | 探活：返回 `{"status":"ok"}` |
| GET  | `/` | 返回演示页 HTML（仅本地试算用，联调不需要） |

- CORS：已允许跨域（`Access-Control-Allow-Origin: *`），前端可直接 `fetch`，无需代理。
- 编码：请求/响应均为 UTF-8 JSON。

---

## 2. POST /api/plan

### 2.1 请求体（application/json）

```json
{
  "text": "两周内学完模电，完全没基础，最怕卡诺图，考到90分，每天2小时",
  "graph": { "course": "数字电子技术", "nodes": [ ... ] },
  "user_id": "student_123"
}
```

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `text` | string | ✅ | 用户在单文本框里自由写的学习目标/要求（可同时含水平、薄弱点、时长、周期、期望分） |
| `graph` | object \| string | ❌ | 知识图谱。**后端传来的图谱走这里**。支持「后端 5 段式」或「内部格式」，算法自动 `normalize_knowledge_graph` 兼容。留空则用内置「数字电子」默认图谱 |
| `user_id` | string | ❌ | 用户标识，透传给算法（用于会话/历史/个性化，待对齐） |

> 待对齐：图谱究竟是**前端透传**还是**后端注入后整体调用算法**？两种都支持，但需定下联调拓扑。

### 2.2 成功响应 200 — 正常生成

```json
{
  "status": "ok",
  "subject": "模拟电子技术",
  "survey": {
    "target": "…", "level": "零基础", "duration": "每天2小时",
    "period": "两周", "goal_score": "90", "style": "…"
  },
  "plan": {
    "quality_status": "partial_success",
    "fallback_graph": true,
    "understanding": {
      "target_kp_ids": ["mod_karnaugh", "…"],
      "weak_kp_ids": ["mod_karnaugh"],
      "depth": "深入",
      "style_notes": "多练卡诺图化简"
    },
    "tasks": [
      {
        "task_id": "t1",
        "day": 1,
        "type": "前置补齐",
        "action": "补齐前置「卡诺图化简」：快速过基础概念，再练 8 题打底。",
        "question_count": 8,
        "estimated_minutes": 68,
        "kp_ids": ["mod_karnaugh"],
        "completion_criteria": "完成约 8 道练习题，正确率 ≥ 80%",
        "jump_target": "practice",
        "status": "todo"
      }
    ],
    "summary_text": "🎯 目标：…\n📊 大模型理解：…\n…"
  }
}
```

| 字段 | 含义 | 前端用途 |
|------|------|----------|
| `status` | `ok` / `need_clarification` | 决定渲染「计划」还是「澄清问题」 |
| `subject` | 算法识别出的学科名 | 顶部学科标签；与图谱不一致时提示 |
| `plan.fallback_graph` | 是否由大模型自动生成了临时图谱 | `true` 时显示「已自动生成该学科图谱」提示（验证「输入模电不出数电」） |
| `plan.quality_status` | `good`/`ok`/`partial_success`/`mismatch` | 计划质量标签 |
| `plan.tasks[].day` | 第几天 | 按天分组渲染日历/列表 |
| `plan.tasks[].type` | 学习/复习/薄弱巩固/前置补齐 | 配色与图标区分 |
| `plan.tasks[].action` | 具体动作描述 | 任务卡片正文 |
| `plan.tasks[].question_count` / `estimated_minutes` | 题量/时长 | 任务卡片元信息 |
| `plan.tasks[].jump_target` | `practice` 等 | 点击任务跳转到练习页（待对齐路由） |
| `plan.summary_text` | 自然语言总结 | 底部总结卡片 |

### 2.3 成功响应 200 — 需要澄清

当关键信息（学科/目标）说不清时，算法只返回澄清问题，**前端同页文本框下方展示，不跳独立问卷页**：

```json
{
  "status": "need_clarification",
  "subject": "",
  "survey": { "…已解析字段…": "…" },
  "questions": [
    { "text": "你想重点突破哪部分？", "options": ["卡诺图", "时序逻辑", "组合逻辑"], "dimension": "weak" }
  ]
}
```

前端做法：把 `questions` 同页展示，用户在**同一个文本框**补充后再次 POST（原文本 + 补充），即可拿到 `status:"ok"` 的计划。

### 2.4 错误响应

| 状态码 | body | 触发 |
|--------|------|------|
| 400 | `{"error":"请输入学习目标"}` | `text` 为空 |
| 500 | `{"error":"…", "trace":"…"}` | 算法/大模型异常（Key 失效、超时、网络） |

---

## 3. 前端对接建议（最小可用）

1. 单文本框提交 → `POST /api/plan`（`text` 必填，`graph` 由后端注入或留空）。
2. 按 `status` 分支：`ok` 渲染 `plan.tasks`；`need_clarification` 渲染 `questions` 并复用同一文本框。
3. `plan.tasks` 按 `day` 分组、`type` 配色；`fallback_graph=true` 给提示横幅。
4. 联调期可用演示页 `http://127.0.0.1:8000` 验证算法产出；正式环境由后端导入 `packages.planning_algo`（HTTP 仅作联调桥梁）。

---

## 4. 待与前端（鲁欣悦）/ 后端（华姚东）对齐项

1. **调用拓扑**：前端直连算法服务？还是前端 → 后端 → 算法？（当前服务两种都兼容）
2. **图谱来源**：`graph` 由谁提供（前端传 / 后端注入）？字段是否需按后端 5 段式裁剪？
3. **响应裁剪**：前端是否只需要 `tasks` + `subject` + `fallback_graph`，其余可省略？字段名是否要改成前端既有命名？
4. **user_id / 历史计划**：是否需要持久化、计划列表、进度回写？（当前演示无）
5. **jump_target 路由**：任务点击跳转到哪个练习页（URL/路由约定）？
6. **部署形态**：联调用 HTTP 服务；生产是否改为后端 import 包直接调用（避免额外网络跳）？

> 把本草案发给鲁欣悦确认上述项；或把她的前端接口约定/调用代码片段发我，我把 `server.py` 精确改成她期望的格式，实现真正的前端联调。
