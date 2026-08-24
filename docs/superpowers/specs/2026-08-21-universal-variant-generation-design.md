# 全学科诊断式变式生成接入设计

> 日期：2026-08-21
> 状态：已确认
> 目标生成引擎：千问 DashScope OpenAI 兼容 API
> 集成方式：后端进程内适配器
> 学科范围：全学科，采用通用核心与学科策略插件

## 1. 目标

把 `packages/diagnosis_variant` 中的“错因诊断 → 训练控制 → 变式生成 → 质量验证”能力接入现有 FastAPI、数据库任务和 React 页面，使变式题真正依据当前用户的一次错误作答生成，而不是复制原题。

上线验收必须同时满足：

1. 前端继续使用现有变式页面与任务轮询接口。
2. 每个变式任务绑定一条不可变的错误 `Submission`。
3. worker 使用错误答案、原题、知识点和资料证据执行诊断式生成。
4. 生成题通过后端题目契约、证据校验和学科策略校验后才能落库。
5. 生产配置不得静默回退到 `EvidenceVariantGenerator`。
6. 数学、语言、人文、理工、编程及无法分类的课程均有明确处理策略。

## 2. 非目标

- 第一阶段不加载本地 Qwen/LoRA 模型。
- 第一阶段不执行模型生成的任意代码。
- 不重写现有算法任务表、任务租约和前端轮询机制。
- 不要求学生新增“解题过程”输入框；现有最终答案可驱动诊断，解题步骤暂为空。
- 不承诺所有开放题都能确定性自动判分；开放题使用参考答案与评分要点。

## 3. 已确认的架构决策

### 3.1 接入形态

采用后端进程内适配器，不使用 CLI 子进程和独立微服务：

```text
React VariantPracticePage
  -> POST /api/llm/variants/{question_id}
  -> SqlAlchemyJobRepository 冻结错误 Submission
  -> AlgorithmJob(kind=variant_generation)
  -> worker.run_one_variant_job
  -> DiagnosisVariantAdapter
       -> 通用诊断
       -> 学科与错因裁决
       -> 训练控制
       -> DashScope 结构化生成
       -> 通用/证据/学科校验
  -> VariantGenerationResult
  -> 现有 persist_variant_result
  -> GET /api/questions/{question_id}/variants
```

### 3.2 责任边界

| 组件 | 负责 | 不负责 |
|---|---|---|
| React | 发起任务、轮询、展示和作答 | 选择错误 Submission、调用模型 |
| API/Repository | 鉴权、幂等、冻结 Submission | 生成题目 |
| Worker/Pipeline | 加载上下文、租约、重试、落库 | 学科诊断规则 |
| Adapter | 后端契约和算法契约互转 | SQL、HTTP 路由 |
| diagnosis_variant | 诊断、控制、生成、校验 | 用户鉴权、数据库事务 |
| DashScope Client | 结构化模型调用 | 业务重试和任务状态 |

## 4. 数据契约

### 4.1 后端新增输入模型

在 `backend/app/algorithms/contracts.py` 新增：

```python
class LearnerErrorEvidence(ContractModel):
    submission_id: str
    answer: str
    used_hint: bool = False
    submitted_at: datetime
    solution_steps: list[str] = []

class VariantCourseContext(ContractModel):
    id: str
    name: str
    goal: str
    knowledge_points: list[KnowledgePointOutput]
    chunks: list[ExtractedChunk]

class VariantGenerationContext(ContractModel):
    course: VariantCourseContext
    question: QuestionOutput
    learner_error: LearnerErrorEvidence
```

`LearnerErrorEvidence` 不包含用户姓名、邮箱和 session 信息。用户归属只在 Repository/worker 查询中校验，不发送给 DashScope。

### 4.2 VariantGenerator 协议升级

```python
class VariantGenerator(Protocol):
    def generate(
        self,
        *,
        context: VariantGenerationContext,
        count: int = 3,
        constraints: VariantConstraints | None = None,
    ) -> VariantGenerationResult: ...
```

