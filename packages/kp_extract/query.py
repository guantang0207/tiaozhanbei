"""
知识查询工具
加载知识图谱输出文件，按关键词查找知识点，展示关系和来源 chunk。

用法：
  python query.py                    # 默认读取 ./output
  python query.py --dir ./my_output  # 指定输出目录
"""

import json
import os
import sys
import io
import argparse
from pathlib import Path
from typing import List, Dict, Optional

# 修复 Windows 编码
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")

# 关系类型中文说明
REL_CN = {
    "prerequisite": "前置依赖",
    "general_specific": "总分从属",
    "part_of": "组成包含",
    "cause_effect": "因果推导",
    "application": "实际应用",
    "comparison": "对比类比",
    "example_of": "举例说明",
    "related": "相关关联",
}

# 节点类型颜色（控制台 ANSI）
TYPE_COLORS = {
    "concept": "\033[32m", "method": "\033[33m", "application": "\033[35m",
    "example": "\033[36m", "formula": "\033[91m", "other": "\033[90m",
}
RESET = "\033[0m"


class KnowledgeQuery:
    def __init__(self, output_dir: str = "./output"):
        self.dir = Path(output_dir)
        self.kp: Dict[str, dict] = {}      # id → kp dict
        self.kp_list: List[dict] = []       # all kp records
        self.edges: List[dict] = []          # all edges
        self.adj_in: Dict[str, List[dict]] = {}   # id → incoming edges
        self.adj_out: Dict[str, List[dict]] = {}  # id → outgoing edges
        self.chunks: Dict[int, dict] = {}    # chunk_id → chunk dict
        self._loaded = False

    def load(self) -> bool:
        """加载所有输出文件"""
        kp_path = self.dir / "knowledge_points.json"
        graph_path = self.dir / "knowledge_graph.json"
        summary_path = self.dir / "summaries.json"

        for name, path in [("知识点", kp_path), ("图谱", graph_path), ("摘要", summary_path)]:
            if not path.exists():
                print(f"  [错误] 找不到 {name} 文件: {path}")
                return False

        # 加载知识点
        with open(kp_path, "r", encoding="utf-8") as f:
            kp_data = json.load(f)
        self.kp_list = kp_data.get("points", kp_data if isinstance(kp_data, list) else [])
        for kp in self.kp_list:
            self.kp[kp.get("id", "")] = kp

        # 加载图谱边
        with open(graph_path, "r", encoding="utf-8") as f:
            graph_data = json.load(f)
        self.edges = graph_data.get("edges", [])
        for e in self.edges:
            src, tgt = e["source"], e["target"]
            if src in self.kp and tgt in self.kp:
                self.adj_out.setdefault(src, []).append(e)
                self.adj_in.setdefault(tgt, []).append(e)

        # 加载 chunk 摘要
        with open(summary_path, "r", encoding="utf-8") as f:
            sum_data = json.load(f)
        for c in sum_data.get("chunks", []):
            cid = c.get("chunk_id", -1)
            self.chunks[int(cid)] = c

        self._loaded = True
        print(f"已加载: {len(self.kp)} 个知识点, {len(self.edges)} 条关系, "
              f"{len(self.chunks)} 个 chunk\n")
        print("输入关键词搜索知识点，输入 :q 退出，输入 :h 查看帮助\n")
        return True

    def search(self, keyword: str, top_n: int = 8) -> List[dict]:
        """按关键词模糊匹配知识点"""
        kw = keyword.strip().lower()
        scored = []
        for kp in self.kp_list:
            title = kp.get("title", "")
            content = kp.get("content", "")
            # 标题命中权重高
            score = 0
            if kw in title.lower():
                score += 100 - title.lower().index(kw) * 0.1  # 越靠前越高
            if kw in content.lower():
                score += 50 - content.lower().index(kw) * 0.05
            if score > 0:
                scored.append((score, kp))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [kp for _, kp in scored[:top_n]]

    def show_detail(self, kp: dict):
        """展示知识点的完整信息"""
        kp_id = kp.get("id", "")
        tp = kp.get("type", "other")
        color = TYPE_COLORS.get(tp, "")
        try:
            width = min(80, max(40, os.get_terminal_size()[0] - 4))
        except OSError:
            width = 80

        print("─" * width)
        print(f"{color}{kp_id} [{tp}] {kp['title']}{RESET}")
        print("─" * width)
        print(f"\n  {kp['content']}")
        print(f"\n  置信度: {kp.get('confidence', 0):.0%}  "
              f"来源 Chunk: {kp.get('source_chunk_ids', [])}")

        # 关系
        out_edges = self.adj_out.get(kp_id, [])
        in_edges = self.adj_in.get(kp_id, [])

        if out_edges or in_edges:
            print(f"\n  {'─' * 40}")
            print(f"  关联关系（共 {len(out_edges) + len(in_edges)} 条）")
            print(f"  {'─' * 40}")

            if in_edges:
                print(f"\n  ← 入边（其他知识点指向本知识点）:")
                for e in in_edges:
                    src = e["source"]
                    src_kp = self.kp.get(src, {})
                    rel = e["relation_type"]
                    cn = REL_CN.get(rel, rel)
                    print(f"      {src} [{cn}] → {kp_id}")
                    print(f"         {src_kp.get('title', '?')}")

            if out_edges:
                print(f"\n  → 出边（本知识点指向其他知识点）:")
                for e in out_edges:
                    tgt = e["target"]
                    tgt_kp = self.kp.get(tgt, {})
                    rel = e["relation_type"]
                    cn = REL_CN.get(rel, rel)
                    print(f"      {kp_id} [{cn}] → {tgt}")
                    print(f"         {tgt_kp.get('title', '?')}")

        # 来源 chunk
        chunk_ids = kp.get("source_chunk_ids", [])
        if chunk_ids:
            print(f"\n  {'─' * 40}")
            print(f"  来源 Chunk（共 {len(chunk_ids)} 个）")
            print(f"  {'─' * 40}")
            for cid in chunk_ids:
                chunk = self.chunks.get(int(cid), {})
                if chunk:
                    text = chunk.get("content_preview", chunk.get("summary", ""))
                    if text:
                        snippet = self._snippet(text, kp.get("source_text", kp["content"]))
                        print(f"\n  [Chunk {cid}] {chunk.get('summary', '')[:60]}...")
                        print(f"  {snippet[:300]}")

    def _snippet(self, text: str, query: str, context: int = 80) -> str:
        """在长文本中找到 query 相关片段"""
        if not text or not query:
            return text[:300] if text else "（无内容）"
        # 取 query 的前 15 个字符做匹配
        q = query[:30]
        idx = text.find(q)
        if idx < 0:
            # 尝试前 10 个字符
            q = query[:10]
            idx = text.find(q)
        if idx >= 0:
            start = max(0, idx - context)
            end = min(len(text), idx + len(q) + context)
            prefix = "... " if start > 0 else ""
            suffix = " ..." if end < len(text) else ""
            return prefix + text[start:end] + suffix
        return text[:300]

    def run(self):
        """交互 REPL"""
        while True:
            try:
                cmd = input("\n> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n退出")
                break

            if not cmd:
                continue
            if cmd in (":q", ":quit", ":exit"):
                print("退出")
                break
            if cmd in (":h", ":help"):
                self._help()
                continue
            if cmd.startswith(":id"):
                # 直接按 ID 查看:  :id KP-0015
                parts = cmd.split()
                if len(parts) < 2:
                    print("用法: :id KP-0015")
                    continue
                kp_id = parts[1].upper()
                kp = self.kp.get(kp_id)
                if kp:
                    self.show_detail(kp)
                else:
                    print(f"未找到: {kp_id}")
                continue

            # 关键词搜索
            results = self.search(cmd)
            if not results:
                print(f"  未找到匹配 '{cmd}' 的知识点")
                continue

            if len(results) == 1:
                self.show_detail(results[0])
                continue

            # 多个结果，列出让用户选
            try:
                width = min(80, max(40, os.get_terminal_size()[0] - 4))
            except OSError:
                width = 80
            for i, kp in enumerate(results):
                tp = kp.get("type", "other")
                color = TYPE_COLORS.get(tp, "")
                title = kp["title"]
                content = kp["content"][:60].replace("\n", " ")
                print(f"  {i+1:2d}. {color}{kp['id']} [{tp}]{RESET} {title}")
                print(f"       {content}...")

            print(f"\n  找到 {len(results)} 个匹配，输入编号查看详情（或输 q 返回）")
            while True:
                try:
                    sel = input("  #> ").strip()
                except (EOFError, KeyboardInterrupt):
                    return
                if not sel:
                    continue
                if sel.lower() in ("q", "quit"):
                    break
                if sel.isdigit():
                    idx = int(sel) - 1
                    if 0 <= idx < len(results):
                        self.show_detail(results[idx])
                        break
                    else:
                        print(f"  编号 1-{len(results)}")
                else:
                    print("  输入编号或 q")

    def _help(self):
        try:
            width = min(80, max(40, os.get_terminal_size()[0] - 4))
        except OSError:
            width = 80
        print("─" * width)
        print("  知识查询工具")
        print("─" * width)
        print("""
  命令：
    <关键词>        搜索知识点（匹配标题和内容）
    :id <KP-0015>   按 ID 直接查看某个知识点
    :h / :help      显示帮助
    :q / :quit      退出

  结果查看：
    匹配到单个   → 直接展示详情
    匹配到多个   → 列出列表，输入编号查看详情
    详情包括     → 标题、内容、类型、置信度、
                    关联关系（入/出）、来源 Chunk
""")
        print("─" * width)


def main():
    parser = argparse.ArgumentParser(description="知识图谱查询工具")
    parser.add_argument("--dir", "-d", default="./output", help="输出目录（默认 ./output）")
    args = parser.parse_args()

    tool = KnowledgeQuery(args.dir)
    ok = tool.load()
    if not ok:
        sys.exit(1)
    tool.run()


if __name__ == "__main__":
    main()
