# Architecture Foundation and Practice Slice Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立可自动约束的应用级目录和依赖边界，清理仓库根目录，并将练习业务迁移为第一个完整的模块化垂直切片，同时保持现有 API 行为兼容。

**Architecture:** 保留 `backend/` 与 `src/` 正式入口，后端新增 `domain`、`ports`、`application`、`infrastructure`、`api`、`bootstrap` 六个明确边界。现有练习题生成与答题流程先通过兼容适配层迁移，旧导入在所有调用方切换前保留薄转发，避免一次性破坏 1171 行路由与 1310 行算法流水线。

**Tech Stack:** Python 3.11、FastAPI、SQLAlchemy 2、Pydantic、pytest、React 19、Vitest、GitHub Actions。

## Global Constraints

- 保持现有 HTTP API 路径、请求字段、响应 envelope 和业务错误码兼容。
- 保持现有数据库数据和迁移路径，不删除或重建业务表。
- 生产代码不得静默回退到 mock、示例数据或 `null`。
- 领域层不得导入 FastAPI、SQLAlchemy、Pydantic、HTTP 客户端或具体算法包。
- 外部服务调用不得持有长数据库事务。
- 根目录只保留应用入口、包入口、工具入口、测试入口、文档入口和构建配置。
- 用户未跟踪的 `.codex_tmp/`、`PROJECT_MEMORY.md`、`outputs/`、`qa/` 不删除、不移动、不提交。
- 每项生产代码调整必须先有一个因目标能力缺失而失败的测试。

---

### Task 0: 修复测试基线隔离与题目顺序契约

**Files:**
- Modify: `backend/tests/conftest.py`
- Modify: `backend/app/models.py`
- Modify: `backend/app/algorithms/pipeline.py`
- Modify: `backend/app/api.py`
- Modify: `backend/tests/test_api.py`
- Modify: `backend/tests/test_document_pipeline.py`
- Create: `backend/alembic/versions/006_question_position.py`

**Interfaces:**
- Consumes: pytest process identity、CI 的 worker 配置语义和算法输出顺序。
- Produces: 每进程独立的临时 SQLite/上传目录、测试环境中可用的健康检查，以及持久化的 `Question.position` 顺序契约。

- [x] **Step 1: 使用当前失败用例验证 worker 基线 RED**

Run: `cd backend; python -m pytest tests/test_api.py::test_complete_frontend_flow tests/test_reliability_and_safety.py::test_health_requires_schema_migration_005 -v`

Expected: health 返回 `503`，因为本地测试没有像 CI 一样设置 `REQUIRE_WORKER_HEARTBEAT=false`。

- [x] **Step 2: 统一测试配置并验证 GREEN**

在导入应用前设置 `REQUIRE_WORKER_HEARTBEAT=false`。SQLite 路径使用当前进程 ID，上传目录使用同名进程目录，并在进程退出时清理，从而避免并发 pytest 互删共享 `test.db`。

- [x] **Step 3: 写入题目顺序失败测试**

在规划持久化测试中断言算法返回的三道题分别持久化为 `position == [0, 1, 2]`，API 测试使用显式反序 UUID 和相同时间戳，断言响应仍按 position 返回。

- [x] **Step 4: 运行并验证 RED**

Run: `cd backend; python -m pytest tests/test_daily_practice.py -k question_position tests/test_api.py -k orders_questions_by_position -v`

Expected: FAIL，因为 Question 尚无 position 字段。

- [x] **Step 5: 添加迁移、模型字段和写入/读取顺序**

迁移 006 新增非空整数 `questions.position`，默认值为 0，并添加 `(task_id, position)` 索引。规划结果按算法输出顺序写入 position；变式题继承父题 position；任务题目接口按 `position, created_at, id` 排序。

- [x] **Step 6: 串行验证完整后端基线**

Run: `cd backend; python -m pytest -q -W error`

Expected: 全部测试通过；测试结束后不留下 `backend/tests/test-*.db` 或 `backend/tests/uploads-*`。

- [x] **Step 7: Commit**

```powershell
git add backend docs/superpowers/plans/2026-08-16-architecture-foundation-and-practice-slice.md
git commit -m "fix: stabilize backend test baseline"
```

---