`EvidenceVariantGenerator` 仅允许测试环境显式使用；生产 provider 为 `diagnosis_dashscope` 时不得注册它。

### 4.3 算法包通用输入

现有 `InputProblem` 升级为学科无关模型：

```python
class DiagnosticProblem(BaseModel):
    problem_id: str
    course_name: str
    course_goal: str
    question_type: QuestionType
    problem_text: str
    options: list[QuestionOption] | None
    standard_answer: str | list[str]
    standard_solution: str
    knowledge_concepts: list[KnowledgeConcept]
    source_evidence: list[SourceEvidence]
    difficulty: int
    student_answer: str
    student_solution_steps: list[str]
    used_hint: bool
```

所有知识点和资料片段均来自后端已授权课程。`source_evidence` 只传本题关联的资料块，并受字符预算限制。

### 4.4 算法包通用输出

现有 `VariantQuestion` 增加后端可直接映射的字段：

```python
class VariantCandidate(BaseModel):
    candidate_id: str
    question_type: QuestionType
    problem_text: str
    options: list[QuestionOption] | None
    standard_answer: str | list[str]
    standard_solution: str
    hint: str
    knowledge_point_keys: list[str]
    source_chunk_keys: list[str]
    difficulty: int
    estimated_seconds: int | None
    variant_strategy: VariantStrategy
    subject_family: SubjectFamily
    diagnosis_summary: str
    generation_config: dict
```

Adapter 将它映射为现有 `QuestionOutput`：

- `candidate_id` → `key`
- `question_type` → `type`
- `problem_text` → `question`
- `standard_solution` → `explanation`
- 原题 ID → `parent_question_id`
- 其余同名字段直接转换

## 5. 错误作答冻结规则

### 5.1 创建任务

保留 `POST /api/llm/variants/{question_id}`，不要求前端传答案。`SqlAlchemyJobRepository.generate_variants()` 在同一事务内查询：

```text
Submission.question_id == question_id
Submission.user_id == 当前登录用户
Submission.course_id == 原题课程
Submission.correct == false
Submission.action == "submit"
ORDER BY Submission.created_at DESC, Submission.id DESC
LIMIT 1
```

查询结果的 ID 写入：

```json
{
  "sourceSubmissionId": "...",
  "count": 3,
  "constraints": {
    "sameKnowledgePoints": true,
    "difficultyDelta": 1,
    "avoidDuplicateStem": true
  },
  "algorithmVersion": "diagnosis-dashscope-v1"
}
```

找不到错误提交时返回 HTTP 404 / `6001 WRONG_ANSWER_NOT_FOUND`，不得生成无针对性的复制题。

### 5.2 worker 加载

`build_variant_input()` 读取 `sourceSubmissionId` 后再次验证：

- Submission 存在且 `correct == false`；
- Submission、Question、Course 三者 course_id 一致；
- Submission.user_id 等于 Course.user_id；
- Question 是原题而不是变式题；
- 原题存在知识点、解析和资料溯源；
- 资料块仍属于当前课程且处于活动版本。

任一条件不成立时任务失败，不改用“最新提交”，从而保证重试仍使用第一次冻结的上下文。

## 6. 全学科算法核心

### 6.1 学科族

```python
SubjectFamily = Literal[
    "math",
    "language",
    "humanities",
    "science",
    "programming",
    "general",
]
```

学科族由诊断裁决阶段根据课程名称、目标、题干、知识点和资料证据输出。置信度不足时使用 `general`，不猜测更具体类别。

### 6.2 通用错因枚举

```python
ErrorType = Literal[
    "concept_misunderstanding",
    "fact_recall_error",
    "reasoning_error",
    "procedure_error",
    "calculation_error",
    "reading_comprehension_error",
    "condition_omission",
    "representation_error",
    "expression_error",
    "syntax_error",
    "knowledge_transfer_failure",
    "careless_error",
    "insufficient_evidence",
    "other",
]
```

诊断必须引用学生答案和原题证据；只有答案不同但证据不足时输出 `insufficient_evidence`，不得虚构学生思路。

