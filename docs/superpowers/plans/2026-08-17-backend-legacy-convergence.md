# Backend Legacy Convergence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Migrate all 29 routes out of `backend/app/api/legacy.py`, preserve external behavior, and remove the architecture waiver.

**Architecture:** Each business slice receives an API router and application service; database work is hidden behind focused route contexts/repositories. Public and authenticated router dependencies remain explicit, and `bootstrap.factory` is the only registration point.

**Tech Stack:** Python 3.12, FastAPI, Pydantic, SQLAlchemy 2, Alembic, pytest.

## Global Constraints

- Preserve all HTTP paths, methods, status codes, response models, response envelopes, error codes, headers, and authorization behavior.
- Keep database transactions, idempotency reservations, job uniqueness, upload cleanup, and row-lock ordering unchanged.
- Write characterization and structure tests before moving each slice.
- Do not leave forwarding routes or a renamed legacy god-module.

---

### Task 1: Freeze the route inventory and removal contract

**Files:**
- Create: `backend/tests/api/test_route_inventory.py`
- Modify: `backend/tests/test_architecture_boundaries.py`

**Interfaces:**
- Produces: an exact set of `(method, path)` pairs from the FastAPI application and a failing assertion that `app/api/legacy.py` must eventually be absent.

- [ ] Add an inventory test containing all current `/api` routes from health/auth through `/llm/plan/{course_id}`; assert there are no duplicate method/path pairs.
- [ ] Add a separate structure test requiring `legacy.py` absence and no architecture waiver.
- [ ] Run the inventory test and confirm it passes, then run the structure test and confirm it fails only because the legacy file/waiver exists.
- [ ] Commit with `test: freeze backend route inventory`.

### Task 2: Extract health and authentication

**Files:**
- Create: `backend/app/api/routers/health.py`
- Create: `backend/app/api/routers/auth.py`
- Create: `backend/app/application/auth/services.py`
- Create: `backend/app/ports/auth.py`
- Create: `backend/app/infrastructure/persistence/sqlalchemy_auth.py`
- Modify: `backend/app/bootstrap/container.py`
- Modify: `backend/app/bootstrap/factory.py`
- Modify: `backend/app/api/legacy.py`
- Test: `backend/tests/test_api.py`, `backend/tests/test_config_and_readiness.py`

**Interfaces:**
- `AuthApplicationService.register(command)`, `.login(command, client_ip)`, `.session()`, and `.logout()` return existing response dictionaries.
- `AuthRepository` owns user/session/login-failure persistence.

- [ ] Add module-boundary assertions requiring health/auth decorators outside legacy and run them to confirm failure.
- [ ] Move `/health`, `/auth/register`, `/auth/login`, `/auth/session`, and `/auth/logout`; preserve cookie, `Retry-After`, anonymous-session `data: null`, and requestId behavior.
- [ ] Run focused auth/readiness/rate-limit tests and route inventory.
- [ ] Commit with `refactor: extract health and authentication routes`.

### Task 3: Extract courses, files, and knowledge graph

**Files:**
- Create: `backend/app/api/routers/courses.py`
- Create: `backend/app/application/courses/services.py`
- Create: `backend/app/ports/courses.py`
- Create: `backend/app/infrastructure/persistence/sqlalchemy_courses.py`
- Modify: `backend/app/bootstrap/container.py`, `backend/app/bootstrap/factory.py`, `backend/app/api/legacy.py`
- Test: `backend/tests/test_api.py`, `backend/tests/test_document_pipeline.py`, `backend/tests/test_reliability_and_safety.py`

**Interfaces:**
- `CourseApplicationService` exposes list/create/detail, upload/list/delete material, and knowledge graph queries.
- `CourseRepository` preserves ownership filters and upload cleanup transaction ordering.

- [ ] Add failing boundary assertions for course/file/graph paths.
- [ ] Move the eight course/file/graph routes and their helper logic without changing upload validation, idempotency, cleanup, or response serialization.
- [ ] Run course, upload, traversal, concurrency, and route inventory tests.
- [ ] Commit with `refactor: extract course and material routes`.

### Task 4: Extract review and user statistics