### Task 1: 仓库卫生规则与根目录清理

**Files:**
- Create: `tools/quality/check_repo_hygiene.py`
- Create: `tests/test_repo_hygiene.py`
- Modify: `.gitignore`
- Move: `interactive_test.py` -> `tools/manual/planning/interactive_test.py`
- Move: `interactive_adjust_test.py` -> `tools/manual/planning/interactive_adjust_test.py`
- Move: `interactive_coverage_test.py` -> `tools/manual/planning/interactive_coverage_test.py`
- Move: `run_adjust_test.bat` -> `tools/manual/planning/run_adjust_test.bat`
- Move: `run_coverage_test.bat` -> `tools/manual/planning/run_coverage_test.bat`
- Move: `_gen_snapshot.py` -> `tools/manual/snapshot/generate_snapshot.py`
- Move: `static_snapshot.html` -> `tools/manual/snapshot/static_snapshot.html`
- Move: `业务错误码交接文档.md` -> `docs/handoff/业务错误码交接文档.md`
- Move: `前端去Mock改造交接文档.md` -> `docs/handoff/前端去Mock改造交接文档.md`
- Move: `后端接入审计与改造清单.md` -> `docs/handoff/后端接入审计与改造清单.md`
- Move: `按钮功能接口对照表.md` -> `docs/handoff/按钮功能接口对照表.md`
- Delete: `练习规划.zip` after confirming its source files exist in `planning_algo/`
- Delete: tracked generated files under `kp_extract/output/` and `kp_extract/test_data/output/`; retain intentional source fixtures under `kp_extract/test_data/input/`

**Interfaces:**
- Consumes: `git ls-files` output and repository-relative paths.
- Produces: `python tools/quality/check_repo_hygiene.py` with exit code `0` only when no forbidden tracked artifact exists.

- [x] **Step 1: Write the failing hygiene test**

```python
# tests/test_repo_hygiene.py
from pathlib import Path

from tools.quality.check_repo_hygiene import find_hygiene_violations


def test_tracked_repository_has_no_generated_or_root_clutter() -> None:
    root = Path(__file__).resolve().parents[1]
    assert find_hygiene_violations(root) == []
```

- [x] **Step 2: Run the test and verify RED**

Run: `python -m pytest tests/test_repo_hygiene.py -v`

Expected: FAIL listing the tracked zip, generated knowledge extraction output, root manual scripts and root handoff documents.

- [x] **Step 3: Implement the hygiene checker**

```python
# tools/quality/check_repo_hygiene.py
from __future__ import annotations

import subprocess
from pathlib import Path

FORBIDDEN_PREFIXES = (
    "backend/tests/uploads/",
    "kp_extract/output/",
    "kp_extract/test_data/output/",
)
FORBIDDEN_ROOT_SUFFIXES = (".zip", ".db", ".sqlite", ".sqlite3")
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
    return tuple(path.decode("utf-8") for path in result.stdout.split(b"\0") if path)


def find_hygiene_violations(root: Path) -> list[str]:
    violations: list[str] = []
    for path in tracked_paths(root):
        if path.startswith(FORBIDDEN_PREFIXES):
            violations.append(path)
        if "/" not in path and (path in FORBIDDEN_ROOT_NAMES or path.endswith(FORBIDDEN_ROOT_SUFFIXES)):
            violations.append(path)
    return sorted(set(violations))


if __name__ == "__main__":
    found = find_hygiene_violations(Path(__file__).resolve().parents[2])
    for item in found:
        print(item)
    raise SystemExit(bool(found))
```

- [x] **Step 4: Move documentation and manual tools, remove reproducible artifacts, and extend ignores**

Add these exact rules to `.gitignore`:

```gitignore
# Python caches and local test/runtime state
__pycache__/
.pytest_cache/
.ruff_cache/
*.py[cod]
*.db
*.sqlite
*.sqlite3
backend/uploads/
backend/tests/uploads/

# Local algorithm and QA outputs
kp_extract/output/
kp_extract/test_data/output/
outputs/
qa/
.codex_tmp/
```

Use `git mv` for tracked source/doc files and `git rm` only for reproducible generated files and the verified redundant archive.

- [x] **Step 5: Verify GREEN and imports in moved manual scripts**

Run:

