# diagnosis_variant

`diagnosis_variant` 是可独立测试、无数据库依赖的全学科诊断式变式算法包。公共入口
`VariantGenerationService.generate()` 按顺序执行作答对齐、错因假设、诊断裁决、训练控制、
结构化候选生成以及通用/证据/学科策略校验。

## 支持范围

- 题型：`choice`、`multiple_choice`、`fill`、`true_false`、`short_answer`。
- 学科策略：`math`、`language`、`humanities`、`science`、`programming`、`general`。
- 错因：公共 `ErrorType` 契约中的概念、事实、推理、步骤、计算、阅读、条件、表示、表达、
  语法、迁移、粗心、证据不足和其他类型。
- 生成最多两轮；0 道候选通过时抛出 `ProviderOutputInvalid`，部分通过时返回 warning。

算法输入只包含原题、冻结错误作答、题目关联知识点和资料块。Prompt 将学生答案和资料视为
不可信数据；候选必须使用白名单中的知识点与资料 key，不能复制原题。编程策略只静态检查
文本，绝不执行模型生成代码。

## 安装与离线测试

从仓库根目录执行：

```powershell
python -m pip install -e ".\packages\diagnosis_variant[math,dev]"
python -m pytest packages/diagnosis_variant/tests -q
```

六学科固定 fixture 位于 `tests/fixtures/`，通过真实 `VariantGenerationService` 和脚本化
`StructuredLLM` fake 运行完整诊断、生成与验证公共契约；自动测试不访问网络。

## 生产 DashScope 接入

后端的 `DiagnosisVariantAdapter` 是生产集成入口。`VARIANT_ALGORITHM_PROVIDER` 必须为
`diagnosis_dashscope`，并配置：

```dotenv
DASHSCOPE_API_KEY=
DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
DASHSCOPE_VARIANT_MODEL=qwen-plus
DASHSCOPE_REVIEW_MODEL=qwen-plus
VARIANT_TIMEOUT_SECONDS=90
VARIANT_MAX_GENERATION_ROUNDS=2
VARIANT_EVIDENCE_CHAR_LIMIT=12000
VARIANT_MIN_REVIEW_SCORE=0.75
```

缺 key、SDK 或有效生产 adapter 时 readiness 失败，不回退 `EvidenceVariantGenerator`。
`ProviderNotConfigured`、请求失败、超时、限流、额度、安全拒绝和非法输出由后端分别映射到
7001–7007。

练习规划的 `SPARK_API_PASSWORD` 与上述 DashScope 配置无关。未来本地 LoRA 使用独立的
`local-model` extra；常规 API 安装和当前生产后端不会导入或加载 Torch、Transformers、PEFT
及 LoRA 权重。
