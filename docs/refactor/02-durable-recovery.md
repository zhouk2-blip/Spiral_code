# 批次 02 验收记录：让计划、收轮和节点完成恢复独立于 Catalog

- 基线：`ad96518`（批次 01 已验收）。前置批次 01：通过。
- 范围：运行控制事务与恢复。未启用统一 Loop，未改动研究规则、Catalog 科学内容或 close_recovery 的修复语义。
- 授权边界：只使用临时 campaign；对真实运行仅做只读检查。

## 1. 核实到的差异

| 差异 | 服务器原状 | 本批结果 |
| --- | --- | --- |
| 收轮事务依赖 Catalog | `catalog/round_transactions` 只在 Catalog 启用时写入和恢复 | 收轮事务始终写入 `policy/transactions/rounds/`，恢复与 Catalog 无关；只有知识步骤（研究账户吸收、Catalog 入库与审查、来源 pin 修复）仍依赖 Catalog |
| 重复收轮 | Catalog 关闭时，已完成的 Discovery/Development 收轮再执行 `close-round` 会再收一轮（批次 01 已实测）；只有 Depth 有防护 | `round_closed` 防护覆盖所有阶段和模式；已收轮返回保存的结果或 `already_closed`；未 plan 时不会凭空收轮 |
| 计划事务依赖 Catalog | `catalog/plan_transactions` 只在 Catalog 启用时生效 | 计划事务始终写入 `policy/transactions/plans/`；中断重试会原样登记保存的计划（包括 `created_at`），不重新计算 |
| plan 前完成上一轮收尾 | 只在 Catalog 启用时执行 | 所有模式下，plan 都先完成已提交收轮的剩余工作，再替换 ticket |
| 边界可核查 | 无统一视图 | `status.pending_transactions` 列出 plan / round_close / finalization 及其 `accepted`/`committed` 状态 |
| 历史记录 | 读写都固定在 `catalog/` 下 | `policy_core/transactions.py` 集中读取：优先读新位置，没有则在原处读取旧记录；完成旧事务时把带结果的副本写到新位置，旧文件逐字节不变 |

已核实无需修改的部分：节点完成（`recordings/` receipt 和 finalize marker）、上传队列（基于归档重试）、`reselect-anchor`（冻结的 shortlist 和 context）、Catalog 入库 receipt（`already_published` 检查）、审查发布（`PENDING.publication`）本来就不依赖 Catalog 开关或已经可以恢复，本批只补测试。

## 2. 修改内容

- 新增 `scripts/policy_core/transactions.py`：管理 plan/close 事务的位置、定位、读取和写入，并兼容旧位置。
- `scripts/graph_policy.py`：
  - `plan_command` 在所有模式下先恢复收轮，并读写计划事务。
  - `close_round_command` 在所有模式下先恢复，再用 `round_closed` 防护。
  - `_commit_round_close` 和 `_finish_round_close` 在所有模式下写事务及其 `result`。
  - `repair-close-review` 通过适配层定位事务。
  - 新增 `pending_transactions`，并加入 `status` 输出。
- 文档：更新 `docs/research-operations.md`、`docs/handoff-boundaries.md`、`program.md`、`contract.md`。
- 测试：新增 `tests/test_durable_recovery.py`，7 个场景分别在 Catalog 开和关下运行，另有 2 个仅 Catalog 场景，共 16 项。两个已有集成测试原本直接写死旧路径来读取新代码写的事务，现改为通过适配层读取；构造旧位置记录的单元测试保持不变。

## 3. 验收结果

| 验收条件 | 结果 | 证据（Catalog 关 / 开） |
| --- | --- | --- |
| 1. 节点已记录未清理、收轮已提交未结算、知识已发布但 receipt 未落盘，都能恢复剩余工作 | 通过 | `test_recorded_node_finishes_cleanup_without_recording_again`：不重新 assemble/record，snapshot/events 不变，worktree 清理完成，发布队列只有一个任务。`test_close_committed_before_its_report_is_finished_before_the_next_plan`：报告补齐，round 不重复增加。`test_published_ingestion_without_its_receipt_is_finished_once`、`test_published_review_without_its_completion_receipt_is_finished_once`：只发布一次，receipt 补齐 |
| 2. Catalog 开关两种模式都通过中断恢复与重试 | 通过 | 7 个场景两种模式都通过：重复收轮、提交前中断（Development 的 Anchor 只应用一次）、提交后中断、计划保存未提交、节点清理中断、历史事务、冲突的历史事务 |
| 3. 合法历史事务可读，来源变化不绕过证据检查 | 通过 | 临时 campaign 中，旧位置的 plan/close 事务被原处读取并完成，旧文件逐字节不变；`base_sequence` 冲突的旧事务被拒绝，且不写入任何文件；close_recovery 的来源 pin 测试（证据改变不能修复、不允许科学修改）未改动且通过。真实 SPIRAL2 只读检查：第 35–37 轮事务在 `catalog/round_transactions` 原处读取，第 36 轮修复 receipt 仍通过来源校验 |

### 验证

| 检查 | 结果 |
| --- | --- |
| 全量测试（`SPIRAL_SITE_PUBLISH=0`） | 491 项通过（批次 01 后为 475），366 s |
| 变异检查：恢复旧的仅 Depth 防护 / 恢复仅 Catalog 才恢复的逻辑 | 分别有 2 项和 4 项新测试失败 |
| 文档测试、`git diff --check`、Codex 同步检查 | 通过 |
| 真实 SPIRAL/SPIRAL2 只读检查 | `pending_transactions` 为空；SPIRAL2 的 round 37 被判定为已收轮；检查前后没有新增文件（唯一一个比会话开始更新的文件是项目 hook 写的 `.slots/events.log`，与 campaign 无关） |

## 4. 兼容与切换

- 无需迁移，真实运行的历史事务保留在原处。新的 plan/close 写入 `policy/transactions/`；搬迁运行时需要同时保留新旧两个目录。
- CLI 不变；`status` 增加 `pending_transactions`。重复 `close-round` 的返回值从“再收一轮”改为保存的结果或 `already_closed`。

## 5. 限制

- Development 收轮第一阶段（冻结 shortlist、等待 Selector）没有单独的事务；它在提交前的写入（shortlist 文件，以及 Catalog 关闭时的 Curate cluster 更新）是幂等重算，中断后重试结果相同。
- `pending_transactions` 只检查当前轮和下一轮，以及本 run 的 finalization marker。
- 并发仍沿用原有的 campaign 锁和 slot 租约，本批没有新增并发测试。
- 站点发布仍在释放锁后尽力执行，失败不影响收轮。
