"""
知识点提取模块
从文档块中提取结构化知识点，字段精简对齐后端需求。
"""

import json
import re
import uuid
import logging
import numpy as np
from typing import List, Optional, Dict, Tuple
from dataclasses import dataclass, field
from enum import Enum
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

from chunker import Chunk

logger = logging.getLogger(__name__)
from chunk_processor import LLMClient, ChunkRecord, EmbeddingModel


class KnowledgeType(Enum):
    CONCEPT = "concept"
    METHOD = "method"
    APPLICATION = "application"
    EXAMPLE = "example"
    FORMULA = "formula"
    OTHER = "other"


@dataclass
class KnowledgePoint:
    """知识点（精简版）"""
    kp_id: str                           # 唯一 ID
    title: str                           # 知识点标题（简洁表述）
    content: str                         # 完整表述
    knowledge_type: KnowledgeType        # 类型
    confidence: float                    # 置信度
    source_chunk_ids: List[int]          # 来源 chunk（支持跨 chunk）
    source_text: str                     # 原文摘录


@dataclass
class KnowledgeExtractionResult:
    total_points: int
    points: List[KnowledgePoint]
    type_distribution: Dict[str, int]
    chunk_index: Dict[int, List[str]]    # chunk_id → kp_id 列表
    document_overview: Optional[str] = None  # 文档全局概览（可能为空）


