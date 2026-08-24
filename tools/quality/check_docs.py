from __future__ import annotations

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
HANDOFF = ROOT / "docs" / "handoff"
ERROR_CODES = HANDOFF / "业务错误码交接文档.md"
AUDIT = HANDOFF / "后端接入审计与改造清单.md"


def main() -> None:
    error_text = ERROR_CODES.read_text(encoding="utf-8")
    failure_codes = re.findall(r"^\|\s*(\d{4})\s*\|", error_text, flags=re.MULTILINE)
    if len(failure_codes) != 84 or len(set(failure_codes)) != 84:
        raise SystemExit(
            f"业务错误码必须保持 84 个且不重复，当前 {len(failure_codes)} 个/"
            f"{len(set(failure_codes))} 个唯一值"
        )
    if "| 0 |" not in error_text:
        raise SystemExit("业务错误码文档缺少统一成功码 0")

    audit_text = AUDIT.read_text(encoding="utf-8")
    remaining = re.findall(r"^\|\s*(P[012]-\d+)", audit_text, flags=re.MULTILINE)
    if remaining:
        raise SystemExit(f"审计清单仍包含未清理问题行: {', '.join(remaining)}")
    print("documentation contracts passed")


if __name__ == "__main__":
    main()
