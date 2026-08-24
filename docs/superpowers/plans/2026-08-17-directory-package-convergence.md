# Directory and Package Convergence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove root clutter and consolidate the three Python algorithm projects beneath `packages/` without changing their behavior.

**Architecture:** Repository hygiene is enforced from tracked paths, while a separate cross-platform cleaner handles ignored local artifacts. Algorithm source has one canonical location; imports, subprocess paths, tests, CI, and documentation move together.

**Tech Stack:** Python 3.12, pytest, unittest, Git, PowerShell-compatible tooling.

## Global Constraints

- Keep all HTTP paths, response envelopes, error codes, authentication, idempotency, concurrency, and job-state semantics unchanged.
- Do not keep compatibility copies, symlinks, or duplicate source trees.
- Move files and update paths without changing algorithm behavior.
- Every deletion requires a tracked-reference scan plus automated tests.

---

### Task 1: Lock the allowed repository roots

**Files:**
- Modify: `tools/quality/check_repo_hygiene.py`
- Modify: `tests/test_repo_hygiene.py`

**Interfaces:**
- Consumes: `tracked_paths(root: Path) -> tuple[str, ...]`
- Produces: `find_hygiene_violations(root: Path) -> list[str]` reporting forbidden top-level source directories.

- [ ] Add a failing test that supplies tracked paths under `backend_adapter/`, `project/`, `planning_algo/`, `kp_extract/`, and `scripts/`, and asserts that every obsolete root is reported.
- [ ] Run `python -m pytest tests/test_repo_hygiene.py -q` and confirm the new assertion fails because top-level allowlisting is absent.
- [ ] Add `ALLOWED_TOP_LEVEL_DIRECTORIES` containing `.github`, `backend`, `docs`, `e2e`, `packages`, `public`, `src`, `tests`, and `tools`; inspect only tracked paths so ignored local build directories do not make ordinary development fail.
- [ ] Run the same test and confirm the unit assertion passes while `python tools/quality/check_repo_hygiene.py` still fails on the current obsolete roots.
- [ ] Commit with `test: lock repository top-level structure`.

### Task 2: Add a safe generated-artifact cleaner

**Files:**
- Create: `tools/maintenance/__init__.py`
- Create: `tools/maintenance/clean_workspace.py`
- Create: `tests/test_workspace_cleanup.py`
- Modify: `.gitignore`
- Modify: `docs/TESTING.md`

**Interfaces:**
- Produces: `discover_generated(root: Path) -> tuple[Path, ...]` and `clean_generated(root: Path, *, apply: bool) -> tuple[Path, ...]`.
- CLI: `python tools/maintenance/clean_workspace.py` is dry-run; `--apply` deletes only the declared generated names below the resolved repository root.

- [ ] Write a failing temporary-directory test proving dry-run preserves `.pytest_cache`, `dist`, and `test-results`, apply mode removes them, source directories survive, and a symlink/reparse target outside the root is never traversed.
- [ ] Run `python -m pytest tests/test_workspace_cleanup.py -q` and confirm import failure for the missing module.
- [ ] Implement the allowlisted cleaner for `.codex_tmp`, `.pytest_cache`, `.ruff_cache`, `dist`, `test-results`, `playwright-report`, Python `__pycache__`, and `*.pyc`; do not delete `node_modules` by default because dependency installation is intentionally reusable.
- [ ] Document dry-run and apply commands, then rerun the targeted test.
- [ ] Resolve every reported deletion target and run `python tools/maintenance/clean_workspace.py --apply` only in the linked worktree.
- [ ] Commit with `chore: add safe workspace cleanup`.

### Task 3: Consolidate algorithm projects under packages

**Files:**
- Move: `planning_algo/` to `packages/planning_algo/`
- Move: `kp_extract/` to `packages/kp_extract/`
- Move: `project/` to `packages/diagnosis_variant/`
- Delete: `backend_adapter/user_planner.py`
- Modify: `backend/app/core/config.py`
- Modify: `backend/.env.example`
- Modify: algorithm imports in `tests/` and `tools/manual/`
- Modify: internal imports under `packages/diagnosis_variant/`
- Modify: `requirements.txt`, `.github/workflows/ci.yml`, `README.md`, and current docs

**Interfaces:**
- Planning imports become `from packages.planning_algo ...`.
- Knowledge extraction default path becomes `../packages/kp_extract` when launched from `backend/`.
- Diagnosis/variant imports become `from packages.diagnosis_variant ...`.

- [ ] Extend `tests/test_repo_hygiene.py` with assertions that all three package roots exist and all four old roots are absent; run it and confirm failure.
- [ ] Use `git mv` for the three source trees and `git rm backend_adapter/user_planner.py`; add `packages/__init__.py` and update Python imports and mock patch targets exactly.
- [ ] Update `Settings.kp_extract_path`, `.env.example`, subprocess tests, CI commands, READMEs, architecture docs, API/backend contracts, and non-archived handoff documents. Archived documents retain historical paths and are labeled as historical.
- [ ] Run `rg -n -e "from planning_algo" -e "import planning_algo" -e "backend_adapter" -e "../kp_extract" -e "from project" --glob "!docs/archive/**" .` and require no stale current references.
- [ ] Run `python -m pytest -q tests`, `python -m unittest tests.test_planner tests.test_algorithms tests.test_optimized_modules tests.test_backend_contract -v`, and `python -m pytest -q -W error` from `backend/`.
- [ ] Commit with `refactor: consolidate algorithm packages`.

### Task 4: Merge scripts into quality tooling

**Files:**
- Move: `scripts/check_docs.py` to `tools/quality/check_docs.py`
- Modify: `.github/workflows/ci.yml`
- Modify: `README.md`
- Modify: `docs/TESTING.md`
- Modify: `tests/test_repo_hygiene.py`

**Interfaces:**
- CLI becomes `python tools/quality/check_docs.py` from repository root.

- [ ] Add a structural assertion that `scripts/` is absent and `tools/quality/check_docs.py` exists; run it and confirm failure.
- [ ] Move the script, update every current command reference, and delete the empty directory.
- [ ] Run the moved command, repository hygiene, architecture check, and root pytest suite.
- [ ] Commit with `refactor: consolidate quality tools`.

### Task 5: Phase verification

**Files:**
- Modify: `docs/ARCHITECTURE.md`
- Modify: `docs/handoff/后端接入审计与改造清单.md`

**Interfaces:**
- Produces: a truthful package map and zero unresolved directory/package findings for this phase.

- [ ] Run `git status --short`, `git diff --check`, the two quality scripts, root pytest/unittest, backend pytest with warnings as errors, frontend tests/lint/build, and `npm audit --audit-level=high`.
- [ ] Run mock and real-backend Playwright suites to prove path changes did not break startup.
- [ ] Update architecture and handoff evidence with exact commands and results; do not mark frontend or backend compatibility layers complete yet.
- [ ] Commit with `docs: record package convergence verification`.
