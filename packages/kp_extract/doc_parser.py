"""
文档解析模块
支持 Markdown / 纯文本格式加载；PDF/Office/图片可通过 MinerU API 自动转换。
标题结构仅作辅助参考，不依赖它做分块决策。
"""

import json
import re
from pathlib import Path
from typing import List, Dict, Any, Optional, TYPE_CHECKING
from dataclasses import dataclass, field

if TYPE_CHECKING:
    from mineru_client import MinerUClient


@dataclass
class HeadingInfo:
    """标题参考信息（辅助线索，不保证可靠）"""
    text: str           # 标题文本
    level: int          # 标题层级 (1-6)
    line: int           # 所在行号
    children: List['HeadingInfo'] = field(default_factory=list)


@dataclass
class PageInfo:
    """物理页信息"""
    page_number: int                 # 页码（1-based）
    text: str                        # 本页纯文本
    para_start: int                  # 起始段落索引
    para_end: int                    # 结束段落索引（含）


@dataclass
class ParsedDocument:
    """解析后的文档——纯文本为主，标题结构仅作参考"""
    source_path: str
    text: str                        # 全文纯文本
    paragraphs: List[str]            # 按段落拆分
    pages: List[PageInfo]            # 按固定字数切分的物理页
    headings: List[HeadingInfo]      # 标题线索（可能不准确/不完整）
    total_chars: int
    metadata: Dict[str, Any] = field(default_factory=dict)


class DocumentLoader:
    """统一的文档加载器，输出纯文本 + 标题参考"""

    @staticmethod
    def load(
        file_path: str,
        mineru_client: Optional["MinerUClient"] = None,
        mineru_output_dir: Optional[str] = None,
    ) -> ParsedDocument:
        """
        加载文档。若为 PDF/Office/图片格式，自动通过 MinerU 转换为 Markdown 后再解析。

        Args:
            file_path: 文件路径
            mineru_client: MinerU 客户端实例（解析非文本文件时需要）
            mineru_output_dir: MinerU 产物保存目录（ZIP/图片/JSON），默认不保存
        """
        path = Path(file_path)
        ext = path.suffix.lower()

        # 非文本格式 → MinerU 转换为 Markdown（含 .zip 压缩包）
        from mineru_client import MINERU_SUPPORTED_EXTS
        if ext in MINERU_SUPPORTED_EXTS or ext == ".zip":
            if mineru_client is None:
                raise ValueError(
                    f"文件类型 {ext} 需要 MinerU API 来解析。\n"
                    f"  方式一（免配置，≤10MB）：不设 Token，自动用 Agent 模式\n"
                    f"  方式二（更强大）：设环境变量 MINERU_API_TOKEN\n"
                    f"  也可预先转换为 .md 再传入"
                )
            print(f"\n📄 MinerU 解析: {path.name}")
            markdown = mineru_client.parse_file(str(path), output_dir=mineru_output_dir)
            print(f"  ✓ 解析完成 ({len(markdown)} 字符)\n")
            return DocumentLoader._parse(markdown, str(path.absolute()))

        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
        return DocumentLoader._parse(content, str(path.absolute()))

    @staticmethod
    def load_text(text: str, source_name: str = "inline") -> ParsedDocument:
        return DocumentLoader._parse(text, source_name)

    @staticmethod
    def _parse(content: str, source: str) -> ParsedDocument:
        lines = content.split("\n")

        # 提取标题线索
        headings = []
        heading_pattern = re.compile(r"^(#{1,6})\s+(.+)$")
        for i, line in enumerate(lines):
            m = heading_pattern.match(line)
            if m:
                headings.append(HeadingInfo(
                    text=m.group(2).strip(),
                    level=len(m.group(1)),
                    line=i,
                ))

        # 构建标题树（辅助参考）
        heading_tree = DocumentLoader._build_heading_tree(headings)

        # 按空行拆段落（对纯文本更可靠）
        paragraphs = []
        buf = []
        for line in lines:
            stripped = line.strip()
            if stripped == "":
                if buf:
                    paragraphs.append("\n".join(buf))
                    buf = []
            else:
                buf.append(line)
        if buf:
            paragraphs.append("\n".join(buf))

        # 合并太短的段落
        merged = []
        for p in paragraphs:
            if merged and len(p) < 60:
                merged[-1] += "\n" + p
            else:
                merged.append(p)

        return ParsedDocument(
            source_path=source,
            text=content,
            paragraphs=merged,
            pages=DocumentLoader._split_pages(merged),
            headings=heading_tree,
            total_chars=len(content),
            metadata={
                "heading_count": len(headings),
                "paragraph_count": len(merged),
            }
        )

    @staticmethod
    def _split_pages(paragraphs: List[str], chars_per_page: int = 800) -> List[PageInfo]:
        """按固定字数切物理页，尊重段落边界"""
        pages = []
        buf = []
        buf_len = 0
        buf_start = 0  # 当前页起始段落索引

        for i, p in enumerate(paragraphs):
            if buf and buf_len + len(p) > chars_per_page:
                pages.append(PageInfo(
                    page_number=len(pages) + 1,
                    text="\n\n".join(buf),
                    para_start=buf_start,
                    para_end=i - 1,
                ))
                buf = [p]
                buf_len = len(p)
                buf_start = i
            else:
                if not buf:
                    buf_start = i
                buf.append(p)
                buf_len += len(p)

        if buf:
            pages.append(PageInfo(
                page_number=len(pages) + 1,
                text="\n\n".join(buf),
                para_start=buf_start,
                para_end=len(paragraphs) - 1,
            ))

        return pages

    @staticmethod
    def _build_heading_tree(headings: List[HeadingInfo]) -> List[HeadingInfo]:
        """把扁平标题列表变成树（辅助参考）"""
        if not headings:
            return []
        root = HeadingInfo(text="", level=0, line=0)
        stack = [root]
        for h in headings:
            while stack and stack[-1].level >= h.level:
                stack.pop()
            if stack:
                stack[-1].children.append(h)
            stack.append(h)
        return root.children


if __name__ == "__main__":
    test_md = """# 人工智能概述

人工智能是计算机科学的一个分支。

## 机器学习

机器学习是实现人工智能的一种方法。

### 监督学习

监督学习使用带标签的数据进行训练。

### 无监督学习

无监督学习使用无标签的数据。
"""
    doc = DocumentLoader.load_text(test_md)
    print(f"段落数: {len(doc.paragraphs)}")
    print(f"总字符: {doc.total_chars}")
    print(f"标题线索: {len(doc.headings)}")
    for h in doc.headings:
        print(f"  {'#' * h.level} {h.text}")
    print("\n段落列表:")
    for i, p in enumerate(doc.paragraphs):
        print(f"  [{i}] {p[:80]}...")
