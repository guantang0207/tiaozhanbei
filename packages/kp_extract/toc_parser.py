"""
目录解析与标题对齐模块

在文档进入分页/语义分块之前：
1. 判断文本长度，长文本取前 N 字
2. 让 LLM 从文本开头嗅探可能的目录结构
3. 用提取的目录项对全文做正则匹配，统一标题格式
4. 输出规范化文本，原样流入后续管线
"""

import re
import json
import logging
from typing import List, Optional
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


# ============================================================
# 数据结构
# ============================================================

@dataclass
class TOCItem:
    """目录树中的一个条目"""
    level: int                # 层级，从 1 开始
    title: str                # 标题文本（原始提取，可能含编号）
    normalized_title: str = ""  # 清洗后的纯标题（去编号）
    line: int = -1            # 在正文中匹配到的行号，-1 表示未匹配
    prefix: str = ""          # 编号前缀（如 "1.1", "一"），用于正则构造
    page_range: Optional[str] = None  # 原始目录中的页码范围（可选）

    def __repr__(self):
        indent = "  " * (self.level - 1)
        return f"{indent}{self.prefix} {self.title}"


# ============================================================
# LLM 目录提取的 Prompt
# ============================================================

TOC_EXTRACT_PROMPT = """你是一位专业的文档结构分析专家。请仔细阅读以下文本片段，提取其中包含的文档目录/大纲结构。

要求：
1. 只提取文档中实际出现的标题/章节信息，不要编造
2. 每个标题给出：层级(1=章, 2=节, 3=小节...)、标题文本(去掉编号前缀的纯文本)、编号前缀(如"第一章"、"1.1"、"一、")
3. 如果文档有明确的目录页，优先从目录页提取；如果没有目录页，从正文标题层级中推导
4. 忽略"目录"字样本身、前言、附录等非正文标题的条目
5. 输出严格的 JSON 数组格式，不要有任何额外文字

输出格式示例：
[
  {{"level": 1, "title": "函数与极限", "prefix": "第一章"}},
  {{"level": 2, "title": "函数的概念", "prefix": "1.1"}},
  {{"level": 3, "title": "函数的定义", "prefix": "1.1.1"}},
  {{"level": 3, "title": "函数的图形", "prefix": "1.1.2"}}
]

文本片段：
---
{text_sample}
---

请输出 JSON 数组："""


# ============================================================
# TOCParser
# ============================================================

