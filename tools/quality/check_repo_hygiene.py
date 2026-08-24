from __future__ import annotations

import subprocess
from pathlib import Path


FORBIDDEN_PREFIXES = (
    "backend/tests/uploads/",
    "packages/kp_extract/output/",
    "packages/kp_extract/test_data/output/",
)
FORBIDDEN_SUFFIXES = (".zip", ".db", ".sqlite", ".sqlite3", ".pyc")
ALLOWED_TOP_LEVEL_DIRECTORIES = {
    ".github",
    "backend",
    "docs",
    "e2e",
    "packages",
    "public",
    "src",
    "tests",
    "tools",
}
FORBIDDEN_ROOT_NAMES = {
    "interactive_test.py",
    "interactive_adjust_test.py",
    "interactive_coverage_test.py",
    "run_adjust_test.bat",
    "run_coverage_test.bat",
    "_gen_snapshot.py",
    "static_snapshot.html",
    "业务错误码交接文档.md",
    "前端去Mock改造交接文档.md",
    "后端接入审计与改造清单.md",
    "按钮功能接口对照表.md",
}


def tracked_paths(root: Path) -> tuple[str, ...]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    return tuple(
        raw_path.decode("utf-8")
        for raw_path in result.stdout.split(b"\0")
        if raw_path
    )


def find_hygiene_violations(root: Path) -> list[str]:
    violations: list[str] = []
    for path in tracked_paths(root):
        normalized = path.replace("\\", "/")
        if "/" in normalized:
            top_level = normalized.split("/", maxsplit=1)[0]
            if top_level not in ALLOWED_TOP_LEVEL_DIRECTORIES:
                violations.append(normalized)
        if normalized.startswith(FORBIDDEN_PREFIXES):
            violations.append(normalized)
        if normalized.casefold().endswith(FORBIDDEN_SUFFIXES):
            violations.append(normalized)
        if "/" not in normalized and normalized in FORBIDDEN_ROOT_NAMES:
            violations.append(normalized)
        if "/__pycache__/" in f"/{normalized}/":
            violations.append(normalized)
    return sorted(set(violations))


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    violations = find_hygiene_violations(root)
    if violations:
        print("Repository hygiene violations:")
        for violation in violations:
            print(f"- {violation}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
