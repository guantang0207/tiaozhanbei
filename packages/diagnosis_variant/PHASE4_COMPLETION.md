# 第四阶段：验证模块 - 完成报告

## 概述
成功实现变式题质量验证模块，包含硬约束验证和软评分验证两大部分，提供 CLI 工具支持单个和批量验证。

## 完成内容

### Phase 4.1：硬约束验证 ✅
**文件**：
- `validation/math_checker.py` - 数学验算工具（sympy）
- `validation/hard_validator.py` - 硬约束验证器

**功能**：
1. ✓ 答案唯一性检查
2. ✓ 答案正确性验证（与解析一致）
3. ✓ 解析正确性验证（计算步骤正确）
4. ✓ KC 一致性检查（符合目标知识点）
5. ✓ 年级匹配检查（符合三年级要求）

**测试结果**：
```
测试用例：5 + 3 = 8, 6 × 9 = 54
结果：全部通过 ✓
```

### Phase 4.2：软评分验证 ✅
**文件**：
- `validation/soft_validator.py` - LLM 软评分验证器
- `validation/__init__.py` - 导出 SoftValidator, SoftScoreResult

**功能**：
1. ✓ 针对性评分（0-1）：是否针对学生错误原因
2. ✓ 难度匹配评分（0-1）：是否符合目标难度调整
3. ✓ 结构性变化评分（0-1）：是否仅数字替换
4. ✓ 自然度评分（0-1）：表述是否自然流畅

**技术实现**：
- 使用 Pydantic BaseModel 定义 ScoreSchema
- 通过 LLMClient.structured_call() 获取结构化评分
- 每个维度独立评分，计算平均分

**测试结果**：
```
针对性：0.80-1.00
难度匹配：1.00
结构性：0.00-0.80
自然度：0.90-1.00
平均分：0.70-0.95
```

### Phase 4.3：CLI 工具 ✅
**文件**：
- `validation/validate_cli.py` - 命令行验证工具

**功能**：
```bash
# 单个验证
python -m validation.validate_cli validate \
    --variant variant.json \
    --sample math_g001.json \
    [--hard-only] \
    [--api-key KEY]

# 批量验证
python -m validation.validate_cli batch \
    --samples samples/ \
    --output results.json \
    [--hard-only]
```

**输出格式**：
```json
{
  "hard_validation": {
    "all_passed": true,
    "results": {
      "unique_answer": {"passed": true, "message": "..."},
      ...
    }
  },
  "soft_validation": {
    "average_score": 0.95,
    "results": {
      "targeting": {"score": 1.0, "message": "..."},
      ...
    }
  }
}
```

### Phase 4.4：集成测试 ✅
**测试文件**：
- `test_validation_integration.py` - 端到端集成测试
- `test_soft_validator.py` - 软评分单元测试

**测试结果**：
```
样本：math_g001.json
变式题：妈妈买了36颗糖果，每个小朋友分4颗...

硬约束：5/5 通过 ✓
软评分：0.95/1.00
  - 针对性：1.00
  - 难度匹配：1.00
  - 结构性：0.80
  - 自然度：1.00

结论：✅ 变式题质量良好，可以使用！
```

## 使用示例

### 1. 快速硬约束验证（不调用 LLM）
```bash
python -m validation.validate_cli validate \
    --variant variant.json \
    --sample math_g001.json \
    --hard-only
```

### 2. 完整验证（硬约束 + 软评分）
```bash
python -m validation.validate_cli validate \
    --variant variant.json \
    --sample math_g001.json \
    --api-key sk-xxx
```

### 3. 批量验证
```bash
python -m validation.validate_cli batch \
    --samples samples/ \
    --output validation_results.json
```

### 4. Python API 调用
```python
from validation import HardValidator, SoftValidator
from agents.llm_client import LLMClient

# 硬约束验证
hard_validator = HardValidator()
hard_results = hard_validator.validate_all(
    problem_text="题目",
    answer="答案",
    solution="解析",
    target_kc="KC_XXX",
    knowledge_points=["KC_XXX"],
    difficulty=2
)

# 软评分验证
llm_client = LLMClient(api_key="sk-xxx")
soft_validator = SoftValidator(llm_client)
soft_results = soft_validator.validate_all(
    original_problem="原题",
    original_answer="原答案",
    student_answer="学生答案",
    error_description="错误原因",
    original_difficulty=2,
    target_difficulty_adjustments={...},
    training_focus="训练重点",
    variant_problem="变式题",
    variant_answer="变式答案",
    variant_difficulty=2
)
```

## 质量评估标准

### 硬约束（必须全部通过）
- ✓ 答案唯一且正确
- ✓ 解析计算正确
- ✓ 符合目标 KC
- ✓ 符合三年级要求

### 软评分（建议 ≥ 0.7）
- **0.9-1.0**：优秀，可直接使用
- **0.7-0.9**：良好，可使用
- **0.5-0.7**：一般，建议优化
- **< 0.5**：较差，需要重新生成

## 文件清单
```
validation/
├── __init__.py              # 模块导出
├── math_checker.py          # 数学验算工具
├── hard_validator.py        # 硬约束验证器
├── soft_validator.py        # 软评分验证器
└── validate_cli.py          # CLI 工具

测试文件：
├── test_soft_validator.py           # 软评分单元测试
├── test_validation_integration.py   # 集成测试
└── batch_pipeline.py                # 批量流水线脚本
```

## 总结
第四阶段验证模块已全部完成，具备：
1. ✅ 完整的硬约束验证（5 项检查）
2. ✅ LLM 驱动的软评分（4 个维度）
3. ✅ CLI 工具（单个 + 批量）
4. ✅ 集成测试通过（0.95/1.00）

可直接集成到完整流水线中，用于自动筛选高质量变式题。
