# 智学刷题后端

该目录是与仓库根目录 React 前端配套的 FastAPI + SQLAlchemy 后端。前端请求实现位于 `src/shared/api/client.js` 与各 `src/features/*/api.js`，不存在迁移期兼容导出。

## 架构

请求按以下边界处理：

```text
React /api 请求
      │
      ▼
FastAPI 路由（字段兼容、参数校验）
      │
      ▼
application 用例 → domain / ports
      │
      ▼
infrastructure 适配器 → SQLAlchemy 2 → SQLite / PostgreSQL
      │
algorithm_jobs（异步任务边界）
                    │
         ┌──────────┼──────────┐
         ▼          ▼          ▼
      知识提取   练习规划    变式练习
```

数据表除课程与答题主表外，还包括 `source_chunks`、`knowledge_point_chunks`、
`knowledge_point_relations`、`question_knowledge_points`、`question_source_chunks`，用于保存原文切片、
知识证据、图谱关系以及题目溯源；`idempotency_records` 保存关键写请求的首次响应。API 使用服务端 Session Cookie 识别用户，除健康检查、注册和登录外的业务接口均要求有效会话；接入说明见 [`docs/session-auth.md`](docs/session-auth.md)。

## 启动

需要 Python 3.11+。仓库只提交安全的 `.env.example`；本地配置复制为未跟踪的 `.env`。示例默认使用本地 SQLite：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e "../packages/diagnosis_variant[math,dev]" -e ".[dev]"
Copy-Item .env.example .env
# 编辑 .env，注入有效的 DASHSCOPE_API_KEY 和 SPARK_API_PASSWORD
python run.py
```

`python run.py` 会同时启动 Web 服务和算法 worker，且关闭开发用自动重载。需要独立扩容时，也可以分别运行 `uvicorn app.main:app` 和 `python -m app.worker`。
`SPARK_API_PASSWORD` 只供规划题目生成使用；`DASHSCOPE_API_KEY` 只供诊断式变式生成和证据
审查使用，两套凭证不可混用。任一必需凭证为空或仍是常见占位值时，`/api/health` 返回 503。
完整 readiness 只有在迁移 007、知识提取/规划算法、生产 `DiagnosisVariantAdapter`、Spark 配置
和 worker 心跳全部就绪时返回 200。变式 readiness 还要求 provider 为
`diagnosis_dashscope`、DashScope key 有效，且注册 identity 的 provider/model 与配置一致；配置
缺失不会回退测试生成器。

团队共享或生产部署建议改用 PostgreSQL 15+。可执行 `docker compose up -d db`，在未跟踪的 `.env` 或部署环境变量中设置 `DATABASE_URL`，并先运行 `alembic upgrade head`。

服务地址为 `http://localhost:8000`，OpenAPI 文档为 `http://localhost:8000/docs`。Vite 默认把 `/api` 代理到 `127.0.0.1:8000`。生产环境设置 `AUTO_CREATE_TABLES=false`，数据库结构统一由 Alembic 管理；`.env` 不能提交到 Git。

## 前端契约

已覆盖前端预留的全部请求：

- 课程：列表、创建、详情、每日任务、规划、知识图谱
- 题目：任务题目、课程题库、答题、提示
- 错题：列表、详情、提示、解析、重做、删除
- 变式：获取变式、提交答案
- 用户：个人资料、学习统计；浏览器缓存仅由前端本地清理，服务端任务不会被“清缓存”操作删除
- LLM 兼容层：题目生成、变式生成、答案分析、规划生成

提供 `POST /api/courses/{courseId}/files`，参数为 multipart 的 `files`，支持 PDF、DOCX、TXT、Markdown，最多 5 个、单文件最大 20MB。尚未接入 OCR 的图片和旧 DOC 文件不会被假装解析，接口会明确拒绝。旧的 `/materials` 路径保留为隐藏兼容别名。

