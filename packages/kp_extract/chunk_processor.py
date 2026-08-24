"""
Chunk 处理器：embedding + 摘要 + 目录索引 一体化
对每个 chunk 同时做向量化和内容概括，然后用层次聚类形成语义目录。
"""

import os
import json
import numpy as np
from typing import List, Optional, Dict, Any
from dataclasses import dataclass, field
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

from chunker import Chunk


# ============================================================
# 嵌入模型（从原 embedder.py 精简而来）
# ============================================================

class EmbeddingModel:
    """嵌入模型封装，优先用 API embedding，降级到本地模型"""

    def __init__(
        self,
        model_name: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
    ):
        self.model_name = model_name or os.getenv("EMBEDDING_MODEL", "text-embedding-v4")
        # 通用变量优先，DashScope 变量为兼容回退
        self.api_key = (api_key
                        or os.getenv("OPENAI_API_KEY")
                        or os.getenv("DASHSCOPE_API_KEY"))
        self.base_url = (base_url
                         or os.getenv("OPENAI_BASE_URL")
                         or os.getenv("DASHSCOPE_BASE_URL")
                         or "https://dashscope.aliyuncs.com/compatible-mode/v1")
        self._client = None
        self._local_model = None
        self._use_local = False

        # 尝试初始化 API 客户端
        if self.api_key:
            try:
                from openai import OpenAI
                self._client = OpenAI(api_key=self.api_key, base_url=self.base_url)
            except Exception:
                pass

        if self._client is None:
            # 降级到本地模型
            try:
                from sentence_transformers import SentenceTransformer
                self._local_model = SentenceTransformer(
                    "paraphrase-multilingual-MiniLM-L12-v2"
                )
                self._use_local = True
            except ImportError:
                print("[提示] 无 embedding 后端，将使用降级策略（长度断点分块）")

    def embed(self, texts: List[str]) -> np.ndarray:
        """批量向量化"""
        if self._client is not None:
            return self._embed_api(texts)
        elif self._local_model is not None:
            vecs = self._local_model.encode(texts, normalize_embeddings=True)
            return np.array(vecs)
        else:
            # 完全没有 embedding 后端，返回零向量（调用方应处理）
            return np.zeros((len(texts), 384))

    def embed_single(self, text: str) -> np.ndarray:
        return self.embed([text])[0]

    def _embed_api(self, texts: List[str]) -> np.ndarray:
        """通过 DashScope / OpenAI 兼容 API 向量化"""
        all_embeddings = []
        batch_size = 10  # DashScope text-embedding-v4 限制 batch≤10
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            resp = self._client.embeddings.create(
                model=self.model_name, input=batch,
            )
            all_embeddings.extend([d.embedding for d in resp.data])
        return np.array(all_embeddings)

    @property
    def dimension(self) -> int:
        if self._local_model is not None:
            return self._local_model.get_sentence_embedding_dimension()
        return 1536  # Qwen text-embedding-v4 默认

    @property
    def available(self) -> bool:
        return self._client is not None or self._local_model is not None


# ============================================================
# LLM 客户端
# ============================================================

