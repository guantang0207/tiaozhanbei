# 后端知识图谱 → 规划算法 对接契约

本文档定义**后端返回的知识点数据**与**练习规划算法（`packages.planning_algo`）输入**之间的契约。
对应需求文档「知识点返回要求.docx」。

> 算法只负责「理解目标 + 生成规划」，**不生成也不修改知识图谱**。后端把图谱作为参数
> 传入即可，算法会自动适配下面两种格式（无需后端做任何额外加工）。

---

## 一、后端应返回的格式（5 段式）

与「知识点返回要求.docx」一致：

```jsonc
{
  // ① 可选但强烈建议：课程名，用于算法做学科匹配 / 临时图谱兜底
  "course": "高等数学（上）",

  // ② 原文切片（溯源用，算法原样透传）
  "chunks": [
    { "chunk_id": "c1", "page_start": 3, "page_end": 3,
      "content_type": "definition", "clean_text": "函数极限表示函数值的变化趋势。" }
  ],

  // ③ 知识点（算法规划的基本单元）
  "knowledge_points": [
    { "kp_id": "k1", "title": "函数极限", "source_chunk_ids": ["c1", "c2"] },
    { "kp_id": "k2", "title": "函数连续性", "source_chunk_ids": ["c3"] }
  ],

  // ④ 知识点关联（DAG 边）
  "knowledge_edges": [
    { "source_kp_id": "k1", "target_kp_id": "k2", "relation_type": "prerequisite" }
  ],

  // ⑤ 出题边界（算法原样透传，供后续出题/溯源）
  "question_blueprints": [
    { "kp_id": "k1", "source_chunk_ids": ["c1", "c2"], "question_type": "choice",
      "difficulty": 2, "target_ability": "concept_understanding",
      "must_cover": ["极限的含义"], "avoid": ["不要涉及导数"] }
  ]
}
```

`knowledge_point_chunks`（知识点↔chunk 关联表）与 `knowledge_points[].source_chunk_ids`
内容冗余，算法以 `source_chunk_ids` 为准，可不传该表。

### 字段说明

| 段 | 字段 | 类型 | 含义 | 算法是否必填 |
|---|---|---|---|---|
| course | course | str | 课程名 | 否（建议带，否则无法做学科匹配） |
| chunks | chunk_id / page_start / page_end / content_type / clean_text | — | 原文切片 | 否（透传） |
| knowledge_points | kp_id / title / source_chunk_ids | — | 知识点 | **是**（kp_id、title 必填） |
| knowledge_edges | source_kp_id / target_kp_id / relation_type | — | 前置等关系 | 否（缺则无前置约束） |
| question_blueprints | kp_id / difficulty / target_ability / must_cover / avoid … | — | 出题边界 | 否（影响难度/认知层级推导） |

`relation_type` 算法当前只认 `"prerequisite"`（前置），其他类型忽略。

---

## 二、算法自动补全的规划字段（后端无需返回）

后端返回里**不含**规划所需的 `study_min / q_count / difficulty / cognitive / prereqs`，
这些由 `knowledge_graph.normalize_knowledge_graph()` 依据后端已有数据**推导补全**：

| 算法内部字段 | 推导规则 | 说明 |
|---|---|---|
| `prereqs` | 由 `knowledge_edges`（relation_type=prerequisite）反推 | 前置约束 |
| `difficulty` (1~5) | 取该知识点 `question_blueprints` 的难度均值；无则默认 `2` | 对应 IRT 难度 b 思路 |
| `study_min` | `20 + difficulty × 15`（分钟） | diff1→35 … diff5→95 |
| `q_count` | `3 + difficulty × 2` | diff1→5 … diff5→13 |
| `cognitive` | 由 `target_ability` 映射（concept_understanding→理解 等）；无则默认「理解」 | 认知层级 |
| `desc` | `title` + 该知识点 `must_cover` 重点 | 展示/理解用 |
| `aliases` | `[]`（后端不返回别名，匹配靠 `title`） | — |

> 若后端希望更精细，可直接在 `knowledge_points` 节点里带上这些字段（富格式），
> 算法会**原样采用、不再推导**（见第三节）。

---

## 三、兼容：富格式图谱（演示 / 已含规划字段）

算法内置的 `default_graph.json` 及任何已含完整规划字段的图谱，同样可直接传入：

```jsonc
{
  "course": "数字电子技术基础",
  "nodes": [
    { "kp_id": "de_gate", "title": "逻辑门", "prereqs": [],
      "difficulty": 1, "study_min": 40, "q_count": 6,
      "cognitive": "理解", "aliases": ["门电路"], "desc": "与或非门..." }
  ],
  "edges": [ { "source_kp_id": "...", "target_kp_id": "...", "relation_type": "prerequisite" } ]
}
```

`normalize_knowledge_graph()` 对富格式是**幂等**的：已有字段保留，仅补全缺失项。

---

## 四、算法调用示例（后端视角）

```python
from packages.planning_algo import plan_from_free_text

# 后端把「用户上传资料切分生成的图谱」+「用户自由文本目标」传给算法
backend_graph = { ... }          # 见第一节 5 段式
user_text     = "两周学完高数上册，考到90分"

result = plan_from_free_text(
    user_text,
    knowledge_graph=backend_graph,
    llm_config={"api_key": "...", "base_url": "...", "model": "glm-4-flash"},
)
# result["plan"] 即 PracticePlan（PRD 10.3）：按天排好的任务清单
```

无需后端关心大模型、问卷、拓扑排序、FSRS 复习等细节——全部在算法内部完成。

---

## 五、对接校验清单

- [ ] `knowledge_points` 每个节点有唯一 `kp_id` 与 `title`
- [ ] 前置关系写在 `knowledge_edges`（relation_type="prerequisite"）
- [ ] 尽量带上 `course` 字段（否则算法无法做学科匹配/兜底）
- [ ] 如想让难度更准，在 `question_blueprints` 提供 `difficulty` 与 `target_ability`
- [ ] 直接把上述 JSON 作为 `knowledge_graph=` 参数传入算法即可，无需预转换
