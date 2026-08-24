"""
知识提取与知识图谱构建系统 - 主流程
=====================================

管线（6步，标题对齐是可选的预处理）：
  标题对齐预处理 → 文档加载 → 语义分块 → embedding+摘要+目录 → 知识点提取 → 知识图谱

用法：
  python main.py --input <文件路径> [--output <输出目录>]
  python main.py --input doc.md
  python main.py --input "ch1.md,ch2.md,ch3.md" --output ./my_output
  python main.py --input "docs/*.md" --domain "高等数学（同济版）下册，理工科本科教材"
  python main.py --input doc.md --domain "电路分析基础，第二章" --llm-model qwen-plus
"""

import os
import io
import sys
import re
import json
import glob
import argparse
from pathlib import Path
from datetime import datetime
from typing import Optional, List

# 修复 Windows 编码
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

# 加载 .env 环境变量
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:
    pass

from doc_parser import DocumentLoader, ParsedDocument
from chunker import SemanticChunker, ChunkResult, Chunk
from chunk_processor import (
    EmbeddingModel, LLMClient, ChunkProcessor,
    ChunkRecord, TopicNode,
)
from knowledge_extractor import (
    KnowledgeExtractor, KnowledgePoint,
    KnowledgeExtractionResult, KnowledgeType,
)
from knowledge_graph import KnowledgeGraph
from toc_parser import TOCParser
from mineru_client import MinerUClient, MINERU_SUPPORTED_EXTS


# ============================================================
# 多文件路径解析
# ============================================================

def resolve_input_files(input_spec: str) -> List[Path]:
    """
    解析 --input 参数，支持：
    - .md / .txt 单文件
    - 逗号分隔多文件："a.md,b.md"
    - glob 通配符："docs/*.md"
    """
    files = []
    for part in input_spec.split(","):
        part = part.strip()
        if not part:
            continue
        # glob 展开
        matched = glob.glob(part)
        if matched:
            for m in matched:
                p = Path(m)
                if p.is_file() and (
                    p.suffix.lower() in (".md", ".txt", ".zip")
                    or p.suffix.lower() in MINERU_SUPPORTED_EXTS
                ):
                    files.append(p)
                elif p.is_file():
                    print(f"  ⚠ 跳过不支持的文件类型: {p.name}")
        else:
            # 没匹配到 glob，当作已存在的文件路径（支持带逗号的文件名）
            p = Path(part)
            if p.is_file() and (
                p.suffix.lower() in (".md", ".txt", ".zip")
                or p.suffix.lower() in MINERU_SUPPORTED_EXTS
            ):
                files.append(p)
            elif p.is_file():
                print(f"  ⚠ 跳过不支持的文件类型: {p.name}")
            else:
                print(f"  ⚠ 文件不存在: {part}")

    # 去重 + 排序
    seen = set()
    unique = []
    for f in files:
        key = str(f.absolute())
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique


# ============================================================
# 管线
# ============================================================

