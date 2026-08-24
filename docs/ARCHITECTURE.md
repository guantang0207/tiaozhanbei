# 应用架构

## 1. 总体结构

仓库采用模块化单体：部署保持简单，代码按业务切片组织，并以自动化门禁限制依赖方向。

```mermaid
flowchart LR
    WEB["React Web"] --> API["FastAPI routers"]
    API --> APP["application use cases"]
    APP --> PORTS["ports"]
    APP --> DOMAIN["domain"]
    BOOT["bootstrap"] --> API
    BOOT --> INFRA["infrastructure adapters"]
    INFRA --> PORTS
    INFRA --> DB["SQLAlchemy / algorithms / external services"]
```

依赖规则：

- `domain` 不依赖 FastAPI、SQLAlchemy、Pydantic、应用层或基础设施。
- `ports` 只描述应用需要的能力，不导入具体框架和数据库实现。
- `application` 依赖 `domain` 与 `ports`，负责用例编排。
- `api` 只转换 HTTP 输入输出并调用应用服务，不写 SQL。
- `infrastructure` 实现端口，可依赖 SQLAlchemy、算法和外部客户端。
- `bootstrap` 是唯一同时装配协议与具体实现的位置。

`tools/quality/check_backend_architecture.py` 使用 AST 检查依赖方向。当前没有架构豁免，也不存在历史路由兼容模块。

## 2. 后端切片

`app.main:app` 只调用 `bootstrap.factory.create_app()`。工厂负责 CORS、requestId、统一异常、显式路由注册和依赖装配；lifespan 负责数据库、存储及算法 provider 初始化。

公开路由按能力位于：

```text
backend/app/api/routers/
  auth.py       health.py      courses.py
  practice.py   review.py      user.py
  planning.py   variants.py    jobs.py
```

每个路由调用对应的 `application/<slice>/services.py`，应用服务依赖 `ports/*.py`，具体 SQLAlchemy 实现在 `infrastructure/persistence/sqlalchemy_*.py`。40 条公开 method/path 组合由 `backend/tests/api/test_route_inventory.py` 精确锁定，禁止重复或无意漂移。

worker 入口为 `python -m app.worker`，与 Web lifespan 共用 `app.algorithms.provider.configure_algorithms()`，不维护第二套算法注册规则。

## 3. 前端切片

```text
src/main.jsx
  -> src/app/App.jsx
  -> src/app/router.jsx
  -> src/features/*
  -> src/shared/api/client.js
```

页面、样式、组件测试和 feature API 位于 `src/features/*`。跨 feature 的请求层位于 `src/shared/api`；只有统一响应 `code === 0` 才返回 `data`，HTTP、业务、网络、超时、非 JSON 和响应结构错误均抛出 `ApiError`。不存在 `src/pages`、`src/api`、根级 `src/App.jsx` 或失败后 `return null` 的兼容实现。

## 4. 包和目录职责

```text
packages/
  planning_algo/       规划算法
  kp_extract/          知识提取算法
  diagnosis_variant/   诊断与变式算法
tools/
  quality/             CI 和本地质量门禁
  maintenance/         安全清理工具
  manual/              人工运维工具
docs/handoff/          当前交接文档
```

构建产物、SQLite、上传文件、缓存、测试报告和算法输出不进入 Git。顶层目录白名单、后端依赖检查、前端结构测试与安全清理器共同阻止旧目录和生成物回流。
