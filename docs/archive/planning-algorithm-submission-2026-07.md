# 练习规划算法 · 分支提交说明（ALG2-O / 算法组）

> 历史快照：本文保留 2026-07 当时的交付说明，不代表当前仓库状态。相关人工脚本现位于 `tools/manual/planning/`，静态快照及生成器位于 `tools/manual/snapshot/`；当前架构和验证命令以 `docs/ARCHITECTURE.md`、`docs/TESTING.md` 为准。

> 本文档整理本次要提交的分支内容。**职责边界**：本分支只交付「练习规划算法」本身
> （`exercise-planning/planning_algo/` 下的代码 + 对应测试 + 演示窗口），
> 后端（EvidencePracticePlanner / pipeline / 契约等）不在此提交范围内。

---

## 一、本次改动对应的需求（两处）

### 需求①：取消题量/学习时长规划，改为规划「目标知识点熟练度(0~3)」
- 不再规划 `question_count` / `estimated_minutes` / `daily_minutes`。
- 每个目标知识点只规划一个 **目标熟练度(0~3)**，由「知识点难度 × 用户目标」映射得出：
  - 难度分桶 `1~5 → {易:1, 中:2, 难:3}`（可由大模型预判难度）；
  - 目标等级 `goal_level(1~3)` 由 `target_score` 与规划 `depth` 推导；
  - 权威映射表 `TARGET_PROFICIENCY_MATRIX[goal_level][diff_bucket]`（见 `planner.py`）。
- 知识点划分（周建盛算法）、知识图谱（后端生成）均**只调用、不负责**。

### 需求②：按前一天完成情况动态调整第二天任务
- 新增 `adjust_plan_by_progress(plan, progress_reports, previous_day, knowledge_graph)`：
  - 前一天某知识点 **熟练度 < 目标** → 以「薄弱巩固」追加到 `previous_day+1` 天，**目标掌握度不变**；
  - 前一天知识点 **全部达标/超额** → 不调整（`is_adjusted=False`）。

---

## 二、要提交的文件清单（本次新增/修改，均为 Jul 31）

| 文件 | 类型 | 说明 |
|---|---|---|
| `planning_algo/planner.py` | 修改(重写) | 核心引擎：目标熟练度(0~3)规划模型 + `adjust_plan_by_progress` |
| `planning_algo/rearrange.py` | 修改(重写) | 计划重排适配熟练度模型（贝叶斯→0~3→薄弱巩固） |
| `planning_algo/knowledge_graph.py` | 修改 | 修复 `compute_compliance_rate` 适配 `proficiency(0~3)`，消除"已达标被过滤"导致的假前置违规 |
| `tests/test_planner.py` | 修改(重写) | 测试对齐新模型（任务字段/覆盖语义/动态调整/源溯） |
| `interactive_test.py` | 新增 | 交互测试窗口（端口 8123），含需求②「动态调第二天」入口 |
| `static_snapshot.html` | 新增 | 离线静态快照（双击即看，含需求①②真实算法输出，无需后端） |
| `_gen_snapshot.py` | 新增 | 静态快照生成器（调用真实算法产出 `static_snapshot.html`） |

### 不在本提交范围（明确排除）
- `reference/` 下后端 `defaults.py` 补丁：**非本组交付物**（属后端华姚东职责），不提交。
- `understand.py`：本次仅读取复用，未修改。
- `algorithms.py` / `default_graph.json` / `__init__.py`：未改动（或仅随包结构）。
- `README.md`、`ALGORITHM_DESIGN.md`、`API_CONTRACT.md`、`TESTING.md` 等：为早期文档，本次未改，按需决定是否一并提交。

---

## 三、关键设计要点（供评审/答辩）

1. **目标熟练度矩阵**（唯一权威配置，便于调参）：
   ```
                 难度桶
   目标等级   易(1)  中(2)  难(3)
     低(1)     1      1      2
     中(2)     2      2      3
     高(3)     3      3      3
   ```
2. **拓扑调度**：知识点按 `topo_sort` 排序后均匀铺入各天（`kps_per_day = ceil(N/周期)`）。
3. **前置补齐**：目标/薄弱点的未掌握祖先自动补入计划（在泛目标扩展之前计算，保留语义）。
4. **合规修复**：`compute_compliance_rate` 优先用 `proficiency(0~3)` 映射掌握度（旧模型缺此字段会误报"前置违规"）；新增条件——前置点已达标被 planner 过滤时不再计违规。

---

## 四、验证结果

- 单元测试：全量 **137/137 通过**（含 `test_planner` 44 例、`test_optimized_modules`、`test_backend_contract`、`test_algorithms`）。
- 端到端 `e2e_quiz_playbook.py`：**23/23 通过**（重排仍插入「薄弱巩固」、前置合规率 100%）。
- 接口实测：`POST /api/plan` 返回 `daily_minutes=None`、任务含 `target_proficiency/current_proficiency`、无 `question_count`；`POST /api/adjust` 未达标→`is_adjusted=True` 追任务、全部达标→不调整。
- 合规率：默认/标记已熟练/混合熟练度/短周期泛目标 四种场景均 **compliance=100%、violations=0**。

---

## 五、建议的 commit message（草稿）

```
feat(planning): 改目标熟练度(0~3)规划，并按前一天完成度动态调整

- 取消题量/学习时长规划，改为依据「知识点难度×用户目标」规划目标熟练度(0~3)
  - 新增 TARGET_PROFICIENCY_MATRIX[goal_level][diff_bucket]
  - 难度可由 LLM 预判；起始熟练度由 survey/learner-state 兜底
- 新增 adjust_plan_by_progress：前一天未达标→第二天加练(目标不变)；全部达标→不调整
- 重构 rearrange.py 适配熟练度模型
- 修复 compute_compliance_rate：适配 proficiency(0~3)，消除"已达标被过滤"假违规
- 测试对齐新模型：test_planner.py 全量重写；137 单测 + e2e 23 检查通过
- 新增交互测试窗口 interactive_test.py（含动态调第二天入口）与离线静态快照

职责边界：仅算法层(planning_algo/)交付；后端 EvidencePracticePlanner 等不属本提交
```

---

## 六、Git 状态与下一步（重要）

- **当前工作目录与桌面交付包均无 git 仓库**，因此本地不存在可提交/推送的"分支"。
- 按项目 Git 红线，**未执行任何 `git init` / `commit` / `push`**（此前你已明确不满过擅自动手）。
- 后续提交方式（需你确认其一）：
  1. 你的真实仓库在**其他路径** → 告诉我路径，我把上述交付物同步过去再提交；
  2. 要我**在此目录 `git init`** 并把交付物整理成待提交状态（仍不推送，等你给 gitcode PAT）；
  3. 你**自己来 git**，本文件仅作提交清单与说明。
