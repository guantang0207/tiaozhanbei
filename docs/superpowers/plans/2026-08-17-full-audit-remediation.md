# Full Audit Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复全量审计确认的默认连接、CI、安全、校验、就绪状态和真实集成测试缺陷。

**Architecture:** 保持现有 React/FastAPI 边界；运行配置和文档直接纠偏，请求错误在 API 边界净化，登录限流由数据库持久化，真实 E2E 独立启动 FastAPI 与 Vite。迁移 007 只新增登录失败表，不改变业务实体语义。

**Tech Stack:** React 19、Vite 8、Playwright、FastAPI、Pydantic 2、SQLAlchemy 2、Alembic、SQLite/PostgreSQL。

## Global Constraints

- 默认前后端端口必须一致为 `8000`。
- 失败响应必须保持 `{code,message,data,requestId}`，不得返回 `null` 代替失败。
- 登录限流必须跨 Web 进程生效，不得仅存内存。
- 仓库不得包含真实外部服务密钥或测试生成物。
- 所有行为修改遵循先失败测试、后最小实现的 TDD 顺序。

---

### Task 1: 默认连接与交付门禁

**Files:**
- Modify: `vite.config.js`
- Modify: `scripts/check_docs.py`
- Modify: `package.json`
- Modify: `package-lock.json`

**Interfaces:**
- Consumes: FastAPI 默认监听 `127.0.0.1:8000`，现行交接文档位于 `docs/handoff/`。
- Produces: 无额外环境变量也可用的 Vite 代理、可执行文档门禁、无 high 级 npm audit 结果。

- [ ] 运行 `python scripts/check_docs.py`、`npm audit --audit-level=high` 和默认代理实体请求，记录现有失败。
- [ ] 将 Vite 默认代理改为 `http://127.0.0.1:8000`，将文档路径改到 `docs/handoff/`。
- [ ] 执行 npm 的兼容安全升级并审查锁文件，不引入主版本降级。
- [ ] 运行文档检查、依赖审计、前端测试、lint 和 build，确认通过。

### Task 2: 可序列化请求校验错误

**Files:**
- Modify: `backend/tests/test_api.py`
- Modify: `backend/app/api/errors.py`

**Interfaces:**
- Consumes: `RequestValidationError.errors()`。
- Produces: `serializable_validation_errors(exc) -> list[dict]`，移除异常对象但保留字段位置、类型和消息。

- [ ] 增加注册空格名称、非法邮箱、课程空格名称/目标均返回 422、正确业务码和非空 requestId 的回归测试。
- [ ] 运行目标测试并确认因当前 500 行为失败。
- [ ] 在 API 错误边界净化验证错误结构。
- [ ] 运行目标测试和后端完整测试。

### Task 3: 持久化登录限流与迁移 007

**Files:**
- Modify: `backend/app/models.py`
- Create: `backend/app/core/login_rate_limit.py`
- Modify: `backend/app/core/config.py`
- Modify: `backend/app/core/http.py`
- Modify: `backend/app/api/errors.py`
- Modify: `backend/app/api/legacy.py`
- Modify: `backend/app/core/database.py`
- Modify: `backend/app/core/migrations.py`
- Create: `backend/alembic/versions/007_login_rate_limit.py`
- Modify: `backend/tests/test_api.py`
- Modify: `backend/tests/test_reliability_and_safety.py`

**Interfaces:**
- Consumes: `Session`、规范化邮箱和 `request.client.host`。
- Produces: `enforce_login_rate_limit`、`record_login_failure`、`clear_login_failures`；429 响应包含 `Retry-After`。

- [ ] 增加连续和并发错误密码最终出现 429、成功登录清除组合记录、迁移创建/回滚表的失败测试。
- [ ] 运行目标测试并确认缺少限流及迁移 007。
- [ ] 新增登录失败模型、迁移、配置和限流服务，并接入登录路由。
- [ ] 扩展 `ApiError`/错误处理器透传响应头。
- [ ] 运行认证、迁移和完整后端测试。

### Task 4: worker、模型配置和健康检查防呆

**Files:**
- Modify: `backend/app/core/config.py`
- Modify: `backend/app/algorithms/provider.py`
- Modify: `backend/app/api/legacy.py`
- Modify: `backend/.env.example`
- Modify: `README.md`
- Modify: `backend/README.md`
- Modify: `backend/tests/test_api.py`

**Interfaces:**
- Consumes: Spark 密钥、worker 心跳和算法注册状态。
- Produces: health `checks.externalServices.spark`，缺配置时 readiness 503；已知占位密钥规范化为未配置。

- [ ] 增加空密钥、占位密钥和已配置密钥对应 readiness 的失败测试。
- [ ] 运行目标测试并确认当前健康检查误报。
- [ ] 实现设置规范化和 health 外部依赖检查，测试环境显式注入非真实测试值。
- [ ] 统一 README 启动命令和 `.env.example` 注释。
- [ ] 运行健康、配置与完整后端测试。

### Task 5: 匿名会话与真实后端 E2E

**Files:**
- Modify: `backend/app/core/auth.py`
- Modify: `backend/app/api/legacy.py`
- Modify: `backend/tests/test_api.py`
- Modify: `src/components/RequireAuth.jsx`
- Modify: `src/pages/AuthPage.jsx`
- Create: `src/components/RequireAuth.test.jsx`
- Create: `e2e/real-backend.spec.js`
- Create: `playwright.real.config.js`
- Modify: `package.json`
- Modify: `.github/workflows/ci.yml`
- Modify: `docs/TESTING.md`

**Interfaces:**
- Consumes: 会话 cookie。
- Produces: `/api/auth/session` 对匿名用户返回 `data: null`；`npm run test:e2e:real` 启动真实 FastAPI/Vite 并验证默认代理和注册链路。

- [ ] 增加匿名会话 200/null、受保护接口仍 401，以及 RequireAuth 对 null 导航的失败测试。
- [ ] 运行目标测试并确认当前 401/错误状态行为。
- [ ] 实现可选会话依赖及前端 null 分支。
- [ ] 新增不拦截 `/api` 的真实 Playwright 配置和 CI integration job。
- [ ] 运行组件测试、mock E2E 和真实 E2E。

### Task 6: 全量复检

**Files:**
- Modify: `docs/handoff/后端接入审计与改造清单.md`

**Interfaces:**
- Consumes: 所有质量门禁和审计复现步骤。
- Produces: 只保留仍未解决事项的交接清单；若全部解决则明确零遗留及验证证据。

- [ ] 运行算法、后端 SQLite、可用 PostgreSQL、前端单测、lint、build、两套 E2E、文档、架构、仓库卫生和依赖审计。
- [ ] 重跑非法输入、36 路登录爆破、24 路幂等并发和文件边界脚本。
- [ ] 真实 Chromium 点击注册、首页和关键业务页面，检查控制台及 HTTP 错误。
- [ ] 更新交接文档，运行 `git diff --check` 和 `git status --short`，完成本地评分复审。
