# Repository Convergence Design

## 目标

把当前“新分层架构与历史目录并存”的仓库收敛为可长期维护的模块化单体。重构不得改变现有 HTTP 路径、统一响应外壳、业务错误码、鉴权、幂等、并发和任务状态语义；任何目录删除都必须由引用扫描和自动化测试共同证明安全。

## 最终顶层结构

```text
.github/                 CI 与仓库自动化
backend/                 FastAPI Web、worker、迁移和后端测试
src/                     React 应用源码
packages/                可独立测试的 Python 业务算法包
  planning_algo/
  kp_extract/
  diagnosis_variant/
public/                  Web 静态资源
e2e/                     浏览器端到端测试
tests/                   跨包契约与仓库结构测试
tools/                   质量门禁和人工运维工具
docs/                    架构、契约、测试和交接材料
```

根目录只保留构建入口和依赖清单。`backend_adapter/`、`scripts/`、通用名 `project/`、根级算法目录以及散落的兼容入口不得留在最终结构中。

本地生成的 `.codex_tmp/`、`.pytest_cache/`、`.ruff_cache/`、`dist/`、`node_modules/`、`test-results/`、SQLite 数据库、上传文件和算法输出不是源码。它们必须被忽略，并可由统一清理命令安全删除。

## 算法包收敛

- `planning_algo/` 移入 `packages/planning_algo/`，保持算法 API 行为不变。
- `kp_extract/` 移入 `packages/kp_extract/`；后端默认路径和子进程入口同步更新。
- `project/` 改为有业务含义的 `packages/diagnosis_variant/`，内部绝对导入、配置和测试路径一并更新。
- `backend_adapter/user_planner.py` 当前没有生产引用且导入路径失效，直接删除；需要的规划适配能力只能在 `backend/app/infrastructure/algorithms/` 中通过正式端口实现。
- 测试夹具保留，运行生成物删除。禁止用兼容复制、符号链接或第二份源码维持旧路径。

## 前端收敛

`src/app/` 只负责应用装配、路由和全局 provider；`src/shared/` 只放跨业务基础设施；页面、样式、局部 API 和测试按业务放进 `src/features/`。

目标 feature 为：

- `auth`
- `courses`
- `planning`
- `knowledge`
- `practice`
- `review`
- `variants`
- `profile`
- `onboarding`

迁移完成后删除 `src/pages/`、`src/api/` 和根级 `src/App.jsx`。业务组件不得继续从兼容聚合文件导入；它们直接依赖自己的 feature API 或 `src/shared/api/client.js`。公共 UI 组件继续放在 `src/components/`，通用 hooks 继续放在 `src/hooks/`。

## 后端收敛

保留已经建立的 `domain -> application -> ports <- infrastructure` 依赖方向，以及 `api` 和 `bootstrap` 适配层。按业务切片迁出 `backend/app/api/legacy.py`：

1. 鉴权与会话；
2. 课程、资料和知识图谱；
3. 规划与任务；
4. 错题、复习和学习统计；
5. 变式题；
6. 健康检查和任务状态。

每个切片先固定外部行为，再把业务编排移入 application service，把数据库访问移入 repository/route context，最后注册独立 router。所有切片迁完后删除 `legacy.py` 和架构检查中的唯一 waiver。`core/` 只允许配置、数据库、鉴权、HTTP、存储、任务和幂等等跨业务能力，不接收新的业务规则。

## 工具与文档

- `scripts/check_docs.py` 移入 `tools/quality/check_docs.py`，所有 CI 和文档命令同步更新，随后删除空的 `scripts/`。
- `docs/handoff/` 只保留当前交接事实；已完成问题从待办表删除，修理证据放入完成记录。
- `docs/superpowers/` 保存设计与实施决策，不参与应用运行。
- 增强仓库卫生门禁：顶层目录使用白名单；禁止兼容目录、生成物、压缩包和根级临时脚本重新进入 Git。

## 迁移策略

采用分批、可回滚迁移，不做一次性重写：

1. 先增加会失败的目录卫生或导入边界测试。
2. 迁移一组文件并更新所有引用。
3. 运行该包的定向测试和结构门禁。
4. 运行全量回归后再删除旧路径。
5. 每批形成独立提交，禁止把大规模移动与行为修改混在同一提交。

只有在 Git 搜索无引用、定向测试通过、全量测试通过三项同时满足时，旧目录才能删除。

## 兼容性与错误处理

- 前后端公开接口和响应格式保持不变。
- 任何请求失败继续抛出结构化 `ApiError`，不返回 `null` 冒充成功。
- 匿名会话查询仍可返回成功外壳中的 `data: null`；受保护资源仍返回鉴权错误。
- 算法子进程缺失、超时、非法输出和配置缺失继续映射为现有业务错误码。
- 文件移动导致的导入错误必须在启动测试和真实后端 E2E 中被捕获。

## 验证标准

完成必须同时满足：

- 顶层目录符合白名单，`backend_adapter/`、`scripts/`、`project/`、根级 `planning_algo/`、根级 `kp_extract/` 不存在。
- `src/pages/`、`src/api/`、`src/App.jsx` 和 `backend/app/api/legacy.py` 不存在。
- Python 算法、后端 SQLite、可用时 PostgreSQL、前端单测、lint、build、mock E2E、真实后端 E2E、文档检查、架构边界、仓库卫生和依赖审计全部通过。
- 非法输入、登录爆破、并发幂等、文件边界、任务轮询、刷新恢复和浏览器控制台/API 错误复检通过。
- 交接清单只列仍未解决事项；若为零，明确记录零遗留及复现命令。

## 非目标

- 不改变产品视觉设计。
- 不改变业务功能、公开 API 或错误码含义。
- 不把模块拆成独立微服务。
- 不保留旧路径的复制品作为长期兼容方案。
