from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
CHECKER_PATH = ROOT / "tools" / "quality" / "check_backend_architecture.py"
SPEC = importlib.util.spec_from_file_location("check_backend_architecture", CHECKER_PATH)
assert SPEC is not None and SPEC.loader is not None
CHECKER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECKER)


def test_backend_dependency_direction_is_valid() -> None:
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "tools/quality/check_backend_architecture.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_domain_cannot_import_legacy_orm_models(tmp_path: Path) -> None:
    app_root = tmp_path / "app"
    domain_root = app_root / "domain"
    domain_root.mkdir(parents=True)
    (domain_root / "bad.py").write_text(
        "from app import models\n",
        encoding="utf-8",
    )

    assert CHECKER.find_dependency_violations(app_root) == [
        "domain/bad.py:1: forbidden import app.models in domain layer"
    ]


def test_api_files_no_longer_receive_legacy_architecture_waivers(tmp_path: Path) -> None:
    app_root = tmp_path / "app"
    api_root = app_root / "api"
    api_root.mkdir(parents=True)
    (api_root / "legacy.py").write_text(
        "from sqlalchemy import select\n",
        encoding="utf-8",
    )

    assert CHECKER.find_dependency_violations(app_root) == [
        "api/legacy.py:1: forbidden import sqlalchemy in api layer"
    ]