class KnowledgeExtractor:
    """知识点提取器（三阶段：全局概览 → 专门化提取）"""

    EXTRACTION_SYSTEM_PROMPT = """你是专业的知识提炼专家。从文档内容中提取结构化的知识点。

**核心理念：每个知识点都是一个独立、完整的学习单元。**

一个学习单元意味着：
- 读者看完这个知识点就能理解一个主题，不需要额外查阅其他内容
- 它有自己的标题、有条理的内容、有清晰的边界
- 它是可以被单独纳入教程、百科或知识库的最小完整单元

**粒度要求**：
- ❌ 错误做法——把一句话拆成一条知识点，或者同一个东西用不同角度写两条：
  "CISC 指令集的特点是 x86 代表" / "x86 是复杂指令集"
- ✅ 正确做法——把相关内容合并为一个学习单元：
  "CISC（复杂指令集计算机）以 x86 为典型代表，指令长度可变、硬件复杂度高，追求高代码密度，与 RISC 的固定长度精简指令形成对比。现代 x86 处理器内部将 CISC 指令译码为微操作，融合了两者优势。"

**输出规范**：
1. title：简洁名词短语，4~20 字，准确概括内容主题，像百科词条名
   - 第一原则是**准确**：标题必须忠实反映 content 讲的是什么
   - ❌ "指令系统（ISA）是软硬件之间的交互界面…"（太长，是摘要不是标题）
   - ❌ 把"计算机系统四层抽象结构"压缩成"指令系统设计四原则"（改变了主题，错误）
   - ✅ "计算机系统抽象分层结构" "CISC 与 RISC 对比" "段页式存储管理"
2. content：完整、自包含的表述，涵盖定义、关键特征、与其他概念的关系
3. 标注知识点类型
4. 提取原文摘录作为 source_text

类型选项：concept / method / application / example / formula / other
  - concept: 概念、定义、原理、关系、对比等抽象知识
  - method: 方法、技术、流程、步骤等操作性知识
  - application: 应用场景、落地实践
  - example: 事实、数据、案例、示例等具体实例
  - formula: 公式、计算、条文、规范、规定等格式化知识
  - other: 无法归类

输出 JSON 数组：
[{
  "title": "知识点简短标题",
  "content": "知识点的完整独立表述",
  "type": "concept",
  "source_text": "原文对应片段"
}]

注意：只提取有知识价值的点。过渡性/描述性内容、命名示例、符号约定等不要单独列出。"""

    OVERVIEW_SYSTEM_PROMPT = """你是学科文献分析专家。请通读以下文档并生成结构化的"文档知识概览"。
这份概览将嵌入到每个片段的提取提示词中，作为全局参考，确保逐段提取时保持整体连贯性。"""

    def __init__(self, llm_client: Optional[LLMClient] = None,
                 domain: Optional[str] = None,
                 max_points_per_chunk: int = 3,
                 min_content_len: int = 30):
        self.llm = llm_client or LLMClient()
        self.domain = domain
        self.max_points_per_chunk = max_points_per_chunk
        self.min_content_len = min_content_len

    # ============================================================
    # 阶段 1：文档全局概览生成
    # ============================================================

    def generate_document_overview(
        self,
        doc_full_text: str,
        headings: List = None,
        topics: List[Dict] = None,
        max_chars: int = 30000,
    ) -> Optional[str]:
        """生成文档全局知识概览，一次 LLM 调用，存入 _document_overview

        采样策略：≤max_chars 直接全文；超出则按一级标题分层采样。
        概览内容：文档定位、知识结构、跨段概念、非核心内容、提取粒度建议。
        该概览将注入到每个 chunk 的提取系统提示词中，作为全局参考。
        """
        # ---- 采样：3w 内直接用全文，超出则按标题分层 ----
        doc_sample = self._build_stratified_sample(doc_full_text, headings, max_chars)
        if doc_sample is doc_full_text:
            print(f"  ✓ 文档 {len(doc_full_text)} 字符，在阈值内，使用全文生成概览")
        else:
            print(f"  ✓ 文档 {len(doc_full_text)} 字符，超出阈值，已按标题分层采样（{len(doc_sample)} 字符）")

        # 拼装标题结构文本
        heading_text = "（无标题）"
        if headings:
            flat = self._flatten_headings(headings)
            if flat:
                heading_text = "\n".join(
                    f"{'  ' * (h.level - 1)}- {h.text}" for h in flat
                )

        # 拼装主题分组文本
        topic_text = "（无主题信息）"
        if topics:
            topic_text = "\n".join(
                f"- {t.get('label', '?')} (chunks: {t.get('chunk_ids', [])})"
                for t in topics
            )

        prompt = f"""请通读以下文档并生成"文档知识概览"，该概览将作为后续逐段知识点提取的全局参考。

## 文档标题结构
{heading_text}

## 语义主题分组
{topic_text}

## 文档内容样本
{doc_sample}

## 任务：生成文档知识概览

请按以下结构输出（Markdown 格式，不要用 JSON 包裹）：

### 1. 文档定位
- 学科领域、核心主题、目标读者

### 2. 知识结构
- 主要知识模块及其逻辑递进关系
- 各模块包含的核心概念

### 3. 跨段概念
- 哪些概念/定义在多个段落中逐步展开，必须整体提取为一个知识点，不可拆散

### 4. 非核心内容（勿提取）
- 哪些内容不应作为独立知识点：
  * 命名示例（如"狄利克雷函数"中的命名来源说明）
  * 符号/区间/默认域等约定俗成的表示法
  * 过渡性/描述性语句
  * 纯图片引用或习题
  * 非实质性的作者注释

### 5. 提取粒度建议
- 适合的知识点粒度标准：
  * 完整的定义+核心解释 应为一条知识点，不要拆成多条
  * 相关的多个性质可合并到同一概念下
  * 避免单句切割
  * 示例类内容若仅为辅助说明，附属于其概念，不要独立列出"""

        try:
            resp = self.llm.chat([
                {"role": "system", "content": self.OVERVIEW_SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ], temperature=0.3, max_tokens=2000)
            return resp.strip()
        except Exception as e:
            print(f"\n  [警告] 文档概览生成失败: {e}，将不使用概览")
            return None

    @staticmethod
    def _flatten_headings(headings: List) -> List:
        """将标题树拍平为列表（保留层级关系）"""
        result = []

        def walk(h_list):
            for h in h_list:
                result.append(h)
                if hasattr(h, 'children') and h.children:
                    walk(h.children)

        walk(headings)
        return result

    @staticmethod
    def _build_stratified_sample(
        doc_text: str,
        headings: List,
        max_chars: int = 30000,
        per_section_chars: int = 1500,
    ) -> str:
        """按标题分层采样，确保超长文档的每个模块都有代表性内容进入概览。

        逻辑：
        - ≤max_chars → 返回全文
        - 超出 → 引言 + 每个一级标题下取前 per_section_chars 字
        - 无一级标题 → 降级为按二级标题，再不行直接截断
        """
        if len(doc_text) <= max_chars:
            return doc_text

        lines = doc_text.split("\n")
        total_lines = len(lines)

        # ---- 找一级标题位置 ----
        all_headings = KnowledgeExtractor._flatten_headings(headings) if headings else []
        target_level = 1
        h_positions = [(h.line, h.text) for h in all_headings if h.level == target_level]

        # 没有一级标题 → 降级为二级
        if not h_positions and target_level == 1:
            target_level = 2
            h_positions = [(h.line, h.text) for h in all_headings if h.level == target_level]

        # 实在没有标题 → 兜底截断
        if not h_positions:
            return doc_text[:max_chars]

        # ---- 构建分区 ----
        sections = []  # (label, text)

        # 引言：第一个标题之前的内容
        first_h_line = h_positions[0][0]
        if first_h_line > 0:
            intro = "\n".join(lines[:first_h_line]).strip()
            if intro:
                sections.append(("引言（标题前内容）", intro))

        # 每个标题分区
        for i, (start_line, title) in enumerate(h_positions):
            if i + 1 < len(h_positions):
                end_line = h_positions[i + 1][0]
            else:
                end_line = total_lines
            section_text = "\n".join(lines[start_line:end_line]).strip()
            if section_text:
                sections.append((title, section_text))

        # ---- 每段取前 per_section_chars 字 ----
        parts = []
        for label, text in sections:
            sample = text[:per_section_chars]
            if len(text) > per_section_chars:
                sample += "\n...（本节后续内容已省略）"
            parts.append(f"## {label}\n{sample}")

        return "\n\n".join(parts)

    def _build_extraction_prompt(self, document_overview: Optional[str] = None) -> str:
        """构建提取阶段的系统提示词。领域声明由 LLMClient 统一注入，此处仅拼接核心指令。"""
        parts = [self.EXTRACTION_SYSTEM_PROMPT]

        # 数量限制
        parts.append(
            f"\n\n**重要：每个文本片段只提取最重要的 {self.max_points_per_chunk} "
            f"个以内知识点，宁缺毋滥。相关概念合并为一条，不要拆散。**"
        )

        # 文档全局概览
        if document_overview:
            parts.append(
                "\n\n"
                + "=" * 50
                + "\n## 本文档全局知识概览（作为提取参考，确保与整体连贯）\n"
                + "=" * 50
                + "\n\n"
                + document_overview
            )

        return "\n".join(parts)

    def extract_from_chunk(self, chunk: Chunk,
                           document_overview: Optional[str] = None) -> List[KnowledgePoint]:
        system_prompt = self._build_extraction_prompt(document_overview=document_overview)
        prompt = f"""请从以下文档片段中提取知识点。

---
{chunk.content[:4000]}
---

以 JSON 数组格式输出。"""

        try:
            resp = self.llm.chat([
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ], temperature=0.2, max_tokens=3000)

            raw = self._parse_json(resp)
            points = []
            for item in raw:
                content = item.get("content", "")
                # 过滤过短的内容（无实质信息）
                if len(content) < self.min_content_len:
                    continue
                kp_id = f"kp_{uuid.uuid4().hex[:12]}"
                points.append(KnowledgePoint(
                    kp_id=kp_id,
                    title=item.get("title", content[:30]),
                    content=content,
                    knowledge_type=self._parse_type(item.get("type", "其他")),
                    confidence=0.85,
                    source_chunk_ids=[chunk.chunk_id],
                    source_text=item.get("source_text", ""),
                ))
            # 数量上限截断（尊重 LLM 可能忽略限制的情况）
            if len(points) > self.max_points_per_chunk:
                points = points[:self.max_points_per_chunk]
            return points
        except Exception as e:
            print(f"  [警告] Chunk {chunk.chunk_id} 提取失败: {e}")
            return self._fallback(chunk)

    def extract_from_chunks(self, chunks: List[Chunk],
                            show_progress: bool = True,
                            embedder: Optional[EmbeddingModel] = None,
                            max_workers: int = 5,
                            doc_info: Optional[Dict] = None) -> KnowledgeExtractionResult:
        # ---- 阶段 0：生成文档全局概览（一次 LLM 调用）----
        overview: Optional[str] = None
        if doc_info:
            print("  📋 正在生成文档全局概览...")
            overview = self.generate_document_overview(
                doc_full_text=doc_info.get("full_text", ""),
                headings=doc_info.get("headings"),
                topics=doc_info.get("topics"),
            )
            if overview:
                print(f"  ✓ 文档概览生成完成 ({len(overview)} 字符)")
            else:
                print("  ⚠ 未生成概览，使用默认提取策略")

        # 过滤：跳过纯图片/文本过少的 chunk
        valid = self._filter_text_poor(chunks, min_text_len=50)
        if len(valid) < len(chunks):
            skipped = len(chunks) - len(valid)
            print(f"  ⏭ 已跳过 {skipped} 个文本不足的 chunk（纯图片/无内容）")

        all_points = []
        total = len(valid)

        # 并行提取（overview 通过参数传入，不再依赖实例变量，线程安全）
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_idx = {
                executor.submit(self.extract_from_chunk, chunk, overview): i
                for i, chunk in enumerate(valid)
            }
            completed = 0
            for future in as_completed(future_to_idx):
                completed += 1
                if show_progress:
                    print(f"\r  知识点提取: {completed}/{total}", end="", flush=True)
                try:
                    all_points.extend(future.result())
                except Exception as e:
                    idx = future_to_idx[future]
                    print(f"\n  [警告] Chunk {valid[idx].chunk_id} 提取失败: {e}")

        if show_progress:
            print()

        # 语义去重（embedding 优先，Jaccard 兜底）
        if embedder is not None and len(all_points) >= 2:
            all_points = self._deduplicate_semantic(all_points, embedder)
        else:
            all_points = self._deduplicate(all_points)

        # 统计
        type_dist = defaultdict(int)
        chunk_index = defaultdict(list)
        for kp in all_points:
            type_dist[kp.knowledge_type.value] += 1
            for cid in kp.source_chunk_ids:
                chunk_index[cid].append(kp.kp_id)

        return KnowledgeExtractionResult(
            total_points=len(all_points),
            points=all_points,
            type_distribution=dict(type_dist),
            chunk_index=dict(chunk_index),
            document_overview=overview,
        )

    @staticmethod
    def renumber_kps(result: KnowledgeExtractionResult, start: int = 0) -> KnowledgeExtractionResult:
        """阶段结束时，将临时 UUID ID 统一替换为顺序编号，并同步更新 chunk_index

        Args:
            result: 知识点提取结果（其中 kp_id 为临时 uuid）
            start: 起始编号偏移（多文件时用于全局连续编号）

        Returns:
            同一对象，ID 已重编
        """
        # 建立 旧ID → 新ID 映射
        mapping = {}
        for i, kp in enumerate(result.points):
            new_id = f"KP-{start + i + 1:04d}"
            mapping[kp.kp_id] = new_id
            kp.kp_id = new_id

        # 同步更新 chunk_index：chunk_id → [kp_id, ...]
        new_chunk_index = {}
        for cid, kp_ids in result.chunk_index.items():
            new_chunk_index[cid] = [mapping.get(kid, kid) for kid in kp_ids]
        result.chunk_index = new_chunk_index

        logger.info(f"知识点 ID 重编号完成: {len(result.points)} 条, 范围 KP-{start+1:04d} ~ KP-{start+len(result.points):04d}")
        return result

    @staticmethod
    def _filter_text_poor(chunks: List[Chunk], min_text_len: int = 50) -> List[Chunk]:
        """过滤纯图片或文本过少的 chunk（去掉 markdown 图片语法后再判断）"""
        valid = []
        for c in chunks:
            # 去掉 ![](...) 图片引用和 markdown 链接语法
            text = re.sub(r'!\[.*?\]\(.*?\)', '', c.content)
            text = re.sub(r'\[(.*?)\]\(.*?\)', r'\1', text)
            # 去 LaTeX 公式和空白
            text = re.sub(r'\$\$.*?\$\$', '', text, flags=re.DOTALL)
            text = re.sub(r'\$.*?\$', '', text)
            text = text.strip()
            if len(text) >= min_text_len:
                valid.append(c)
        return valid

    def _parse_json(self, resp: str) -> List[Dict]:
        m = re.search(r'\[[\s\S]*\]', resp)
        if m:
            try:
                return json.loads(m.group())
            except json.JSONDecodeError:
                pass
        # 逐行解析
        results = []
        for line in resp.split("\n"):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    results.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return results

    @staticmethod
    def _parse_type(s: str) -> KnowledgeType:
        s_stripped = s.lower().strip()
        # 直接匹配新类型
        new_types = {
            "concept": KnowledgeType.CONCEPT,
            "method": KnowledgeType.METHOD,
            "application": KnowledgeType.APPLICATION,
            "example": KnowledgeType.EXAMPLE,
            "formula": KnowledgeType.FORMULA,
            "other": KnowledgeType.OTHER,
        }
        if s_stripped in new_types:
            return new_types[s_stripped]
        # 旧类型 → 新类型映射（兼容旧输出）
        concept_keys = {"概念", "定义", "原理", "机制", "关系", "关联",
                        "对比", "区别", "principle", "relation", "comparison"}
        method_keys = {"方法", "技术", "算法", "流程", "步骤",
                       "procedure"}
        example_keys = {"事实", "数据", "示例", "案例",
                        "fact"}
        formula_keys = {"公式", "计算", "规则", "规范", "条文", "规定",
                        "rule"}
        if s_stripped in concept_keys:
            return KnowledgeType.CONCEPT
        if s_stripped in method_keys:
            return KnowledgeType.METHOD
        if s_stripped in example_keys:
            return KnowledgeType.EXAMPLE
        if s_stripped in formula_keys:
            return KnowledgeType.FORMULA
        if s_stripped in {"应用", "场景"}:
            return KnowledgeType.APPLICATION
        return KnowledgeType.OTHER

    def _fallback(self, chunk: Chunk) -> List[KnowledgePoint]:
        """降级提取：正则匹配定义/方法句式"""
        points = []
        patterns = [
            (r'(.{3,40})(?:是指|指的是|即|定义为)(.{5,120})[。.]', KnowledgeType.CONCEPT),
            (r'(.{3,40})(?:是一种|属于)(.{5,120})[。.]', KnowledgeType.CONCEPT),
            (r'(?:方法|步骤|流程)[：:]\s*(.{10,200})', KnowledgeType.METHOD),
        ]
        for pat, ktype in patterns:
            for m in re.finditer(pat, chunk.content):
                kp_id = f"kp_{uuid.uuid4().hex[:12]}"
                full = m.group(0).strip()
                # 用被定义的主体作为标题，而不是截取原文
                if ktype == KnowledgeType.CONCEPT:
                    title = m.group(1).strip().rstrip("，,；;")
                elif ktype == KnowledgeType.METHOD:
                    title = m.group(1).strip()[:40]
                else:
                    title = full[:40]
                # 去掉标题中常见的"其中""例如"等无意义前缀
                title = re.sub(r'^[其这那此]?中[，,]?\s*', '', title)
                title = re.sub(r'^例如[，,]?\s*', '', title)
                points.append(KnowledgePoint(
                    kp_id=kp_id,
                    title=title[:50],
                    content=full,
                    knowledge_type=ktype,
                    confidence=0.5,
                    source_chunk_ids=[chunk.chunk_id],
                    source_text=full,
                ))
        return points

    @staticmethod
    def _deduplicate(points: List[KnowledgePoint],
                     threshold: float = 0.85) -> List[KnowledgePoint]:
        """Jaccard 去重"""
        if len(points) <= 1:
            return points

        def jaccard(a: str, b: str) -> float:
            sa, sb = set(a), set(b)
            if not sa or not sb:
                return 0.0
            return len(sa & sb) / len(sa | sb)

        unique = []
        for p in points:
            dup = False
            for e in unique:
                if jaccard(p.content, e.content) > threshold:
                    if p.confidence > e.confidence:
                        unique.remove(e)
                        unique.append(p)
                    dup = True
                    break
            if not dup:
                unique.append(p)
        return unique

    def _deduplicate_semantic(self, points: List[KnowledgePoint],
                               embedder: EmbeddingModel,
                               threshold: float = 0.85) -> List[KnowledgePoint]:
        """基于 embedding 的语义去重，将重复知识点合并为一个"""
        if len(points) <= 1:
            return points

        contents = [kp.content for kp in points]
        vectors = embedder.embed(contents)  # shape (n, d)

        # 聚类：贪心分配
        clusters: List[List[int]] = []  # 每个聚类是原始索引列表
        for i in range(len(points)):
            best_cluster = -1
            best_sim = threshold
            for ci, cluster in enumerate(clusters):
                # 跟聚类内所有成员的最大相似度
                max_sim = max(
                    float(np.dot(vectors[i], vectors[j]))
                    for j in cluster
                )
                if max_sim > best_sim:
                    best_sim = max_sim
                    best_cluster = ci
            if best_cluster >= 0:
                clusters[best_cluster].append(i)
            else:
                clusters.append([i])

        # 合并：用 LLM 融合互补内容
        merged: List[KnowledgePoint] = []
        duplicate_count = 0
        for indices in clusters:
            group = [points[i] for i in indices]
            if len(group) == 1:
                merged.append(group[0])
            else:
                duplicate_count += len(group) - 1
                kp_merged = self._merge_duplicate_group(group)
                merged.append(kp_merged)

        if duplicate_count:
            print(f"  ✓ 语义去重: 合并 {duplicate_count} 个重复知识点，{len(points)} → {len(merged)}")

        return merged

    def _merge_duplicate_group(self, group: List[KnowledgePoint]) -> KnowledgePoint:
        """用 LLM 将多个重复知识点融合为一条，保留所有互补信息"""
        if len(group) == 1:
            return group[0]

        # 合并来源信息
        all_chunk_ids = list(set(cid for kp in group for cid in kp.source_chunk_ids))
        all_sources = list(dict.fromkeys(kp.source_text for kp in group if kp.source_text))
        # 类型取众数
        type_votes: Dict = {}
        for kp in group:
            t = kp.knowledge_type.value
            type_votes[t] = type_votes.get(t, 0) + 1
        best_type = KnowledgeType(max(type_votes, key=type_votes.get))  # type: ignore

        titles = "\n".join(f"{i+1}. {kp.title}" for i, kp in enumerate(group))
        contents = "\n---\n".join(f"[{i+1}] {kp.content}" for i, kp in enumerate(group))

        prompt = f"""你是一位知识融合专家。以下是 {len(group)} 条描述同一事物的重复知识点，请将它们融合成一条完整、不冗长的描述。

各条的标题：
{titles}

各条的内容：
{contents}

要求：
- 保留每条中不重复的信息，互补合并
- 去除冗余表述，最终是一条流畅完整的描述
- 标题取最准确的一条，无需新造
- 输出 JSON：{{"title": "标题", "content": "融合后的内容"}}"""

        try:
            resp = self.llm.chat([
                {"role": "system", "content": "你是知识融合专家，擅长将多条描述合并为完整描述。"},
                {"role": "user", "content": prompt},
            ], temperature=0.1, max_tokens=1000, inject_domain=False)
            result = self._parse_json(resp)
            if isinstance(result, list):
                result = result[0] if result else {}
            merged_title = result.get("title", group[0].title)
            merged_content = result.get("content", group[0].content)
        except Exception:
            # LLM 合并失败，退回到选最长的
            best = max(group, key=lambda kp: len(kp.content))
            merged_title = best.title
            merged_content = best.content

        return KnowledgePoint(
            kp_id=group[0].kp_id,
            title=merged_title,
            content=merged_content,
            knowledge_type=best_type,
            confidence=round(max(kp.confidence for kp in group), 2),
            source_chunk_ids=all_chunk_ids,
            source_text=" | ".join(all_sources),
        )


if __name__ == "__main__":
    from doc_parser import DocumentLoader
    from chunker import SemanticChunker

    test_md = """# 机器学习

机器学习是人工智能的一个分支，使计算机能从数据中学习。

监督学习是指使用带标签的训练数据来训练模型的方法。

深度学习的核心是使用多层神经网络提取层次化特征。
"""
    doc = DocumentLoader.load_text(test_md)
    chunker = SemanticChunker(max_chunk_size=800)
    result = chunker.chunk(doc)

    ext = KnowledgeExtractor()
    kr = ext.extract_from_chunks(result.chunks)
    for kp in kr.points:
        print(f"{kp.kp_id} [{kp.knowledge_type.value}] {kp.title}")
