"""
XES3G5M 数据加载器

加载 XES3G5M 格式的知识点树和题目数据。
支持：
- 加载层级 KC 树（来自 kc_routes_map.json 或 knowledge_concepts.json）
- 加载题目（兼容 mock 格式和真实格式）
- 查询 KC 的子节点、父节点（用于前置知识回退）
- 按 KC 检索题目
- 应用题过滤（只保留应用题类型的题目）

真实 XES3G5M 格式：
- questions.json: {qid: {content, kc_routes, answer, options, analysis, type}}
  - type: 0 = 填空题, 1 = 选择题
  - kc_routes: "KC_A----KC_B----KC_C" 形式的路径
- kc_routes_map.json: {kc_text: kc_id, ...} 文本到 ID 的映射
- metadata/knowledge_concepts.json (mock 格式): 层级树

字段映射（真实 → 内部）：
- content → problem_text
- analysis → standard_solution
- answer → standard_answer
- concept (从 kc_routes 解析) → knowledge_concepts
"""

import json
import re
from pathlib import Path
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

# 默认 XES3G5M 数据路径（真实数据）
DEFAULT_XES3G5M_PATH = Path(__file__).parent.parent / "datasets" / "xes3g5m_real"
# Mock 数据路径（测试用）
MOCK_XES3G5M_PATH = Path(__file__).parent.parent / "datasets" / "xes3g5m"