**Files:**
- Create: `backend/app/api/routers/review.py`
- Create: `backend/app/api/routers/user.py`
- Create: `backend/app/application/review/services.py`
- Create: `backend/app/application/users/services.py`
- Create: `backend/app/ports/review.py`
- Create: `backend/app/ports/users.py`
- Create: `backend/app/infrastructure/persistence/sqlalchemy_review.py`
- Create: `backend/app/infrastructure/persistence/sqlalchemy_users.py`
- Modify: bootstrap registration and `legacy.py`

**Interfaces:**
- Review service owns list/detail/redo/hint/solution/delete/review operations.
- User service owns profile, stats, study-time, and cache deletion operations.

- [ ] Add failing boundary assertions for the twelve review/user paths.
- [ ] Move routes and database operations while preserving pagination, ownership, mastery updates, review scheduling, and deletion semantics.
- [ ] Run wrong-answer, study-time, profile, authorization, and route inventory tests.
- [ ] Commit with `refactor: extract review and user routes`.

### Task 5: Extract planning, variants, and job APIs

**Files:**
- Create: `backend/app/api/routers/planning.py`
- Create: `backend/app/api/routers/variants.py`
- Create: `backend/app/api/routers/jobs.py`
- Create: `backend/app/application/planning/services.py`
- Create: `backend/app/application/variants/services.py`
- Create: `backend/app/application/jobs/services.py`
- Create: `backend/app/ports/planning.py`
- Create: `backend/app/ports/variants.py`
- Create: `backend/app/ports/jobs.py`
- Create: `backend/app/infrastructure/persistence/sqlalchemy_planning.py`
- Create: `backend/app/infrastructure/persistence/sqlalchemy_variants.py`
- Create: `backend/app/infrastructure/persistence/sqlalchemy_jobs.py`
- Modify: bootstrap registration and `legacy.py`
- Test: planning, daily practice, Spark, idempotency, worker, and reliability suites

**Interfaces:**
- Job service owns enqueue, latest, status, and legacy `/llm/*` aliases through one implementation.
- Planning and variant services preserve existing response serialization and ownership checks.

- [ ] Add failing boundary assertions for plan, variant, algorithm-job, and `/llm/*` paths.
- [ ] Move the remaining routes; aliases call the same application methods rather than duplicating enqueue logic.
- [ ] Run planning, variant, job polling, idempotency, concurrency, retry, and route inventory tests.
- [ ] Commit with `refactor: extract planning variant and job routes`.

### Task 6: Delete legacy and enforce boundaries

**Files:**
- Delete: `backend/app/api/legacy.py`
- Modify: `backend/app/api/__init__.py`
- Modify: `backend/app/bootstrap/factory.py`
- Modify: `tools/quality/check_backend_architecture.py`
- Modify: `backend/tests/test_architecture_boundaries.py`

**Interfaces:**
- `create_app()` registers only explicit routers; no legacy router export remains.

- [ ] Run the legacy-removal structure test and confirm it still fails before deletion.
- [ ] Delete the empty module/export, remove the waiver, and require every router to avoid direct SQLAlchemy imports unless explicitly represented by a route-context port.
- [ ] Run architecture check, route inventory, full backend pytest with warnings as errors, and Alembic upgrade on an empty SQLite database.
- [ ] Commit with `refactor: remove backend legacy compatibility layer`.

### Task 7: Full safety and handoff verification

**Files:**
- Modify: `README.md`
- Modify: `docs/ARCHITECTURE.md`
- Modify: `docs/TESTING.md`
- Modify: `docs/handoff/后端接入审计与改造清单.md`

**Interfaces:**
- Produces: zero backend legacy findings and exact verification evidence.

- [ ] Run root algorithms, repository hygiene, documentation and architecture checks; backend SQLite and available PostgreSQL suites; frontend test/lint/build/audit; mock and real browser E2E.
- [ ] Re-run malformed input, login burst, concurrent idempotency, file boundary, job polling/refresh, and browser console/API error probes.
- [ ] Search for `legacy.py`, legacy router exports, direct SQL in API routers, and obsolete current documentation references; require zero results except historical plans.
- [ ] Update handoff documents by deleting completed pending rows and recording reproducible evidence.
- [ ] Commit with `docs: complete repository architecture convergence`.
