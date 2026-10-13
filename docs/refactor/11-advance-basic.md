# 批次 11 验收记录：用 advance 跑通 Discovery 与 Development

- 基线：`0b49d70`。前置批次 10：通过。
- 范围：统一推进入口 `graph_policy.py advance`，覆盖 Discovery、Development（到 lineage 选择的人工门槛）以及 Research in Depth 的开启（profile epoch 和 Anchor baseline 轮）。Depth 的后续轮次、窗口边界、Anchor 重选和隐藏 confirmation 由批次 12 接入，本批对这些边界返回 `unsupported` 并列出现有命令。
- 授权边界：只使用临时 campaign 和合成数据；对 SPIRAL、SPIRAL2 仅做只读的步骤判断（替换写入函数并核对没有文件被写）。

## 1. 核实到的差异

| 最终需求 | 服务器原状 | 本批结果 |
| --- | --- | --- |
| 统一推进入口：读状态 → 确定下一步 → 调用模块 → 校验保存 → 推进 | 外层自己决定何时调用 plan、next、slot_setup、brief、bind-*、slot_run、molecular/analyze、slot_finalize、close-round | 新增 `advance`：先恢复已保存的 plan/收轮事务和未完成的绑定，再收轮或计划下一轮，预留空闲 slot，绑定已到达的响应，在人工门槛写出 dossiers；其余工作以结构化结果返回 |
| 外层只执行返回的工作再调用 advance | — | 返回 `status`（work/waiting/human/complete/unsupported/blocked/busy/step_limit）、stage/round/open_round/window、`performed`，以及 `work`/`waiting` 列表。Agent 工作带 role、phase、request_path、response_path、ticket、slot、reservation（含冻结 profile）、rejection、note；slot 工作带 setup/smoke/seed/finalize 的确切命令和完成条件 |
| 现有状态是唯一真相，不另存流程状态，不内嵌 SDK | — | 新模块 `policy_core/loop.py` 只读取 snapshot、事务、绑定日志、slot 文件和请求/响应文件；不保存任何流程副本 |
| 内部调用现有服务；旧命令是同一实现 | 批次 07 的 `ticket_request` 是另一个入口 | advance 的每个确定性步骤都调用 CLI 用的同一函数（plan_command、next_command、bind_*_command、close_round_command、dossiers_command、brief_command）；`ticket_request` 删除，由 advance 取代 |
| 先恢复已开始的操作；有界推进；识别无进展；不 busy-loop | — | 恢复顺序：plan/收轮事务 → 绑定日志 → 已记录但未清理的 finalize。一次调用最多 32 步（`--max-steps`）；同一步骤在一次调用中第二次出现即返回 `blocked`；只剩被阻塞项时返回 `blocked` 并给出原因 |
| 缺响应等待原身份；非法响应按角色协议；Selector 缺响应不 fallback | Selector 规则已有 | 每张票的工作 id 为 `ticket:role:phase`，与请求内容无关；被拒绝的票级响应带着错误回到原角色，其他 slot 照常推进；campaign 级请求的拒绝通过 `agents.request` 在异常上附带 request/response 路径（异常类型不变）；Selector 缺响应时一直等待，弃权或非法选择沿用记录 + fallback |
| Discovery 确定性筛选、Development 收轮选 Anchor 保持；失败实验可合法结算 | 已有 | 复用。失败的 seed 有执行回执即算完成，不重试；Analyze 对失败票照样请求（区分技术失败），Molecular 只在有成功 seed 时请求；Analyze/Molecular 报告在 finalize 前用 record 的同一校验（抽出 `check_post_run_report`）先检查，不合格就退回角色，不会把无效报告归档 |
| 遵守 slot 容量、所有权与租约；并行工作身份稳定、不重复派发 | — | 只预留真正空闲的 slot（池记录空闲、无他人 ticket 文件、无中断标记、无遗留 worktree），否则列为等待项；正在运行的 seed 和 smoke 返回为 waiting，不会再次派发 |
| 短期锁保护写入；等待期间不持长期锁 | 命令各自持 campaign 锁 | advance 另有一个非阻塞的单 campaign 锁，只在执行确定性步骤时持有；并发调用直接返回 `busy` |
| smoke 结果可识别 | `slot_run.sh` 只在成功时写 `smoke_passed` | `slot_run.sh` 写 `smoke_running`/`smoke_passed`/`smoke_failed`；绑定实现记录会把状态重置为 `implemented`，修订后的记录会重新 smoke。正式评估前 smoke 失败时，票退回 apply 角色修复 |

## 2. 修改内容

