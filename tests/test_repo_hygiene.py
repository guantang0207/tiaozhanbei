from __future__ import annotations

from pathlib import Path
import subprocess
import sys

from tools.quality import check_repo_hygiene


ROOT = Path(__file__).resolve().parents[1]


def test_tracked_repository_has_no_generated_or_root_clutter() -> None:
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "tools/quality/check_repo_hygiene.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_documented_commands_are_portable() -> None:
    testing = (ROOT / "docs" / "TESTING.md").read_text(encoding="utf-8")
    assert "C:/Users/" not in testing
    assert "C:\\Users\\" not in testing


def test_hygiene_rejects_obsolete_top_level_source_directories(
    monkeypatch,
    tmp_path: Path,
) -> None:
    obsolete_paths = (
        "backend_adapter/user_planner.py",
        "project/pipeline/full_pipeline.py",
        "planning_algo/planner.py",
        "kp_extract/main.py",
        "scripts/check_docs.py",
    )
    monkeypatch.setattr(check_repo_hygiene, "tracked_paths", lambda _: obsolete_paths)

    violations = check_repo_hygiene.find_hygiene_violations(tmp_path)

    assert violations == sorted(obsolete_paths)


def test_algorithm_packages_have_one_canonical_location() -> None:
    expected_packages = (
        ROOT / "packages" / "planning_algo",
        ROOT / "packages" / "kp_extract",
        ROOT / "packages" / "diagnosis_variant",
    )
    obsolete_roots = (
        ROOT / "planning_algo",
        ROOT / "kp_extract",
        ROOT / "project",
        ROOT / "backend_adapter",
    )

    assert all(path.is_dir() for path in expected_packages)
    assert all(not path.exists() for path in obsolete_roots)


def test_hygiene_rejects_generated_outputs_in_canonical_package(
    monkeypatch,
    tmp_path: Path,
) -> None:
    generated = ("packages/kp_extract/output/knowledge_graph.json",)
    monkeypatch.setattr(check_repo_hygiene, "tracked_paths", lambda _: generated)

    assert check_repo_hygiene.find_hygiene_violations(tmp_path) == list(generated)


def test_documentation_check_lives_with_quality_tools() -> None:
    assert (ROOT / "tools" / "quality" / "check_docs.py").is_file()
    assert not (ROOT / "scripts").exists()
