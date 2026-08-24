from __future__ import annotations

import logging
import os
import shlex
import subprocess
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models import Material


logger = logging.getLogger(__name__)
RASTER_IMAGE_SUFFIXES = {".bmp", ".gif", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}


def is_path_in_upload_root(path: Path, settings: Settings | None = None) -> bool:
    root = (settings or get_settings()).upload_dir.resolve()
    try:
        path.resolve().relative_to(root)
        return True
    except ValueError:
        return False


def _safe_docx(path: Path, settings: Settings) -> bool:
    try:
        with ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > settings.max_docx_entries:
                return False
            names = {entry.filename for entry in entries}
            if "word/document.xml" not in names or "word/vbaProject.bin" in names:
                return False
            total_size = 0
            for entry in entries:
                pure = PurePosixPath(entry.filename)
                if pure.is_absolute() or ".." in pure.parts:
                    return False
                total_size += entry.file_size
                if total_size > settings.max_docx_uncompressed_bytes:
                    return False
                if entry.file_size and entry.compress_size == 0:
                    return False
                if entry.compress_size and (
                    entry.file_size / entry.compress_size > settings.max_docx_compression_ratio
                ):
                    return False
                suffix = PurePosixPath(entry.filename).suffix.casefold()
                if entry.filename.startswith("word/media/") and suffix in RASTER_IMAGE_SUFFIXES:
                    try:
                        with Image.open(BytesIO(archive.read(entry))) as image:
                            width, height = image.size
                            if width <= 0 or height <= 0:
                                return False
                            if width * height > settings.max_docx_image_pixels:
                                return False
                            image.verify()
                    except (Image.DecompressionBombError, UnidentifiedImageError, OSError):
                        return False
            return True
    except (BadZipFile, OSError):
        return False


def _safe_pdf(path: Path) -> bool:
    try:
        reader = PdfReader(str(path), strict=True)
        return not reader.is_encrypted and len(reader.pages) > 0
    except Exception:
        return False


def _external_scan(path: Path, settings: Settings) -> bool:
    command = settings.malware_scan_command
    if not command:
        return True
    completed = subprocess.run(
        [*shlex.split(command, posix=os.name != "nt"), str(path)],
        check=False,
        capture_output=True,
        timeout=settings.malware_scan_timeout_seconds,
        text=True,
    )
    if completed.returncode != 0:
        logger.warning("material security scanner rejected %s", path.name)
        return False
    return True


def validate_material_file(path: Path, suffix: str, settings: Settings | None = None) -> bool:
    """Validate content, archive structure and optional malware-scanner result."""

    settings = settings or get_settings()
    try:
        header = path.read_bytes()[:8]
        if suffix in {".txt", ".md", ".markdown"}:
            raw = path.read_bytes()
            valid = any(_decodes_to_text(raw, encoding) for encoding in ("utf-8-sig", "utf-8", "gb18030"))
        elif suffix == ".pdf":
            valid = header.startswith(b"%PDF-") and _safe_pdf(path)
        elif suffix == ".docx":
            valid = header.startswith(b"PK") and _safe_docx(path, settings)
        else:
            valid = False
        return valid and _external_scan(path, settings)
    except (OSError, subprocess.SubprocessError):
        logger.exception("material security validation failed for %s", path.name)
        return False


def _decodes_to_text(raw: bytes, encoding: str) -> bool:
    try:
        return bool(raw.decode(encoding).strip())
    except UnicodeDecodeError:
        return False


def cleanup_upload_paths(paths: list[Path], settings: Settings | None = None) -> None:
    """Best-effort cleanup that never masks the upload error being handled."""

    settings = settings or get_settings()
    for path in paths:
        if not is_path_in_upload_root(path, settings):
            logger.error("refused to clean upload path outside configured root: %s", path.name)
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.exception("failed to clean upload artifact %s", path.name)


def cleanup_material_storage(db: Session, settings: Settings | None = None) -> int:
    """Remove expired failed material records and abandoned upload artifacts."""

    settings = settings or get_settings()
    root = settings.upload_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=settings.material_retention_days)
    expired = list(
        db.scalars(
            select(Material).where(
                Material.updated_at < cutoff,
                Material.processing_status == "failed",
            )
        ).all()
    )
    removed = 0
    for material in expired:
        path = Path(material.storage_path)
        if is_path_in_upload_root(path, settings):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.exception("failed to remove expired material %s", material.id)
                continue
        db.delete(material)
        removed += 1

    temporary_cutoff = now.timestamp() - 24 * 60 * 60
    for pattern in ("*.part", "*.deleting"):
        for path in root.rglob(pattern):
            try:
                if path.stat().st_mtime < temporary_cutoff and is_path_in_upload_root(path, settings):
                    path.unlink(missing_ok=True)
            except OSError:
                logger.exception("failed to remove abandoned upload %s", path.name)
    if removed:
        db.commit()
    return removed
