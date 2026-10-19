# 批次 25 验收记录：窗口上下文如实显示被占用的位置

- 基线：`0a9dff0`（批次 24）。
- 来源：SPIRAL2 第 47 轮规划。用户问"窗口不是 20 个吗，前面用掉 12 个，现在不是还有 8 个吗"，
  核对后确认 Search Policy 读错了窗口余量；用户授权"这个要改掉"。
- 授权边界：协议上下文的展示字段、prompt、契约与规格文档、测试。**没有**改任何记账规则，
  没有改任何运行记录，第 47 轮已提交的计划不动。

## 1. 现象

第 47 轮规划前，窗口 3 的状态是：已花 12 个位置，两条定价路线
（`a-L01-improvement-priced-allocation`、`a-L01-calibrated-predictive-scale`）的
break-in 预留各占 2 个，`remaining` 显示 4。

Search Policy 的响应写道："Window 3 reports four of twenty remaining, and all four were
held by the unredeemed break-in reservations of the two pricing routes"，于是认为释放这两条
路线后可用的只有 4 个，花成 1 个初始 + 2 个新预留 + 1 个探针，并称"故意空着两个执行槽"是
给新方法预留连续几轮的代价。

实际上 `remaining = 20 − used − outstanding`（`exploration.py:139`、
`committed()`），**已经扣除**了被占的 4 个。释放后可用的是 8 个，不是 4 个。这一轮本可以跑满
4 个槽，同时保留新方法的 2 个预留。规划后窗口仍有 4 个空闲位置，所以窗口预算没有损失，损失的是
第 47 轮一半的 GPU 时间。

## 2. 根因：两处

1. **上下文把已释放的预留显示为仍在占用。** `exploration.context` 计算每条路线的
   `outstanding` 时用的是 `max(0, reserved − redeemed)`，不看状态；而真正参与记账的
   `exploration.outstanding()` 只统计 `status == 'active'`。第 47 轮规划前，上下文里 7 条路线的
   `outstanding` 加起来是 14，实际被占的只有 4。agent 无论怎么读这一栏，都得不出正确的数。
2. **prompt 只说"剩余位置"。** `search_policy.md` 的上下文表把这一栏写成
   "remaining positions"，没说它已扣除预留；扣除关系只写在 `docs/exploration-windows.md`
   里，agent 收到的上下文表里没有。

## 3. 改动

### 3.1 `exploration.context`

- 新增窗口级 `outstanding` = `exploration.outstanding(window)`，于是上下文里同时有
  `used`、`outstanding`、`remaining`，三者满足 `remaining = 20 − used − outstanding`；
- 每条路线的 `outstanding` 只在 `status == 'active'` 时非零；已释放、已结算的路线显示 0。
  `reserved`、`redeemed`、`status` 照旧，历史仍可读。

没有任何代码读这几个上下文字段（`grep` 确认：`reserved_followups` 与 `remaining` 只供 agent
阅读）。记账本身（`register`、`committed`、`outstanding`）一行未改。

### 3.2 指导

- `.claude/agents/search_policy.md`：上下文表写明 `used`、`outstanding`、`remaining` 及其关系；
  break-in 一节补上：`remaining` 已不含被占位置，被占的是 `reserved_followups` 里的
  `outstanding`；本次响应释放一条路线，会把它的 `outstanding` 加回，所以本轮可花的是
  `remaining` 加上释放的部分。
- `agent_contracts/research_agents.md`、`docs/exploration-windows.md`：同一条关系。
- `.codex/agents/search_policy.toml` 由 `sync_codex_agents.py` 重新生成。

## 4. 对在途工作的影响

`exploration.context` 只进入 Search Policy 的上下文和窗口结束时的 shortlist 构建。第 47 轮的
四个在途请求（两张 ticket 的 plan/apply）都不含它 —— 唯一的结构性命中是
`external_introduction.reserved_followups`，那是路线声明里的整数，与此无关 —— 所以改动不会
重发任何在途请求。下一次 Search Policy 请求（第 48 轮）起生效。

## 5. 测试

- `tests/test_approach_reservations.py` 新增
  `test_remaining_is_already_net_of_held_positions_and_a_release_shows_none_held`：
  - 引入一条预留 3 个的路线后，`used`、`outstanding`、`remaining` 为 `(1, 3, 16)`，且
    `remaining == 20 − used − outstanding`；
  - 结束该路线后，它的 `reserved_followups` 为
    `{'reserved': 3, 'redeemed': 0, 'outstanding': 0, 'status': 'released'}`，窗口为
    `(2, 0, 18)` —— 释放的 3 个全部回到 `remaining`。
  - 这项测试在旧代码上必然失败：窗口级 `outstanding` 不存在，已释放路线的 `outstanding` 是 3。

## 6. 结果

- 全量 `.evaluator-venv/bin/python -B -m unittest discover -s tests -t . -q`：586 项通过
  （批次 24 为 585 项，新增 1 项），723.141 秒。
- `sync_codex_agents.py --check` 与 `git diff --check` 干净。