- 新增 `scripts/policy_core/loop.py`：输出状态和步骤枚举、非阻塞推进锁、slot 状态与评估进度判断、统一结果结构。
- `scripts/graph_policy.py`：新增 `advance_command` 及其步骤函数（`_next_step`、`_round_step`、`_ticket_step`、`_role_step`、`_replay_binding` 等）和 `advance` CLI；抽出 `_slot_node_id`、`check_post_run_report`，record 与 advance 共用；ImplementationHandoff 绑定后重置 smoke 状态；删除 `ticket_request`。
- `scripts/policy_core/agents.py`：FileAdapter 新增 `locate`；文件响应校验失败时，在原异常上附带 role/request_path/response_path。
- `scripts/slot_run.sh`：smoke 的运行/通过/失败状态。
- 文档：`program.md` 新增 “The unified loop: advance”（用法、输出、已支持阶段和交给批次 12 的边界），smoke 状态说明；`docs/handoff-boundaries.md` 改为指向 advance。
- 测试：新增 `tests/test_advance_loop.py`（7 项）。模拟外层只执行 advance 返回的工作：slot 命令在文件边界上模拟，finalize 走真实的 assemble/record 代码（只替换 Git）。`test_phase_context_binding` 和 `test_implementation_record` 改为通过 advance 断言请求顺序。

## 3. 验收结果

| 验收条件 | 结果 | 证据 |
| --- | --- | --- |
| 1. 用 advance → 执行工作 → advance 的外层，完成 Discovery/Development 到各自的人工边界 | 通过 | `test_the_outer_loop_reaches_the_development_gate_and_opens_depth`：从 init 到 `awaiting_human_selection`，每轮只计划一次，每张票只记录一次；门槛处重复调用不改变状态；人工选择后 advance 完成 profile 开启和 baseline，然后对 Depth 后续轮次返回 `unsupported` |
| 2. 缺响应补齐后继续；并行 slot 一个成功一个失败仍合法收轮 | 通过 | `test_a_missing_response_waits_and_a_failed_slot_still_closes_the_round`（缺响应时重复调用返回同一 id，sequence 不变；补齐后绑定；4 张票 2 成功 2 失败，round 1 正常收轮）、`test_a_refused_response_returns_to_its_role_while_other_slots_proceed`、`test_the_selector_is_waited_for_and_only_an_invalid_choice_falls_back`、`test_a_failed_smoke_returns_to_apply_before_any_formal_run` |
| 3. 节点/收轮中断、重复/并发推进不重计数、不重分配、不重评估；Catalog 开/关都可恢复 | 通过 | `test_interrupted_cleanup_and_close_resume_once_with_or_without_a_catalog`（Catalog 开、关两种情况：记录后清理前中断，下一次调用立即重新交出 finalize；收轮提交后中断由 `resume_round_close` 完成；每轮计划一次、收轮一次、每票记录一次；持锁时并发调用返回 `busy` 且不写入；重复调用不执行任何步骤）、`test_an_inconsistent_reservation_is_reported_not_repaired` |

验证：全量 543 项通过。7 项变异检查全部被测试发现：去掉推进锁、已绑定的响应被重复绑定、Selector 缺响应时 fallback、忽略 smoke 失败、忽略未完成的清理标记、重试失败的 seed、重新绑定后不重置 smoke 状态。`git diff --check`、`bash -n` 和 Codex 同步检查均通过；CLI `advance --help` 和临时 campaign 中的首次调用正常。

真实运行只读检查（只调用步骤判断，替换写入函数，并核对 runs/、.slots、.worktrees 没有新文件）：

- SPIRAL（seq 247，第 8 轮进行中）：快照中 slot 2 仍预留给 `r0008-14-improve-L08`，但该 slot 的 ticket 文件已经不在（worktree 被人工移到 `.worktrees/recovered-SPIRAL-r0008-slot-2`）。advance 会返回 `blocked` 并说明原因，不会自动修复或重新分配。
- SPIRAL2（seq 820，Research in Depth，已 baseline）：返回 `unsupported`，列出现有命令，等待批次 12。

## 4. 限制

- slot 工作（setup、smoke、seed、finalize）仍由外层执行现有脚本；advance 只给出确切命令和完成条件。seed 在后台运行，进程如果在写出回执之前崩溃，advance 会一直报告该 seed 正在运行；这时需要外层按 `slot_reconcile.sh` 的现有流程处理。
- 工作 id 稳定，但请求文件内容会随状态变化（例如同轮其他票绑定了 intent），因此同一 id 可能对应更新后的 request_path。外层应按 id 去重。
- inherited 实现（replication/baseline）smoke 失败时返回被阻塞的等待项，由人工判断；实现记录为 `blocked`/`incomplete` 时，advance 会再次请求 apply，但不会自行取消票据。
- 正式评估已经开始、但没有结构化实现记录的旧票（批次 08 之前的单行确认）直接进入评估阶段；正式评估尚未开始的票必须先提供实现记录。
- 当 Selector 需要为多个 lineage 作答时，重复执行 close-round 会为同一个无效选择多写一行 `anchor_decision_rejected` 审计记录（原有行为）；fallback 只应用一次。
- Depth 的后续轮次、窗口结束与 Anchor 重选、Depth 中的人工动作和隐藏 confirmation 尚未接入 advance（批次 12）。