class LLMClient:
    """LLM 客户端，基于 OpenAI 兼容协议，支持任意厂商 API"""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: int = 600,
        domain: Optional[str] = None,
    ):
        # 通用变量优先，DashScope 变量为兼容回退
        self.api_key = (api_key
                        or os.getenv("OPENAI_API_KEY")
                        or os.getenv("DASHSCOPE_API_KEY"))
        self.base_url = (base_url
                         or os.getenv("OPENAI_BASE_URL")
                         or os.getenv("DASHSCOPE_BASE_URL")
                         or "https://dashscope.aliyuncs.com/compatible-mode/v1")
        self.model = model or os.getenv("LLM_MODEL", "qwen-plus")
        self.timeout = timeout
        self.domain = domain
        self._client = None

    @property
    def client(self):
        if self._client is None:
            from openai import OpenAI
            self._client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=self.timeout,
            )
        return self._client

    def chat(self, messages: List[Dict[str, str]],
             temperature: float = 0.3, max_tokens: int = 2000,
             retries: int = 3, inject_domain: bool = True) -> str:
        """发送聊天请求，支持自动重试

        inject_domain: 是否将 self.domain 注入到第一条 system 消息中。
                       默认 True（摘要、提取、关系等场景）；
                       去重融合、目录解析、类型分类等纯机械任务请传 False。
        """
        import time

        # 注入领域声明到第一条 system 消息
        msg_list = list(messages)
        if inject_domain and self.domain:
            for i, m in enumerate(msg_list):
                if m["role"] == "system":
                    msg_list[i] = {
                        "role": "system",
                        "content": f"【上下文】你正在处理的是：{self.domain}\n请据此调整分析方向和用词。\n\n{m['content']}",
                    }
                    break

        last_error = None
        for attempt in range(retries):
            try:
                resp = self.client.chat.completions.create(
                    model=self.model,
                    messages=msg_list,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                return resp.choices[0].message.content
            except Exception as e:
                last_error = e
                if attempt < retries - 1:
                    wait = 2 ** attempt
                    print(f"  [重试 {attempt+1}/{retries}] {e}，{wait}s 后重试...")
                    time.sleep(wait)
        raise last_error


# ============================================================
# 向量存储
# ============================================================

@dataclass
class ChunkRecord:
    """chunk 的完整记录：向量 + 摘要"""
    chunk_id: int
    content: str
    vector: np.ndarray
    summary: str                      # 概括
    key_points: List[str]             # 关键要点
    page_start: int = 1               # 起始页码
    page_end: int = 1                 # 结束页码
    content_type: str = "other"       # definition/example/method/formula/application/other
    para_indices: List[int] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


class VectorStore:
    """向量存储 + 检索"""

    def __init__(self):
        self._records: List[ChunkRecord] = []
        self._vectors: Optional[np.ndarray] = None

    def add(self, records: List[ChunkRecord]):
        self._records.extend(records)
        vecs = np.array([r.vector for r in records])
        if self._vectors is None:
            self._vectors = vecs
        else:
            self._vectors = np.vstack([self._vectors, vecs])

    def search(self, query_vector: np.ndarray, top_k: int = 5) -> List[Dict]:
        if self._vectors is None or len(self._records) == 0:
            return []
        sims = np.dot(self._vectors, query_vector)
        indices = np.argsort(sims)[-top_k:][::-1]
        return [
            {
                "chunk_id": self._records[i].chunk_id,
                "score": float(sims[i]),
                "content": self._records[i].content,
                "summary": self._records[i].summary,
            }
            for i in indices
        ]

    def search_text(self, query: str, embedder: EmbeddingModel, top_k: int = 5):
        qv = embedder.embed_single(query)
        return self.search(qv, top_k)

    def save(self, file_path: str):
        data = {
            "records": [
                {
                    "chunk_id": r.chunk_id,
                    "vector": r.vector.tolist(),
                    "content": r.content,
                    "summary": r.summary,
                    "key_points": r.key_points,
                    "para_indices": r.para_indices,
                }
                for r in self._records
            ]
        }
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def __len__(self):
        return len(self._records)

    def __getitem__(self, idx):
        return self._records[idx]


# ============================================================
# 摘要器
# ============================================================

@dataclass
class ChunkSummary:
    chunk_id: int
    summary: str
    key_points: List[str]


class Summarizer:
    """chunk 内容概括"""

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def summarize(self, chunk: Chunk) -> ChunkSummary:
        prompt = f"""请用 2-3 句话概括以下文档片段的核心内容，并提取 3-5 个关键要点。

---
{chunk.content[:3000]}
---

按以下格式输出：
【概括】
（概括内容）

【要点】
- 要点1
- 要点2
- ...
"""
        try:
            resp = self.llm.chat([
                {"role": "system", "content": "你是专业的知识提炼助手。"},
                {"role": "user", "content": prompt},
            ])
            summary, points = self._parse(resp)
        except Exception:
            summary = chunk.content[:200].replace("\n", " ")
            points = [chunk.content[:80]]

        return ChunkSummary(chunk_id=chunk.chunk_id, summary=summary, key_points=points)

    def summarize_batch(self, chunks: List[Chunk], show_progress: bool = True,
                       max_workers: int = 8) -> List[ChunkSummary]:
        results: List[Optional[ChunkSummary]] = [None] * len(chunks)
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_idx = {
                executor.submit(self.summarize, c): i
                for i, c in enumerate(chunks)
            }
            completed = 0
            total = len(chunks)
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                results[idx] = future.result()
                completed += 1
                if show_progress:
                    print(f"\r  概括进度: {completed}/{total}", end="", flush=True)
        if show_progress:
            print()
        return results  # type: ignore[return-value]

    @staticmethod
    def _parse(resp: str):
        summary = ""
        points = []
        if "【概括】" in resp:
            parts = resp.split("【概括】", 1)[1]
            if "【要点】" in parts:
                summary = parts.split("【要点】")[0].strip()
                pts = parts.split("【要点】")[1].strip()
            else:
                summary = parts.strip()
                pts = ""
        else:
            summary = resp.strip()
            pts = ""
        for line in pts.split("\n"):
            line = line.strip().lstrip("-•*0123456789.、 ")
            if line:
                points.append(line)
        return summary, points


# ============================================================
# ContentType 分类器
# ============================================================

class ContentTypeClassifier:
    """用 LLM 判别每个 chunk 的内容类型"""

    TYPE_OPTIONS = ["definition", "example", "method", "formula", "application", "other"]

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def classify(self, chunk: 'Chunk') -> str:
        prompt = f"""请判断以下文档片段的内容类型，从下列选项中选一个：

类型选项：定义(definition) / 例题(example) / 方法步骤(method) / 公式(formula) / 应用(application) / 其他(other)

片段内容：
---
{chunk.content[:2000]}
---

只输出一个英文单词（definition/example/method/formula/application/other），不要解释。"""
        try:
            result = self.llm.chat(
                [{"role": "user", "content": prompt}],
                max_tokens=20,
            )
            result = result.strip().lower()
            if result in self.TYPE_OPTIONS:
                return result
        except Exception:
            pass
        return "other"

    def classify_batch(self, chunks: List['Chunk'], show_progress: bool = True,
                       max_workers: int = 8) -> List[str]:
        results: List[Optional[str]] = [None] * len(chunks)
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_idx = {
                executor.submit(self.classify, c): i
                for i, c in enumerate(chunks)
            }
            completed = 0
            total = len(chunks)
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                results[idx] = future.result()
                completed += 1
                if show_progress:
                    print(f"\r  类型分类: {completed}/{total}", end="", flush=True)
        if show_progress:
            print()
        return results  # type: ignore[return-value]


# ============================================================
# 目录索引构建
# ============================================================

@dataclass
class TopicNode:
    """语义目录节点"""
    topic_id: str
    label: str                       # 节点标签（LLM 生成的章节标题）
    summary: str                     # 该主题的摘要
    chunk_ids: List[int]             # 属于该主题的 chunk
    children: List['TopicNode'] = field(default_factory=list)


class TopicIndexer:
    """
    目录索引构建器
    通过层次聚类 + LLM 生成语义目录结构
    """

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def build(self, records: List[ChunkRecord]) -> List[TopicNode]:
        """
        输入 chunk 记录（含向量+摘要），输出语义目录树
        """
        if len(records) <= 1:
            return [TopicNode(
                topic_id="T-0001",
                label="全文",
                summary=records[0].summary if records else "",
                chunk_ids=[r.chunk_id for r in records],
            )]

        vectors = np.array([r.vector for r in records])

        # 层次聚类
        from scipy.cluster.hierarchy import linkage, fcluster
        from scipy.spatial.distance import pdist

        dists = pdist(vectors, metric="cosine")
        Z = linkage(dists, method="ward")

        # 自动确定聚类数：用最大距离的 30% 做阈值
        max_d = Z[-1, 2] if len(Z) > 0 else 1.0
        threshold = max_d * 0.3
        labels = fcluster(Z, threshold, criterion="distance")

        # 按聚类分组
        clusters = defaultdict(list)
        for i, label in enumerate(labels):
            clusters[int(label)].append(i)

        # 为每个聚类生成标题
        topics = []
        topic_id = 0
        for cluster_id in sorted(clusters.keys()):
            indices = clusters[cluster_id]
            cluster_records = [records[i] for i in indices]
            label = self._generate_topic_label(cluster_records)

            topic_id += 1
            topics.append(TopicNode(
                topic_id=f"T-{topic_id:04d}",
                label=label,
                summary="\n".join(r.summary for r in cluster_records),
                chunk_ids=[r.chunk_id for r in cluster_records],
            ))

        return topics

    def _generate_topic_label(self, records: List[ChunkRecord]) -> str:
        """用 LLM 为聚类生成简短标题"""
        summaries = "\n".join(
            f"- {r.summary[:200]}" for r in records[:5]
        )
        prompt = f"""以下是一组相关文档片段的摘要，请为这组内容生成一个简短的章节标题（5-15字）。

{summaries}

直接输出标题，不要任何解释。"""
        try:
            label = self.llm.chat([
                {"role": "user", "content": prompt},
            ], max_tokens=50)
            return label.strip()
        except Exception:
            # 降级：用第一个摘要的前 20 字
            return records[0].summary[:20] + "..."

    def to_dict(self, topics: List[TopicNode]) -> List[Dict]:
        """序列化目录"""
        result = []
        for t in topics:
            result.append({
                "topic_id": t.topic_id,
                "label": t.label,
                "summary": t.summary,
                "chunk_ids": t.chunk_ids,
                "chunk_count": len(t.chunk_ids),
            })
        return result


# ============================================================
# ChunkProcessor：统一的处理入口
# ============================================================

class ChunkProcessor:
    """
    统一处理器：对 chunks 做 embedding + 摘要 + 目录索引
    """

    def __init__(
        self,
        embedder: Optional[EmbeddingModel] = None,
        llm: Optional[LLMClient] = None,
    ):
        self.embedder = embedder or EmbeddingModel()
        self.llm = llm or LLMClient()
        self.summarizer = Summarizer(self.llm)
        self.classifier = ContentTypeClassifier(self.llm)
        self.indexer = TopicIndexer(self.llm)
        self.vector_store = VectorStore()
        self.records: List[ChunkRecord] = []
        self.topics: List[TopicNode] = []

    def process(self, chunks: List[Chunk], output_dir: str = "./output",
                show_progress: bool = True) -> Dict:
        """处理所有 chunks"""
        if show_progress:
            print(f"  嵌入模型: {'API' if self.embedder._client else '本地'} ({self.embedder.dimension}维)")

        # Step 1: embedding
        texts = [c.content for c in chunks]
        if show_progress:
            print(f"  正在向量化 {len(texts)} 个块...")
        vectors = self.embedder.embed(texts)

        # Step 2: 摘要
        if show_progress:
            print(f"  正在概括 {len(chunks)} 个块...")
        summaries = self.summarizer.summarize_batch(chunks, show_progress)

        # Step 2.5: 内容类型分类
        if show_progress:
            print(f"  正在分类 {len(chunks)} 个块...")
        content_types = self.classifier.classify_batch(chunks, show_progress)

        # 回写 chunk 的 content_type 和 clean_text
        for chunk, ct in zip(chunks, content_types):
            chunk.content_type = ct
            chunk.clean_text = chunk.content

        # Step 3: 组装记录
        self.records = []
        for i, chunk in enumerate(chunks):
            rec = ChunkRecord(
                chunk_id=chunk.chunk_id,
                content=chunk.content,
                vector=vectors[i],
                summary=summaries[i].summary,
                key_points=summaries[i].key_points,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                content_type=chunk.content_type,
                para_indices=chunk.para_indices,
            )
            self.records.append(rec)
        self.vector_store.add(self.records)

        # Step 4: 构建目录索引
        if show_progress:
            print(f"  正在构建语义目录...")
        self.topics = self.indexer.build(self.records)

        if show_progress:
            print(f"  ✓ 完成：{len(self.records)} 个块, {len(self.topics)} 个主题")

        # 保存结果
        os.makedirs(output_dir, exist_ok=True)

        # 向量库
        vec_path = os.path.join(output_dir, "vectors.json")
        self.vector_store.save(vec_path)

        # 摘要
        summary_path = os.path.join(output_dir, "summaries.json")
        self._save_summaries(summary_path)

        # 目录
        toc_path = os.path.join(output_dir, "topic_index.json")
        self._save_topics(toc_path)

        return {
            "records": len(self.records),
            "topics": len(self.topics),
            "topic_index": self.indexer.to_dict(self.topics),
        }

    def _save_summaries(self, path: str):
        data = {
            "chunks": [
                {
                    "chunk_id": r.chunk_id,
                    "page_start": r.page_start,
                    "page_end": r.page_end,
                    "content_type": r.content_type,
                    "summary": r.summary,
                    "key_points": r.key_points,
                    "content_preview": r.content[:200],
                }
                for r in self.records
            ]
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def _save_topics(self, path: str):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.indexer.to_dict(self.topics), f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    from doc_parser import DocumentLoader
    from chunker import SemanticChunker

    test_md = """# 机器学习入门

机器学习是人工智能的一个分支，使计算机能从数据中学习。

## 监督学习

监督学习使用带标签数据训练模型。常用算法有线性回归和决策树。

## 无监督学习

无监督学习处理无标签数据，主要用于聚类和降维。

## 深度学习

深度学习使用多层神经网络学习数据的层次化表示。
"""
    doc = DocumentLoader.load_text(test_md)
    chunker = SemanticChunker(max_chunk_size=800)
    result = chunker.chunk(doc)

    processor = ChunkProcessor()
    info = processor.process(result.chunks, show_progress=True)
    print("\n结果:", json.dumps(info, ensure_ascii=False, indent=2))
