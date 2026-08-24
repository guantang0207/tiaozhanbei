# 知科随行

知科随行是一套以用户资料为证据来源的学习辅助应用，覆盖课程创建、资料处理、知识提取、学习规划、每日练习、错题复习和变式题生成。仓库同时包含 React Web 应用、FastAPI 服务、后台任务 worker 与可独立测试的 Python 算法包。

## 快速开始

前端依赖安装在仓库根目录：

```powershell
npm install
npm run dev
```

后端使用 Python 3.12+：

```powershell
Set-Location backend
python -m pip install -e ".[dev]"
python run.py
```

`python run.py` 会同时启动 Web 服务和 worker，是完整应用的默认启动方式。仅调试 API、
明确不执行知识提取/规划/变式任务时，才分别启动进程：

```powershell
Set-Location backend
python -m uvicorn app.main:app --reload
# 另开终端
python -m app.worker
```

启动前从 `.env.example` 创建本地 `.env` 并注入有效的 `SPARK_API_PASSWORD`；仓库示例不会
提供可误用的占位密钥。完整 `/api/health` 只有在数据库迁移、算法、Spark 配置和 worker
心跳全部就绪时才返回 200。本地默认使用 SQLite，生产或并发验收应配置 PostgreSQL；密钥和
本地 `.env` 不进入版本控制。

## 目录职责

```text
backend/app/
  domain/          纯业务实体与规则
  ports/           应用层依赖的协议
  application/     用例编排与事务边界
  infrastructure/ SQLAlchemy、外部算法等适配器
  api/             FastAPI 协议适配器
  bootstrap/       应用工厂与依赖装配
src/
  app/             React 应用入口与路由
  features/        按业务能力组织的页面和 API
  shared/          跨 feature 的请求层等基础能力
packages/          可独立测试的业务算法包
  planning_algo/   练习规划算法
  kp_extract/      可选知识提取算法
  diagnosis_variant/ 诊断与变式生成算法
tools/             质量门禁和人工运维工具
docs/              架构、契约、测试及交接文档
```

详细依赖方向和迁移边界见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)，测试命令见 [docs/TESTING.md](docs/TESTING.md)。

## 质量门禁

```powershell
python tools/quality/check_repo_hygiene.py
python tools/quality/check_backend_architecture.py
python tools/quality/check_docs.py
python -m pytest tests/test_repo_hygiene.py
Set-Location backend
python -m pytest
python -m ruff check app tests
Set-Location ..
npm test
npm run lint
npm run build
```

HTTP 成功响应统一返回 `code: 0` 外壳；任何 HTTP、业务、网络、超时或响应契约失败都会抛出结构化 `ApiError`，不会用 `null` 冒充成功。

## 当前迁移状态

前后端目录和业务切片已完成收敛。后端全部公开路由由 `api/routers/*` 显式注册，业务调用经 `application` 与 `ports` 进入 `infrastructure`，历史 `api/legacy.py` 及其架构豁免已删除；前端页面和局部 API 全部位于 `src/features/*`，不存在 `src/pages`、`src/api` 或根级兼容入口。交接问题表只保留尚未解决的问题，已完成项通过 Git 历史和修理记录追踪。
