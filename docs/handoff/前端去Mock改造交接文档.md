# 智学刷题前端去 Mock 与 P0 闭环交接文档

> 更新日期：2026-08-16
>
> 工作分支：`codex/application-architecture-impl`
>
> 依据文档：`后端接入审计与改造清单.md`
>
> 维护规则：只记录当前事实和未完成项；已解决问题不继续作为待办保留。

## 1. 当前结论

本轮已完成前后端 P0 闭环，当前 P0 为 0：

- 标准 Vite 入口为 `index.html -> /src/main.jsx`，不再运行旧内嵌构建快照。
- 前端本地 Mock、localStorage 业务数据层和失败自动回退已删除。
- 请求失败统一抛出 `ApiError`，不会以 `null` 冒充成功结果。
- 后端不再创建固定章节、固定任务、固定题目或合成学习规划。
- 知识提取、练习规划和变式生成三类任务均有 worker 消费、契约校验和数据库落库。
- 新建课程会等待知识提取和练习规划两个任务完成后再进入详情页。
- 课程详情页可按课程恢复最新规划任务，并使用 `pending/running/completed/failed` 状态轮询。
- 会话鉴权、CSRF、用户资源归属和关键写请求幂等已经接入。
- 固定返回成功的 `/api/user/sync` 已删除，个人中心也不再展示虚假同步入口。

上述结论不代表项目已经达到生产发布标准。仍未完成的问题以《后端接入审计与改造清单》当前保留的 P1/P2 表为准。

## 2. 修理点记录

| 编号 | 修理点 | 主要文件 | 当前结果 |
|---|---|---|---|
| R-01 | 恢复标准 Vite 源码入口，删除旧内嵌构建代码 | `index.html`、`src/main.jsx` | 已完成 |
| R-02 | 建立统一请求层和 `ApiError` | `src/shared/api/client.js`、`errors.js` | HTTP、网络、超时、非法响应、非零业务码均抛错 |
| R-03 | 删除失败后 `return null` 和 Mock 回退 | `src/shared/api/client.js`、页面组件 | 成功空数据与失败明确区分 |
| R-04 | 删除前端 Mock/localStorage 业务模块 | `src/data/*` | 课程、题库、错题、熟练度等不再由浏览器伪造 |
| R-05 | 接入真实课程创建与资料上传 | `NewCoursePage.jsx`、共享 API 兼容导出 | 必须上传资料，支持 PDF/DOCX/TXT/Markdown |
| R-06 | 接入知识提取任务轮询 | `NewCoursePage.jsx` | 等待 `knowledge_extraction` 完成并读取 `nextJobId` |
| R-07 | 接入规划任务轮询及刷新恢复 | `NewCoursePage.jsx`、`CourseDetailPage.jsx` | 等待/恢复 `practice_planning`，完成后刷新详情 |
| R-08 | 后端实现三类 worker 和默认证据算法 | `backend/app/worker.py`、`backend/app/algorithms/` | 提取、规划、变式均可消费和落库 |
| R-09 | 删除后端正式链路占位数据 | `backend/app/services.py`、API 路由、迁移 `003` | 新课程为空；无规划返回 `stages: []` |
| R-10 | 题目以后端判题为准 | `src/features/practice/PracticePage.jsx`、其余练习页 | 前端不携带/推断正确答案 |
| R-11 | 接入关键写请求幂等 | 前端三类练习页、`backend/app/core/idempotency.py` | 重试复用请求 ID，服务端返回首次成功结果 |
| R-12 | 接入会话鉴权和用户隔离 | `backend/app/core/auth.py`、路由与测试 | 未登录、CSRF、跨用户资源访问均受控 |
| R-13 | 删除虚假同步入口 | `ProfilePage.jsx`、后端 API 路由 | `/api/user/sync` 返回 404，不再提示固定成功 |
| R-14 | 统一真实空态和错误态 | `RequestState.jsx`、课程/错题/图谱页面 | 后端空数组不切换示例数据 |
| R-15 | 建立应用级前端目录 | `src/app/`、`src/features/*`、`src/shared/api/` | 页面、样式、测试和局部 API 已全部按 feature 收敛，旧入口已删除 |
| R-16 | 建立后端应用分层 | `backend/app/{domain,ports,application,infrastructure,api,bootstrap}` | 全部公开路由不再直接写 ORM，依赖方向由自动门禁约束 |
| R-17 | 删除后端历史兼容层 | `backend/app/api/routers/*`、`bootstrap/factory.py` | 40 条公开 method/path 显式注册，`api/legacy.py` 与 waiver 已删除 |