class XES3G5MLoader:
    """
    XES3G5M 数据加载器

    自动检测真实格式或 mock 格式并加载。
    """

    def __init__(
        self,
        data_path: str | Path | None = None,
        prefer_real: bool = True,
    ):
        """
        初始化加载器。

        Args:
            data_path: XES3G5M 数据目录路径
            prefer_real: 优先尝试真实数据路径
        """
        if data_path:
            self.data_path = Path(data_path)
        else:
            # 自动选择：真实数据存在则用真实，否则用 mock
            if prefer_real and DEFAULT_XES3G5M_PATH.exists():
                self.data_path = DEFAULT_XES3G5M_PATH
            else:
                self.data_path = MOCK_XES3G5M_PATH

        self.kc_tree: dict[str, Any] | None = None
        self.questions: dict[str, dict[str, Any]] = {}

        # 索引
        self.kc_to_questions: dict[str, list[str]] = {}
        self.kc_parent: dict[str, str | None] = {}
        self.kc_info: dict[str, dict[str, Any]] = {}

        # 真实数据的 KC 文本 → ID 映射
        self.kc_text_to_id: dict[str, str] = {}
        self.kc_id_to_text: dict[str, str] = {}

        # 数据格式标记
        self.is_real_format: bool = False

        self._load()

    def _load(self) -> None:
        """加载数据，自动检测格式。"""
        metadata_path = self.data_path / "metadata"

        # 检测格式：真实数据有 kc_routes_map.json
        kc_routes_map_path = metadata_path / "kc_routes_map.json"
        self.is_real_format = kc_routes_map_path.exists()

        if self.is_real_format:
            logger.info("detected_real_xes3g5m_format", path=str(self.data_path))
            self._load_real_format()
        else:
            logger.info("detected_mock_format", path=str(self.data_path))
            self._load_mock_format()

    def _load_real_format(self) -> None:
        """加载真实 XES3G5M 格式。"""
        metadata_path = self.data_path / "metadata"

        # 1. 加载 KC 映射（文本 ↔ ID）
        kc_routes_map_path = metadata_path / "kc_routes_map.json"
        if kc_routes_map_path.exists():
            with open(kc_routes_map_path, encoding="utf-8") as f:
                raw_map = json.load(f)

            # 格式可能是 {kc_text: kc_id} 或 {kc_id: kc_text}
            # 检测并统一
            if raw_map:
                first_key = next(iter(raw_map))
                first_val = raw_map[first_key]
                # 如果 value 是数字（字符串形式的数字），则是 text→id
                if isinstance(first_val, (int, str)) and str(first_val).isdigit():
                    self.kc_text_to_id = {k: str(v) for k, v in raw_map.items()}
                    self.kc_id_to_text = {str(v): k for k, v in raw_map.items()}
                else:
                    # 否则是 id→text
                    self.kc_id_to_text = {str(k): str(v) for k, v in raw_map.items()}
                    self.kc_text_to_id = {str(v): str(k) for k, v in raw_map.items()}

            logger.info(
                "kc_routes_map_loaded",
                total_kcs=len(self.kc_id_to_text),
            )

            # 构建 kc_info（扁平列表，无层级）
            for kc_id, kc_text in self.kc_id_to_text.items():
                self.kc_info[kc_id] = {
                    "name": kc_text,
                    "level": 0,  # 真实数据没有层级，设为 0
                    "sub_kcs": [],
                }

        # 2. 加载题目
        questions_path = metadata_path / "questions.json"
        if questions_path.exists():
            with open(questions_path, encoding="utf-8") as f:
                raw_questions = json.load(f)

            # 转换到内部格式
            for qid, qdata in raw_questions.items():
                self.questions[qid] = self._normalize_real_question(qid, qdata)

            self._build_question_index()
            logger.info(
                "questions_loaded",
                total=len(self.questions),
            )
        else:
            logger.warning("questions_not_found", path=str(questions_path))

    def _normalize_real_question(self, qid: str, qdata: dict) -> dict:
        """将真实 XES3G5M 题目转换为内部格式。"""
        # 字段映射
        content = qdata.get("content", "")
        analysis = qdata.get("analysis", "")
        answer = qdata.get("answer", "")
        options = qdata.get("options") or []
        question_type = qdata.get("type", 0)
        kc_routes = qdata.get("kc_routes", "")

        # 从 kc_routes 解析 KC IDs
        # 真实格式的 kc_routes 是 "text1----text2----text3" 形式
        kc_ids = self._parse_kc_routes(kc_routes)

        return {
            "qid": qid,
            "problem_text": content,
            "standard_answer": answer,
            "standard_solution": analysis,
            "knowledge_concepts": kc_ids,
            "question_type": question_type,
            "options": options,
            "kc_routes_raw": kc_routes,
            # 兼容性字段（用于 question_to_input_problem）
            "text": content,  # mock 格式用这个
            "answer": answer,
            "analysis": analysis,
            "concept": kc_ids,
        }

    def _parse_kc_routes(self, kc_routes) -> list[str]:
        """
        解析 kc_routes 为 KC ID 列表。

        真实格式：kc_routes 是一个列表，每个元素是 "A----B----C" 形式的层级路径。
        取每条路径的最后一个元素（叶子 KC）作为该题的 KC。
        """
        if not kc_routes:
            return []

        # 处理列表或字符串
        if isinstance(kc_routes, list):
            routes = kc_routes
        else:
            # 单个字符串
            routes = [kc_routes]

        kc_ids = []
        for route in routes:
            if not isinstance(route, str):
                continue
            # 分割路径，取最后一个（叶子 KC）
            parts = [p.strip() for p in route.split("----") if p.strip()]
            if parts:
                leaf_text = parts[-1]
                # 映射到 ID
                if leaf_text in self.kc_text_to_id:
                    kc_ids.append(self.kc_text_to_id[leaf_text])
                else:
                    # 降级：用文本本身作为 ID
                    kc_ids.append(leaf_text)

        return kc_ids

    def _load_mock_format(self) -> None:
        """加载 mock 格式（向后兼容）。"""
        metadata_path = self.data_path / "metadata"

        # 加载 KC 树
        kc_path = metadata_path / "knowledge_concepts.json"
        if kc_path.exists():
            with open(kc_path, encoding="utf-8") as f:
                self.kc_tree = json.load(f)
            self._build_kc_index(self.kc_tree, parent_id=None)
            logger.info(
                "kc_tree_loaded",
                path=str(kc_path),
                total_kcs=len(self.kc_info),
            )

        # 加载题目
        questions_path = metadata_path / "questions.json"
        if questions_path.exists():
            with open(questions_path, encoding="utf-8") as f:
                self.questions = json.load(f)
            # 确保有 qid 字段
            for qid, qdata in self.questions.items():
                if "qid" not in qdata:
                    qdata["qid"] = qid
            self._build_question_index()
            logger.info(
                "questions_loaded",
                path=str(questions_path),
                total=len(self.questions),
            )

    def _build_kc_index(self, node: dict, parent_id: str | None) -> None:
        """递归构建 KC 索引（mock 格式的层级树）。"""
        cid = node.get("cid")
        if cid:
            self.kc_info[cid] = {
                "name": node.get("name", ""),
                "level": node.get("level", 0),
                "sub_kcs": [sub.get("cid") for sub in node.get("sub_kcs", [])],
            }
            self.kc_parent[cid] = parent_id
            self.kc_to_questions.setdefault(cid, [])

        for sub in node.get("sub_kcs", []):
            self._build_kc_index(sub, parent_id=cid)

    def _build_question_index(self) -> None:
        """构建题目索引（按 KC）。"""
        for qid, qdata in self.questions.items():
            # 兼容两种字段名
            concepts = qdata.get("knowledge_concepts") or qdata.get("concept") or []
            for cid in concepts:
                self.kc_to_questions.setdefault(cid, []).append(qid)

    # ============================================================
    # 查询接口
    # ============================================================

    def get_all_kcs(self) -> list[str]:
        """获取所有 KC ID。"""
        return list(self.kc_info.keys())

    def get_kc_info(self, kc_id: str) -> dict | None:
        """获取 KC 信息。"""
        return self.kc_info.get(kc_id)

    def get_kc_name(self, kc_id: str) -> str:
        """获取 KC 名称。"""
        info = self.kc_info.get(kc_id)
        return info["name"] if info else ""

    def get_parent_kc(self, kc_id: str) -> str | None:
        """获取父 KC（仅 mock 格式支持层级）。"""
        return self.kc_parent.get(kc_id)

    def get_sub_kcs(self, kc_id: str) -> list[str]:
        """获取子 KC（仅 mock 格式支持层级）。"""
        info = self.kc_info.get(kc_id)
        return info["sub_kcs"] if info else []

    def get_ancestor_kcs(self, kc_id: str) -> list[str]:
        """获取所有祖先 KC（仅 mock 格式支持层级）。"""
        ancestors = []
        current = kc_id
        while True:
            parent = self.kc_parent.get(current)
            if parent is None:
                break
            ancestors.append(parent)
            current = parent
        return ancestors

    def get_questions_by_kc(self, kc_id: str) -> list[dict]:
        """获取某 KC 下的所有题目。"""
        qids = self.kc_to_questions.get(kc_id, [])
        return [self.questions[qid] for qid in qids if qid in self.questions]

    def get_question(self, qid: str) -> dict | None:
        """获取单道题目。"""
        return self.questions.get(qid)

    def get_all_questions(self) -> list[dict]:
        """获取所有题目。"""
        return list(self.questions.values())

    def get_leaf_kcs(self) -> list[str]:
        """获取叶子 KC。"""
        return [cid for cid, info in self.kc_info.items() if not info.get("sub_kcs")]

    def get_kcs_at_level(self, level: int) -> list[str]:
        """获取指定层级的 KC。"""
        return [cid for cid, info in self.kc_info.items() if info.get("level") == level]

    # ============================================================
    # 应用题过滤
    # ============================================================

    def get_word_problems(self) -> list[dict]:
        """
        获取所有应用题（排除纯计算题）。

        启发式判断：
        1. 有 analysis（解析）字段且非空 → 应用题可能性高
        2. 题目文本长度 > 20 → 应用题可能性高（纯计算题通常很短）
        3. question_type == 0（填空题）且文本含"问题"类描述 → 应用题
        """
        word_problems = []
        for q in self.questions.values():
            if self._is_word_problem(q):
                word_problems.append(q)
        return word_problems

    def _is_word_problem(self, q: dict) -> bool:
        """启发式判断是否为应用题。"""
        # 必须有解析（纯计算题通常没有）
        analysis = q.get("standard_solution") or q.get("analysis") or ""
        if not analysis or len(analysis) < 10:
            return False

        # 题目文本长度
        text = q.get("problem_text") or q.get("text") or ""
        if len(text) < 15:
            return False

        # 应用题特征词
        word_problem_indicators = [
            "一共有", "还剩", "多少", "几个", "平均", "分给",
            "买来", "卖出", "共有", "需要", "可以", "每",
            "比", "多", "少", "倍",
        ]
        indicator_count = sum(1 for w in word_problem_indicators if w in text)
        if indicator_count < 1:
            return False

        return True

    # ============================================================
    # 转换为内部格式
    # ============================================================

    def question_to_input_problem(self, qid: str, difficulty: int = 3) -> dict:
        """将题目转换为内部 InputProblem 格式。"""
        q = self.get_question(qid)
        if q is None:
            raise ValueError(f"Question {qid} not found")

        return {
            "problem_id": qid,
            "problem_text": q.get("problem_text") or q.get("text", ""),
            "standard_answer": q.get("standard_answer") or q.get("answer", ""),
            "standard_solution": q.get("standard_solution") or q.get("analysis", ""),
            "knowledge_concepts": q.get("knowledge_concepts") or q.get("concept", []),
            "difficulty": difficulty,
            "student_answer": "",
            "student_solution_steps": None,
        }

    # ============================================================
    # 统计
    # ============================================================

    def summary(self) -> dict:
        """数据集摘要。"""
        word_problems = self.get_word_problems()
        return {
            "format": "real" if self.is_real_format else "mock",
            "total_kcs": len(self.kc_info),
            "total_questions": len(self.questions),
            "word_problems": len(word_problems),
            "word_problem_ratio": len(word_problems) / max(len(self.questions), 1),
            "questions_per_kc": {
                kc: len(qids)
                for kc, qids in self.kc_to_questions.items()
                if qids
            },
        }