class TOCParser:
    """目录解析与标题对齐"""

    def __init__(
        self,
        llm_client,                        # LLMClient 实例
        max_sample_chars: int = 8000,      # LLM 目录提取取前多少字
        long_text_threshold: int = 50000,  # 超过此字数视为"有结构的书/材料"，才提取目录
        fuzzy_match_threshold: float = 0.7, # 模糊匹配阈值
    ):
        self.llm = llm_client
        self.max_sample_chars = max_sample_chars
        self.long_text_threshold = long_text_threshold
        self.fuzzy_match_threshold = fuzzy_match_threshold

    # ----------------------------------------------------------
    # Step 1: LLM 提取目录
    # ----------------------------------------------------------

    def extract_toc(self, text: str) -> List[TOCItem]:
        """
        从文本中提取目录结构。
        - 短文本：直接全文发给 LLM
        - 长文本：取前 max_sample_chars 字（通常包含目录/前言/第一章）
        """
        text_len = len(text)

        if text_len <= self.long_text_threshold:
            sample = text
            logger.info(f"文本较短 ({text_len} 字)，全文发送 LLM 提取目录")
        else:
            sample = text[:self.max_sample_chars]
            logger.info(f"长文本 ({text_len} 字)，截取前 {self.max_sample_chars} 字发送 LLM 提取目录")

        messages = [
            {"role": "system", "content": "你是文档结构分析专家，只输出 JSON。"},
            {"role": "user", "content": TOC_EXTRACT_PROMPT.format(text_sample=sample)},
        ]

        try:
            response = self.llm.chat(messages, temperature=0.1, max_tokens=2000, inject_domain=False)
            toc_items = self._parse_llm_response(response)
            logger.info(f"LLM 提取到 {len(toc_items)} 个目录条目")
            return toc_items
        except Exception as e:
            logger.warning(f"LLM 提取目录失败: {e}，将跳过标题对齐")
            return []

    def _parse_llm_response(self, response: str) -> List[TOCItem]:
        """解析 LLM 返回的 JSON 数组"""
        # 尝试提取 JSON 数组
        json_match = re.search(r'\[.*\]', response, re.DOTALL)
        if not json_match:
            logger.warning("LLM 返回中未找到 JSON 数组，尝试直接解析")
            json_str = response.strip()
        else:
            json_str = json_match.group(0)

        raw_items = json.loads(json_str)
        items = []
        for raw in raw_items:
            title = raw.get("title", "").strip()
            if not title:
                continue
            prefix = raw.get("prefix", "").strip()
            # 纯 Markdown 符号（#, ##, ### 等）不是真正的编号前缀，是 LLM 误解读
            if re.match(r'^#{1,6}$', prefix):
                prefix = ""
            items.append(TOCItem(
                level=raw.get("level", 1),
                title=title,
                normalized_title=self._normalize_title(title),
                prefix=prefix,
            ))
        return items

    def _normalize_title(self, title: str) -> str:
        """清洗标题：去掉序号前缀、多余空格"""
        # 去掉类似 "第一章 "、"1.1 "、"一、" 的前缀
        cleaned = re.sub(
            r'^第[一二三四五六七八九十百千万\d]+[章节篇]\s*',
            '', title
        )
        cleaned = re.sub(
            r'^[\d\.]+\s*', '', cleaned
        )
        cleaned = re.sub(
            r'^[一二三四五六七八九十]+[、，,.\s]+', '', cleaned
        )
        return cleaned.strip()

    # ----------------------------------------------------------
    # Step 2: 标题正则对齐
    # ----------------------------------------------------------

    def align_headings(self, text: str, toc_items: List[TOCItem]) -> str:
        """
        在正文中用目录项逐行匹配，将标题行统一为 Markdown 标准格式。
        未匹配到目录项的标题行保持原样。
        
        返回规范化后的全文。
        """
        if not toc_items:
            logger.info("无目录项，跳过标题对齐")
            return text

        lines = text.split('\n')
        matched_count = 0
        total_headings = sum(1 for item in toc_items)

        # 构建模糊匹配模式：对每个标题的纯文本部分进行模糊匹配
        for item in toc_items:
            pattern = self._build_match_pattern(item)
            for i, line in enumerate(lines):
                if pattern.search(line):
                    # 校验：该行是否真的像标题（避免正文误匹配）
                    if not self._is_plausible_heading(line):
                        continue
                    # 构建正确的 Markdown 标题
                    prefix_part = f"{item.prefix} " if item.prefix else ""
                    new_line = f"{'#' * item.level} {prefix_part}{item.title}"
                    lines[i] = new_line
                    item.line = i
                    matched_count += 1
                    break  # 每个目录项只匹配一次

        logger.info(f"标题对齐完成：{matched_count}/{total_headings} 个目录项在正文中匹配到")
        unmatched = [item for item in toc_items if item.line == -1]
        if unmatched:
            logger.info(f"未匹配的条目: {[u.title for u in unmatched]}")

        return '\n'.join(lines)

    def _build_match_pattern(self, item: TOCItem):
        """
        为目录项构建正则模式，支持多种常见标题格式：
        - "## 一、函数的概念"
        - "### 1.1 函数的概念"
        - "**1. 函数的定义**"
        - "一、函数的概念"
        - "1. 函数的定义"
        """
        title = re.escape(item.title)
        patterns = []

        # 模式1：Markdown 标题格式（任意层级），.*? 非贪婪匹配 "## 标题" 或 "## 1.1 标题"
        patterns.append(rf'^#{{1,6}}\s*.*?{title}')

        # 模式2：纯文本标题（开头可能有编号）
        if item.prefix:
            prefix = re.escape(item.prefix)
            patterns.append(rf'^{prefix}\s*[、，,.\s]*{title}')
            # 带 Markdown 加粗标记
            patterns.append(rf'^\*\*{prefix}[、，,.\s]*{title}\*\*')

        # 模式3：标题行首锚定（宽松兜底，但要求标题在行首，避免匹配正文中的关键词）
        patterns.append(rf'^\s*{title}')

        # 合并所有模式
        combined = '|'.join(patterns)
        return re.compile(combined, re.IGNORECASE)

    def _is_plausible_heading(self, line: str) -> bool:
        """
        判断一行文本是否像标题（避免正文中的关键词误匹配）。

        标题的特征：
        - 本身是 Markdown 标题格式 → 一定是标题
        - 较短的行（< 100 字符）→ 可能是标题
        - 长句子、含多个标点的段落 → 不是标题
        """
        stripped = line.strip()
        if not stripped:
            return False
        # 已是 Markdown 标题 → 肯定是标题
        if re.match(r'^#{1,6}\s', stripped):
            return True
        # 太长的行 → 大概率不是标题，是正文
        if len(stripped) > 100:
            return False
        # 短行 → 可能是标题
        return True

    # ----------------------------------------------------------
    # 完整流程：提取 + 对齐
    # ----------------------------------------------------------

    def process(self, text: str, force: bool = False) -> str:
        """
        完整流程：提取目录 → 对齐标题 → 返回规范化文本
        
        Args:
            text: 原始文档全文
            force: 强制提取目录（忽略长度阈值），通过 --force-toc 开启
        
        Returns:
            标题格式化后的文本。短文本且未 force 时原样返回。
        """
        text_len = len(text)

        # 门控：非强制模式下，短文本直接跳过
        if text_len < self.long_text_threshold and not force:
            logger.info(
                f"文本较短 ({text_len} 字 < {self.long_text_threshold})，"
                f"跳过目录解析（使用 --force-toc 可强制）"
            )
            return text

        logger.info("=" * 50)
        logger.info("  TOC Parser: 开始目录解析与标题对齐")
        logger.info(f"  文本长度: {text_len} 字")
        logger.info("=" * 50)

        # Step 1: 提取目录
        toc_items = self.extract_toc(text)

        if not toc_items:
            logger.info("LLM 未提取到目录，尝试启发式标题识别")
            toc_items = self._heuristic_extract(text)

        # Step 2: 标题对齐
        if toc_items:
            text = self.align_headings(text, toc_items)

        return text

    # ----------------------------------------------------------
    # 降级方案：启发式标题识别
    # ----------------------------------------------------------

    def _heuristic_extract(self, text: str) -> List[TOCItem]:
        """
        LLM 不可用时，通过正则从文本中提取标题层级。
        仅限 Markdown # 标题。
        """
        items = []
        lines = text.split('\n')
        for i, line in enumerate(lines):
            m = re.match(r'^(#{1,6})\s+(.+)', line.strip())
            if m:
                level = len(m.group(1))
                title = m.group(2).strip()
                # 过滤明显不是标题的行（太长的行）
                if len(title) > 80:
                    continue
                items.append(TOCItem(
                    level=min(level, 4),
                    title=title,
                    normalized_title=self._normalize_title(title),
                    line=i,
                ))
        logger.info(f"启发式识别到 {len(items)} 个标题")
        return items

    # ----------------------------------------------------------
    # 按 TOC 边界切分章节
    # ----------------------------------------------------------

    def split_by_sections(
        self,
        text: str,
        toc_items: List[TOCItem],
        split_level: int = 1,
    ) -> List[dict]:
        """
        按 TOC 匹配到的标题行号将文本切分成章节级伪文件。

        只使用 line != -1 且 level == split_level 的条目作为切分边界。
        第一个边界之前的内容作为"前言"，最后一个边界之后自然被其覆盖。

        Args:
            text: 全文纯文本（已做标题格式化对齐后的文本）
            toc_items: align_headings() 输出的 TOCItem 列表（含 line 属性）
            split_level: 在哪个 TOC 层级切分（1=章级, 2=节级）

        Returns:
            [{"title": "第一章 xxx", "full_title": "第一章 xxx",
              "text": "...", "level": 1, "index": 1,
              "line_start": 50, "line_end": 350}, ...]
            无匹配边界时返回单条"全文"。
        """
        lines = text.split('\n')
        total_lines = len(lines)

        # 只取目标层级的已匹配条目
        boundaries = sorted(
            [item for item in toc_items if item.line != -1 and item.level == split_level],
            key=lambda x: x.line
        )

        if not boundaries:
            logger.info(f"split_by_sections: 没有 level={split_level} 的匹配边界，返回全文")
            return [{
                "title": "全文",
                "full_title": "全文",
                "text": text,
                "level": 1,
                "index": 0,
                "line_start": 0,
                "line_end": total_lines,
            }]

        sections = []

        # 前言：第一个章节标题之前的内容
        first = boundaries[0]
        if first.line > 0:
            preamble = '\n'.join(lines[:first.line]).strip()
            if len(preamble) > 20:  # 太短的前言跳过
                sections.append({
                    "title": "前言",
                    "full_title": "前言",
                    "text": preamble,
                    "level": 0,
                    "index": 0,
                    "line_start": 0,
                    "line_end": first.line,
                })

        # 各章节
        for i, item in enumerate(boundaries):
            start = item.line
            end = boundaries[i + 1].line if i + 1 < len(boundaries) else total_lines
            section_text = '\n'.join(lines[start:end]).strip()

            if not section_text:
                continue

            full_title = f"{item.prefix} {item.title}".strip() if item.prefix else item.title

            sections.append({
                "title": item.title,
                "prefix": item.prefix,
                "full_title": full_title,
                "text": section_text,
                "level": item.level,
                "index": i + 1,
                "line_start": start,
                "line_end": end,
                "page_range": item.page_range,
            })

        logger.info(f"split_by_sections: 切分得到 {len(sections)} 个章节 (level={split_level})")
        return sections


# ============================================================
# 便捷函数
# ============================================================

def extract_and_align(text: str, llm_client) -> str:
    """便捷函数：一步完成目录解析与标题对齐"""
    parser = TOCParser(llm_client=llm_client)
    return parser.process(text)
