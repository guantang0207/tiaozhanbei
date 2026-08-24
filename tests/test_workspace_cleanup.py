from __future__ import annotations

from pathlib import Path

from tools.maintenance.clean_workspace import clean_generated


def test_clean_generated_is_dry_run_by_default_and_preserves_source(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    generated = [root / ".pytest_cache", root / "dist", root / "test-results"]
    for directory in generated:
        directory.mkdir()
        (directory / "artifact.txt").write_text("generated", encoding="utf-8")
    source = root / "src"
    source.mkdir()
    (source / "app.py").write_text("print('keep')", encoding="utf-8")

    discovered = clean_generated(root, apply=False)

    assert discovered == tuple(path.resolve() for path in generated)
    assert all(path.exists() for path in generated)
    assert (source / "app.py").exists()

    removed = clean_generated(root, apply=True)

    assert removed == discovered
    assert all(not path.exists() for path in generated)
    assert (source / "app.py").exists()


def test_clean_generated_does_not_follow_directory_symlinks(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    marker = outside / "keep.txt"
    marker.write_text("keep", encoding="utf-8")
    link = root / "dist"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        return

    removed = clean_generated(root, apply=True)

    assert removed == (link.absolute(),)
    assert not link.exists()
    assert marker.read_text(encoding="utf-8") == "keep"
