from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from app.algorithms.contracts import (
    ChunkLocator,
    ChunkReference,
    CourseInput,
    ExtractedChunk,
    ExtractionMetrics,
    ExtractionResult,
    KnowledgePointOutput,
    KnowledgeRelationOutput,
    MaterialInput,
    MaterialProcessingOutput,
)
from app.core.config import get_settings


_slots_lock = threading.Lock()
_slots: tuple[int, threading.BoundedSemaphore] | None = None


def _semaphore() -> threading.BoundedSemaphore:
    global _slots
    limit = get_settings().kp_extract_max_parallel
    with _slots_lock:
        if _slots is None or _slots[0] != limit:
            _slots = (limit, threading.BoundedSemaphore(limit))
        return _slots[1]


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise ValueError(f"kp_extract output must be an object: {path.name}")
    return value


def _relation_type(value: str) -> str:
    normalized = value.casefold()
    if normalized in {"prerequisite", "part_of", "related", "applies_to", "contrasts_with"}:
        return normalized
    if normalized in {"general_specific", "contains", "hierarchy"}:
        return "part_of"
    return "related"


class KpExtractAdapter:
    """Run the optional kp_extract CLI in an isolated process and map its JSON contract."""

    def extract_and_split(
        self, *, files: list[MaterialInput], course: CourseInput
    ) -> ExtractionResult:
        settings = get_settings()
        project = settings.kp_extract_path.resolve()
        entrypoint = project / "main.py"
        if not entrypoint.is_file():
            raise RuntimeError("kp_extract 入口不存在")
        slot = _semaphore()
        if not slot.acquire(timeout=settings.kp_extract_timeout_seconds):
            raise TimeoutError("kp_extract 并发槽等待超时")
        started = time.monotonic()
        try:
            return self._run_files(files, course, entrypoint, started)
        finally:
            slot.release()

    def _run_files(
        self,
        files: list[MaterialInput],
        course: CourseInput,
        entrypoint: Path,
        started: float,
    ) -> ExtractionResult:
        settings = get_settings()
        chunks: list[ExtractedChunk] = []
        points: list[KnowledgePointOutput] = []
        relations: list[KnowledgeRelationOutput] = []
        materials: list[MaterialProcessingOutput] = []
        warnings: list[str] = []
        with tempfile.TemporaryDirectory(prefix="zhixue-kp-") as temp_root:
            for material in files:
                output_dir = Path(temp_root) / material.material_id
                try:
                    completed = subprocess.run(
                        [
                            sys.executable,
                            str(entrypoint),
                            "--input",
                            material.path,
                            "--output",
                            str(output_dir),
                        ],
                        cwd=entrypoint.parent,
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=settings.kp_extract_timeout_seconds,
                    )
                except subprocess.TimeoutExpired as exc:
                    raise TimeoutError("kp_extract 执行超时") from exc
                if completed.returncode != 0:
                    summary = (completed.stderr or completed.stdout).strip().splitlines()[-1:]
                    raise RuntimeError(f"kp_extract 执行失败: {summary[0] if summary else 'unknown'}")
                mapped = self._map_output(material, output_dir)
                chunks.extend(mapped[0])
                points.extend(mapped[1])
                relations.extend(mapped[2])
                materials.append(mapped[3])
        duration_ms = round((time.monotonic() - started) * 1000)
        return ExtractionResult(
            chunks=chunks,
            knowledge_points=points,
            relations=relations,
            materials=materials,
            warnings=warnings,
            metrics=ExtractionMetrics(
                material_count=len(materials),
                chunk_count=len(chunks),
                knowledge_point_count=len(points),
                relation_count=len(relations),
                duration_ms=duration_ms,
            ),
            metadata={"provider": "kp_extract", "courseId": course.id},
        )

    def _map_output(
        self, material: MaterialInput, output_dir: Path
    ) -> tuple[
        list[ExtractedChunk],
        list[KnowledgePointOutput],
        list[KnowledgeRelationOutput],
        MaterialProcessingOutput,
    ]:
        raw_chunks = _read_json(output_dir / "chunks.json").get("chunks", [])
        raw_points = _read_json(output_dir / "knowledge_points.json").get("points", [])
        raw_graph = _read_json(output_dir / "knowledge_graph.json")
        if not isinstance(raw_chunks, list) or not isinstance(raw_points, list):
            raise ValueError("kp_extract output collection has an invalid type")

        chunk_keys: list[str] = []
        chunk_key_by_source: dict[int | str, str] = {}
        chunks: list[ExtractedChunk] = []
        for order, item in enumerate(raw_chunks):
            content = str(item.get("clean_text") or "").strip()
            if not content:
                continue
            key = f"{material.material_id}:{item.get('chunk_id', order)}"
            chunk_keys.append(key)
            chunk_key_by_source[order] = key
            chunk_key_by_source[str(item.get("chunk_id", order))] = key
            chunks.append(
                ExtractedChunk(
                    key=key,
                    material_id=material.material_id,
                    order=order,
                    content=content,
                    locator=ChunkLocator(
                        page_start=item.get("page_start"), page_end=item.get("page_end")
                    ),
                    char_count=len(content),
                    content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                    metadata={"contentType": item.get("content_type")},
                )
            )
        if not chunks:
            raise ValueError("kp_extract did not return usable chunks")

        point_key_by_raw: dict[str, str] = {}
        points: list[KnowledgePointOutput] = []
        for order, item in enumerate(raw_points):
            raw_key = str(item.get("id") or f"point-{order}")
            point_key_by_raw[raw_key] = f"{material.material_id}:{raw_key}"
        for order, item in enumerate(raw_points):
            raw_key = str(item.get("id") or f"point-{order}")
            references: list[ChunkReference] = []
            for source in item.get("source_chunk_ids") or []:
                source_key = chunk_key_by_source.get(source)
                if source_key is None:
                    source_key = chunk_key_by_source.get(str(source))
                if source_key is not None:
                    references.append(ChunkReference(chunk_key=source_key, relevance=1))
            if not references:
                references = [ChunkReference(chunk_key=chunk_keys[0], relevance=0.5)]
            title = str(item.get("title") or raw_key).strip()[:150]
            summary = str(item.get("content") or title).strip()
            confidence = float(item.get("confidence") or 0.5)
            points.append(
                KnowledgePointOutput(
                    key=point_key_by_raw[raw_key],
                    name=title,
                    summary=summary,
                    importance=max(0, min(1, confidence)),
                    tags=[str(item.get("type") or "concept")],
                    chunk_refs=references,
                )
            )

        relations: list[KnowledgeRelationOutput] = []
        for edge in raw_graph.get("edges", []):
            source = point_key_by_raw.get(str(edge.get("source")))
            target = point_key_by_raw.get(str(edge.get("target")))
            if not source or not target or source == target:
                continue
            weight = float(edge.get("weight") or 1)
            relations.append(
                KnowledgeRelationOutput(
                    source_key=source,
                    target_key=target,
                    type=_relation_type(str(edge.get("relation_type") or "related")),
                    weight=max(0, min(1, weight)),
                )
            )
        pages = [chunk.locator.page_end for chunk in chunks if chunk.locator.page_end]
        return (
            chunks,
            points,
            relations,
            MaterialProcessingOutput(
                material_id=material.material_id,
                page_count=max(pages) if pages else None,
            ),
        )
