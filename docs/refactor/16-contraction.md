# 批次 16 验收记录：调度归位与删除切换期兼容代码

- 基线：`69522d6`（批次 15）。本批是重构评估之后用户批准的两项收缩，不改变任何协议行为。
- 授权边界：没有启动实验，没有调用 oracle，没有推进 SPIRAL/SPIRAL2（seq 仍为 247/820，runs/ 下没有新写入的文件）。

## 1. advance 的调度移到 `policy_core/loop.py`（`b438b95`）

- 步骤顺序（恢复已保存的工作 → 人工门槛/窗口选择 → 收轮 → 计划 → 预留 slot → 绑定 → 返回工作）现在全部在 `loop.advance` 中。
- `loop.Port` 列出 advance 能读取和执行的全部内容。`graph_policy.AdvancePort` 用各子命令本身的函数实现它，所以 advance 与 CLI 仍是同一份实现，而 `loop` 不需要导入 CLI。
- `round_closed` 移到 `campaign`。
- 补了一项原来没有覆盖的测试：被拒的 Analyze 报告会在 finalize 之前退回该角色。

## 2. 删除切换期的兼容代码

删除前，用只读检查确认了 SPIRAL2 和 SPIRAL 都没有任何数据需要这些代码：

| 兼容代码 | SPIRAL2 | SPIRAL | 删除内容 |
| --- | --- | --- | --- |
| 旧双 Anchor trial/potential 协议的退役处理 | 无 `anchor_trial`、无待处理选择、当前边界无 `-reselect.json` | 同左 | `RETIRED_SELECTION`；对缺少 contract 的窗口 shortlist 的拒绝；Depth 轮内冻结选择的关闭分支（campaign 和 close-round 两处）；`anchor_trial` 退役；`_retire_legacy_selection` 与 `protocol_switches` 记录 |
| 旧 `catalog_review` 待处理复查 | 无 PENDING | 无 PENDING | `catalog_review` 角色（`ROLE_PAYLOADS`、contexts 分支、reviews 的默认角色、补写指纹）；Claude 和 Codex 的 Agent 定义；契约与运维文档中的说明。`catalog_review` **payload** 保留，historical_review 仍用它作答 |
| 已退役的 Catalog 设置键 | 设置文件中没有 | 设置文件中没有 | `research_action_limit`、`research_oracle_limit`、`catalog_review_interval_rounds` 不再被静默忽略，出现时按未知设置报错 |
| 缺少冻结响应的绑定日志 | 无未完成绑定 | 无未完成绑定 | `replay` 中的旧日志提示 |

- `DEPTH_SELECTION_CONTRACT` 保留：它是当前契约的身份，schema 中为可选字段，SPIRAL2 已冻结的 shortlist 都带有它。
- Search Policy 上下文中 composition_review 缺口的 `owner` 由 `catalog_review` 改为 `curate`，因为前者已不再是一个角色。
- 删除的测试只覆盖被删的代码。保留的部分（trial 动作和 `potential_basis` 被拒绝、Development 的 trial 动作走 fallback）仍有测试。

## 3. 原地保留的历史读取规则

以下规则不是切换期的兼容代码，而是读取历史或冻结数据的规则，所以保留在各自的模块中：

- `transactions.py`：读取 `catalog/` 旧位置下的事务记录。
- `knowledge.py`：旧 Curate 列表字段（lessons/open_questions/removable_mechanisms）对应的稳定 finding ID。
- `handoffs.py`：旧报告位置的查找，以及旧预留的 run hash（重构前已有）。
- `prepared_artifact.py`：没有受控记录的旧准备产物可读，但永远不可继承。
- `campaign.normalize_settings`：`recovery_attempt_limit` 保留在冻结设置中，两个 run 的冻结设置都带有它，删除会改变设置哈希。
- `reviews._already_reviewed`：没有指纹的已完成复查（SPIRAL2 有 9 个）按“未覆盖”读取。
- 没有结构化实现记录的票：replication/baseline 本来就没有，所以这些分支不是兼容代码。

## 4. 验证

- 全量 555 项通过（380 s）：批次 15 的 558 项，加第 1 项新增的 1 项，减去只覆盖被删代码的 4 项。第 1 项的 6 项变异检查全部被测试发现，其中一项由新增测试发现。
- `sync_codex_agents.py --check`、`git diff --check` 均通过。
- 只读决策对比：在 SPIRAL2 和 SPIRAL 上，旧代码（`69522d6`）与新代码对下一步的判断相同。SPIRAL2 为第 38 轮计划（窗口 2）；SPIRAL 仍因 slot 2 预留不一致返回 `blocked`。两个 run 的 Catalog 设置仍可正常加载。

## 5. 结果与限制

- `graph_policy.py` 从 2938 行降到 2663 行；`loop.py` 从 95 行增到 423 行。本批合计约 −90 行代码和测试，并删除了两个 Agent 定义文件。
- 如果有一份更早的 run（例如备份）处在切换前的状态，它需要用切换前的代码（`69522d6` 或更早）完成待处理的工作。这两个 run 都不需要。
