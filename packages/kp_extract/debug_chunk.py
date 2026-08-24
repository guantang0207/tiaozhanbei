"""
调试语义分块：打印每一步的相似度矩阵和断点位置
"""
import sys
import io
import numpy as np
from pathlib import Path

if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

from doc_parser import DocumentLoader
from chunker import SemanticChunker
from chunk_processor import EmbeddingModel


def debug_chunk(filepath: str):
    # 加载文档（统一读取文件内容后走 load_text）
    with open(filepath, 'r', encoding='utf-8') as f:
        text = f.read()
    doc = DocumentLoader.load_text(text)

    paragraphs = doc.paragraphs
    print("=" * 60)
    print(f"文档: {filepath}")
    print(f"总字符数: {sum(len(p) for p in paragraphs)}")
    print(f"段落数: {len(paragraphs)}")
    print("=" * 60)

    # 打印每个段落（截断显示）
    for i, p in enumerate(paragraphs):
        preview = p.replace('\n', ' ')[:80]
        print(f"  P{i:02d} [{len(p):3d}字符] {preview}...")

    print("\n" + "=" * 60)
    print("计算 embedding 并检测语义断点")
    print("=" * 60)

    # 向量化所有段落
    embedder = EmbeddingModel()
    embeddings = embedder.embed(paragraphs)
    print(f"embedding 维度: {embeddings.shape[1]}")
    mode = "API (Qwen text-embedding-v4)" if embedder._client else ("本地 sentence-transformers" if embedder._local_model else "无后端")
    print(f"使用模型: {mode}")

    # Step 1: 计算原始相似度
    raw_similarities = []
    for i in range(len(embeddings) - 1):
        sim = float(np.dot(embeddings[i], embeddings[i + 1]))
        raw_similarities.append(sim)

    # 计算全局统计
    mean_sim = np.mean(raw_similarities)
    std_sim = np.std(raw_similarities)
    print(f"全局统计: 均值={mean_sim:.4f}, 标准差={std_sim:.4f}, 最小值={min(raw_similarities):.4f}, 最大值={max(raw_similarities):.4f}")

    # 打印原始相似度
    print(f"\n相邻段落 cosine 相似度:")
    print("-" * 70)
    for i, sim in enumerate(raw_similarities):
        bar_len = int(sim * 40)
        bar = "█" * bar_len + "░" * (40 - bar_len)
        # 标记：局部极小值 + 低于均值
        is_min = (i > 0 and i < len(raw_similarities) - 1 and
                  sim <= raw_similarities[i-1] and sim <= raw_similarities[i+1])
        below_mean = sim < mean_sim
        tags = []
        if is_min:
            tags.append("局部低谷")
        if below_mean:
            tags.append("低于均值")
        tag_str = " ◀ " + ",".join(tags) if tags else ""
        print(f"  P{i:02d}↔P{i+1:02d}  sim={sim:.4f}  [{bar}]{tag_str}")

    # 平滑后
    chunker = SemanticChunker(similarity_threshold=0.35, window_size=3, use_relative=True, min_breakpoints=2)
    if len(raw_similarities) >= 3:
        smoothed = chunker._smooth(raw_similarities, 3)
        mean_sm = np.mean(smoothed)
        print(f"\n滑动窗口平滑后 (window=3), 均值={mean_sm:.4f}:")
        print("-" * 70)
        for i, (raw, sm) in enumerate(zip(raw_similarities, smoothed)):
            is_min = (i > 0 and i < len(smoothed) - 1 and
                      sm <= smoothed[i-1] and sm <= smoothed[i+1])
            below_mean = sm < mean_sm
            tags = []
            if is_min:
                tags.append("局部低谷")
            if below_mean:
                tags.append("低于均值")
            tag_str = " ◀ " + ",".join(tags) if tags else ""
            print(f"  P{i:02d}↔P{i+1:02d}  raw={raw:.4f} → smooth={sm:.4f}{tag_str}")

    # 相对断点检测
    print(f"\n相对断点检测 (找局部低谷+低于均值):")
    print("-" * 70)
    bp = chunker._detect_relative_breakpoints(smoothed if len(raw_similarities) >= 3 else raw_similarities)
    if bp:
        for b in sorted(bp):
            sim_val = smoothed[b] if len(raw_similarities) >= 3 else raw_similarities[b]
            depth = mean_sm - sim_val if len(raw_similarities) >= 3 else mean_sim - sim_val
            print(f"  断点在 P{b}↔P{b+1} 之间 (相似度={sim_val:.4f}, 低于均值{depth:.4f})")
    else:
        print(f"  未检测到相对断点")

    # 对比绝对模式
    abs_bp = chunker._detect_absolute_breakpoints(smoothed if len(raw_similarities) >= 3 else raw_similarities)
    print(f"\n绝对模式对比 (阈值=0.35):")
    print(f"  断点数: {len(abs_bp)} (相对模式: {len(bp)})")

    # 执行分块
    result = chunker.chunk(doc, embedder=embedder)

    print(f"\n" + "=" * 60)
    print(f"分块结果: {result.total_chunks} 个 chunk, 平均 {result.avg_chunk_size} 字符")
    print("=" * 60)

    for c in result.chunks:
        overlap_info = c.metadata.get("overlap", 0)
        print(f"\n[Chunk {c.chunk_id}] {len(c.content)} 字符, "
              f"核心: P{c.para_indices[0]}→P{c.para_indices[-1]} "
              f"(共{len(c.para_indices)}段)" + 
              (f" +{overlap_info}段重叠" if overlap_info else ""))
        lines = c.content.split('\n')
        print(f"  开头: {lines[0][:100]}")
        print(f"  结尾: {lines[-1][:100]}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="test_doc.md")
    args = ap.parse_args()
    debug_chunk(args.input)
