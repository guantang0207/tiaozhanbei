"""
语义分块模块
不依赖标题结构，通过 embedding 相似度在语义断点处切分文档。
"""

import numpy as np
from typing import List, Optional
from dataclasses import dataclass, field

from doc_parser import ParsedDocument


@dataclass
class Chunk:
    """文档块（聚合一个或多个连续 page 的语义单元）"""
    chunk_id: int
    content: str                       # 块文本（clean_text 的原始版本）
    page_start: int = 1                # 起始页码（1-based）
    page_end: int = 1                  # 结束页码（1-based，含）
    content_type: str = "other"        # 类型标签：definition/example/method/formula/application/other
    clean_text: str = ""               # 精简版文本（去除冗余格式）
    para_indices: List[int] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)


@dataclass
class ChunkResult:
    chunks: List[Chunk]
    total_chunks: int
    avg_chunk_size: int


class SemanticChunker:
    """
    语义分块器

    策略：
    1. 先按段落预分（段落是天然的最小语义单元）
    2. 计算相邻段落的 embedding 余弦相似度
    3. 在相似度低谷（语义断点）处切分
    4. 控制每个 chunk 的大小范围
    """

    def __init__(
        self,
        max_chunk_size: int = 1200,         # 最大块字符数
        min_chunk_size: int = 200,          # 最小块字符数
        similarity_threshold: float = 0.35,  # 低于此值视为语义断点（绝对模式）
        window_size: int = 3,               # 平滑窗口大小
        use_relative: bool = True,          # 相对断点模式：找局部低谷而非绝对阈值
        min_breakpoints: int = 1,           # 相对模式下最少断点数（0=不强制）
        overlap_paragraphs: int = 1,        # 相邻 chunk 重叠段落数（0=不重叠）
    ):
        self.max_chunk_size = max_chunk_size
        self.min_chunk_size = min_chunk_size
        self.similarity_threshold = similarity_threshold
        self.window_size = window_size
        self.use_relative = use_relative
        self.min_breakpoints = min_breakpoints
        self.overlap_paragraphs = overlap_paragraphs

    def chunk(self, doc: ParsedDocument, embedder=None) -> ChunkResult:
        """
        对文档进行语义分块

        Args:
            doc: 解析后的文档
            embedder: EmbeddingModel 实例（用于计算段落相似度）

        Returns:
            ChunkResult
        """
        paragraphs = doc.paragraphs

        if len(paragraphs) <= 1:
            chunks = [Chunk(
                chunk_id=0,
                content="\n\n".join(paragraphs),
                para_indices=list(range(len(paragraphs))),
            )]
            return ChunkResult(chunks=chunks, total_chunks=1,
                             avg_chunk_size=len(chunks[0].content))

        # Step 1: 计算段落相似度矩阵（如果有 embedder）
        if embedder is not None:
            breakpoints = self._detect_semantic_breakpoints(paragraphs, embedder)
        else:
            # 无 embedder：用段落长度作为简单断点（长段落后可能断）
            breakpoints = self._detect_length_breakpoints(paragraphs)

        # Step 2: 根据断点合并段落为 chunks
        chunks = self._merge_by_breakpoints(paragraphs, breakpoints)

        # Step 3: 后处理——合并过小/拆分过大的 chunk
        chunks = self._postprocess(chunks, paragraphs)

        # Step 4: 计算每个 chunk 覆盖的 page 范围
        if doc.pages:
            chunks = self._compute_page_ranges(chunks, doc.pages)

        avg_size = sum(len(c.content) for c in chunks) // max(len(chunks), 1)
        return ChunkResult(chunks=chunks, total_chunks=len(chunks), avg_chunk_size=avg_size)

    def _detect_semantic_breakpoints(
        self, paragraphs: List[str], embedder
    ) -> List[int]:
        """用 embedding 检测语义断点

        两种模式：
        - 绝对模式（use_relative=False）：相似度低于固定阈值的位置
        - 相对模式（use_relative=True）：找局部低谷 + 低于均值的位置
        """
        # 获取所有段落 embedding
        embeddings = embedder.embed(paragraphs)
        n = len(embeddings)

        # 计算相邻段落相似度
        similarities = []
        for i in range(n - 1):
            sim = np.dot(embeddings[i], embeddings[i + 1])
            similarities.append(float(sim))

        # 平滑处理
        if self.window_size > 1 and len(similarities) >= self.window_size:
            similarities = self._smooth(similarities, self.window_size)

        # 存入实例变量供调试
        self._similarities = similarities

        if self.use_relative:
            breakpoints = self._detect_relative_breakpoints(similarities)
        else:
            breakpoints = self._detect_absolute_breakpoints(similarities)

        return sorted(breakpoints)

    def _detect_absolute_breakpoints(self, similarities: List[float]) -> set:
        """绝对阈值断点"""
        bp = set()
        for i, sim in enumerate(similarities):
            if sim < self.similarity_threshold:
                bp.add(i)
        return bp

    def _detect_relative_breakpoints(self, similarities: List[float]) -> set:
        """相对断点：找局部低谷

        策略：
        1. 找局部极小值（比左右邻居都低）
        2. 必须低于全局均值
        3. 按深度（与均值的差距）排序，取最深的 N 个
        """
        n = len(similarities)
        if n < 3:
            return set()

        mean_sim = np.mean(similarities)
        std_sim = np.std(similarities)

        # 找局部极小值点
        candidates = []  # (index, similarity, depth)
        for i in range(1, n - 1):
            if similarities[i] <= similarities[i - 1] and similarities[i] <= similarities[i + 1]:
                # 局部极小值，且低于均值
                if similarities[i] < mean_sim:
                    depth = mean_sim - similarities[i]
                    candidates.append((i, similarities[i], depth))

        # 如果局部极小值不够，也考虑低于均值-0.5个标准差的位置
        if len(candidates) < self.min_breakpoints:
            fallback_threshold = mean_sim - 0.3 * std_sim
            for i in range(n):
                if similarities[i] < fallback_threshold:
                    if i not in {c[0] for c in candidates}:
                        depth = mean_sim - similarities[i]
                        candidates.append((i, similarities[i], depth))

        # 按深度排序，取最深的
        candidates.sort(key=lambda x: x[2], reverse=True)

        # 保证至少 min_breakpoints 个断点（如果存在够深的低谷）
        if self.min_breakpoints > 0:
            candidates = candidates[:max(self.min_breakpoints, len(candidates))]

        return {c[0] for c in candidates}

    def _detect_length_breakpoints(self, paragraphs: List[str]) -> List[int]:
        """无 embedding 时的简单断点策略"""
        breakpoints = []
        for i in range(len(paragraphs) - 1):
            # 如果前一段很长（>500 字符），可能是独立章节，在此断开
            if len(paragraphs[i]) > 500:
                breakpoints.append(i)
            # 如果前一段以句号/问号/感叹号结尾，且下一段以数字或大写开头
            elif paragraphs[i].rstrip().endswith(("。", "？", "！", ".")) and \
                 paragraphs[i + 1].strip() and \
                 (paragraphs[i + 1].strip()[0].isdigit() or
                  paragraphs[i + 1].strip()[0].isupper()):
                breakpoints.append(i)
        return breakpoints

    @staticmethod
    def _smooth(values: List[float], window: int) -> List[float]:
        """滑动窗口平滑"""
        result = []
        half = window // 2
        n = len(values)
        for i in range(n):
            start = max(0, i - half)
            end = min(n, i + half + 1)
            result.append(sum(values[start:end]) / (end - start))
        return result

    def _merge_by_breakpoints(
        self, paragraphs: List[str], breakpoints: List[int]
    ) -> List[Chunk]:
        """按断点合并段落为 chunks，支持重叠"""
        chunks = []
        chunk_id = 0
        start = 0
        overlap = self.overlap_paragraphs

        for bp in breakpoints:
            if start <= bp:
                core_indices = list(range(start, bp + 1))

                # 重叠：往后多看 overlap_paragraphs 段
                extended_end = min(bp + 1 + overlap, len(paragraphs))
                extended_indices = list(range(start, extended_end))
                content = "\n\n".join(paragraphs[start:extended_end])

                if content.strip():
                    chunks.append(Chunk(
                        chunk_id=chunk_id,
                        content=content,
                        para_indices=core_indices,       # 实际所属段落
                        metadata={"overlap": extended_end - (bp + 1)}  # 记录重叠量
                    ))
                    chunk_id += 1
            start = bp + 1

        # 最后一块（重叠只往前看，无需往后）
        if start < len(paragraphs):
            content = "\n\n".join(paragraphs[start:])
            if content.strip():
                chunks.append(Chunk(
                    chunk_id=chunk_id,
                    content=content,
                    para_indices=list(range(start, len(paragraphs))),
                    metadata={"overlap": 0},
                ))

        return chunks

    def _postprocess(self, chunks: List[Chunk], paragraphs: List[str]) -> List[Chunk]:
        """后处理：合并过小的 chunk，拆分过大的 chunk"""
        if not chunks:
            return chunks

        # 1. 合并过小的 chunk
        merged = []
        for c in chunks:
            if merged and len(c.content) < self.min_chunk_size:
                # 合并到前一个
                prev = merged[-1]
                prev.content += "\n\n" + c.content
                prev.para_indices.extend(c.para_indices)
            else:
                merged.append(c)

        # 2. 拆分过大的 chunk（按段落边界）
        final = []
        chunk_id = 0
        for c in merged:
            if len(c.content) <= self.max_chunk_size:
                c.chunk_id = chunk_id
                final.append(c)
                chunk_id += 1
            else:
                sub_chunks = self._split_large_chunk(c, paragraphs)
                for sc in sub_chunks:
                    sc.chunk_id = chunk_id
                    final.append(sc)
                    chunk_id += 1

        return final

    def _split_large_chunk(self, chunk: Chunk, paragraphs: List[str]) -> List[Chunk]:
        """拆分过大的 chunk（在段落边界处）"""
        result = []
        buf = []
        buf_indices = []
        current_len = 0

        for pi in chunk.para_indices:
            para_text = paragraphs[pi]
            if current_len + len(para_text) > self.max_chunk_size and buf:
                result.append(Chunk(
                    chunk_id=0,
                    content="\n\n".join(buf),
                    para_indices=buf_indices,
                ))
                buf = [para_text]
                buf_indices = [pi]
                current_len = len(para_text)
            else:
                buf.append(para_text)
                buf_indices.append(pi)
                current_len += len(para_text)

        if buf:
            result.append(Chunk(
                chunk_id=0,
                content="\n\n".join(buf),
                para_indices=buf_indices,
            ))

        return result

    @staticmethod
    def _compute_page_ranges(chunks: List[Chunk], pages) -> List[Chunk]:
        """根据每个 chunk 的 para_indices 映射到 page 范围"""
        para_to_page = {}
        for page in pages:
            for pi in range(page.para_start, page.para_end + 1):
                para_to_page[pi] = page.page_number

        for c in chunks:
            page_nums = set()
            for pi in c.para_indices:
                pg = para_to_page.get(pi)
                if pg is not None:
                    page_nums.add(pg)
            if page_nums:
                c.page_start = min(page_nums)
                c.page_end = max(page_nums)
            else:
                c.page_start = 1
                c.page_end = 1

        return chunks


