# PDF / 课程资料处理链路与算法接入规范

本文档是资料提取、练习规划和变式生成算法与后端之间的稳定边界。算法开发者只处理
输入 DTO 并返回对应契约结果，不直接操作业务数据库，也不依赖前端。

## 1. 完整处理链路

```text
客户端上传资料
  -> 后端锁定课程行，校验扩展名、单文件/课程总配额、每课程最多 5 份
  -> 检查 PDF 加密、DOCX 路径穿越/压缩炸弹/宏，并按配置调用恶意文件扫描器
  -> 以 UUID 文件名落盘，同时计算 SHA-256
  -> materials.status = queued
  -> 创建 knowledge_extraction job
  -> worker 使用 FOR UPDATE SKIP LOCKED 原子领取
  -> materials.status = processing
  -> 调用 KnowledgeExtractor.extract_and_split
  -> Pydantic 校验全部键、父子关系、引用和环
  -> 同一事务写入 chunk / 知识点 / 证据 / 图谱关系
  -> materials.status = processed，job = completed
  -> 自动创建并消费 practice_planning job
  -> 写入学习阶段、任务、题目及其知识点/原文证据关联
  -> 前端轮询 completed 后加载真实规划、任务和图谱
```

失败时，数据库会保存稳定 `errorCode` 和安全错误摘要。瞬时异常最多重试 3 次，并使用
指数退避、抖动和 `retryAt`；契约错误和“算法未注册”直接失败。worker 通过租约和心跳
回收崩溃遗留任务。任何一次算法结果在完整校验前都不会写入业务表。

## 2. 上传与任务查询 API

### 上传资料

`POST /api/courses/{courseId}/files`，`multipart/form-data` 字段名为 `files`。
后端同时保留 `/materials` 作为兼容别名。

支持 `.pdf`、`.docx`、`.txt`、`.md`、`.markdown`；单文件最大 20MB；每门课程
累计最多 5 个文件。统一响应外壳中的 `data` 是文件列表，所有文件共享同一个 `jobId`：

```json
{
  "code": 0,
  "message": "success",
  "data": [
    {
      "id": "material-uuid",
      "name": "高等数学.pdf",
      "size": 1048576,
      "sha256": "64位十六进制摘要",
      "status": "queued",
      "jobId": "job-uuid"
    }
  ],
  "requestId": "req-uuid"
}
```

上传采用 `.part` 临时文件并在完整写入后原子改名。任一文件失败时，本批数据库记录和
已写文件都会回滚；启动清理会回收废弃临时文件、删除中间文件和超期失败资料，已处理
课程资料只由用户显式删除。资料可通过
`DELETE /api/courses/{courseId}/files/{materialId}` 删除，处理中资料不会被强制移除。

### 查询任务

`GET /api/algorithm-jobs/{jobId}`：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "id": "job-uuid",
    "kind": "knowledge_extraction",
    "status": "running",
    "stage": "algorithm_running",
    "progress": 20,
    "attempts": 1,
    "result": null,
    "error": null,
    "errorCode": null,
    "retryAt": null
  },
  "requestId": "req-uuid"
}
```

`status` 为 `pending | running | completed | failed`；`stage` 提供更细的
`queued / preparing_input / algorithm_running / persisting / persisted / retry_wait / failed`。

## 3. Python 算法接口

实现 `app.algorithms.contracts.KnowledgeExtractor`：

```python
class MyExtractor:
    def extract_and_split(
        self,
        *,
        files: list[MaterialInput],
        course: CourseInput,
    ) -> ExtractionResult:
        ...
```

`MaterialInput` 包含：

- `material_id`：后端资料 ID，返回 chunk 时必须原样引用；
- `name`、`content_type`、`size_bytes`；
- `path`：worker 可读的服务端文件路径，禁止回传给客户端；
- `checksum_sha256`：可用于算法缓存和幂等判断。

算法注册与 worker 启动建议由部署项目提供 bootstrap：

```python
from app.algorithms import register_knowledge_extractor
from app.worker import run_forever
from my_algorithm import MyExtractor