## 3. 已删除的本地业务数据层

以下文件已删除且 `src` 中没有对应引用：

```text
src/data/courses.js
src/data/localStore.js
src/data/mockData.js
src/data/questionBank.js
```

浏览器只保留 UI 偏好和鉴权凭证，不再把课程、题库、错题、熟练度、学习时长或任务进度作为正式业务数据存入 localStorage。

## 4. 课程创建与规划链路

```text
创建课程（Idempotency-Key）
  -> 上传资料（Idempotency-Key）
  -> 返回 knowledge_extraction jobId
  -> 每 1.5 秒轮询任务
  -> completed.result.nextJobId
  -> 继续轮询 practice_planning
  -> completed 后进入课程详情
  -> 详情页刷新时按 courseId 查询最新 planning job 并恢复轮询
```

任务状态只认：

```text
pending | running | completed | failed
```

前端不会再使用错误的 `status === "success"`，也不会在规划尚未完成时显示“已生成”。任务失败会展示后端错误并保留已创建课程，重试不会重复创建课程或重复累计写入。

## 5. 响应和失败契约

所有非 204 响应使用统一外壳：

```json
{
  "code": 0,
  "message": "success",
  "data": {},
  "requestId": "req-001"
}
```

关键规则：

- 只有 `code === 0` 才是成功。
- HTTP 失败、网络失败、超时、响应外壳错误和非零业务码均抛 `ApiError`。
- 204 转换为 `{ "success": true }`；这是成功响应，不是失败返回 `null`。
- 成功空列表保持 `[]`；无规划保持 `stages: []`。
- 题目列表不返回答案，判题结果由提交接口返回。

## 6. 幂等范围

当前已覆盖：

- 创建课程、上传资料、重新入队知识提取、规划和变式任务：`Idempotency-Key`。
- 普通作答、看答案、错题重做、变式作答、学习时长：`clientAttemptId`。
- 相同键且请求体相同：返回首次成功结果，不重复创建或累计。
- 相同键但请求体不同：返回业务错误码 `1006`。

幂等与业务任务去重是两层保护：即使使用不同幂等键，同一课程规划或同一原题变式的活动任务
也会返回现有任务，不会重复入队；终态后才能创建新的任务。

## 7. 当前未完成事项

当前审计范围内没有未完成 P0/P1/P2。已解决条目已从本节删除；当前状态以
《后端接入审计与改造清单.md》为准，历史通过 Git 查看。

## 8. 验证口径

当前验证覆盖：

- 后端 Ruff。
- 后端 pytest：SQLite 全量回归、Alembic 升降级、任务去重/退避/租约、文件安全、归档题隔离和完成度；设置 `TEST_DATABASE_URL` 时执行 PostgreSQL 并发上传。
- 前端 Vitest：ApiError/取消/Schema、可访问弹层和 Toast 生命周期。
- Playwright：真实 Vite 页面中的课程选择、完整知识图谱、键盘可关闭课程弹层、失败规划恢复和错题跨页加载。
- 前端 lint、生产构建、Ruff、pytest 零警告、`pip check`、完整 `npm audit`、文档契约检查和 `git diff --check`。
- 静态反查固定 Mock 文案、`seed_course_content`、`return null` 失败分支和旧规划状态值。
- `python run.py` 实进程烟测：注册、建课、上传、提取、自动规划和任务/阶段读取全部成功。

最终数字以本次交付消息和《后端接入审计与改造清单》的最新“质量验证”章节为准。

## 9. 完成边界

可以确认：当前正式运行链路不再使用前端本地 Mock，也不再由后端创建固定占位课程内容；
知识提取、规划、变式、鉴权、幂等、任务恢复、文件安全和前端错误处理均形成可测试闭环，
当前 P0/P1/P2 清单为零。

不能据此声称 84 个失败码都已在运行中触发，或目标生产环境的数据库、扫描器、外部
`kp_extract`、代理、监控和备份已经完成部署验收；这些环境条件见审计清单“发布边界”。