```powershell
python -m pytest tests/test_repo_hygiene.py -v
python tools/quality/check_repo_hygiene.py
python -m compileall -q tools/manual tools/quality
```

Expected: all commands exit `0`.

- [x] **Step 6: Commit**

```powershell
git add .gitignore tools tests/test_repo_hygiene.py docs/handoff
git add -u
git commit -m "chore: enforce clean repository layout"
```

---

### Task 2: 自动执行依赖方向规则

**Files:**
- Create: `tools/quality/check_backend_architecture.py`
- Create: `backend/tests/test_architecture_boundaries.py`
- Create: `backend/app/domain/__init__.py`
- Create: `backend/app/ports/__init__.py`
- Create: `backend/app/application/__init__.py`
- Create: `backend/app/infrastructure/__init__.py`
- Create: `backend/app/api/__init__.py`
- Create: `backend/app/bootstrap/__init__.py`
- Modify: `.github/workflows/ci.yml`

**Interfaces:**
- Consumes: Python AST for modules below `backend/app`.
- Produces: `find_dependency_violations(app_root: Path) -> list[str]` and a CI command that blocks forbidden imports.

- [x] **Step 1: Write failing architecture tests**

```python
# backend/tests/test_architecture_boundaries.py
from pathlib import Path

from tools.quality.check_backend_architecture import find_dependency_violations


def test_backend_dependency_direction_is_valid() -> None:
    app_root = Path(__file__).resolve().parents[1] / "app"
    assert find_dependency_violations(app_root) == []
```

- [x] **Step 2: Run and verify RED**

Run: `python -m pytest backend/tests/test_architecture_boundaries.py -v`

Expected: FAIL because the checker module and boundary packages do not yet exist.

- [x] **Step 3: Implement AST dependency checker**

The checker must enforce this exact matrix:

```python
FORBIDDEN_IMPORT_PREFIXES = {
    "domain": ("fastapi", "sqlalchemy", "pydantic", "httpx", "app.infrastructure", "app.api", "app.bootstrap"),
    "ports": ("fastapi", "sqlalchemy", "httpx", "app.infrastructure", "app.api", "app.bootstrap"),
    "application": ("fastapi", "sqlalchemy", "httpx", "app.infrastructure", "app.api", "app.bootstrap"),
    "api": ("sqlalchemy", "app.infrastructure"),
}
```

`find_dependency_violations` parses every `*.py`, resolves both `import` and `from ... import ...`, and returns `path:line: forbidden import` strings in sorted order. Empty `__init__.py` files establish the packages without compatibility re-exports.

- [x] **Step 4: Run and verify GREEN**

Run:

```powershell
python -m pytest backend/tests/test_architecture_boundaries.py -v
python tools/quality/check_backend_architecture.py
```

Expected: both commands exit `0`; legacy files are outside the new boundary packages and therefore are not falsely rejected during migration.

- [x] **Step 5: Add CI gates**

Add root setup and commands to CI:

```yaml
- name: Repository hygiene
  run: python tools/quality/check_repo_hygiene.py
- name: Backend architecture boundaries
  run: python tools/quality/check_backend_architecture.py
- name: Planning algorithm tests
  run: python -m unittest tests.test_planner tests.test_algorithms tests.test_optimized_modules tests.test_backend_contract -v
```

- [x] **Step 6: Commit**

```powershell
git add tools/quality backend/app backend/tests/test_architecture_boundaries.py .github/workflows/ci.yml
git commit -m "test: enforce backend architecture boundaries"
```

---

### Task 3: 建立领域对象与算法端口

**Files:**
- Create: `backend/app/domain/practice/__init__.py`
- Create: `backend/app/domain/practice/entities.py`
- Create: `backend/app/domain/practice/errors.py`
- Create: `backend/app/ports/practice.py`
- Create: `backend/tests/domain/practice/test_entities.py`
- Create: `backend/tests/ports/test_practice_ports.py`

**Interfaces:**
- Consumes: primitive question, evidence and planning values.
- Produces: framework-independent `PracticeQuestion`, `PracticeSet`, `QuestionGenerator`, and `LearningPlanner` contracts.

- [x] **Step 1: Write failing domain tests**

