# Frontend Feature Convergence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move all React pages and endpoint imports into feature-owned modules and delete the frontend compatibility directories.

**Architecture:** `src/app` owns composition and routing, `src/features` owns business UI/API/tests, and `src/shared` owns cross-feature infrastructure. Moves are behavior-neutral and are guarded by route rendering, unit tests, build, and browser flows.

**Tech Stack:** React 19, React Router 7, Vitest, Testing Library, Vite, Playwright.

## Global Constraints

- Preserve every hash route, screen behavior, accessibility label, request payload, and error state.
- Keep `src/shared/api/client.js` as the only transport implementation.
- Do not create barrel files that recreate `src/api/index.js` under another name.
- Move files with Git history and update imports in the same task.

---

### Task 1: Add the frontend structure contract

**Files:**
- Create: `tests/test_frontend_structure.py`

**Interfaces:**
- Produces: static assertions for required features and forbidden compatibility paths.

- [ ] Write a failing pytest test requiring feature directories `auth`, `courses`, `planning`, `knowledge`, `practice`, `review`, `variants`, `profile`, and `onboarding`, while forbidding `src/pages`, `src/api`, and `src/App.jsx`.
- [ ] Run `python -m pytest tests/test_frontend_structure.py -q` and confirm failure lists the current compatibility paths.
- [ ] Commit the red contract with `test: define frontend feature structure`.

### Task 2: Remove the API aggregation layer

**Files:**
- Modify: imports in `src/components/`, `src/hooks/`, and every historical page
- Delete: `src/api/index.js`
- Delete: `src/api/index.test.js`
- Modify: `src/shared/api/client.test.js`

**Interfaces:**
- All generic requests import named functions directly from `src/shared/api/client.js`.
- Practice-only calls remain in `src/features/practice/api.js`.

- [ ] Add or extend client tests for every export currently consumed through `src/api/index.js`; temporarily remove one expected export in the test import and confirm Vitest fails for the missing named export, then restore the production export before migration.
- [ ] Replace `../api` imports with exact relative imports to `shared/api/client`, delete the aggregation files, and run `rg -n "from ['\"]\.\.?/api['\"]" src` with no results.
- [ ] Run `npm test -- --run`, `npm run lint`, and `npm run build`.
- [ ] Commit with `refactor: remove frontend api compatibility layer`.

### Task 3: Move entry, auth, and onboarding features

**Files:**
- Delete: `src/App.jsx`
- Move: `src/pages/AuthPage.*` to `src/features/auth/`
- Move: `src/pages/OnboardingPage.*` to `src/features/onboarding/`
- Modify: `src/app/router.jsx`
- Modify: related imports and tests

**Interfaces:**
- `src/main.jsx -> src/app/App.jsx -> src/app/router.jsx` remains the only application entry chain.

- [ ] Extend the structure test to require the moved files and root entry absence; confirm it fails before the moves.
- [ ] Move files, fix relative component/shared imports, update router imports, and delete the unused root re-export.
- [ ] Run focused Vitest for authentication/route guard plus full frontend tests, lint, and build.
- [ ] Commit with `refactor: move auth and onboarding features`.

### Task 4: Move course, planning, and knowledge features

**Files:**
- Move: `HomePage.*`, `NewCoursePage.*`, and `CourseDetailPage.*` to `src/features/courses/`
- Move: `CoursePlanPage.*` to `src/features/planning/`
- Move: `KnowledgeGraphPage.*` to `src/features/knowledge/`
- Modify: `src/app/router.jsx`

**Interfaces:**
- Routes `/home`, `/new-course`, `/course/:id`, `/course-plan/:id`, and `/knowledge-graph/:id?` remain unchanged.

- [ ] Extend the structure test with exact destination files and confirm failure.
- [ ] Move source/style/test files, update router and relative imports, and preserve component names and route paths.
- [ ] Run frontend unit tests, lint, build, and the Playwright course/graph/planning flows.
- [ ] Commit with `refactor: group course planning and knowledge features`.

### Task 5: Move review, variant, profile, and layout features

**Files:**
- Move: `WrongAnswersPage.*` and `WrongRedoPage.*` to `src/features/review/`
- Move: `VariantPracticePage.*` to `src/features/variants/`
- Move: `ProfilePage.*` to `src/features/profile/`
- Move: `MainLayout.*` to `src/app/layout/`
- Modify: `src/app/router.jsx`

**Interfaces:**
- Routes `/wrong-answers/:id?`, `/wrong-redo/:id`, `/variant-practice/:id`, and `/profile` remain unchanged.

- [ ] Extend the structure test to require destinations and an absent `src/pages`; confirm the final remaining source paths fail it.
- [ ] Move files and fix imports; ensure layout remains app composition rather than a business feature.
- [ ] Run `python -m pytest tests/test_frontend_structure.py -q`, all Vitest tests, lint, build, mock E2E, and real-backend E2E.
- [ ] Commit with `refactor: finish frontend feature convergence`.

### Task 6: Update contracts and verification

**Files:**
- Modify: `README.md`
- Modify: `docs/ARCHITECTURE.md`
- Modify: `docs/TESTING.md`
- Modify: `docs/handoff/前端去Mock改造交接文档.md`
- Modify: `docs/handoff/后端接入审计与改造清单.md`

**Interfaces:**
- Produces: current frontend file map with no compatibility-layer caveat.

- [ ] Search current docs for `src/pages`, `src/api/index.js`, and root `src/App.jsx`; retain only explicitly historical references.
- [ ] Run full repository quality, frontend, backend smoke, dependency audit, and both browser suites.
- [ ] Update current docs and handoff evidence, then commit with `docs: record frontend convergence`.
