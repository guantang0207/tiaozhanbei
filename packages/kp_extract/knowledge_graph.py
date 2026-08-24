"""
知识图谱构建模块
候选发现 → LLM 关系分类 → 类型化边

不再使用 hierarchy/related/co_occurrence 作为最终关系类型，
而是将它们作为候选发现策略，由 LLM 统一判断语义关系。
"""

import json
import re
import numpy as np
from typing import List, Dict, Optional, Tuple, Set
from dataclasses import dataclass, field
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

from knowledge_extractor import KnowledgePoint, KnowledgeExtractionResult
from chunk_processor import EmbeddingModel, LLMClient


# ============================================================
# 关系类型定义
# ============================================================

RELATION_TYPES = [
    "prerequisite",       # 前置依赖：A 是 B 的基础/前提，必须先掌握 A 才能理解 B
    "general_specific",   # 总分从属：A 是总概念/大类，B 是其子类/具体分支
    "part_of",            # 组成包含：B 是 A 的组成部分（A 由 B 构成）
    "cause_effect",       # 因果推导：A 导致/推导出/引出了 B
    "application",        # 实际应用：B 是 A 在实践中的应用/落地场景
    "comparison",         # 对比类比：A 与 B 在某个维度上形成对比或类比
    "example_of",         # 举例说明：B 是 A 的示例/典型案例
    "related",            # 兜底：存在一般语义关联，但不属于上述任何一种
]

RELATION_DESCRIPTIONS = {
    "prerequisite": "学习/理解上存在先后顺序，A 是 B 的基础知识",
    "general_specific": "A 是更上层的总概念，B 是更具体的分支/子类/实例",
    "part_of": "B 是 A 的组成部分或构成元素",
    "cause_effect": "A 会引发/导致/推导出 B",
    "application": "B 是将 A 应用于具体场景的实践",
    "comparison": "A 与 B 形成对比或类比关系",
    "example_of": "B 是 A 的典型示例或案例",
    "related": "存在有意义的语义关联，但不够精确归类",
}


# ============================================================
# 图谱数据结构
# ============================================================

@dataclass
class GraphNode:
    """图谱节点"""
    id: str
    title: str
    content: str
    node_type: str
    confidence: float
    source_chunk_ids: List[int]


@dataclass
class GraphEdge:
    """图谱边 —— 现在 relation_type 是语义关系而非发现来源"""
    source: str
    target: str
    weight: float
    relation_type: str  # prerequisite / general_specific / part_of / ...


@dataclass
class CandidatePair:
    """候选边，用于 LLM 分类"""
    src_id: str
    tgt_id: str
    weight: float           # 来自发现策略的置信度
    source_strategy: str    # 来自哪个发现策略


# ============================================================
# 知识图谱
# ============================================================

