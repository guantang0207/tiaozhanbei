# 文档索引

## 当前事实来源

- [ARCHITECTURE.md](ARCHITECTURE.md)：应用结构、依赖方向、运行入口和迁移边界。
- [API_CONTRACT.md](API_CONTRACT.md)：HTTP 接口与统一响应约定。
- [TESTING.md](TESTING.md)：可移植的本地与 CI 验证命令。
- [ALGORITHM_DESIGN.md](ALGORITHM_DESIGN.md)：练习规划算法设计。
- [BACKEND_CONTRACT.md](BACKEND_CONTRACT.md)：规划算法与后端的数据契约。

## 交接文档

交接材料统一放在 `docs/handoff/`，不再散落仓库根目录：

- [后端接入审计与改造清单.md](handoff/后端接入审计与改造清单.md)
- [前端去Mock改造交接文档.md](handoff/前端去Mock改造交接文档.md)
- [业务错误码交接文档.md](handoff/业务错误码交接文档.md)
- [按钮功能接口对照表.md](handoff/按钮功能接口对照表.md)（历史快照，不作为当前实现依据）

`docs/superpowers/specs/` 和 `docs/superpowers/plans/` 保存架构决策与可执行迁移计划；完成状态以代码、测试和当前交接清单共同确认。
