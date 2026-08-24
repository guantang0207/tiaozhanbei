from __future__ import annotations

import ast
from importlib.util import resolve_name
from pathlib import Path


LEGACY_RUNTIME_PREFIXES = (
    "app.models",
    "app.services",
    "app.algorithms",
    "app.core",
    "app.main",
    "app.worker",
)

FORBIDDEN_IMPORT_PREFIXES = {
    "domain": (
        "fastapi",
        "sqlalchemy",
        "pydantic",
        "httpx",
        "app.application",
        "app.ports",
        "app.infrastructure",
        "app.api",
        "app.bootstrap",
        *LEGACY_RUNTIME_PREFIXES,
    ),
    "ports": (
        "fastapi",
        "sqlalchemy",
        "httpx",
        "app.application",
        "app.infrastructure",
        "app.api",
        "app.bootstrap",
        *LEGACY_RUNTIME_PREFIXES,
    ),
    "application": (
        "fastapi",
        "sqlalchemy",
        "httpx",
        "app.infrastructure",
        "app.api",
        "app.bootstrap",
        *LEGACY_RUNTIME_PREFIXES,
    ),
    "api": (
        "sqlalchemy",
        "app.infrastructure",
        "app.bootstrap",
    ),
}

def _matches_prefix(module: str, prefix: str) -> bool:
    return module == prefix or module.startswith(f"{prefix}.")


def _module_names(node: ast.Import | ast.ImportFrom, package: str) -> tuple[str, ...]:
    if isinstance(node, ast.Import):
        return tuple(alias.name for alias in node.names)

    module = node.module or ""
    if node.level:
        module = resolve_name(f"{'.' * node.level}{module}", package)
    names = [module] if module else []
    if module == "app":
        names.extend(f"app.{alias.name}" for alias in node.names if alias.name != "*")
    return tuple(names)


def find_dependency_violations(app_root: Path) -> list[str]:
    violations: list[str] = []
    for layer, forbidden_prefixes in FORBIDDEN_IMPORT_PREFIXES.items():
        layer_root = app_root / layer
        if not layer_root.exists():
            continue
        for path in sorted(layer_root.rglob("*.py")):
            relative = path.relative_to(app_root)
            package_parts = ("app", *relative.with_suffix("").parts[:-1])
            package = ".".join(package_parts)
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(relative))
            except SyntaxError as error:
                violations.append(f"{relative.as_posix()}:{error.lineno}: invalid syntax")
                continue
            for node in ast.walk(tree):
                if not isinstance(node, (ast.Import, ast.ImportFrom)):
                    continue
                for module in _module_names(node, package):
                    forbidden = next(
                        (
                            prefix
                            for prefix in forbidden_prefixes
                            if _matches_prefix(module, prefix)
                        ),
                        None,
                    )
                    if forbidden is not None:
                        violations.append(
                            f"{relative.as_posix()}:{node.lineno}: "
                            f"forbidden import {module} in {layer} layer"
                        )
    return sorted(set(violations))


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    violations = find_dependency_violations(root / "backend" / "app")
    if violations:
        print("Backend architecture violations:")
        for violation in violations:
            print(f"- {violation}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
