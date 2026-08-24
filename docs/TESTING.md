# 测试与验收

所有命令默认从仓库根目录执行。

## 1. 仓库和架构门禁

```powershell
python tools/quality/check_repo_hygiene.py
python tools/quality/check_backend_architecture.py
python tools/quality/check_docs.py
python -m pytest tests/test_repo_hygiene.py tests/test_frontend_structure.py -v
git diff --check
```

## 2. 后端

```powershell
Set-Location backend
python -m ruff check app tests alembic
python -m pytest -q -W error
python -m alembic upgrade head
Set-Location ..
```

空数据库迁移必须到 `007_login_rate_limit`，并写入业务迁移记录 `001` 至 `007`。本机 SQLite 会跳过仅适用于 PostgreSQL 的并发锁测试；目标数据库验证使用可丢弃的独立数据库：

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://user:password@localhost:5432/zhixue_test"
Set-Location backend
python -m pytest tests/test_postgres_concurrency.py -v
```

不得指向生产数据库。

## 3. 算法包

```powershell
python -m pytest packages/diagnosis_variant/tests -q
python -m pytest -q
python -m unittest `
  tests.test_planner `
  tests.test_algorithms `
  tests.test_optimized_modules `
  tests.test_backend_contract `
  -v
```

## 4. 前端

```powershell
npm test
npm run lint
npm run build
npm audit --audit-level=high
```

## 5. 浏览器端到端

```powershell
npx playwright install chromium
npm run test:e2e
npm run test:e2e:real
```

`test:e2e` 使用完整 API 契约 fixture 验证主要页面流；`test:e2e:real` 不拦截 `/api`，会启动 FastAPI 与 Vite，验证健康检查、匿名会话、注册 Cookie、空首页及浏览器控制台。

关键变式 fixture 必须真实观察空题目列表、创建任务、`diagnosing` 阶段、任务完成和再次查询题目；
不得用直接注入页面数据绕过轮询状态机。

## 6. 显式真实 DashScope smoke

真实 smoke 不属于默认 pytest，也不会自动运行。前置条件是测试后端已通过 `/api/health`、
worker 心跳有效，并且专用测试账号对 `question-id` 已有一条错误 `Submission`。密码只放在指定
环境变量中：

```powershell
$env:ZHIXUE_SMOKE_PASSWORD = '<test-account-password>'
python tools/smoke/variant_generation_smoke.py `
  --base-url http://127.0.0.1:8000 `
  --email variant-smoke@example.com `
  --password-env ZHIXUE_SMOKE_PASSWORD `
  --question-id '<test-question-id>' `
  --timeout-seconds 300
```

工具只使用公开 HTTP API，登录后自动携带 Session Cookie，并在写请求中回传 CSRF Cookie；
输出仅含 provider、数量以及题目 ID/类型/知识点摘要，不输出密码、Cookie、API key、题干或学生
答案。成功时 `provider` 必须是 `diagnosis_dashscope`、`generatedCount >= 1`，每道题均含
`knowledgePoints`。

## 7. Provider 与 readiness 验收

- 变式：`VARIANT_ALGORITHM_PROVIDER=diagnosis_dashscope`，使用 `DASHSCOPE_API_KEY`、
  `DASHSCOPE_VARIANT_MODEL` 和 `DASHSCOPE_REVIEW_MODEL`。
- 规划：使用独立的 `SPARK_API_PASSWORD`；不得从 DashScope 配置取值。
- 未来 LoRA：是独立可选路径，当前生产后端不加载本地模型依赖或权重。
- `/api/health` 还要求数据库、迁移 `007`、全部算法注册、Spark 和 worker；任一未就绪返回 503。
- 自动测试只用 fake provider，不访问 DashScope；`evidence_test` 仅允许测试环境显式选择，不能
  冒充生产 readiness。

## 8. 暴力与防蠢边界

最终验收至少覆盖：非法 JSON/字段、空白输入、未授权与越权、CSRF、重复幂等键、并发上传槽位、文件类型/大小/内容伪装、错误登录爆破及 `Retry-After`、任务重复入队/租约/重试、刷新后任务轮询、错题重复重做和空数据页面。

失败响应必须抛出 `ApiError`，不得以 `null` 或 Mock 数据冒充成功；生成物在验收后使用 `python tools/maintenance/clean_workspace.py --apply` 清理。