```python
from datetime import date

import pytest

from app.domain.practice.entities import PracticeQuestion, PracticeSet, QuestionKind
from app.domain.practice.errors import InvalidPracticeSet


def test_practice_set_requires_two_choices_and_one_fill() -> None:
    questions = (
        PracticeQuestion("q1", QuestionKind.CHOICE, "A?", ("A", "B", "C", "D"), "A", "h", "e"),
        PracticeQuestion("q2", QuestionKind.CHOICE, "B?", ("A", "B", "C", "D"), "B", "h", "e"),
        PracticeQuestion("q3", QuestionKind.FILL, "C?", (), "C", "h", "e"),
    )
    result = PracticeSet.create("kp-1", date(2026, 8, 16), 1, questions)
    assert result.questions == questions


def test_practice_set_rejects_wrong_question_mix() -> None:
    question = PracticeQuestion("q1", QuestionKind.FILL, "A?", (), "A", "h", "e")
    with pytest.raises(InvalidPracticeSet):
        PracticeSet.create("kp-1", date(2026, 8, 16), 1, (question, question, question))
```

- [x] **Step 2: Run and verify RED**

Run: `cd backend; python -m pytest tests/domain/practice/test_entities.py -v`

Expected: FAIL because `app.domain.practice` is missing.

- [x] **Step 3: Implement immutable domain entities**

Implement `QuestionKind` as a string enum and both entities as frozen dataclasses. `PracticeSet.create` validates exactly three questions, exactly two choices, exactly one fill, non-empty text/hint/explanation, four unique choice options, and `round >= 1`. It raises `InvalidPracticeSet(code="PRACTICE_SET_INVALID", message=...)`.

- [x] **Step 4: Write failing port shape test**

```python
from typing import get_type_hints

from app.ports.practice import LearningPlanner, QuestionGenerator


def test_practice_ports_expose_stable_operations() -> None:
    assert "generate" in QuestionGenerator.__dict__
    assert "build_plan" in LearningPlanner.__dict__
    assert get_type_hints(QuestionGenerator.generate)["return"].__name__ == "PracticeSet"
```

- [x] **Step 5: Implement ports and verify GREEN**

Define runtime-checkable protocols:

```python
@runtime_checkable
class QuestionGenerator(Protocol):
    def generate(self, request: QuestionGenerationRequest) -> PracticeSet: ...


@runtime_checkable
class LearningPlanner(Protocol):
    def build_plan(self, request: PlanningRequest) -> PracticePlan: ...
```

Request and result types must be domain dataclasses and may not reference Pydantic or ORM models.

Run:

```powershell
cd backend
python -m pytest tests/domain/practice tests/ports/test_practice_ports.py -v
python ../tools/quality/check_backend_architecture.py
```

- [x] **Step 6: Commit**

```powershell
git add backend/app/domain backend/app/ports backend/tests/domain backend/tests/ports
git commit -m "feat: define practice domain and algorithm ports"
```

---

### Task 4: 用适配器封装现有 Spark 生成器

**Files:**
- Create: `backend/app/infrastructure/algorithms/__init__.py`
- Create: `backend/app/infrastructure/algorithms/spark_question_generator.py`
- Create: `backend/tests/infrastructure/test_spark_question_generator_adapter.py`
- Modify: `backend/app/algorithms/defaults.py`

**Interfaces:**
- Consumes: `QuestionGenerationRequest` from `app.ports.practice` and existing `SparkQuestionGenerator`.
- Produces: `SparkQuestionGeneratorAdapter.generate(request) -> PracticeSet`.

- [x] **Step 1: Write the failing adapter contract test**

Use a deterministic fake Spark transport that returns the current valid three-question JSON. Assert the adapter returns a domain `PracticeSet` and preserves knowledge point, planned date, round, stems, answers, hints and explanations. Add a second test asserting malformed legacy output raises `InvalidPracticeSet` and never returns `None`.

- [x] **Step 2: Run and verify RED**

Run: `cd backend; python -m pytest tests/infrastructure/test_spark_question_generator_adapter.py -v`

Expected: FAIL because the adapter does not exist.

- [x] **Step 3: Implement the minimal adapter**

The adapter owns all translation between legacy Pydantic contracts and domain dataclasses. It accepts the existing generator in its constructor and contains no settings lookup or global registry access:

```python
class SparkQuestionGeneratorAdapter(QuestionGenerator):
    def __init__(self, generator: SparkQuestionGenerator) -> None:
        self._generator = generator

    def generate(self, request: QuestionGenerationRequest) -> PracticeSet:
        legacy = self._generator.generate(...)
        questions = tuple(_to_domain_question(item) for item in legacy.questions)
        return PracticeSet.create(request.knowledge_point_id, request.planned_for, request.round, questions)
```

- [x] **Step 4: Keep the legacy default as a thin compatibility wrapper**

Change `EvidencePracticePlanner` construction so new composition code can inject a `QuestionGenerator`; do not remove its old constructor until backend API and worker callers have migrated.

- [x] **Step 5: Verify GREEN and regression suite**

Run:

```powershell
cd backend
python -m pytest tests/infrastructure/test_spark_question_generator_adapter.py tests/test_spark_questions.py tests/test_document_pipeline.py -v
python ../tools/quality/check_backend_architecture.py
```

- [x] **Step 6: Commit**

```powershell
git add backend/app/infrastructure backend/app/algorithms/defaults.py backend/tests/infrastructure
git commit -m "refactor: adapt Spark generator behind practice port"
```

---

### Task 5: 建立练习应用服务和事务边界

**Files:**
- Create: `backend/app/application/practice/__init__.py`
- Create: `backend/app/application/practice/dto.py`
- Create: `backend/app/application/practice/services.py`
- Create: `backend/app/ports/repositories.py`
- Create: `backend/app/infrastructure/persistence/__init__.py`
- Create: `backend/app/infrastructure/persistence/sqlalchemy_practice_repository.py`
- Create: `backend/tests/application/practice/test_submit_answer.py`
- Create: `backend/tests/application/practice/test_get_hint.py`
- Create: `backend/tests/infrastructure/test_practice_repository.py`
- Modify: `backend/app/services.py`

**Interfaces:**
- Consumes: `SubmitAnswerCommand`, `GetHintQuery`, `PracticeRepository`, and `UnitOfWork`.
- Produces: `PracticeApplicationService.submit_answer` and `PracticeApplicationService.get_hint`.

- [x] **Step 1: Write failing submit-answer use-case tests**

Test real application behavior with in-memory repository implementations:

- viewing an answer always records incorrect and resets proficiency to zero;
- correct without hint increments proficiency once;
- correct with hint does not increment proficiency;
- repeated request with the same idempotency key returns the existing result;
- repository `commit` occurs once on success and never on validation failure.

The production change that makes these tests pass is moving orchestration from route/service helpers into `PracticeApplicationService`.

- [x] **Step 2: Run and verify RED**

Run: `cd backend; python -m pytest tests/application/practice/test_submit_answer.py -v`

Expected: FAIL because the application service and repository ports do not exist.

- [x] **Step 3: Define repository and unit-of-work ports**

```python
class PracticeRepository(Protocol):
    def get_question_for_user(self, question_id: str, user_id: str) -> QuestionState | None: ...
    def get_submission_by_key(self, user_id: str, key: str) -> SubmissionResult | None: ...
    def save_submission(self, submission: SubmissionDraft) -> SubmissionResult: ...
    def update_proficiency(self, point_id: str, user_id: str, value: int) -> None: ...


class UnitOfWork(Protocol):
    practice: PracticeRepository
    def commit(self) -> None: ...
    def rollback(self) -> None: ...
```

- [x] **Step 4: Implement application service**

The service accepts ports in its constructor, owns authorization and business sequencing, raises domain/application exceptions, and contains no FastAPI or SQLAlchemy imports. `get_hint` returns a non-empty hint or raises a stable not-found/invalid-state exception.

- [x] **Step 5: Add SQLAlchemy adapters and compatibility forwarding**

Implement ORM access in `sqlalchemy_practice_repository.py`. Existing public helpers in `backend/app/services.py` call the new pure functions or remain serialization-only; they must no longer own write transactions after API migration.

- [x] **Step 6: Verify GREEN and repository integration**

Run:

```powershell
cd backend
python -m pytest tests/application/practice tests/infrastructure/test_practice_repository.py -v
python -m pytest tests/test_daily_practice.py tests/test_api.py -v
python ../tools/quality/check_backend_architecture.py
```

