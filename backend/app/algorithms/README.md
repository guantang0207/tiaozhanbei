# 算法接入说明

## 代码位置

- `contracts.py`：三个算法的输入、输出和字段校验，是返回格式的唯一事实来源。
- `registry.py`：算法实现的运行时注册入口；未注册时明确抛出 `AlgorithmNotConfigured`。
- `provider.py` / `kp_extract_adapter.py`：按配置选择默认实现或隔离的 `kp_extract` 子进程 adapter。
- `pipeline.py`：任务领取、输入组装、结果校验和知识数据事务落库。
- `../api.py`：异步 Job API，只负责入队与查询状态，不直接执行算法。
- `../../tests/test_algorithm_contracts.py`：合法/非法返回值样例。

完整字段、上传响应、状态机和数据库映射见 [`../../docs/pdf-processing.md`](../../docs/pdf-processing.md)。

## 三个算法

### 1. 知识提取与切分

实现 `KnowledgeExtractor.extract_and_split()`，返回 `ExtractionResult`：

- `chunks: list[ExtractedChunk]`
- `knowledgePoints: list[KnowledgePointOutput]`
- `relations: list[KnowledgeRelationOutput]`
- `warnings`、`metrics`、`metadata`

每个知识点必须引用至少一个已返回的 chunk；父知识点和关系端点也必须存在。

### 2. 练习规划与题目生成

实现 `PracticePlanner.generate()`，输入课程、知识点、相关 chunks 和学习者状态，返回
`PracticePlanResult`：

- `stages: list[PlanStageOutput]`
- `tasks: list[PracticeTaskOutput]`
- 每个 task 可包含 `questions: list[QuestionOutput]`

题目必须关联至少一个知识点和一个来源 chunk。选择题的 `answer` 必须与
`options[].correct` 一致。

### 3. 变式练习

实现 `VariantGenerator.generate()`，返回 `VariantGenerationResult`。每道变式题必须：

- 使用新的 `key`；
- 通过 `parentQuestionId` 指向原题；
- 声明 `variantStrategy`；
- 保留知识点与来源 chunk；
- 与 `metadata.generatedCount` 数量一致。

## JSON 序列化

Python 属性使用 `snake_case`，对外 JSON 使用 `camelCase`：

```python
payload = result.model_dump(mode="json", by_alias=True)
```

反向校验算法 JSON：

```python
result = ExtractionResult.model_validate(payload)
```

模型配置为 `extra="forbid"`，算法返回未知字段、无效引用或越界数值时会立即校验失败。

## Job API

- `POST /api/algorithms/knowledge-extraction/jobs`
- `POST /api/algorithms/practice-planning/jobs`
- `POST /api/algorithms/variant-generation/jobs`
- `GET /api/algorithm-jobs/{jobId}`

所有 API 使用 `{code,message,data,requestId}` 外壳，任务对象位于 `data`：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "id": "job-uuid",
    "kind": "knowledge_extraction",
    "status": "pending",
    "stage": "queued",
    "progress": 0,
    "attempts": 0,
    "result": null,
    "error": null,
    "errorCode": null,
    "retryAt": null
  },
  "requestId": "req-uuid"
}
```

`pipeline.py` 已实现三类任务的原子领取、数据库级活动任务去重、租约回收、指数退避、
稳定失败码、契约校验和事务落库；`app.worker` 提供 `run_once/run_forever`，并按
`KNOWLEDGE_ALGORITHM_PROVIDER` 注册默认算法或 `kp_extract` adapter。
若要替换成外部/LLM 算法，应通过 registry adapter 保持本页契约，不得绕过结果校验和落库边界。