if __name__ == "__main__":
    from doc_parser import DocumentLoader

    test_md = """# 人工智能概述

人工智能（Artificial Intelligence，简称 AI）是计算机科学的一个重要分支，旨在创建能够模拟、延伸和扩展人类智能的理论、方法、技术及应用系统。AI 的研究领域包括知识表示、自动推理、机器学习、自然语言处理、计算机视觉和机器人学等。

## 机器学习基础

机器学习（Machine Learning）是实现人工智能的核心方法之一。与传统的基于规则的系统不同，机器学习通过算法让计算机从数据中自动学习模式和规律，从而做出预测或决策。

机器学习的核心思想是：通过大量数据训练模型，使模型能够泛化到未见过的数据上。

### 监督学习

监督学习（Supervised Learning）是机器学习中最常见的学习范式。在监督学习中，训练数据包含输入特征和对应的标签（正确答案）。模型的目标是学习从输入到输出的映射关系。

常见的监督学习算法包括：
- 线性回归：用于预测连续值
- 逻辑回归：用于二分类问题
- 支持向量机（SVM）：通过寻找最大间隔超平面进行分类
- 决策树和随机森林：基于树结构的分类和回归方法
- 神经网络：通过多层非线性变换学习复杂模式

### 无监督学习

无监督学习（Unsupervised Learning）处理的是没有标签的数据。算法需要自行发现数据中的隐藏结构、模式或分布。

主要任务包括：
- 聚类分析：将相似的数据点分组（如 K-means、层次聚类）
- 降维：减少特征数量同时保留重要信息（如 PCA、t-SNE）
- 异常检测：识别不符合预期模式的数据点
- 关联规则学习：发现变量之间的有趣关系

## 深度学习

深度学习是机器学习的一个子领域，它使用多层（深度）人工神经网络来学习数据的层次化表示。深度学习的"深度"指的是网络中层的数量。

深度学习在近年来取得了突破性进展，主要得益于三个因素：大规模数据集、强大的计算能力（GPU）以及算法创新。

### 卷积神经网络

卷积神经网络（Convolutional Neural Network, CNN）是专门为处理具有网格状拓扑结构的数据而设计的深度学习架构，最典型的应用是图像处理。

CNN 的核心组件包括：
- 卷积层：通过可学习的滤波器提取局部特征
- 池化层：降低特征图的空间尺寸，增加平移不变性
- 全连接层：将提取的特征用于最终的分类或回归任务
"""

    doc = DocumentLoader.load_text(test_md)
    chunker = SemanticChunker(max_chunk_size=800, min_chunk_size=100)

    # 测试无 embedding 的分块
    result = chunker.chunk(doc)
    print(f"总分块数: {result.total_chunks}")
    print(f"平均块大小: {result.avg_chunk_size} 字符")
    for c in result.chunks:
        print(f"\n[Chunk {c.chunk_id}] {len(c.content)} chars, paras: {c.para_indices}")
        print(f"  {c.content[:120]}...")
