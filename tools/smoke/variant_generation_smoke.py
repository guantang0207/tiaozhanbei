"""Explicit real-HTTP smoke check for diagnosis-driven variant generation."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from http.cookiejar import Cookie, CookieJar
import json
import os
import secrets
import sys
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener


@dataclass(frozen=True)
class SmokeError(RuntimeError):
    category: str
    http_status: int | None = None
    business_code: int | None = None


class ApiClient:
    def __init__(self, base_url: str) -> None:
        parsed = urlsplit(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise SmokeError("invalid_base_url")
        self._base_url = base_url.rstrip("/")
        self._cookies = CookieJar()
        self._opener = build_opener(HTTPCookieProcessor(self._cookies))

    def _csrf_cookie(self) -> Cookie | None:
        preferred = next(
            (cookie for cookie in self._cookies if cookie.name == "zhixue_csrf"),
            None,
        )
        return preferred or next(
            (cookie for cookie in self._cookies if "csrf" in cookie.name.casefold()),
            None,
        )

    def request(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        timeout: float,
    ) -> Any:
        headers = {"Accept": "application/json"}
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        if method not in {"GET", "HEAD", "OPTIONS"}:
            csrf_cookie = self._csrf_cookie()
            if csrf_cookie is not None:
                headers["X-CSRF-Token"] = csrf_cookie.value

        request = Request(
            self._base_url + path,
            data=body,
            headers=headers,
            method=method,
        )
        try:
            with self._opener.open(request, timeout=timeout) as response:
                raw = response.read()
        except HTTPError as error:
            business_code = None
            try:
                payload_value = json.loads(error.read().decode("utf-8"))
                value = payload_value.get("code") if isinstance(payload_value, dict) else None
                business_code = value if type(value) is int else None
            except (UnicodeDecodeError, json.JSONDecodeError):
                pass
            raise SmokeError("http_error", error.code, business_code) from None
        except (TimeoutError, URLError):
            raise SmokeError("network_error") from None

        try:
            envelope = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise SmokeError("invalid_json") from None
        code = envelope.get("code") if isinstance(envelope, dict) else None
        if not isinstance(envelope, dict) or type(code) is not int or code != 0:
            raise SmokeError(
                "business_error",
                business_code=code if type(code) is int else None,
            )
        return envelope.get("data")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run an opt-in variant-generation smoke test against public HTTP APIs."
    )
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--password-env", required=True)
    parser.add_argument("--question-id", required=True)
    parser.add_argument("--timeout-seconds", required=True, type=float)
    return parser.parse_args()


def remaining(deadline: float) -> float:
    value = deadline - time.monotonic()
    if value <= 0:
        raise SmokeError("timeout")
    return value


def require_object(value: Any, category: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SmokeError(category)
    return value


def run(args: argparse.Namespace) -> dict[str, Any]:
    if not isinstance(args.timeout_seconds, (int, float)) or args.timeout_seconds <= 0:
        raise SmokeError("invalid_timeout")
    password = os.environ.get(args.password_env)
    if not password:
        raise SmokeError("password_env_missing")

    deadline = time.monotonic() + float(args.timeout_seconds)
    client = ApiClient(args.base_url)
    client.request(
        "POST",
        "/api/auth/login",
        payload={"email": args.email, "password": password},
        timeout=remaining(deadline),
    )

    question_path = quote(args.question_id, safe="")
    queued = require_object(
        client.request(
            "POST",
            f"/api/llm/variants/{question_path}",
            idempotency_key="variant-smoke-" + secrets.token_urlsafe(18),
            timeout=remaining(deadline),
        ),
        "invalid_job",
    )
    job_id = queued.get("id")
    if not isinstance(job_id, str) or not job_id:
        raise SmokeError("invalid_job")

    completed: dict[str, Any] | None = None
    while completed is None:
        job = require_object(
            client.request(
                "GET",
                f"/api/algorithm-jobs/{quote(job_id, safe='')}",
                timeout=remaining(deadline),
            ),
            "invalid_job",
        )
        status = job.get("status")
        if status == "completed":
            completed = job
        elif status == "failed":
            code = job.get("errorCode")
            raise SmokeError(
                "job_failed",
                business_code=code if type(code) is int else None,
            )
        elif status not in {"pending", "running"}:
            raise SmokeError("invalid_job_status")
        else:
            time.sleep(min(1.0, remaining(deadline)))

    variants = client.request(
        "GET",
        f"/api/questions/{question_path}/variants",
        timeout=remaining(deadline),
    )
    if not isinstance(variants, list) or not variants:
        raise SmokeError("no_variants")
    result = require_object(completed.get("result"), "invalid_job_result")
    provider = result.get("provider")
    generated_count = result.get("generatedCount")
    if (
        provider != "diagnosis_dashscope"
        or type(generated_count) is not int
        or generated_count < 1
    ):
        raise SmokeError("invalid_job_result")

    question_summaries = []
    for item in variants:
        if not isinstance(item, dict):
            raise SmokeError("invalid_variant")
        variant_id = item.get("id")
        question_type = item.get("type")
        knowledge_points = item.get("knowledgePoints")
        if (
            not isinstance(variant_id, str)
            or not variant_id.strip()
            or not isinstance(question_type, str)
            or not question_type.strip()
            or not isinstance(knowledge_points, list)
            or not knowledge_points
            or not all(
                isinstance(point, str) and bool(point.strip())
                for point in knowledge_points
            )
        ):
            raise SmokeError("invalid_variant")
        question_summaries.append(
            {
                "id": variant_id,
                "type": question_type,
                "knowledgePoints": knowledge_points,
            }
        )
    return {
        "ok": True,
        "provider": provider,
        "generatedCount": generated_count,
        "returnedCount": len(question_summaries),
        "questions": question_summaries,
    }


def main() -> int:
    try:
        summary = run(parse_args())
    except SmokeError as error:
        summary = {
            "ok": False,
            "category": error.category,
            "httpStatus": error.http_status,
            "businessCode": error.business_code,
        }
        print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
        return 1
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