- [x] **Step 7: Commit**

```powershell
git add backend/app/application backend/app/ports backend/app/infrastructure backend/app/services.py backend/tests/application backend/tests/infrastructure
git commit -m "refactor: move practice use cases into application layer"
```

---

### Task 6: 拆分练习 API 并建立应用工厂

**Files:**
- Create: `backend/app/api/dependencies.py`
- Create: `backend/app/api/errors.py`
- Create: `backend/app/api/routers/__init__.py`
- Create: `backend/app/api/routers/practice.py`
- Create: `backend/app/bootstrap/container.py`
- Create: `backend/app/bootstrap/factory.py`
- Create: `backend/tests/api/test_practice_routes.py`
- Create: `backend/tests/bootstrap/test_factory.py`
- Modify: `backend/app/api.py`
- Modify: `backend/app/main.py`
- Modify: `backend/app/worker.py`

**Interfaces:**
- Consumes: `PracticeApplicationService` and settings.
- Produces: `create_app(settings: Settings | None = None) -> FastAPI`, `get_practice_service(request)`, and the unchanged practice HTTP endpoints.

- [x] **Step 1: Write failing API compatibility tests**

Copy the existing practice endpoint expectations into focused tests and assert exact status, envelope, error code and idempotency behavior. Override `get_practice_service` with a deterministic service substitute; assert the route only translates HTTP data and invokes one application method.

- [x] **Step 2: Run and verify RED**

Run: `cd backend; python -m pytest tests/api/test_practice_routes.py tests/bootstrap/test_factory.py -v`

Expected: FAIL because router, dependency and factory modules are missing.

- [x] **Step 3: Implement central exception mapping**

`api/errors.py` maps known domain/application exceptions to the existing `ApiError` fields. Unknown exceptions remain handled by the existing global 500 handler. Routes do not catch broad `Exception`.

- [x] **Step 4: Implement practice router**

Move only practice-related endpoints out of the 1171-line legacy `api.py`. Preserve decorators, paths, schemas and response models. The legacy module includes the new router, while non-practice routes remain untouched during this task.

- [x] **Step 5: Implement container and application factory**

`container.py` constructs concrete repositories, Spark adapter and application services. `factory.py` creates FastAPI, installs middleware/handlers, includes routers and owns lifespan startup/cleanup. `main.py` becomes:

```python
from app.bootstrap.factory import create_app

app = create_app()
```

The worker imports the same container factory and application services; it must not configure an independent algorithm registry.

- [x] **Step 6: Verify GREEN and full backend regression**

Run:

```powershell
cd backend
python -m pytest tests/api/test_practice_routes.py tests/bootstrap/test_factory.py -v
python -m pytest -q -W error
python ../tools/quality/check_backend_architecture.py
```

- [x] **Step 7: Commit**

```powershell
git add backend/app/api backend/app/bootstrap backend/app/api.py backend/app/main.py backend/app/worker.py backend/tests/api backend/tests/bootstrap
git commit -m "refactor: route practice through application factory"
```

---

### Task 7: 前端共享请求层和练习 feature 目录

**Files:**
- Create: `src/app/App.jsx`
- Create: `src/app/router.jsx`
- Create: `src/shared/api/client.js`
- Create: `src/shared/api/errors.js`
- Create: `src/shared/api/client.test.js`
- Create: `src/features/practice/api.js`
- Move: `src/pages/PracticePage.jsx` -> `src/features/practice/PracticePage.jsx`
- Move: `src/pages/PracticePage.css` -> `src/features/practice/PracticePage.css`
- Move: `src/pages/PracticePage.test.jsx` -> `src/features/practice/PracticePage.test.jsx`
- Modify: `src/api/index.js`
- Modify: `src/App.jsx`
- Modify: `src/main.jsx`

**Interfaces:**
- Consumes: existing backend response envelope.
- Produces: `request(path, options)`, structured `ApiError`, and practice-specific API functions.

- [x] **Step 1: Write failing request-layer tests**