class KnowledgeGraph:
    """知识图谱"""

    # 候选发现参数
    CLUSTER_TOPK = 5          # 每个聚类簇保留最多 TopK 对
    SIMILARITY_THRESHOLD = 0.6
    SIMILARITY_MAX = 50       # 相似度候选池上限
    COOC_DISTANCE = 3         # 同 chunk 共现距离上限
    COOC_MIN_WEIGHT = 0.35    # co-occurrence 候选最低权重，低于此值不送 LLM（减少噪声）
    LLM_BATCH_SIZE = 12       # LLM 每批处理的候选对数量

    def __init__(self):
        self.nodes: Dict[str, GraphNode] = {}
        self.edges: List[GraphEdge] = []

    # --------------------------------------------------------
    # 基础操作
    # --------------------------------------------------------

    def add_node(self, node: GraphNode):
        self.nodes[node.id] = node

    def add_edge(self, source: str, target: str, weight: float = 1.0,
                 relation_type: str = "related"):
        if source not in self.nodes or target not in self.nodes:
            return
        if source == target:
            return
        # 同 relation_type 去重
        for e in self.edges:
            if {e.source, e.target} == {source, target} and e.relation_type == relation_type:
                e.weight = max(e.weight, weight)
                return
        self.edges.append(GraphEdge(source=source, target=target,
                                    weight=weight, relation_type=relation_type))

    # --------------------------------------------------------
    # 建图主流程
    # --------------------------------------------------------

    def build(
        self,
        result: KnowledgeExtractionResult,
        embedder: Optional[EmbeddingModel] = None,
        llm: Optional[LLMClient] = None,
    ):
        """
        建图流程：
        1. 创建所有节点
        2. 从三个方向发现候选对（聚类 / 相似度 / 共现）
        3. 合并去重候选对
        4. LLM 批量分类 → 生成类型化边
        5. 无 LLM 时 fallback 为 related
        """
        points = result.points
        if not points:
            return

        # Step 1: 创建节点
        for kp in points:
            self.add_node(GraphNode(
                id=kp.kp_id,
                title=kp.title,
                content=kp.content,
                node_type=kp.knowledge_type.value,
                confidence=kp.confidence,
                source_chunk_ids=kp.source_chunk_ids,
            ))

        # Step 2: embedding
        vectors = None
        if embedder is not None and len(points) >= 2:
            contents = [kp.content for kp in points]
            vectors = embedder.embed(contents)

        # Step 3: 候选发现
        candidates, filtered_cooc = self._discover_candidates(points, vectors)

        if not candidates:
            print("  无候选对，跳过长图")
            return

        if filtered_cooc:
            print(f"  已过滤 {filtered_cooc} 个低权重 co-occurrence 候选（weight < {self.COOC_MIN_WEIGHT}）")

        # Step 4: LLM 分类 → 类型化边
        if llm is not None:
            print(f"  候选对总数: {len(candidates)}，正在 LLM 分类...")
            classified = self._classify_edges_with_llm(candidates, llm)
            typed_count = defaultdict(int)
            for src, tgt, weight, rel_type in classified:
                self.add_edge(src, tgt, weight=round(weight, 4),
                              relation_type=rel_type)
                typed_count[rel_type] += 1
            print(f"  LLM 分类完成: {dict(typed_count)}")
        else:
            # 无 LLM 时全部归为 related
            for c in candidates:
                self.add_edge(c.src_id, c.tgt_id, weight=round(c.weight, 4),
                              relation_type="related")

    # --------------------------------------------------------
    # 候选发现
    # --------------------------------------------------------

    def _discover_candidates(
        self,
        points: List[KnowledgePoint],
        vectors: Optional[np.ndarray],
    ) -> Tuple[List[CandidatePair], int]:
        """从三个来源收集候选对，合并去重。
        返回 (候选对列表, 被过滤的低权重 co-occurrence 数量)"""
        seen: Set[Tuple[str, str]] = set()
        candidates: List[CandidatePair] = []
        filtered_cooc = 0

        def add(cp: CandidatePair):
            # co-occurrence 候选加权重下限，减少 LLM 噪声输入
            if cp.source_strategy == "co_occurrence" and cp.weight < self.COOC_MIN_WEIGHT:
                nonlocal filtered_cooc
                filtered_cooc += 1
                return
            key = (cp.src_id, cp.tgt_id) if cp.src_id < cp.tgt_id else (cp.tgt_id, cp.src_id)
            if key not in seen:
                seen.add(key)
                candidates.append(cp)

        if vectors is not None and len(points) >= 3:
            # 来源 1: 层次聚类簇内 TopK
            for cp in self._cluster_candidates(points, vectors):
                add(cp)

        if vectors is not None:
            # 来源 2: 全量 cosine 相似度
            for cp in self._similarity_candidates(points, vectors):
                add(cp)

        # 来源 3: 同 chunk 共现
        for cp in self._cooccurrence_candidates(points):
            add(cp)

        # 按权重降序
        candidates.sort(key=lambda c: c.weight, reverse=True)
        return candidates, filtered_cooc

    def _cluster_candidates(self, points: List[KnowledgePoint],
                             vectors: np.ndarray) -> List[CandidatePair]:
        """层次聚类：每个簇内保留 TopK 最相似对"""
        from scipy.cluster.hierarchy import linkage, fcluster
        from scipy.spatial.distance import pdist

        dists = pdist(vectors, metric="cosine")
        Z = linkage(dists, method="ward")
        if len(Z) == 0:
            return []

        max_d = Z[-1, 2]
        coarse = fcluster(Z, max_d * 0.5, criterion="distance")
        n = len(points)

        cluster_map = defaultdict(list)
        for i, cid in enumerate(coarse):
            cluster_map[int(cid)].append(i)

        pairs = []
        for indices in cluster_map.values():
            if len(indices) <= 1:
                continue
            cluster_pairs = []
            for i in range(len(indices)):
                for j in range(i + 1, len(indices)):
                    idx_i, idx_j = indices[i], indices[j]
                    sim = 1 - float(dists[self._pairwise_index(n, idx_i, idx_j)])
                    cluster_pairs.append((idx_i, idx_j, sim))
            cluster_pairs.sort(key=lambda x: x[2], reverse=True)
            for idx_i, idx_j, sim in cluster_pairs[:self.CLUSTER_TOPK]:
                pairs.append(CandidatePair(
                    src_id=points[idx_i].kp_id,
                    tgt_id=points[idx_j].kp_id,
                    weight=round(sim, 4),
                    source_strategy="cluster",
                ))
        return pairs

    def _similarity_candidates(self, points: List[KnowledgePoint],
                                vectors: np.ndarray) -> List[CandidatePair]:
        """全量 cosine 相似度：阈值以上、Top N"""
        sim_matrix = np.dot(vectors, vectors.T)
        n = len(points)
        pairs = []
        for i in range(n):
            for j in range(i + 1, n):
                sim = float(sim_matrix[i, j])
                if sim >= self.SIMILARITY_THRESHOLD:
                    pairs.append((i, j, sim))
        pairs.sort(key=lambda x: x[2], reverse=True)
        pairs = pairs[:self.SIMILARITY_MAX]
        return [
            CandidatePair(
                src_id=points[i].kp_id,
                tgt_id=points[j].kp_id,
                weight=round(sim, 4),
                source_strategy="similarity",
            )
            for i, j, sim in pairs
        ]

    def _cooccurrence_candidates(self, points: List[KnowledgePoint]) -> List[CandidatePair]:
        """同 chunk 距离 ≤ N 的共现对"""
        pos_map = {kp.kp_id: i for i, kp in enumerate(points)}
        chunk_map = defaultdict(list)
        for kp in points:
            for cid in kp.source_chunk_ids:
                chunk_map[cid].append(kp.kp_id)

        pairs = []
        for kp_ids in chunk_map.values():
            if len(kp_ids) <= 1:
                continue
            kp_ids.sort(key=lambda kid: pos_map.get(kid, 0))
            for i in range(len(kp_ids)):
                for j in range(i + 1, len(kp_ids)):
                    dist = abs(pos_map[kp_ids[i]] - pos_map[kp_ids[j]])
                    if dist <= self.COOC_DISTANCE:
                        weight = round(0.4 - (dist - 1) * 0.1, 2)
                        if weight <= 0:
                            weight = 0.15
                        pairs.append(CandidatePair(
                            src_id=kp_ids[i],
                            tgt_id=kp_ids[j],
                            weight=weight,
                            source_strategy="co_occurrence",
                        ))
        return pairs

    @staticmethod
    def _pairwise_index(n: int, i: int, j: int) -> int:
        if i > j:
            i, j = j, i
        return int(n * i - i * (i + 1) / 2 + j - i - 1)

    # --------------------------------------------------------
    # LLM 关系分类
    # --------------------------------------------------------

    def _classify_edges_with_llm(
        self,
        candidates: List[CandidatePair],
        llm: LLMClient,
        max_workers: int = 3,
    ) -> List[Tuple[str, str, float, str]]:
        """用 LLM 批量分类候选对，返回 (src, tgt, weight, relation_type) — 多 batch 并发"""

        # 拆分成若干 batch
        batches = [
            candidates[i:i + self.LLM_BATCH_SIZE]
            for i in range(0, len(candidates), self.LLM_BATCH_SIZE)
        ]

        def _classify_one_batch(batch: List[CandidatePair]) -> List[Tuple[str, str, float, str]]:
            pairs_lines = []
            for idx, c in enumerate(batch):
                src_node = self.nodes[c.src_id]
                tgt_node = self.nodes[c.tgt_id]
                pairs_lines.append(
                    f"[{idx}] [{src_node.node_type}] {src_node.content}\n"
                    f"    vs [{tgt_node.node_type}] {tgt_node.content}\n"
                )

            type_desc = "\n".join(
                f"  - {t}: {RELATION_DESCRIPTIONS[t]}"
                for t in RELATION_TYPES if t != "related"
            )
            type_desc += "\n  - related: 有关联但无法精确归类"

            prompt = f"""你是一位知识图谱关系分类专家。请判断以下 {len(batch)} 对知识点之间的语义关系。

可选关系类型：
{type_desc}

候选对：
{''.join(pairs_lines)}

请为每对有明确语义关联的 pair 标注关系类型。输出 JSON：
{{"pairs": [{{"id": 编号, "relation": "关系类型"}}]}}

规则：
- 编号从 0 到 {len(batch) - 1}
- 只输出确实有意义的 pair，无关的 pair 不要输出（不算错误）
- 如果两个概念只是偶然出现在同一段落但没有实质关联，不要强行分类
- relation 必须是上述可选类型之一"""

            try:
                resp = llm.chat([
                    {"role": "system",
                     "content": "你是知识图谱关系分类专家。只输出 JSON，不要解释。"},
                    {"role": "user", "content": prompt},
                ], temperature=0.1, max_tokens=800)

                parsed = self._parse_llm_classification(resp)
                results = []
                for item in parsed:
                    idx = item.get("id", -1)
                    rel = item.get("relation", "related")
                    if isinstance(idx, int) and 0 <= idx < len(batch):
                        if rel not in RELATION_TYPES:
                            rel = "related"
                        c = batch[idx]
                        results.append((c.src_id, c.tgt_id, c.weight, rel))
                return results

            except Exception as e:
                print(f"  [警告] LLM 分类批次失败: {e}，该批次所有候选归为 related")
                return [(c.src_id, c.tgt_id, c.weight, "related") for c in batch]

        # 并发处理所有 batch
        classified: List[Tuple[str, str, float, str]] = []
        total_batches = len(batches)
        with ThreadPoolExecutor(max_workers=min(max_workers, total_batches)) as executor:
            future_to_batch = {
                executor.submit(_classify_one_batch, b): i
                for i, b in enumerate(batches)
            }
            for future in as_completed(future_to_batch):
                classified.extend(future.result())
                if total_batches > 1:
                    print(f"  LLM 分类进度: {len(classified)} candidates 已完成")

        return classified

    @staticmethod
    def _parse_llm_classification(resp: str) -> List[Dict]:
        """解析 LLM 返回的关系分类 JSON"""
        m = re.search(r'"pairs"\s*:\s*\[([\s\S]*?)\]', resp)
        if not m:
            return []
        try:
            return json.loads("[" + m.group(1) + "]")
        except json.JSONDecodeError:
            # 尝试逐行找对象
            results = []
            for candidate in re.finditer(r'\{[^{}]*\}', m.group(1)):
                try:
                    results.append(json.loads(candidate.group()))
                except json.JSONDecodeError:
                    continue
            return results

    # --------------------------------------------------------
    # 序列化
    # --------------------------------------------------------

    def to_dict(self) -> Dict:
        return {
            "nodes": [
                {
                    "id": n.id,
                    "title": n.title,
                    "content": n.content,
                    "type": n.node_type,
                    "confidence": n.confidence,
                    "source_chunk_ids": n.source_chunk_ids,
                }
                for n in self.nodes.values()
            ],
            "edges": [
                {
                    "source": e.source,
                    "target": e.target,
                    "weight": e.weight,
                    "relation_type": e.relation_type,
                }
                for e in self.edges
            ],
        }

    def to_json(self, file_path: str):
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

    # --------------------------------------------------------
    # HTML 可视化
    # --------------------------------------------------------

    def generate_html(self, file_path: str = "knowledge_graph.html",
                      title: str = "知识图谱"):
        """生成交互式 HTML"""
        graph_data = json.dumps(self.to_dict(), ensure_ascii=False)

        # 关系类型 → 颜色
        edge_color_map = {
            "prerequisite":     "#ff5252",
            "general_specific": "#7c4dff",
            "part_of":          "#448aff",
            "cause_effect":     "#ff6e40",
            "application":      "#69f0ae",
            "comparison":       "#40c4ff",
            "example_of":       "#e040fb",
            "related":          "#9e9e9e",
        }

        # 节点类型 → 颜色
        type_colors = {
            "concept": "#4CAF50",
            "method": "#FF9800",
            "application": "#E91E63",
            "example": "#00BCD4",
            "formula": "#FF5722",
            "other": "#9E9E9E",
        }

        html = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/vis-network/9.1.2/vis-network.min.js"></script>
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ font-family: "Microsoft YaHei", sans-serif; background: #0f1923; color: #e0e0e0; overflow: hidden; }}
#container {{ display: flex; height: 100vh; }}
#graph {{ flex: 1; background: #1a1a2e; }}
#sidebar {{ width: 380px; background: #16213e; border-left: 1px solid #2a3a5c; display: flex; flex-direction: column; overflow: hidden; }}
#sidebar-header {{ padding: 16px; background: linear-gradient(135deg, #1a3a5c, #16213e); border-bottom: 1px solid #2a3a5c; }}
#sidebar-header h2 {{ font-size: 18px; color: #4fc3f7; margin-bottom: 4px; }}
#sidebar-header .stats {{ font-size: 12px; color: #8899aa; }}
#detail-panel {{ flex: 1; padding: 16px; overflow-y: auto; display: none; }}
#detail-panel.active {{ display: block; }}
#detail-panel h3 {{ color: #4fc3f7; font-size: 15px; margin-bottom: 8px; border-bottom: 1px solid #2a3a5c; padding-bottom: 6px; }}
#detail-panel .field {{ margin-bottom: 12px; }}
#detail-panel .field-label {{ font-size: 11px; color: #8899aa; text-transform: uppercase; letter-spacing: 1px; }}
#detail-panel .field-value {{ font-size: 13px; line-height: 1.6; color: #ccddee; }}
#detail-panel .type-badge {{ display: inline-block; padding: 2px 10px; border-radius: 12px; font-size: 11px; color: #fff; }}
#detail-panel .related-link {{ display: block; padding: 5px 8px; margin: 2px 0; border-radius: 4px; background: #1a2a3e; cursor: pointer; font-size: 12px; color: #8abbee; transition: background .2s; }}
#detail-panel .related-link:hover {{ background: #2a3a5c; }}
#legend {{ padding: 12px 16px; border-top: 1px solid #2a3a5c; }}
#legend .legend-item {{ display: flex; align-items: center; gap: 4px; font-size: 11px; color: #8899aa; margin-bottom: 4px; }}
#legend .legend-dot {{ width: 8px; height: 8px; border-radius: 50%; }}
#legend .legend-line {{ width: 16px; height: 2px; border-radius: 1px; margin-right: 4px; }}
#legend .legend-label {{ font-size: 10px; color: #668899; }}
.search-box {{ padding: 8px 16px; }}
.search-box input {{ width: 100%; padding: 6px 10px; border: 1px solid #2a3a5c; border-radius: 4px; background: #1a1a2e; color: #e0e0e0; font-size: 13px; outline: none; }}
.search-box input:focus {{ border-color: #4fc3f7; }}
.filter-rels {{ padding: 6px 16px; display: flex; flex-wrap: wrap; gap: 4px; }}
.filter-rels .rel-tag {{ padding: 1px 8px; border-radius: 10px; font-size: 10px; cursor: pointer; border: 1px solid transparent; opacity: 0.6; transition: all .2s; }}
.filter-rels .rel-tag.active {{ opacity: 1; border-color: #fff; }}
</style>
</head>
<body>
<div id="container">
  <div id="graph"></div>
  <div id="sidebar">
    <div id="sidebar-header">
      <h2>{title}</h2>
      <div class="stats" id="graph-stats"></div>
    </div>
    <div class="search-box">
      <input type="text" id="search-input" placeholder="搜索知识点..." />
    </div>
    <div class="filter-rels" id="filter-rels"></div>
    <div id="detail-panel"></div>
    <div id="legend"></div>
  </div>
</div>
<script>
const graphData = {graph_data};
const typeColors = {json.dumps(type_colors)};
const edgeColors = {json.dumps(edge_color_map)};

const nodes = new vis.DataSet(graphData.nodes.map(n => ({{
  id: n.id,
  label: n.title.length > 20 ? n.title.substring(0, 20) + '...' : n.title,
  title: `<b>${{n.type}}</b><br>${{n.content.substring(0, 120)}}...`,
  color: {{ background: typeColors[n.type] || '#9E9E9E', border: '#ffffff33',
           highlight: {{ background: typeColors[n.type] || '#9E9E9E', border: '#ffffff' }} }},
  size: Math.min(40, Math.max(12, n.content.length / 8)),
  font: {{ color: '#ffffff', size: 11 }},
}})));

const edges = new vis.DataSet(graphData.edges.map((e, i) => ({{
  id: i,
  from: e.source, to: e.target, value: e.weight,
  title: `<b>${{e.relation_type}}</b><br>置信度: ${{e.weight.toFixed(2)}}`,
  color: {{ color: edgeColors[e.relation_type] || '#ffffff33', highlight: '#ffffff' }},
  smooth: {{ type: 'continuous' }},
  arrows: {{
    to: {{ enabled: e.relation_type !== 'comparison' && e.relation_type !== 'related', scaleFactor: 0.5 }},
  }},
}})));

const container = document.getElementById('graph');
const options = {{
  nodes: {{ shape: 'dot', borderWidth: 1.5 }},
  edges: {{ width: 0.8, selectionWidth: 2.5, arrows: {{ to: {{ scaleFactor: 0.5 }} }} }},
  physics: {{ solver: 'forceAtlas2Based', forceAtlas2Based: {{
    gravitationalConstant: -40, centralGravity: 0.005, springLength: 150, springConstant: 0.08, damping: 0.4
  }}, stabilization: {{ iterations: 150 }} }},
  interaction: {{ hover: true, tooltipDelay: 200, zoomView: true, dragView: true }},
}};

const network = new vis.Network(container, {{ nodes, edges }}, options);
document.getElementById('graph-stats').innerHTML =
  `节点: ${{graphData.nodes.length}} | 边: ${{graphData.edges.length}} | 类型: ${{new Set(graphData.nodes.map(n=>n.type)).size}}种`;

// 关系滤镜
const relCounts = {{}};
graphData.edges.forEach(e => {{ relCounts[e.relation_type] = (relCounts[e.relation_type]||0)+1; }});
const filterDiv = document.getElementById('filter-rels');
Object.entries(edgeColors).forEach(([relType, color]) => {{
  if (!relCounts[relType]) return;
  const tag = document.createElement('span');
  tag.className = 'rel-tag active';
  tag.style.cssText = `background:${{color}}22;color:${{color}};border-color:${{color}}44;`;
  tag.dataset.rel = relType;
  tag.innerHTML = `${{relType}} <small>(${{relCounts[relType]}})</small>`;
  tag.onclick = function() {{
    this.classList.toggle('active');
    const activeRelTypes = new Set();
    filterDiv.querySelectorAll('.rel-tag.active').forEach(t => activeRelTypes.add(t.dataset.rel));
    if (activeRelTypes.size === 0 || activeRelTypes.size === Object.keys(relCounts).length) {{
      edges.forEach(e => edges.update({{ id: e.id, hidden: false }}));
    }} else {{
      edges.forEach(e => {{
        const edgeData = graphData.edges[e.id];
        edges.update({{ id: e.id, hidden: !activeRelTypes.has(edgeData.relation_type) }});
      }});
    }}
  }};
  filterDiv.appendChild(tag);
}});

// 图例
const legendDiv = document.getElementById('legend');
legendDiv.innerHTML = '<div style="font-size:12px;color:#4fc3f7;margin-bottom:6px">关系图例</div>';
Object.entries(edgeColors).forEach(([relType, color]) => {{
  if (!relCounts[relType]) return;
  const item = document.createElement('div');
  item.className = 'legend-item';
  item.innerHTML = `
    <span class="legend-line" style="background:${{color}}"></span>
    <span style="color:${{color}}">${{relType}}</span>
    <span class="legend-label">${{relCounts[relType]}}条</span>`;
  legendDiv.appendChild(item);
}});

// 点击详情
const nodeMap = {{}};
graphData.nodes.forEach(n => nodeMap[n.id] = n);
const detailPanel = document.getElementById('detail-panel');

network.on('click', function(params) {{
  if (params.nodes.length > 0) {{
    const node = nodeMap[params.nodes[0]];
    const relatedEdges = graphData.edges.filter(e => e.source === node.id || e.target === node.id);
    const related = relatedEdges.map(e => {{
      const otherId = e.source === node.id ? e.target : e.source;
      const other = nodeMap[otherId];
      return {{ node: other, relType: e.relation_type, weight: e.weight, direction: e.source === node.id ? '→' : '←' }};
    }});

    detailPanel.className = 'active';
    detailPanel.innerHTML = `
      <h3>${{node.title}}</h3>
      <div class="field"><div class="field-label">ID</div><div class="field-value">${{node.id}}</div></div>
      <div class="field"><div class="field-label">内容</div><div class="field-value">${{node.content}}</div></div>
      <div class="field"><div class="field-label">类型</div><div class="field-value"><span class="type-badge" style="background:${{typeColors[node.type]||'#9E9E9E'}}">${{node.type}}</span></div></div>
      <div class="field"><div class="field-label">置信度</div><div class="field-value">${{(node.confidence*100).toFixed(0)}}%</div></div>
      <div class="field"><div class="field-label">来源 Chunk</div><div class="field-value">${{node.source_chunk_ids.join(', ')}}</div></div>
      ${{related.length > 0 ? `<div class="field"><div class="field-label">关联 (${{related.length}})</div><div class="field-value">${{related.map(r => `<div class="related-link" onclick="navigateToNode('${{r.node.id}}')" style="border-left:2px solid ${{edgeColors[r.relType]||'#666'}}">[${{r.relType}}] ${{r.direction}} ${{r.node.title}}</div>`).join('')}}</div></div>` : ''}}
    `;
  }}
}});

document.getElementById('search-input').addEventListener('input', function(e) {{
  const query = e.target.value.toLowerCase();
  if (query.length < 1) {{
    nodes.forEach(n => nodes.update({{ id: n.id, hidden: false }}));
    edges.forEach(e => edges.update({{ id: e.id, hidden: false }}));
    return;
  }}
  const matched = new Set();
  graphData.nodes.forEach(n => {{
    if (n.title.toLowerCase().includes(query) || n.content.toLowerCase().includes(query))
      matched.add(n.id);
  }});
  nodes.forEach(n => nodes.update({{ id: n.id, hidden: !matched.has(n.id) }}));
  edges.forEach(e => edges.update({{ id: e.id, hidden: !matched.has(e.from) || !matched.has(e.to) }}));
}});

window.navigateToNode = function(nodeId) {{
  network.selectNodes([nodeId]);
  network.focus(nodeId, {{ scale: 1.5, animation: true }});
  const node = nodeMap[nodeId];
  if (node) network.emit('click', {{ nodes: [nodeId] }});
}};
</script>
</body>
</html>'''

        with open(file_path, "w", encoding="utf-8") as f:
            f.write(html)
        return file_path


if __name__ == "__main__":
    from knowledge_extractor import KnowledgePoint, KnowledgeType, KnowledgeExtractionResult

    points = [
        KnowledgePoint("KP-0001", "机器学习", "机器学习是AI分支，从数据中学习。", KnowledgeType.CONCEPT, 0.9, [0], ""),
        KnowledgePoint("KP-0002", "监督学习", "监督学习使用带标签数据训练。", KnowledgeType.METHOD, 0.9, [0], ""),
        KnowledgePoint("KP-0003", "深度学习", "深度学习使用多层神经网络。", KnowledgeType.METHOD, 0.85, [1], ""),
        KnowledgePoint("KP-0004", "CNN", "卷积神经网络用于图像处理。", KnowledgeType.APPLICATION, 0.8, [1], ""),
        KnowledgePoint("KP-0005", "RNN", "循环神经网络处理序列数据。", KnowledgeType.APPLICATION, 0.8, [1], ""),
        KnowledgePoint("KP-0006", "聚类分析", "将相似数据点分组的无监督方法。", KnowledgeType.METHOD, 0.75, [0], ""),
    ]

    result = KnowledgeExtractionResult(
        total_points=len(points), points=points,
        type_distribution={"concept": 1, "method": 3, "application": 2},
        chunk_index={0: ["KP-0001", "KP-0002", "KP-0006"], 1: ["KP-0003", "KP-0004", "KP-0005"]},
    )

    graph = KnowledgeGraph()
    graph.build(result)  # 不传 LLM，fallback 为 related
    graph.generate_html("output/knowledge_graph.html", "知识图谱测试")
    print(f"节点: {len(graph.nodes)}, 边: {len(graph.edges)}")
    for e in graph.edges:
        print(f"  {e.source} --[{e.relation_type}, w={e.weight:.2f}]--> {e.target}")
