# 挑战杯 (project)

> 基于大模型的错题诊断与个性化变式题生成系统

## 项目状态

✅ **已完成**：完整实现四个阶段，可端到端运行

## 系统架构

```
学生错题输入
    ↓
Phase 1: 多智能体错因诊断（3个Agent协作）
    ↓
Phase 2: 规则引擎（KC选择 + 五维难度调整）
    ↓
Phase 3: 变式题生成（API + 本地LoRA模型）
    ↓
Phase 4: 质量验证（硬约束 + 软评分）
    ↓
高质量变式题输出
```

## 核心功能

### Phase 1: 多智能体错因诊断
- **Agent 1（作答对齐）**：比对学生步骤与标准解析，识别第一处实质性偏差
- **Agent 2（错因假设）**：生成多个候选错因（10类错误类型枚举）
- **Agent 3（诊断裁决）**：基于证据裁决最终诊断

**支持 10 种错误类型**：
1. 概念误解 (concept_misunderstanding)
2. 计算错误 (calculation_error)
3. 策略选择错误 (strategy_selection_error)
4. 阅读理解错误 (reading_comprehension_error)
5. 粗心错误 (careless_error)
6. 条件遗漏 (condition_omission)
7. 表示错误 (representation_error)
8. 知识迁移失败 (knowledge_transfer_failure)
9. 证据不足 (insufficient_evidence)
10. 其他 (other)

### Phase 2: 规则引擎
- **目标 KC 自动选择**：基于诊断结果选择需要强化的知识点
- **五维难度调整**：
  - 概念复杂度 (concept)
  - 计算复杂度 (calculation)
  - 阅读负荷 (reading_load)
  - 推理步骤 (reasoning_steps)
  - 干扰项 (distractors)
- **数字范围约束**：根据难度动态调整数字范围

### Phase 3: 变式题生成
- **API 模式**：使用千问 qwen-plus 生成
- **本地模式**：使用 Qwen2.5-7B + LoRA 微调模型
- **情境替换**：系统性更换题目情境（学校→家庭等）
- **结构保持**：保持数学模型不变

### Phase 4: 质量验证
- **5项硬约束验证**：
  1. 答案唯一性
  2. 答案正确性（与解析一致）
  3. 解析正确性（计算步骤正确）
  4. KC 一致性（符合目标知识点）
  5. 年级匹配（三年级范围）

- **4维软评分验证**：
  1. 针对性 (0-1)：是否针对错误原因
  2. 难度匹配 (0-1)：是否符合目标难度
  3. 结构性变化 (0-1)：是否仅数字替换
  4. 自然度 (0-1)：表述是否流畅

## 技术栈

- **语言**：Python 3.12+
- **LLM**：千问 qwen-plus (DashScope API)
- **本地模型**：Qwen2.5-7B-Instruct + LoRA
- **Schema 校验**：Pydantic v2
- **数学验算**：sympy
- **日志**：structlog
- **数据集**：XES3G5M (7652题, 1175个知识点)

## 快速开始

### 1. 安装依赖

```bash
# 使用 uv（推荐）
uv venv --python 3.12
uv pip install -r requirements.txt

# 或使用 pip
pip install -r requirements.txt
```

### 2. 配置 API Key

```bash
export DASHSCOPE_API_KEY="sk-your-dashscope-key"
```

### 3. 完整流水线

```bash
# 运行完整流水线（Phase 1-4）
python -m pipeline.full_pipeline \
    --input samples/math_g001.json \
    --output-dir outputs/

# 使用本地模型生成变式题
python -m pipeline.full_pipeline \
    --input samples/math_g001.json \
    --output-dir outputs/ \
    --use-local \
    --lora-path saves/qwen-variant-gen/lora

# 生成多个变式题
python -m pipeline.full_pipeline \
    --input samples/math_g001.json \
    --output-dir outputs/ \
    --variant-count 3
```

### 4. 单独运行各阶段

```bash
# Phase 1: 错因诊断
python -m pipeline.diagnose --input samples/math_g001.json

# Phase 2: 生成控制
python -m pipeline.generate_control --input samples/math_g001.json

# Phase 3: 变式题生成
python -m pipeline.generate_variant --control outputs/control_xxx.json

# Phase 4: 质量验证
python -m validation.validate_cli validate \
    --variant outputs/variant_xxx.json \
    --sample samples/math_g001.json
```

