# 知识提取与知识图谱构建系统

从 Markdown/文本文档中自动提取知识点并构建知识图谱。

基于**语义分块 + LLM 提取 + 向量检索**的管线，支持中文文档，使用阿里云通义千问 API。

---

## 管线架构

```
文档输入 → [PDF/Office → MinerU API → Markdown] → 标题对齐 → 章节拆分 → 语义分块 → 向量化+摘要+目录 → 知识点提取 → 知识图谱
```

| 步骤 | 说明 |
|------|------|
| **MinerU 预处理** | PDF/Word/PPT/图片等非文本文件自动通过 MinerU API 转换为 Markdown（可选） |
| **标题对齐预处理** | LLM 提取目录结构 + 正则匹配，将非标准标题统一为标准 Markdown 标题格式 |
| **章节拆分** | 按 TOC 层级将长文档拆分为独立章节，支持并行处理 |
| **语义分块** | 基于语义相似度断点，将文档切为适当大小的 chunk |
| **向量化 + 摘要 + 目录** | embedding 向量化；LLM 生成每个 chunk 的摘要、类型分类、语义目录索引 |
| **知识点提取** | 每个知识点作为一个独立、完整的学习单元，涵盖定义、特征与关联关系 |
| **知识图谱构建** | 候选发现 + LLM 关系分类（prerequisite / general_specific / cause_effect 等 8 种关系） |

---

## 环境配置

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置 API Key（复制模板并填入密钥）
cp .env.example .env
```

`.env` 文件内容（兼容所有 OpenAI 协议厂商）：
```
OPENAI_API_KEY=sk-xxxxxxxxxxxxxxxxxxxx
# OPENAI_BASE_URL=https://api.openai.com/v1    # 可选，不填则默认 DashScope
```

支持的厂商只需修改 `OPENAI_BASE_URL` + `--llm-model` 即可切换：OpenAI / DeepSeek / 智谱 / 零一万物 / Moonshot / 硅基流动 等。详见 `.env.example`。

依赖：`sentence-transformers` `chromadb` `numpy` `scipy` `openai` `python-dotenv`

---

## 快速开始

### 基础用法

```bash
# 单文件提取
python main.py --input "文档.md"

# 多文件（逗号分隔）
python main.py --input "ch1.md,ch2.md,ch3.md"

# glob 通配符
python main.py --input "docs/*.md"

# 指定输出目录和模型
python main.py --input doc.md --output ./my_output --llm-model qwen-plus

# 使用其他 API 厂商（例如 DeepSeek）
python main.py --input doc.md --base-url https://api.deepseek.com --llm-model deepseek-chat

# 运行后立即查询
python main.py --input doc.md --query "函数定义"
```

### 领域声明

`--domain` 不是"限制提取什么"，而是告诉管线"正在处理什么材料"。各阶段据此调整分析方向（措辞、术语、关系推断），但保留完整的知识提取。

```bash
# 声明材料类型
python main.py --input doc.md --domain "高等数学（同济版）下册，理工科本科教材"

# 短名
python main.py --input doc.md -d "高等数学"

# 从文件读取（适合大段说明）
python main.py --input doc.md --prompt-file ./domain.txt
```

**注入范围**：摘要生成、主题目录、知识点提取、文档概览、关系分类（自动注入到 system prompt）。去重融合、目录解析、类型分类等纯机械任务不注入。

### 章节拆分控制

```bash
# 按二级标题拆分，3 个并行 worker
python main.py --input long_doc.md --split-level 2 --max-section-workers 3

# 短文档也强制启用目录解析和章节拆分
python main.py --input short_doc.md --force-toc --split-level 2

# 禁用标题对齐或章节拆分
python main.py --input doc.md --no-toc-align
python main.py --input doc.md --no-section-split
```

### 解析 PDF/Office/图片（MinerU）

```bash
# 免登录（Agent 模式，≤10MB/20页），直接丢进去就行
python main.py --input report.pdf

