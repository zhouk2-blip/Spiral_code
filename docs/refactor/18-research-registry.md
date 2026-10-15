# 批次 18 验收记录：研究目标与路线不设数量上限

- 基线：`30bfdc2`（批次 17）。起因：SPIRAL2 在第 38–41 轮的 Search Policy 每轮都报告无法新建目标或路线，只能把已有路线改个说法继续用，导致 14 个节点全部是已有机制的变体。
- 授权边界：只改代码、测试和文档。没有推进 SPIRAL/SPIRAL2，只读核对了 SPIRAL2 的设置和研究状态。

## 1. 问题

- `max_goals`（16）和 `max_approaches`（64）统计的是历史总数，已经结束的目标和路线也占名额。
- SPIRAL2 的 L01：64 条路线中 62 条已经 ended，16 个目标中 12 个已经 answered。实际在研究的只有 2 条路线、4 个目标，但登记表已满，新路线和用于组合的新路线都无法登记。
- 文档给出的上限理由是控制路线膨胀。实际的代价体现在上下文：Search Policy 每轮都收到全部目标和路线的完整记录，在 SPIRAL2 上约 0.78 MB。

## 2. 改动

- 删除 `max_goals` 和 `max_approaches`（`catalog.DEFAULTS`、`research_settings.json`），并删除 `ResearchStore.update` 中的数量检查。
- Search Policy 的上下文中：
  - open、suspended、blocked 的目标和 active、suspended、blocked 的路线仍给完整记录；
  - ended、answered、achieved 的只给摘要（标识、所属目标、问题或想法、状态、结束原因、支持与反例节点、组合与复用关系、依赖），文本上限 300 字符。
  - 完整记录仍在上下文引用的不可变研究版本（`history_path`）中。已结束的路线仍可以被组合或复用。
- `max_goal_dependency_depth`（4）保留。它限制前置依赖的嵌套层数，不限制数量。

## 3. 验证

- 全量 559 项通过：原 558 项，新增 1 项（`test_finished_goals_and_routes_never_block_new_ones`，80 个目标和路线，大多已结束，再新增一条组合路线）。集成测试补充了断言：已结束路线以摘要出现，`review_settings` 不再含上限。
- 变异检查：恢复上限，新测试失败；取消摘要，集成测试失败。
- SPIRAL2 只读核对：设置正常加载。按当前研究状态，目标和路线在上下文中的大小从约 777 KB 降到约 225 KB。