## 项目结构

```
project/
├── agents/              # Phase 1: 多智能体诊断
│   ├── alignment.py     # 作答对齐 Agent
│   ├── hypothesis.py    # 错因假设 Agent
│   ├── verdict.py       # 诊断裁决 Agent
│   └── llm_client.py    # LLM 客户端
├── engine/              # Phase 2: 规则引擎
│   └── rules.py         # 规则引擎实现
├── generator/           # Phase 3: 变式题生成
│   ├── variant.py       # API 生成器
│   └── local_variant.py # 本地模型生成器
├── validation/          # Phase 4: 质量验证
│   ├── math_checker.py  # 数学验算
│   ├── hard_validator.py # 硬约束验证
│   └── soft_validator.py # 软评分验证
├── pipeline/            # 完整流水线
│   └── full_pipeline.py # 端到端流水线
├── schemas/             # Pydantic 数据模型
├── config/              # 配置文件
│   └── rules.toml       # 规则配置
├── samples/             # 测试样本（9个）
├── finetuning/          # 模型微调脚本
└── requirements.txt     # 依赖包
```

## 测试样本

项目包含 9 个测试样本（`samples/math_g001.json` ~ `math_g009.json`），覆盖：
- 除法应用题（包含除、等分除）
- 乘法应用题
- 加减法应用题
- 多步应用题
- 单位换算
- 差比关系
- 倍数关系

## 评估结果

在 9 个测试样本上的评估：

| 指标 | 准确率 | 说明 |
|------|--------|------|
| 知识点识别 | 100% | 8/8 可评估样本 |
| 首错步骤定位 | 100% | 8/8 可评估样本 |
| 错误类型识别 | 44.4% | 4/9 样本 |
| 人工审核判断 | 77.8% | 7/9 样本 |

变式题质量评分（示例）：
- 硬约束通过率：100%
- 软评分平均分：0.95/1.00
  - 针对性：1.00
  - 难度匹配：1.00
  - 结构性：0.80
  - 自然度：1.00

## 使用示例

### 输入：学生错题

```json
{
  "question": {
    "text": "学校买来96本练习册，每个班分12本，可以分给几个班？",
    "standard_answer": "8个班",
    "standard_solution": ["求96里面有几个12", "96 ÷ 12 = 8"]
  },
  "student_response": {
    "answer": "84个班",
    "steps": ["96 - 12 = 84"]
  }
}
```

### 输出：高质量变式题

```json
{
  "diagnosis": {
    "error_type": "concept_misunderstanding",
    "target_kc": "KC_DIVISION_AS_GROUPING",
    "description": "学生未识别平均分组关系"
  },
  "variant": {
    "problem": "妈妈买了36颗糖果，每个小朋友分4颗，可以分给几个小朋友？",
    "answer": "9个小朋友",
    "quality_score": 0.95
  }
}
```

## 模型微调

项目包含 LoRA 微调脚本：

```bash
# 准备数据
python finetuning/prepare_data_real.py

# 训练模型
bash finetuning/run_train.sh

# 测试推理
python finetuning/test_real_model.py
```

训练配置：
- 基础模型：Qwen2.5-7B-Instruct
- LoRA 参数：r=32, alpha=64
- 训练数据：XES3G5M (7652题)
- 训练时长：约 2.5 小时

## 文档

- [PROJECT_COMPLETION.md](./PROJECT_COMPLETION.md) - 项目完成总结
- [PHASE4_COMPLETION.md](./PHASE4_COMPLETION.md) - 第四阶段完成报告
- [SSH_SETUP_GUIDE.md](./SSH_SETUP_GUIDE.md) - SSH 配置指南

## 后续优化方向

1. **提升错误类型分类准确率**（目标 >70%）
2. **增加更多题型支持**（几何、分数等）
3. **Web UI 界面**（Gradio/Streamlit）
4. **批量处理优化**（并行处理）
5. **学生学习轨迹追踪**

## 许可证

本项目为挑战杯竞赛项目。

## 联系方式

如有问题，请联系项目团队。