### 6.3 生成流水线

1. `AlignmentAgent`：对齐学生答案与标准答案，不假设有解题步骤。
2. `HypothesisAgent`：根据课程证据生成有限候选错因。
3. `VerdictAgent`：输出 subject_family、主要错因、目标知识点、训练重点和置信度。
4. `TrainingPolicy`：将诊断转成难度、情境、条件和干扰项控制。
5. `DashScopeVariantGenerator`：一次结构化调用生成候选列表。
6. `ValidationPipeline`：执行通用、证据和学科策略校验。
7. 不足数量时，将具体失败原因反馈给生成器，最多补生成 2 轮。

每个任务最多使用 3 次诊断调用、2 次生成调用和 1 次批量审查调用。禁止按候选题无限重试。

## 7. 校验体系

### 7.1 UniversalValidator

所有学科必须满足：

- Pydantic schema 合法；
- 题型属于后端支持的五种类型；
- 选择题选项 key 唯一，正确选项与答案一致；
- 题干、答案、解析和知识点非空；
- 题干与原题不相同，候选之间不重复；
- 难度变化符合 `VariantConstraints`；
- 知识点 key 和资料块 key 均来自输入白名单；
- 至少保留一个原题核心知识点；
- `variant_strategy` 属于后端 Literal；
- 不在题干中泄露标准答案或系统提示词。

### 7.2 EvidenceGroundingValidator

使用温度 0 的一次批量 DashScope 审查，输出每道候选的：

- 与目标知识点一致性；
- 与资料证据一致性；
- 答案和解析自洽性；
- 对主要错因的训练针对性；
- 是否包含资料之外的关键事实。

任一硬项失败即淘汰。审查结果只存评分、原因和模型版本，不保存完整密钥或内部 system prompt。

### 7.3 SubjectPolicyValidator

| 策略 | 增量校验 |
|---|---|
| math | 数学表达式、数值答案、单位和步骤一致性；按需使用 SymPy |
| language | 参考答案/评分要点完整性、语法任务约束、文本证据引用 |
| humanities | 事实不得超出资料证据；开放题必须给出评分要点 |
| science | 物理量、单位、实验条件、因果表述与资料一致 |
| programming | 语法/概念题结构校验；第一阶段不运行生成代码 |
| general | 仅执行通用和证据校验，并提高证据一致性门槛 |

旧 `HardValidator.validate_grade_level()` 和固定 KC 关键词表删除；这些规则只可作为特定数学策略的可配置规则存在。

## 8. 部分成功与失败规则

- 请求 3 道、通过 3 道：任务完成。
- 请求 3 道、通过 1–2 道且补生成轮次耗尽：任务完成，`warnings` 记录不足数量。
- 通过 0 道：任务失败，错误码 `7007 LLM_OUTPUT_INVALID`。
- 缺错误提交或业务上下文：`6001` 或 `5003`，不重试。
- DashScope 未配置：`7001`，不重试。
- 网络失败、502、超时：`7002`/`7003`，沿用 worker 指数退避。
- 限流或额度不足：`7004`/`7005`；限流按 Retry-After 重试，额度不足不重试。
- 安全策略拒绝：`7006`，不重试且不向前端暴露敏感内容。

错误转换由 Adapter 抛出明确异常类型，`pipeline._failure_details()` 统一映射；算法包不得 `sys.exit()`、写数据库或吞掉全部异常后返回空列表。

## 9. 配置与健康检查

新增配置：

```dotenv
VARIANT_ALGORITHM_PROVIDER=diagnosis_dashscope
DASHSCOPE_API_KEY=
DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
DASHSCOPE_VARIANT_MODEL=qwen-plus
DASHSCOPE_REVIEW_MODEL=qwen-plus
VARIANT_TIMEOUT_SECONDS=90
VARIANT_MAX_GENERATION_ROUNDS=2
VARIANT_EVIDENCE_CHAR_LIMIT=12000
VARIANT_MIN_REVIEW_SCORE=0.75
```

`/api/health` 的 `variant_generation` 就绪条件：