# 精准解析（需 Token，最大 200MB，支持公式和表格）
# 先到 https://mineru.net/apiManage/docs 获取 Token
python main.py --input thesis.pdf --mineru-token YOUR_TOKEN

# 也可设环境变量：MINERU_API_TOKEN=YOUR_TOKEN
```

### 查询已提取的知识

```bash
python query.py                           # 默认 ./output
python query.py --dir ./my_output         # 指定目录
```

进入交互式 REPL，输入关键词搜索知识点：
```
> 函数
找到 5 个相关知识点：
  [KP-0001] [concept] 函数的定义
  [KP-0003] [formula] 函数定义域
  ...

> :id KP-0001       # 查看详情
> :h                 # 帮助
> :q                 # 退出
```

---

## 命令行参数

`main.py`：

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--input` / `-i` | 必填 | 输入文件路径。支持：单文件、逗号分隔多文件、glob 通配符 |
| `--output` / `-o` | `./output` | 输出目录 |
| `--chunk-size` | `1200` | 最大分块字符数 |
| `--min-chunk-size` | `200` | 最小分块字符数 |
| `--llm-model` | `qwen-plus` | LLM 模型 |
| `--embedding-model` | `text-embedding-v4` | 嵌入模型 |
| `--api-key` | 环境变量 | API Key（也可设环境变量 `OPENAI_API_KEY`） |
| `--base-url` | 默认 DashScope | API Base URL（也可设环境变量 `OPENAI_BASE_URL`） |
| `--domain` / `-d` | 无 | 领域声明，全局注入到各阶段帮助调整分析方向 |
| `--prompt-file` | 无 | 从文件读取领域声明文本 |
| `--no-toc-align` | false | 禁用标题对齐预处理 |
| `--force-toc` | false | 强制目录解析（即使文本较短） |
| `--no-section-split` | false | 禁用章节拆分 |
| `--max-section-workers` | `4` | 章节并行处理最大并发数 |
| `--split-level` | `1` | 按 TOC 哪个层级切分（1=章级, 2=节级） |
| `--max-points-per-chunk` | `5` | 每个 chunk 最多提取几个知识点 |
| `--query` / `-q` | 无 | 运行后执行一次查询 |

`query.py`：

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--dir` | `./output` | 查询的输出目录 |

---

## 输出文件

| 文件 | 说明 |
|------|------|
| `chunks.json` | 分块数据（chunk_id、页码、类型、文本） |
| `summaries.json` | 每个 chunk 的摘要和向量 |
| `topic_index.json` | 语义目录索引（主题分组） |
| `vectors.json` | 向量嵌入（ChromaDB 持久化） |
| `document_overview.md` | 文档全局概览 |
| `knowledge_points.json` | 提取的知识点（含类型、置信度、来源） |
| `knowledge_graph.json` | 知识图谱（节点 + 边 + 关系类型） |
| `knowledge_point_chunks.json` | 知识点与 chunk 的关联表 |
| `report.md` | 人类可读的处理报告 |

---

## 项目结构

```
kp_extract/
├── main.py                  # 主入口，命令行与管线编排
├── doc_parser.py            # 文档加载器（MD/TXT 解析、分页）
├── mineru_client.py         # MinerU API 客户端（PDF/Office → Markdown）
├── chunker.py               # 语义分块器
├── chunk_processor.py       # embedding / LLM 客户端 / 摘要与主题目录
├── knowledge_extractor.py   # 知识点提取（核心提示词模板）
├── knowledge_graph.py       # 知识图谱构建
├── toc_parser.py            # 目录提取与标题对齐
├── query.py                 # 交互式知识查询
├── test_data/               # 测试数据和工具脚本
│   ├── isa_chapter.md       # 测试文档（指令系统章节）
│   ├── isa_chapter.Rmd       # 测试文档（R Markdown 源文件）
│   └── clean_rmd.py         # Rmd → Markdown 格式清理工具
├── output/                  # 默认输出目录
└── requirements.txt
```