register_knowledge_extractor(MyExtractor())
run_forever(poll_seconds=2)
```

可用 `result.model_dump(mode="json", by_alias=True)` 获得对外 camelCase JSON。

## 4. 拆分结果要求

最小合法示例：

```json
{
  "schemaVersion": "1.0",
  "materials": [
    {"materialId": "material-uuid", "pageCount": 12, "warnings": []}
  ],
  "chunks": [
    {
      "key": "chapter-1-section-2",
      "materialId": "material-uuid",
      "order": 0,
      "content": "本节正文……",
      "locator": {
        "pageStart": 3,
        "pageEnd": 5,
        "headingPath": ["第一章", "1.2 函数极限"]
      },
      "charCount": 1200,
      "tokenCount": 800,
      "contentHash": "sha256:...",
      "language": "zh-CN",
      "metadata": {}
    }
  ],
  "knowledgePoints": [
    {
      "key": "limit-definition",
      "name": "函数极限",
      "summary": "描述函数值在自变量趋近某一点时的变化趋势。",
      "parentKey": null,
      "level": 0,
      "importance": 0.9,
      "difficulty": 2,
      "tags": ["极限"],
      "chunkRefs": [
        {"chunkKey": "chapter-1-section-2", "relevance": 0.98}
      ]
    }
  ],
  "relations": [],
  "warnings": [],
  "metadata": {}
}
```

强制规则：

- `chunk.key` 和 `knowledgePoint.key` 在单次结果内唯一且长期稳定；
- 每个知识点至少引用一个本次返回的 chunk；
- `parentKey`、关系端点必须引用本次存在的知识点；
- 父子关系不能成环，关系不能指向自身；
- 页码从 1 开始，`pageEnd >= pageStart`；
- 重要度、关联度、关系权重取值为 0 到 1，难度为 1 到 5；
- 不确定信息放入 `warnings` 或 `metadata`，不要虚构页码和知识关系。

## 5. 数据库存储规划

- `materials`：原文件、摘要、处理状态、页数和失败原因；
- `algorithm_jobs`：任务状态机、进度、重试次数、契约版本和结果摘要；
- `source_chunks`：算法切出的可追溯原文片段；旧版本保留但 `is_active=false`；
- `knowledge_points`：课程内稳定知识点，使用 `algorithm_key` 做跨重跑 upsert，保留用户熟练度；
- `knowledge_point_chunks`：知识点到原文证据的多对多关系及 relevance；
- `knowledge_point_relations`：先修、组成、相关、应用、对比等图谱边；
- `question_knowledge_points`：题目对应知识点，支持主知识点和权重；
- `question_source_chunks`：题目引用的原文证据，便于解析溯源和质量审查；
- `questions.knowledge_points`：仅为兼容当前前端保留，新代码不应把它作为事实来源。

知识点采用“稳定行 + 版本号”而不是每次全部删除重建，因此用户的 `proficiency`、历史答题
和题目关联不会因重新上传/重新拆分丢失。chunk 保留版本是为了让历史题目仍能追溯到当时原文。

## 6. 出题接口的准备约束

`PracticePlanner` 返回的每道题必须同时给出：

- `knowledgePointKeys`：至少一个知识点 key；
- `sourceChunkKeys`：至少一个来源 chunk key；
- `difficulty`、`explanation`、`answer`；
- 选择题还需 `options[].correct` 与 `answer` 完全一致。

持久化时应分别写入 `question_knowledge_points` 和 `question_source_chunks`。这使系统可以按章节
出题、统计知识点覆盖率、解释题目来源，并在原文重切后继续审计历史题目。

## 7. 上线与迁移

新数据库和已有 PostgreSQL 数据库均由 Alembic 按顺序升级。先备份，再执行：

```powershell
alembic upgrade head
```

旧 SQL 迁移由 Alembic revision 统一校验顺序并记录到 `schema_migrations`；`004` 增加资料槽位、
任务租约/活动去重和复习记录。降级会删除业务表，只允许用于可丢弃测试库，生产回滚必须走备份恢复。
迁移对旧资料的 SHA-256 使用占位值；上线后应对旧文件离线重算真实摘要，再重新提交拆分任务。
生产环境建议设置 `AUTO_CREATE_TABLES=false`，仅通过受控迁移变更表结构。