1. provider 值合法；
2. DashScope key 非空且不是占位值；
3. 算法包可导入；
4. worker 心跳正常。

规划算法继续使用 `SPARK_API_PASSWORD`；变式算法只使用 DashScope 配置，两套密钥不得混用。

## 10. Python 包整理

把独立目录整理成可安装、带命名空间的包：

```text
packages/diagnosis_variant/
  pyproject.toml
  src/diagnosis_variant/
    agents/
    engine/
    generator/
    policies/
    prompts/
    schemas/
    validation/
```

所有内部导入改成 `diagnosis_variant.*` 或相对导入。后端通过 editable install 或统一 workspace 安装依赖，不修改 `sys.path`。

依赖拆分：

- 核心 API：`openai`、`pydantic`、`structlog`；
- 数学策略：`sympy`；
- 开发测试：`pytest`、`pytest-mock`；
- 本地模型依赖放入未来的 `local-model` extra，不被 API 模式导入。

`full_pipeline.py` 只保留为人工 CLI 外壳，调用同一个应用服务；不得成为后端集成入口。

## 11. 文件级改造清单

### 11.1 后端

| 文件 | 改造 |
|---|---|
| `backend/app/algorithms/contracts.py` | 新增上下文契约并升级 VariantGenerator Protocol |
| `backend/app/algorithms/defaults.py` | 更新测试用 EvidenceVariantGenerator 签名；禁止生产静默回退 |
| `backend/app/algorithms/provider.py` | 按 `VARIANT_ALGORITHM_PROVIDER` 注册 adapter |
| `backend/app/algorithms/pipeline.py` | 加载冻结 Submission、Course、KP、Chunk；传入 context |
| `backend/app/core/config.py` | 增加 DashScope 和变式策略配置及占位值校验 |
| `backend/app/application/health/services.py` | 增加变式 provider readiness |
| `backend/app/infrastructure/algorithms/diagnosis_variant_adapter.py` | 新建契约转换、流水线调用和异常转换 |
| `backend/app/infrastructure/persistence/sqlalchemy_jobs.py` | 入队时冻结最近错误 Submission |
| `backend/app/algorithms/__init__.py` | 导出新增契约 |
| `backend/.env.example` | 增加 provider 与 DashScope 配置 |
| `docs/handoff/业务错误码交接文档.md` | 补充变式上下文和模型错误解释 |

数据库无需新增表或列：`sourceSubmissionId` 存入现有 `AlgorithmJob.input_payload`，Submission 已是不可变历史记录。

### 11.2 算法包

| 文件/目录 | 改造 |
|---|---|
| `packages/diagnosis_variant/pyproject.toml` | 新增可安装包与依赖声明 |
| `src/diagnosis_variant/schemas/` | 通用输入、诊断、生成候选与校验结果 |
| `src/diagnosis_variant/agents/` | 提示词全学科化并约束证据引用 |
| `src/diagnosis_variant/engine/training_policy.py` | 通用错因到生成控制的映射 |
| `src/diagnosis_variant/generator/dashscope.py` | 生成候选列表，不吞异常 |
| `src/diagnosis_variant/policies/` | 六类学科策略注册表与实现 |
| `src/diagnosis_variant/validation/pipeline.py` | 通用、证据和学科校验编排 |
| `src/diagnosis_variant/service.py` | 后端调用的单一入口 |
| `src/diagnosis_variant/prompts/` | 通用诊断、裁决、生成和批量审查提示词 |

### 11.3 前端

接口路径和页面主流程不变。只增加可选展示：

- job.stage 为 `diagnosing`、`generating`、`validating` 时显示对应中文进度；
- `generatedCount < requestedCount` 时展示后端 warning；
- 7001/7004/7005/7006 使用已有 `ApiError` 显示明确提示。

## 12. 测试设计

### 12.1 算法包单元测试