上传成功后会计算 SHA-256、自动创建知识拆分任务，并在统一响应外壳的 `data[].jobId` 中返回任务 ID。前端会每 1.5 秒依次轮询知识拆分任务和其 `nextJobId` 规划任务；刷新课程详情页后会从服务端恢复最近的规划任务。失败、超时或离开页面时会停止轮询。没有资料/知识点的规划任务会明确失败，课程和规划接口保持真实空状态，不生成占位内容。

课程创建、资料上传、规划/变式入队、答题/重做/变式提交和学习时长均支持数据库幂等。HTTP 写请求使用 `Idempotency-Key`，答题及学习时长使用 `clientAttemptId`；相同键和相同请求返回首次响应，相同键被用于不同请求时返回业务码 1006。

所有 JSON 接口统一返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {},
  "requestId": "req-..."
}
```

失败时同时返回合适的 HTTP 状态码和业务错误码，不会把错误统一变成 `null`。

当前题目列表会移除 `answer` 和 `options[].correct`，前端提交答案后以后端返回的 `correct`、`correctAnswer` 和 `explanation` 为准。不得重新把正确答案提前放回题目列表。后端完整依赖方向见 [`../docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md)。

## 三种核心算法接入

稳定协议在 `app/algorithms/contracts.py`，注册入口在 `app/algorithms/registry.py`：

1. `KnowledgeExtractor.extract_and_split`：输入资料路径与课程信息，输出文本切片和知识点。
2. `PracticePlanner.generate`：输入课程、知识点、学习者状态，输出阶段计划。
3. `VariantGenerator.generate`：输入冻结错误 `Submission` 组装的
   `VariantGenerationContext`、数量、约束和进度回调，输出可审计变式结果。

生产变式链路为：repository 在入队时冻结最近一条合法错误 `Submission`，worker 组装
`VariantGenerationContext`，随后调用 `DiagnosisVariantAdapter` →
`VariantGenerationService` → DashScope 结构化诊断、生成和证据审查，只有通过通用与学科校验
的候选才会落库。`EvidenceVariantGenerator` 仅允许 `APP_ENV=test` 且显式选择
`VARIANT_ALGORITHM_PROVIDER=evidence_test` 时注册，不能作为生产默认或 readiness 成功依据。

`app/algorithms/defaults.py` 提供基于真实上传文本和持久化知识证据的默认知识提取与规划实现，
不包含固定课程或固定答案。知识提取还可通过 `KNOWLEDGE_ALGORITHM_PROVIDER=kp_extract` 选择
隔离子进程 adapter，并配置超时、并发和模块路径；未配置时保持默认实现。API 通过
`algorithm_jobs` 保留异步边界：

- `POST /api/algorithms/knowledge-extraction/jobs`
- `POST /api/algorithms/practice-planning/jobs`
- `POST /api/algorithms/variant-generation/jobs`
- `GET /api/algorithm-jobs/{jobId}`

现有 `/api/llm/*` 路由也会映射到这些任务。三类 worker 已在 `app/algorithms/pipeline.py` 和
`app/worker.py` 中实现领取、重试、契约校验和事务落库；多 worker 使用 PostgreSQL
`FOR UPDATE SKIP LOCKED` 防止重复消费。完整算法接入与字段规范见
[`docs/pdf-processing.md`](docs/pdf-processing.md)。

创建课程不再生成任务、题目或合成规划。迁移 `003_p0_completion.sql` 会清理旧版本精确签名的固定占位题，并增加规划落库和幂等约束。正式内容只会由通过契约校验的算法结果写入。

## 验证

```powershell
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\ruff check app tests alembic
.\.venv\Scripts\python -m pip check
```

默认测试使用临时 SQLite；设置 `TEST_DATABASE_URL=postgresql+psycopg://...` 时会额外执行真实 PostgreSQL 并发上传用例。CI 同时运行 SQLite 与 PostgreSQL 17、Alembic 升级、零警告 pytest 和依赖检查。
