from __future__ import annotations

import argparse
import shutil
from pathlib import Path


GENERATED_ROOT_NAMES = (
    ".codex_tmp",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "test-results",
    "playwright-report",
)


def _is_link(path: Path) -> bool:
    is_junction = getattr(path, "is_junction", lambda: False)
    return path.is_symlink() or is_junction()


def discover_generated(root: Path) -> tuple[Path, ...]:
    root = root.resolve(strict=True)
    candidates: list[Path] = []
    for name in GENERATED_ROOT_NAMES:
        path = root / name
        if path.exists() or _is_link(path):
            candidates.append(path.absolute())
    generated_roots = tuple(candidates)

    def is_below_generated_root(path: Path) -> bool:
        absolute = path.absolute()
        return any(absolute.is_relative_to(parent) for parent in generated_roots)

    candidates.extend(
        path.absolute()
        for path in sorted(root.rglob("__pycache__"))
        if not is_below_generated_root(path)
    )
    candidates.extend(
        path.absolute()
        for path in sorted(root.rglob("*.pyc"))
        if not is_below_generated_root(path)
    )
    return tuple(dict.fromkeys(candidates))


def clean_generated(root: Path, *, apply: bool) -> tuple[Path, ...]:
    root = root.resolve(strict=True)
    generated = discover_generated(root)
    if not apply:
        return generated
    for path in generated:
        if not path.is_relative_to(root):
            raise ValueError(f"refusing to delete outside repository: {path}")
        if _is_link(path) or path.is_file():
            path.unlink(missing_ok=True)
        elif path.is_dir():
            shutil.rmtree(path)
    return generated


def main() -> int:
    parser = argparse.ArgumentParser(description="List or remove generated workspace artifacts")
    parser.add_argument("--apply", action="store_true", help="delete the listed artifacts")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    paths = clean_generated(root, apply=args.apply)
    action = "removed" if args.apply else "would remove"
    for path in paths:
        print(f"{action}: {path.relative_to(root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