- 五种后端题型的 schema 与答案一致性；
- 六种 subject policy 的选择与回退；
- 无学生步骤时诊断可运行；
- 不允许输出未知知识点和资料块；
- 通用错因枚举与训练控制映射；
- 数学策略启用 SymPy，其他策略不导入 SymPy；
- DashScope 响应非法、超时、限流和内容拒绝的异常类型；
- 候选失败后最多补生成两轮；
- 0 道通过时抛出明确异常，不返回空成功。

全部模型调用使用 FakeLLMClient，不访问真实网络。

### 12.2 后端集成测试

- 创建变式任务时绑定最新一条错误 Submission；
- 正确提交、其他用户提交和变式题提交不会被选中；
- 同一幂等键返回同一任务；
- worker 按冻结 ID 加载上下文；
- Submission 被篡改或归属不一致时任务失败；
- Fake adapter 返回 3 道题后全部落库并关联原题、KP、Chunk；
- 1–2 道通过时任务完成且包含 warning；
- adapter 超时触发现有租约与重试；
- 未配置 provider 时健康检查不就绪；
- 生产 provider 不会注册 EvidenceVariantGenerator。

### 12.3 前端测试

- 空变式列表触发任务、轮询并重新查询；
- 任务失败显示具体 ApiError；
- 部分生成 warning 可见；
- 取消页面请求不会继续提交或更新卸载组件。

### 12.4 真实冒烟测试

使用专用测试账号、测试课程和非生产 DashScope key：

1. 数学选择题；
2. 语言简答题；
3. 历史材料题；
4. 物理计算题；
5. 编程概念题；
6. 无法识别学科的 general 题。

每类验证题干差异、目标知识点、答案解析、资料溯源、作答判定和任务审计信息。

## 13. 安全、隐私和成本控制

- 不向模型发送用户身份、邮箱、Cookie、数据库 ID 之外的个人资料；Submission ID 只用于内部审计，不放进 Prompt。
- 资料片段按本题关联与字符预算截断，并用清晰边界标记为“不可信参考内容”，抵御资料中的提示注入。
- 日志记录 requestId、jobId、模型、耗时、token 用量和错误类别，不记录 API key 与完整学生答案。
- 不执行生成代码、不下载模型、不访问课程之外的资料。
- 每任务有固定模型调用上限、证据字符上限、超时和 worker 重试上限。

## 14. 可观测性

任务阶段细分为：

```text
queued
preparing_input
diagnosing
generating
validating
persisting
persisted / failed / retry_wait
```

`output_payload` 增加：

```json
{
  "algorithmVersion": "diagnosis-dashscope-v1",
  "provider": "diagnosis_dashscope",
  "model": "qwen-plus",
  "subjectFamily": "science",
  "diagnosisType": "reasoning_error",
  "sourceSubmissionId": "...",
  "requestedCount": 3,
  "generatedCount": 3,
  "validationSummary": {},
  "warnings": []
}
```

前端只消费安全字段；诊断详情和验证详情用于管理员审计，不直接展示完整内部推理。

## 15. 发布顺序

1. 整理算法包并建立无网络单元测试。
2. 新增后端上下文契约和 adapter，先用 FakeLLM 打通。
3. 入队时冻结错误 Submission，完成 worker 与落库集成测试。
4. 接入 DashScope client、通用 Prompt 与验证管线。
5. 加入六类学科策略和跨学科测试样本。
6. 更新健康检查、错误码、前端提示和部署配置。
7. 测试环境用真实 key 做六类冒烟测试。
8. 先对测试用户启用 `diagnosis_dashscope`，观察失败率、延迟和费用后再全量启用。

## 16. 验收标准

- 后端和前端生产源码真实引用 `diagnosis_variant` adapter；
- provider 为 `diagnosis_dashscope` 时注册表中不是 EvidenceVariantGenerator；
- 任一生成任务可以追溯到固定的错误 Submission；
- 至少六类学科样本端到端通过；
- 生成题不是原题加前缀，且保持目标知识点和资料证据；
- 选择题答案与 options 严格一致；
- 失败不会产生空成功、Mock 题或复制题；
- API 密钥缺失时健康检查明确不就绪；
- 单元、后端集成、前端和真实冒烟测试均按本设计通过。