```javascript
import { describe, expect, it, vi } from 'vitest'
import { request } from './client'
import { ApiError } from './errors'

describe('request', () => {
  it('returns payload data for a successful envelope', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: true, data: { id: '1' } }), { status: 200 })))
    await expect(request('/courses')).resolves.toEqual({ id: '1' })
  })

  it('throws ApiError and never returns null for a failed envelope', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: false, error: { code: 'COURSE_NOT_FOUND', message: '课程不存在' } }), { status: 404 })))
    await expect(request('/courses/missing')).rejects.toEqual(expect.objectContaining({ name: 'ApiError', code: 'COURSE_NOT_FOUND', status: 404 }))
  })
})
```

- [x] **Step 2: Run and verify RED**

Run: `npm test -- src/shared/api/client.test.js`

Expected: FAIL because shared request modules do not exist.

- [x] **Step 3: Implement shared request layer**

`ApiError` contains `code`, `message`, `status`, `requestId`, and `details`. `request` handles network failures, invalid JSON, non-2xx responses and `ok: false`; every failure throws and no branch returns `null`.

- [x] **Step 4: Write failing practice feature import test**

Update the moved `PracticePage.test.jsx` imports first and confirm it fails because the feature module is absent. The production change is moving the page and replacing direct generic API imports with `features/practice/api.js`.

- [x] **Step 5: Move the practice feature and add compatibility exports**

`src/api/index.js` temporarily re-exports shared and feature APIs for unmigrated pages. `src/App.jsx` temporarily re-exports `src/app/App.jsx`. No duplicate component implementation remains.

- [x] **Step 6: Verify GREEN and frontend regression**

Run:

```powershell
npm test
npm run lint
npm run build
```

- [x] **Step 7: Commit**

```powershell
git add src
git commit -m "refactor: organize frontend request and practice features"
```

---

### Task 8: 完整验证与交接文档同步

**Files:**
- Modify: `README.md`
- Modify: `docs/README.md`
- Modify: `docs/TESTING.md`
- Modify: `docs/handoff/后端接入审计与改造清单.md`
- Modify: `docs/handoff/前端去Mock改造交接文档.md`
- Create: `docs/ARCHITECTURE.md`

**Interfaces:**
- Consumes: implemented directory tree, commands and compatibility guarantees.
- Produces: current-state documentation with no completed issue left in an open-problem list.

- [x] **Step 1: Add a documentation consistency test**

Extend `tests/test_repo_hygiene.py` to assert:

```python
def test_documented_commands_are_portable() -> None:
    testing = (ROOT / "docs" / "TESTING.md").read_text(encoding="utf-8")
    assert "C:/Users/" not in testing
    assert "C:\\Users\\" not in testing
```

- [x] **Step 2: Run and verify RED**

Run: `python -m pytest tests/test_repo_hygiene.py -v`

Expected: FAIL because `docs/TESTING.md` currently contains another machine's absolute Python path.

- [x] **Step 3: Update architecture and operational documentation**

Document exact current commands, directory responsibilities, dependency diagram, application/worker entry points and algorithm provider configuration. Remove resolved entries from the audit checklist rather than marking them as still pending. Record remaining phases C through E as explicit future migration items.

- [x] **Step 4: Run complete verification**

Run:

```powershell
python tools/quality/check_repo_hygiene.py
python tools/quality/check_backend_architecture.py
python -m pytest tests/test_repo_hygiene.py -v
python -m unittest tests.test_planner tests.test_algorithms tests.test_optimized_modules tests.test_backend_contract -v
Set-Location backend
python -m pytest -q -W error
ruff check app tests
Set-Location ..
npm test
npm run lint
npm run build
git diff --check
git status --short
```

Expected: every command exits `0`; final status contains only explicitly preserved user-owned untracked paths.

- [x] **Step 5: Commit**

```powershell
git add README.md docs tests/test_repo_hygiene.py
git commit -m "docs: align architecture and handoff documentation"
```

---

## Follow-up Plans

This plan deliberately produces one fully migrated and testable vertical slice. After it passes, create separate implementation plans in this order:

1. `planning_algo` production adapter and planning application service.
2. `kp_extract` production adapter and course-material application service.
3. Online diagnosis and variant generation extraction from `project/`.
4. Remaining frontend features and deletion of all expired compatibility shims.

Each follow-up plan must use the same ports, factory, dependency checker, repository hygiene gate and API compatibility rules established here.
