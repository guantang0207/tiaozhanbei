from __future__ import annotations

import argparse
import json
from typing import Any

import pytest

from tools.smoke import variant_generation_smoke as smoke


class _Response:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body


class _FalseCodeOpener:
    def open(self, _request: object, *, timeout: float) -> _Response:
        assert timeout > 0
        return _Response({"code": False, "data": {}})


class _ScriptedClient:
    variants: list[dict[str, Any]] = []

    def __init__(self, _base_url: str) -> None:
        self._job_reads = 0

    def request(self, method: str, path: str, **_kwargs: object) -> Any:
        if path == "/api/auth/login":
            assert method == "POST"
            return {"id": "user-safe"}
        if path.startswith("/api/llm/variants/"):
            return {"id": "job-safe"}
        if path.startswith("/api/algorithm-jobs/"):
            self._job_reads += 1
            return {
                "id": "job-safe",
                "status": "completed",
                "result": {
                    "provider": "diagnosis_dashscope",
                    "generatedCount": 1,
                },
            }
        if path.startswith("/api/questions/"):
            return self.variants
        raise AssertionError(f"unexpected offline request: {method} {path}")


def _args() -> argparse.Namespace:
    return argparse.Namespace(
        base_url="https://smoke.invalid",
        email="offline@example.invalid",
        password_env="TASK9_REVIEW_PASSWORD",
        question_id="question-safe",
        timeout_seconds=5.0,
    )


def _run_main(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    variants: list[dict[str, Any]],
) -> tuple[int, dict[str, Any]]:
    monkeypatch.setenv("TASK9_REVIEW_PASSWORD", "not-printed-test-password")
    monkeypatch.setattr(smoke, "parse_args", _args)
    monkeypatch.setattr(_ScriptedClient, "variants", variants)
    monkeypatch.setattr(smoke, "ApiClient", _ScriptedClient)
    exit_code = smoke.main()
    output = json.loads(capsys.readouterr().out)
    assert "not-printed-test-password" not in json.dumps(output)
    return exit_code, output


def test_false_success_code_is_rejected_and_main_exits_one(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    real_client = smoke.ApiClient("https://smoke.invalid")
    real_client._opener = _FalseCodeOpener()
    monkeypatch.setenv("TASK9_REVIEW_PASSWORD", "not-printed-test-password")
    monkeypatch.setattr(smoke, "parse_args", _args)
    monkeypatch.setattr(smoke, "ApiClient", lambda _base_url: real_client)

    exit_code = smoke.main()

    output = json.loads(capsys.readouterr().out)
    assert exit_code == 1
    assert output == {
        "businessCode": None,
        "category": "business_error",
        "httpStatus": None,
        "ok": False,
    }


@pytest.mark.parametrize(
    "variants",
    [
        [],
        [{"id": "variant-1", "type": "choice", "knowledgePoints": []}],
        [{"id": "variant-1", "type": "choice", "knowledgePoints": [""]}],
        [{"id": "variant-1", "type": "choice", "knowledgePoints": ["   "]}],
        [{"type": "choice", "knowledgePoints": ["树的遍历"]}],
        [{"id": "", "type": "choice", "knowledgePoints": ["树的遍历"]}],
        [{"id": "   ", "type": "choice", "knowledgePoints": ["树的遍历"]}],
        [{"id": "variant-1", "knowledgePoints": ["树的遍历"]}],
        [{"id": "variant-1", "type": "", "knowledgePoints": ["树的遍历"]}],
        [{"id": "variant-1", "type": "   ", "knowledgePoints": ["树的遍历"]}],
    ],
)
def test_invalid_variant_summary_is_rejected_and_main_exits_one(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    variants: list[dict[str, Any]],
) -> None:
    exit_code, output = _run_main(monkeypatch, capsys, variants)

    assert exit_code == 1
    assert output["ok"] is False
    assert output["category"] in {"no_variants", "invalid_variant"}


def test_valid_variant_summary_succeeds_without_rewriting_visible_values(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    variants = [
        {
            "id": "variant-1",
            "type": "choice",
            "knowledgePoints": ["  树的遍历  "],
            "question": "must not be printed",
        }
    ]

    exit_code, output = _run_main(monkeypatch, capsys, variants)

    assert exit_code == 0
    assert output == {
        "generatedCount": 1,
        "ok": True,
        "provider": "diagnosis_dashscope",
        "questions": [
            {
                "id": "variant-1",
                "knowledgePoints": ["  树的遍历  "],
                "type": "choice",
            }
        ],
        "returnedCount": 1,
    }
    assert "must not be printed" not in json.dumps(output, ensure_ascii=False)