class KnowledgePipeline:
    """知识提取管线"""

    def __init__(
        self,
        # 分块
        max_chunk_size: int = 1600,
        min_chunk_size: int = 400,
        # 嵌入
        embedding_model: Optional[str] = None,
        # LLM
        llm_model: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        # 输出
        output_dir: str = "./output",
        # 领域声明（全局注入，帮助各阶段调整分析方向）
        domain: Optional[str] = None,
        # 标题对齐
        enable_toc_align: bool = True,
        force_toc: bool = False,
        # 章节拆分
        enable_section_split: bool = True,
        max_section_workers: int = 4,
        split_level: int = 1,
        # 知识点提取
        max_points_per_chunk: int = 3,
        # MinerU 文档解析
        mineru_token: Optional[str] = None,
    ):
        self.max_chunk_size = max_chunk_size
        self.min_chunk_size = min_chunk_size
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.domain = domain
        self.enable_toc_align = enable_toc_align
        self.force_toc = force_toc
        self.enable_section_split = enable_section_split
        self.max_section_workers = max_section_workers
        self.split_level = split_level
        self.max_points_per_chunk = max_points_per_chunk

        # 初始化各模块
        self.embedder = EmbeddingModel(
            model_name=embedding_model,
            api_key=api_key,
            base_url=base_url,
        )

        self.llm_client = LLMClient(
            api_key=api_key,
            base_url=base_url,
            model=llm_model,
            domain=domain,
        )

        self.chunker = SemanticChunker(
            max_chunk_size=max_chunk_size,
            min_chunk_size=min_chunk_size,
        )

        self.processor = ChunkProcessor(
            embedder=self.embedder,
            llm=self.llm_client,
        )

        # 标题对齐器
        self.toc_parser = TOCParser(llm_client=self.llm_client)

        # MinerU 文档解析（非 Markdown 文件自动转换）
        self.mineru = MinerUClient(api_token=mineru_token, output_root=str(self.output_dir))

        # 提取器（内部使用 uuid 临时标识，阶段末统一重编号）
        self.extractor = KnowledgeExtractor(
            llm_client=self.llm_client,
            domain=domain,
            max_points_per_chunk=self.max_points_per_chunk,
        )

        # 当前文档结果
        self.doc: Optional[ParsedDocument] = None
        self.chunk_result: Optional[ChunkResult] = None
        self.knowledge_result: Optional[KnowledgeExtractionResult] = None
        self.knowledge_graph: Optional[KnowledgeGraph] = None

    # ----------------------------------------------------------
    # 核心管线（单文档）
    # ----------------------------------------------------------

    def run(self, input_path: str):
        """执行完整管线（单文件）"""
        input_files = resolve_input_files(input_path)
        if not input_files:
            print("❌ 没有找到有效文件")
            return self

        if len(input_files) == 1:
            return self._run_single(str(input_files[0]))
        else:
            print(f"\n📚 检测到 {len(input_files)} 个文件，将统一编号处理")
            return self._run_multi(input_files)

    def _run_single(self, file_path: str) -> 'KnowledgePipeline':
        """处理单个文件（可能触发章节拆分）"""
        print("=" * 60)
        print("  知识提取与知识图谱构建系统")
        print("=" * 60)

        # ========================================================
        # Step 0: 标题对齐预处理（目录解析 + 正则匹配）
        # 内联处理以捕获 toc_items，为章节拆分提供边界信息
        # ========================================================
        raw_text = self._load_raw_text(file_path)
        original_len = len(raw_text)
        toc_items = []

        if self.enable_toc_align:
            print("\n[Step 0] 标题对齐预处理...")
            text_len = len(raw_text)
            if text_len >= self.toc_parser.long_text_threshold or self.force_toc:
                toc_items = self.toc_parser.extract_toc(raw_text)
                if not toc_items:
                    print("  LLM 未提取到目录，尝试启发式标题识别")
                    toc_items = self.toc_parser._heuristic_extract(raw_text)
                if toc_items:
                    aligned_text = self.toc_parser.align_headings(raw_text, toc_items)
                else:
                    aligned_text = raw_text
            else:
                aligned_text = raw_text
                print(f"  文本较短 ({text_len} 字)，跳过目录解析")

            if aligned_text != raw_text:
                print(f"  ✓ 标题对齐完成（{original_len} → {len(aligned_text)} 字符）")
            else:
                print(f"  ✓ 标题格式无需调整")
        else:
            aligned_text = raw_text

        # ========================================================
        # Step 0.5: 章节拆分检测
        # ========================================================
        if (
            self.enable_section_split
            and toc_items
            and (len(aligned_text) >= self.toc_parser.long_text_threshold or self.force_toc)
        ):
            sections = self.toc_parser.split_by_sections(
                aligned_text, toc_items, split_level=self.split_level
            )
            if len(sections) > 1:
                return self._run_sections(sections, file_path, aligned_text)

        # ========================================================
        # Step 1: 加载文档（分页）
        # ========================================================
        print("\n[Step 1/4] 加载文档...")
        file_name = Path(file_path).name
        self.doc = DocumentLoader.load_text(aligned_text, source_name=file_path)
        print(f"  ✓ 源文件: {file_name}")
        print(f"  ✓ 段落数: {len(self.doc.paragraphs)}")
        print(f"  ✓ 物理页数: {len(self.doc.pages)}（每页约 800 字）")
        print(f"  ✓ 总字符: {self.doc.total_chars}")
        print(f"  ✓ 标题线索: {len(self.doc.headings)} 个")

        # ========================================================
        # Step 2: 语义分块 + embedding + 摘要 + 目录
        # ========================================================
        print("\n[Step 2/4] 语义分块 + 向量化 + 概括...")

        self.chunk_result = self.chunker.chunk(self.doc, embedder=self.embedder)
        print(f"  ✓ 语义分块: {self.chunk_result.total_chunks} 个")
        print(f"  ✓ 平均大小: {self.chunk_result.avg_chunk_size} 字符")

        proc_info = self.processor.process(
            self.chunk_result.chunks,
            output_dir=str(self.output_dir),
            show_progress=True,
        )
        print(f"  ✓ 向量化完成: {proc_info['records']} 条")
        print(f"  ✓ 语义目录: {proc_info['topics']} 个主题")

        # 打印每个 chunk
        print(f"\n  📄 Chunk 列表（{self.chunk_result.total_chunks} 个）：")
        for c in self.chunk_result.chunks:
            pg = f"p{c.page_start}" if c.page_start == c.page_end else f"p{c.page_start}-{c.page_end}"
            print(f"     [{c.content_type}] {pg}  chunk-{c.chunk_id}: {c.content[:60].replace(chr(10),' ')}...")

        # 保存 chunks.json
        chunks_path = self.output_dir / "chunks.json"
        self._save_chunks(chunks_path)
        print(f"  ✓ 已保存: {chunks_path}")

        # 打印目录
        print("\n  📑 语义目录索引:")
        for t in proc_info["topic_index"]:
            print(f"     [{t['topic_id']}] {t['label']} ({t['chunk_count']} chunks)")

        # ========================================================
        # Step 3: 知识点提取（内部使用 uuid，阶段末统一重编号）
        # ========================================================
        print("\n[Step 3/4] 知识点提取...")

        doc_info = {
            "full_text": self.doc.text,
            "headings": self.doc.headings,
            "topics": [
                {"label": t.label, "chunk_ids": t.chunk_ids}
                for t in self.processor.topics
            ],
        }

        self.knowledge_result = self.extractor.extract_from_chunks(
            self.chunk_result.chunks, show_progress=True,
            embedder=self.embedder,
            doc_info=doc_info,
        )

        # 阶段末：UUID → 顺序编号
        KnowledgeExtractor.renumber_kps(self.knowledge_result, start=0)

        print(f"  ✓ 知识点: {self.knowledge_result.total_points} 个")
        print(f"  ✓ 编号范围: KP-0001 ~ KP-{self.knowledge_result.total_points:04d}")
        print(f"  ✓ 类型分布: {dict(self.knowledge_result.type_distribution)}")

        # 保存文档概览
        if self.knowledge_result.document_overview:
            overview_path = self.output_dir / "document_overview.md"
            with open(overview_path, "w", encoding="utf-8") as f:
                f.write(self.knowledge_result.document_overview)
            print(f"  ✓ 文档概览已保存: {overview_path}")

        # 保存知识点
        kp_path = self.output_dir / "knowledge_points.json"
        self._save_knowledge_points(kp_path)
        print(f"  ✓ 已保存: {kp_path}")

        # ========================================================
        # Step 4: 构建知识图谱
        # ========================================================
        print("\n[Step 4/4] 构建知识图谱...")
        self.knowledge_graph = KnowledgeGraph()
        self.knowledge_graph.build(
            self.knowledge_result,
            embedder=self.embedder,
            llm=self.llm_client,
        )

        graph_json_path = self.output_dir / "knowledge_graph.json"
        self.knowledge_graph.to_json(str(graph_json_path))
        print(f"  ✓ 图谱节点: {len(self.knowledge_graph.nodes)}")
        print(f"  ✓ 图谱边: {len(self.knowledge_graph.edges)}")

        kpc_path = self.output_dir / "knowledge_point_chunks.json"
        self._save_kp_chunks(kpc_path)
        print(f"  ✓ 已保存: {kpc_path}")

        # 关系统计
        edge_types = {}
        for e in self.knowledge_graph.edges:
            edge_types[e.relation_type] = edge_types.get(e.relation_type, 0) + 1
        for t, c in edge_types.items():
            print(f"     {t}: {c} 条")

        # 生成报告
        report_path = self.output_dir / "report.md"
        self._generate_report(report_path)
        print(f"  ✓ 报告: {report_path}")

        print("\n" + "=" * 60)
        print("  处理完成！")
        print(f"  输出目录: {self.output_dir.absolute()}")
        print("=" * 60)

        return self

    def _run_multi(self, input_files: List[Path]) -> 'KnowledgePipeline':
        """处理多个文件，Phase 1 并行预处理，Phase 2 顺序提取，全局编号连续"""
        print("=" * 60)
        print(f"  多文件批量知识提取 ({len(input_files)} 个文件)")
        print("=" * 60)

        # 显示所有文件
        for i, f in enumerate(input_files):
            print(f"  [{i+1}] {f.name}")

        # ============================================================
        # Phase 1: 文件预处理并行（Steps 0-2: TOC→分页→分块→摘要+分类）
        # 每个文件创建独立 ChunkProcessor，彻底避免共享状态冲突
        # ============================================================
        print(f"\n[Phase 1] 文件预处理并行（{len(input_files)} 文件）...")

        from concurrent.futures import ThreadPoolExecutor, as_completed

        def _preprocess_one(file_path, file_idx):
            """单个文件的 Steps 0-2，完全无共享可变状态"""
            raw_text = self._load_raw_text(str(file_path))
            if self.enable_toc_align:
                aligned = self.toc_parser.process(raw_text, force=self.force_toc)
            else:
                aligned = raw_text
            doc = DocumentLoader.load_text(aligned, source_name=str(file_path))
            chunk_result = self.chunker.chunk(doc, embedder=self.embedder)

            file_processor = ChunkProcessor(embedder=self.embedder, llm=self.llm_client)
            proc_info = file_processor.process(
                chunk_result.chunks,
                output_dir=str(self.output_dir / f"chunks_{file_idx:02d}"),
                show_progress=True,
            )
            return {
                "file_idx": file_idx,
                "file_name": file_path.name,
                "file_path": file_path,
                "doc": doc,
                "chunk_result": chunk_result,
                "processor": file_processor,
            }

        per_file = []
        pf_max_workers = min(len(input_files), 4)
        with ThreadPoolExecutor(max_workers=pf_max_workers) as executor:
            futures = {
                executor.submit(_preprocess_one, fp, i): fp
                for i, fp in enumerate(input_files)
            }
            for future in as_completed(futures):
                per_file.append(future.result())

        # 按原始顺序排序
        per_file.sort(key=lambda x: x["file_idx"])

        # ============================================================
        # Phase 2: 顺序分配 chunk_id 偏移 + 知识点提取（Step 3）
        # ============================================================
        print(f"\n[Phase 2] 知识点提取...")

        all_points: List[KnowledgePoint] = []
        all_chunks: List[Chunk] = []
        all_type_dist = {}
        all_chunk_index = {}
        total_chunks = 0
        chunk_offset = 0

        self.knowledge_graph = None

        for pf in per_file:
            file_name = pf["file_name"]
            print(f"\n  📄 提取: {file_name} ({pf['chunk_result'].total_chunks} chunks)")

            # 分配全局 chunk ID 偏移
            for c in pf["chunk_result"].chunks:
                c.chunk_id += chunk_offset
            chunk_offset += pf["chunk_result"].total_chunks
            total_chunks += pf["chunk_result"].total_chunks
            all_chunks.extend(pf["chunk_result"].chunks)

            # 知识点提取
            doc_info = {
                "full_text": pf["doc"].text,
                "headings": pf["doc"].headings,
                "topics": [
                    {"label": t.label, "chunk_ids": t.chunk_ids}
                    for t in pf["processor"].topics
                ],
            }
            result = self.extractor.extract_from_chunks(
                pf["chunk_result"].chunks, show_progress=True,
                embedder=self.embedder,
                doc_info=doc_info,
            )
            print(f"  ✓ 知识点: {result.total_points} 个")

            all_points.extend(result.points)
            for t, c in result.type_distribution.items():
                all_type_dist[t] = all_type_dist.get(t, 0) + c
            all_chunk_index.update(result.chunk_index)

        # ---------- 全局跨文件语义去重 ----------
        if self.embedder is not None and len(all_points) >= 2:
            before_dedup = len(all_points)
            all_points = self.extractor._deduplicate_semantic(
                all_points, self.embedder, threshold=0.82
            )
            if len(all_points) < before_dedup:
                print(f"\n  🔗 跨文件去重: {before_dedup} → {len(all_points)} "
                      f"(合并 {before_dedup - len(all_points)} 个)")
            all_type_dist = {}
            for kp in all_points:
                all_type_dist[kp.knowledge_type.value] = all_type_dist.get(kp.knowledge_type.value, 0) + 1

        # ============================================================
        # 构建全局聚合结果
        # ============================================================
        self.knowledge_result = KnowledgeExtractionResult(
            total_points=len(all_points),
            points=all_points,
            type_distribution=all_type_dist,
            chunk_index=all_chunk_index,
        )

        # 阶段末：UUID → 全局顺序编号
        KnowledgeExtractor.renumber_kps(self.knowledge_result, start=0)

        print(f"\n{'=' * 50}")
        print(f"  🎯 全局汇总")
        print(f"{'=' * 50}")
        print(f"  文件数: {len(input_files)}")
        print(f"  总分块: {total_chunks}")
        print(f"  总知识点: {len(all_points)}")
        print(f"  编号范围: KP-0001 ~ KP-{len(all_points):04d}")
        print(f"  类型分布: {all_type_dist}")

        # 保存全局知识点
        kp_path = self.output_dir / "knowledge_points.json"
        self._save_knowledge_points(kp_path)
        print(f"  ✓ 全局知识点已保存: {kp_path}")

        # ============================================================
        # Step 4: 全局知识图谱
        # ============================================================
        print("\n[Step 4/4] 构建全局知识图谱...")
        self.knowledge_graph = KnowledgeGraph()
        self.knowledge_graph.build(
            self.knowledge_result,
            embedder=self.embedder,
            llm=self.llm_client,
        )
        graph_json_path = self.output_dir / "knowledge_graph.json"
        self.knowledge_graph.to_json(str(graph_json_path))
        print(f"  ✓ 全局图谱节点: {len(self.knowledge_graph.nodes)}")
        print(f"  ✓ 全局图谱边: {len(self.knowledge_graph.edges)}")

        edge_types = {}
        for e in self.knowledge_graph.edges:
            edge_types[e.relation_type] = edge_types.get(e.relation_type, 0) + 1
        for t, c in edge_types.items():
            print(f"     {t}: {c} 条")

        # 保存关联表（需要重建 chunk_map）
        kpc_path = self.output_dir / "knowledge_point_chunks.json"
        total_chars = sum(len(c.content) for c in all_chunks)
        avg_size = total_chars // max(total_chunks, 1)
        self.chunk_result = ChunkResult(
            chunks=all_chunks,
            total_chunks=total_chunks,
            avg_chunk_size=avg_size,
        )
        self._save_kp_chunks(kpc_path)
        print(f"  ✓ 已保存: {kpc_path}")

        # 生成报告
        report_path = self.output_dir / "report.md"
        self._generate_report(report_path, multi=True, file_list=input_files)
        print(f"  ✓ 报告: {report_path}")

        print("\n" + "=" * 60)
        print("  处理完成！")
        print(f"  输出目录: {self.output_dir.absolute()}")
        print("=" * 60)

        return self

    # ----------------------------------------------------------
    # 章节拆分管线（长文档按 TOC 边界拆成伪多文件并行处理）
    # ----------------------------------------------------------

    def _run_sections(
        self, sections: List[dict], source_path: str, full_text: str
    ) -> 'KnowledgePipeline':
        """
        将 TOC 拆分出的章节当作"伪文件"并行处理。

        流程：
          1. 保存章节到中间缓存目录（可复用）
          2. Phase 1：各章节并行预处理（分页→分块→摘要+分类）
          3. Phase 2：顺序提取知识点并全局编号
          4. 构建全局知识图谱 + 生成报告
        """
        print("\n" + "=" * 60)
        print(f"  📖 检测到目录结构，按章节并行处理")
        print(f"  章节数: {len(sections)} | 拆分层级: level={self.split_level}")
        print(f"  最大并行数: {self.max_section_workers}")
        print("=" * 60)

        for i, sec in enumerate(sections):
            preview = sec["text"][:60].replace('\n', ' ')
            print(f"  [{i}] {sec['full_title']} ({len(sec['text'])} 字) → {preview}...")

        # ---------- 保存章节到中间目录（带缓存校验）----------
        sections_dir = self._save_sections_with_cache(sections, source_path)

        # ---------- Phase 1: 章节并行预处理 ----------
        print(f"\n[Phase 1] 章节预处理并行（{len(sections)} 章节, max_workers={self.max_section_workers})...")

        from concurrent.futures import ThreadPoolExecutor, as_completed

        def _preprocess_section(sec, sec_idx, total):
            """单个章节的 Steps 1-2，完全无共享可变状态"""
            doc = DocumentLoader.load_text(
                sec["text"],
                source_name=f"{Path(source_path).name}#{sec['full_title']}",
            )
            chunk_result = self.chunker.chunk(doc, embedder=self.embedder)

            sec_processor = ChunkProcessor(embedder=self.embedder, llm=self.llm_client)
            proc_info = sec_processor.process(
                chunk_result.chunks,
                output_dir=str(self.output_dir / f"_sections" / f"sec_{sec_idx:02d}"),
                show_progress=False,
            )
            print(f"  [{sec_idx+1}/{total}] ✓ {sec['full_title']} "
                  f"→ {chunk_result.total_chunks} chunks, {proc_info['topics']} topics")
            return {
                "sec_idx": sec_idx,
                "sec_title": sec["full_title"],
                "doc": doc,
                "chunk_result": chunk_result,
                "processor": sec_processor,
            }

        per_section = []
        max_w = min(len(sections), self.max_section_workers)
        with ThreadPoolExecutor(max_workers=max_w) as executor:
            futures = {
                executor.submit(_preprocess_section, sec, i, len(sections)): sec
                for i, sec in enumerate(sections)
            }
            for future in as_completed(futures):
                per_section.append(future.result())

        per_section.sort(key=lambda x: x["sec_idx"])

        # ---------- Phase 2: 顺序提取知识点 ----------
        print(f"\n[Phase 2] 知识点提取（{len(per_section)} 个章节）...")

        all_points: List[KnowledgePoint] = []
        all_chunks: List[Chunk] = []
        all_type_dist = {}
        all_chunk_index = {}
        total_chunks = 0
        chunk_offset = 0

        self.knowledge_graph = None

        for ps in per_section:
            title = ps["sec_title"]
            print(f"\n  📄 {title} ({ps['chunk_result'].total_chunks} chunks)")

            # 全局 chunk ID 偏移
            for c in ps["chunk_result"].chunks:
                c.chunk_id += chunk_offset
            chunk_offset += ps["chunk_result"].total_chunks
            total_chunks += ps["chunk_result"].total_chunks
            all_chunks.extend(ps["chunk_result"].chunks)

            doc_info = {
                "full_text": ps["doc"].text,
                "headings": ps["doc"].headings,
                "topics": [
                    {"label": t.label, "chunk_ids": t.chunk_ids}
                    for t in ps["processor"].topics
                ],
            }
            result = self.extractor.extract_from_chunks(
                ps["chunk_result"].chunks, show_progress=True,
                embedder=self.embedder,
                doc_info=doc_info,
            )
            print(f"  ✓ 知识点: {result.total_points} 个")

            all_points.extend(result.points)
            for t, c in result.type_distribution.items():
                all_type_dist[t] = all_type_dist.get(t, 0) + c
            all_chunk_index.update(result.chunk_index)

        # ---------- 全局跨章节语义去重 ----------
        if self.embedder is not None and len(all_points) >= 2:
            before_dedup = len(all_points)
            all_points = self.extractor._deduplicate_semantic(
                all_points, self.embedder, threshold=0.82
            )
            if len(all_points) < before_dedup:
                print(f"\n  🔗 跨章节去重: {before_dedup} → {len(all_points)} "
                      f"(合并 {before_dedup - len(all_points)} 个)")
            # 重算分布
            all_type_dist = {}
            for kp in all_points:
                all_type_dist[kp.knowledge_type.value] = all_type_dist.get(kp.knowledge_type.value, 0) + 1

        # ---------- 全局聚合 ----------
        self.knowledge_result = KnowledgeExtractionResult(
            total_points=len(all_points),
            points=all_points,
            type_distribution=all_type_dist,
            chunk_index=all_chunk_index,
        )
        KnowledgeExtractor.renumber_kps(self.knowledge_result, start=0)

        # 组装 full text + 全局 doc（用于报告等）
        self.doc = DocumentLoader.load_text(full_text, source_name=source_path)

        print(f"\n{'=' * 50}")
        print(f"  🎯 全局汇总（{len(per_section)} 个章节）")
        print(f"{'=' * 50}")
        print(f"  总分块: {total_chunks}")
        print(f"  总知识点: {len(all_points)}")
        print(f"  编号范围: KP-0001 ~ KP-{len(all_points):04d}")
        print(f"  类型分布: {all_type_dist}")

        # 保存全局知识点
        kp_path = self.output_dir / "knowledge_points.json"
        self._save_knowledge_points(kp_path)
        print(f"  ✓ 全局知识点已保存: {kp_path}")

        # ---------- Step 4: 全局知识图谱 ----------
        print("\n[Step 4/4] 构建全局知识图谱...")
        self.knowledge_graph = KnowledgeGraph()
        self.knowledge_graph.build(
            self.knowledge_result,
            embedder=self.embedder,
            llm=self.llm_client,
        )
        graph_json_path = self.output_dir / "knowledge_graph.json"
        self.knowledge_graph.to_json(str(graph_json_path))
        print(f"  ✓ 全局图谱节点: {len(self.knowledge_graph.nodes)}")
        print(f"  ✓ 全局图谱边: {len(self.knowledge_graph.edges)}")

        edge_types = {}
        for e in self.knowledge_graph.edges:
            edge_types[e.relation_type] = edge_types.get(e.relation_type, 0) + 1
        for t, c in edge_types.items():
            print(f"     {t}: {c} 条")

        # 保存关联表
        kpc_path = self.output_dir / "knowledge_point_chunks.json"
        total_chars = sum(len(c.content) for c in all_chunks)
        avg_size = total_chars // max(total_chunks, 1)
        self.chunk_result = ChunkResult(
            chunks=all_chunks,
            total_chunks=total_chunks,
            avg_chunk_size=avg_size,
        )
        self._save_kp_chunks(kpc_path)
        print(f"  ✓ 已保存: {kpc_path}")

        # 生成报告
        report_path = self.output_dir / "report.md"
        self._generate_section_report(report_path, sections, source_path)
        print(f"  ✓ 报告: {report_path}")

        print("\n" + "=" * 60)
        print("  处理完成！")
        print(f"  输出目录: {self.output_dir.absolute()}")
        print(f"  中间目录: {sections_dir}")
        print("=" * 60)

        return self

    # ----------------------------------------------------------
    # 章节中间缓存
    # ----------------------------------------------------------

    def _sections_dir(self) -> Path:
        return self.output_dir / "_sections"

    def _save_sections_with_cache(
        self, sections: List[dict], source_path: str
    ) -> Path:
        """
        将章节保存到中间目录，支持缓存复用。
        若 manifest 已存在且源文件未变，跳过写入。
        """
        import hashlib

        sdir = self._sections_dir()
        sdir.mkdir(parents=True, exist_ok=True)

        # 计算源文件指纹
        source_hash = hashlib.md5(source_path.encode()).hexdigest()[:8]

        manifest_path = sdir / "manifest.json"
        if manifest_path.exists():
            try:
                existing = json.loads(manifest_path.read_text(encoding="utf-8"))
                if existing.get("source_hash") == source_hash and existing.get("section_count") == len(sections):
                    print(f"  ♻ 中间缓存命中 ({len(sections)} 章节)，跳过写入")
                    return sdir
            except Exception:
                pass

        # 写入章节文件
        manifest_sections = []
        for sec in sections:
            safe_name = self._sanitize_filename(sec["full_title"])
            file_name = f"sec_{sec['index']:02d}_{safe_name}.md"
            file_path = sdir / file_name
            file_path.write_text(sec["text"], encoding="utf-8")
            manifest_sections.append({
                "index": sec["index"],
                "title": sec["full_title"],
                "file": file_name,
                "chars": len(sec["text"]),
                "line_start": sec.get("line_start", 0),
                "line_end": sec.get("line_end", 0),
            })

        # 写入 manifest
        manifest = {
            "source_file": source_path,
            "source_hash": source_hash,
            "split_level": self.split_level,
            "section_count": len(sections),
            "created_at": datetime.now().isoformat(),
            "sections": manifest_sections,
        }
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"  ✓ 章节已保存: {sdir} ({len(sections)} 个 .md 文件)")
        return sdir

    @staticmethod
    def _sanitize_filename(name: str) -> str:
        """清理文件名中的非法字符"""
        bad = r'[\\/:*?"<>|]'
        clean = re.sub(bad, '_', name)
        return clean[:80] if len(clean) > 80 else clean

    def _generate_section_report(
        self, path: Path, sections: List[dict], source_path: str
    ):
        """章节模式的报告"""
        lines = []
        lines.append("# 知识提取报告（章节拆分模式）")
        lines.append(f"\n生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        lines.append(f"\n源文件：{Path(source_path).name}")
        lines.append(f"拆分层级：level={self.split_level}")
        lines.append(f"章节数：{len(sections)}")
        lines.append(f"总字符：{self.doc.total_chars}")
        lines.append(f"分块数：{self.chunk_result.total_chunks}")

        lines.append("\n## 章节列表")
        for sec in sections:
            lines.append(f"- {sec['full_title']} ({len(sec['text'])} 字)")

        lines.append("\n---")
        lines.append(f"\n## 知识点 ({self.knowledge_result.total_points} 个)")
        lines.append("\n### 类型分布")
        for t, c in sorted(self.knowledge_result.type_distribution.items(),
                           key=lambda x: x[1], reverse=True):
            lines.append(f"- {t}: {c}")

        lines.append("\n### 知识点列表")
        for kp in self.knowledge_result.points:
            lines.append(f"\n#### {kp.kp_id} [{kp.knowledge_type.value}] {kp.title}")
            lines.append(f"- 内容：{kp.content}")
            lines.append(f"- 置信度：{kp.confidence:.0%}")
            lines.append(f"- 来源：Chunk {kp.source_chunk_ids}")

        if self.knowledge_graph:
            lines.append("\n---")
            lines.append("\n## 知识图谱")
            lines.append(f"- 节点：{len(self.knowledge_graph.nodes)}")
            lines.append(f"- 边：{len(self.knowledge_graph.edges)}")

        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

    # ----------------------------------------------------------
    # 辅助方法
    # ----------------------------------------------------------

    def _load_raw_text(self, file_path: str) -> str:
        """读取文件原始文本，PDF/Office/图片/压缩包 自动通过 MinerU 转换，产物保存到 output_dir/mineru_*"""
        ext = Path(file_path).suffix.lower()
        if ext in MINERU_SUPPORTED_EXTS or ext == ".zip":
            print(f"\n📄 MinerU 解析: {Path(file_path).name}")
            out_dir = str(self.output_dir / f"mineru_{Path(file_path).stem}")
            markdown = self.mineru.parse_file(file_path, output_dir=out_dir)
            print(f"  ✓ 解析完成 ({len(markdown)} 字符)")
            print(f"  ✓ 产物保存: {out_dir}\n")
            return markdown
        with open(file_path, "r", encoding="utf-8") as f:
            return f.read()

    def _save_chunks(self, path: Path):
        data = {
            "chunks": [
                {
                    "chunk_id": f"c{c.chunk_id + 1}",
                    "page_start": c.page_start,
                    "page_end": c.page_end,
                    "content_type": c.content_type,
                    "clean_text": c.content,
                }
                for c in self.chunk_result.chunks
            ]
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def _save_knowledge_points(self, path: Path):
        data = {
            "total_points": self.knowledge_result.total_points,
            "type_distribution": self.knowledge_result.type_distribution,
            "chunk_index": {str(k): v for k, v in self.knowledge_result.chunk_index.items()},
            "points": [
                {
                    "id": kp.kp_id,
                    "title": kp.title,
                    "content": kp.content,
                    "type": kp.knowledge_type.value,
                    "confidence": kp.confidence,
                    "source_chunk_ids": kp.source_chunk_ids,
                    "source_text": kp.source_text,
                }
                for kp in self.knowledge_result.points
            ],
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def _save_kp_chunks(self, path: Path):
        chunk_map = {c.chunk_id: c for c in self.chunk_result.chunks} if self.chunk_result else {}

        associations = []
        for kp in self.knowledge_result.points:
            for cid in kp.source_chunk_ids:
                chunk = chunk_map.get(cid)
                associations.append({
                    "knowledge_point_id": kp.kp_id,
                    "chunk_id": cid,
                    "page_start": chunk.page_start if chunk else 1,
                    "page_end": chunk.page_end if chunk else 1,
                    "content_type": chunk.content_type if chunk else "other",
                })

        data = {
            "associations": associations,
            "edges": [
                {
                    "source_kp_id": e.source,
                    "target_kp_id": e.target,
                    "relation_type": e.relation_type,
                }
                for e in self.knowledge_graph.edges
            ] if self.knowledge_graph else [],
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def _generate_report(self, path: Path, multi: bool = False, file_list: List[Path] = None):
        lines = []
        lines.append("# 知识提取报告")
        lines.append(f"\n生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        if multi and file_list:
            lines.append(f"\n源文件：{len(file_list)} 个文件")
            for f in file_list:
                lines.append(f"  - {f.name}")
        else:
            lines.append(f"\n源文件：{self.doc.source_path}")
        lines.append(f"总字符：{self.doc.total_chars}")
        lines.append(f"分块数：{self.chunk_result.total_chunks}")
        lines.append(f"平均块大小：{self.chunk_result.avg_chunk_size}")

        if self.processor.topics:
            lines.append("\n---")
            lines.append(f"\n## 语义目录 ({len(self.processor.topics)} 个主题)")
            for t in self.processor.topics:
                lines.append(f"\n### {t.topic_id}: {t.label}")
                lines.append(f"包含 {len(t.chunk_ids)} 个块")
                lines.append(t.summary[:200])

        lines.append("\n---")
        lines.append(f"\n## 知识点 ({self.knowledge_result.total_points} 个)")
        lines.append("\n### 类型分布")
        for t, c in sorted(self.knowledge_result.type_distribution.items(),
                           key=lambda x: x[1], reverse=True):
            lines.append(f"- {t}: {c}")

        lines.append("\n### 知识点列表")
        for kp in self.knowledge_result.points:
            lines.append(f"\n#### {kp.kp_id} [{kp.knowledge_type.value}] {kp.title}")
            lines.append(f"- 内容：{kp.content}")
            lines.append(f"- 置信度：{kp.confidence:.0%}")
            lines.append(f"- 来源：Chunk {kp.source_chunk_ids}")
            if kp.source_text:
                lines.append(f"- 原文：{kp.source_text}")

        if self.knowledge_graph:
            lines.append("\n---")
            lines.append("\n## 知识图谱")
            lines.append(f"- 节点：{len(self.knowledge_graph.nodes)}")
            lines.append(f"- 边：{len(self.knowledge_graph.edges)}")
            edge_types = {}
            for e in self.knowledge_graph.edges:
                edge_types[e.relation_type] = edge_types.get(e.relation_type, 0) + 1
            for t, c in edge_types.items():
                lines.append(f"  - {t}: {c} 条")

        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

    def query(self, text: str, top_k: int = 5):
        results = self.processor.vector_store.search_text(
            text, self.embedder, top_k
        )
        print(f"\n查询: '{text}'")
        print("-" * 40)
        for i, r in enumerate(results):
            print(f"\n[{i+1}] 相似度: {r['score']:.4f}")
            print(f"    Chunk {r['chunk_id']}: {r['summary'][:120]}...")
        return results


# ============================================================
# 命令行入口
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description="知识提取与知识图谱构建系统",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python main.py --input doc.md
  python main.py --input "ch1.md,ch2.md,ch3.md"
  python main.py --input "docs/*.md" --domain "高等数学（同济版）下册，理工科本科教材"
  python main.py --input doc.md --domain "高等数学" --no-toc-align
        """,
    )
    parser.add_argument("--input", "-i", required=True,
                        help="输入文件路径。支持: 单文件、逗号分隔多文件、glob通配符")
    parser.add_argument("--output", "-o", default="./output", help="输出目录")
    parser.add_argument("--chunk-size", type=int, default=1200, help="最大块字符数")
    parser.add_argument("--min-chunk-size", type=int, default=200, help="最小块字符数")
    parser.add_argument("--llm-model", default=None,
                        help="LLM 模型名称（默认从环境变量 LLM_MODEL 或 qwen-plus）")
    parser.add_argument("--embedding-model", default=None,
                        help="嵌入模型（默认从环境变量 EMBEDDING_MODEL 或 text-embedding-v4）")
    parser.add_argument("--api-key", default=None, help="API Key（也可设环境变量 OPENAI_API_KEY）")
    parser.add_argument("--base-url", default=None, help="API Base URL（也可设环境变量 OPENAI_BASE_URL）")

    # 自定义提示词
    prompt_group = parser.add_mutually_exclusive_group()
    prompt_group.add_argument("--domain", "-d", default=None,
                               help="领域声明（例：高等数学（同济版）下册），全局注入到各阶段帮助调整分析方向")
    prompt_group.add_argument("--prompt-file", default=None,
                               help="从文件读取领域声明文本")

    # 标题对齐开关
    parser.add_argument("--no-toc-align", action="store_true",
                        help="禁用标题对齐预处理")
    parser.add_argument("--force-toc", action="store_true",
                        help="强制目录解析（即使文本不足 50000 字）")

    # 章节拆分
    parser.add_argument("--no-section-split", action="store_true",
                        help="禁用章节拆分（即使检测到目录结构）")
    parser.add_argument("--max-section-workers", type=int, default=4,
                        help="章节并行处理最大并发数（默认 4）")
    parser.add_argument("--split-level", type=int, default=1,
                        help="按 TOC 哪个层级切分（1=章级, 2=节级，默认 1）")

    # 知识点提取
    parser.add_argument("--max-points-per-chunk", type=int, default=5,
                        help="每个 chunk 最多提取几个知识点（默认 5）")

    # MinerU
    parser.add_argument("--mineru-token", default=None,
                        help="MinerU API Token（也可设环境变量 MINERU_API_TOKEN）。"
                             "不提供则自动用免登录 Agent 模式（限10MB）")

    parser.add_argument("--query", "-q", default=None, help="运行后查询")

    args = parser.parse_args()

    # 解析领域声明
    domain = None
    if args.domain:
        domain = args.domain
    elif args.prompt_file:
        if not os.path.isfile(args.prompt_file):
            print(f"❌ 领域声明文件不存在: {args.prompt_file}")
            sys.exit(1)
        with open(args.prompt_file, "r", encoding="utf-8") as f:
            domain = f.read().strip()

    if domain:
        print(f"📝 领域声明已加载 ({len(domain)} 字符)")
        print(f"   {domain[:120]}{'...' if len(domain) > 120 else ''}")

    pipeline = KnowledgePipeline(
        max_chunk_size=args.chunk_size,
        min_chunk_size=args.min_chunk_size,
        embedding_model=args.embedding_model,
        llm_model=args.llm_model,
        api_key=args.api_key,
        base_url=args.base_url,
        output_dir=args.output,
        domain=domain,
        enable_toc_align=not args.no_toc_align,
        force_toc=args.force_toc,
        enable_section_split=not args.no_section_split,
        max_section_workers=args.max_section_workers,
        split_level=args.split_level,
        max_points_per_chunk=args.max_points_per_chunk,
        mineru_token=args.mineru_token,
    )

    pipeline.run(args.input)

    if args.query:
        pipeline.query(args.query)


if __name__ == "__main__":
    main()
