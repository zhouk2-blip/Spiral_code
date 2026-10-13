# 批次 06 验收记录：为外部方法提供 approach 内磨合预留

- 基线：`e5f3653`。前置批次 03、04、05：均通过。
- 范围：外部方法首次引入后的 2–3 个后续名额（来自窗口原有的 20 个名额）、预留的兑现、退回和释放、防重置、终止依据、Search Policy 的轮次目标说明。不新增调度器或路线注册系统，不改变 Anchor 门槛和 recovery 规则。
- 授权边界：只使用临时 campaign；对 SPIRAL2 只读检查。

## 1. 核实到的差异

| 最终需求 | 服务器原状 | 本批结果 |
| --- | --- | --- |
| 本轮目标不限于瓶颈 | Search Policy 角色以瓶颈为主 | 角色说明：目标可以是性能、机制、模型适配、替代方法或集成；到期的 bottleneck_review 仍然优先 |
| 首次引入时在已有 approach 记录依据、适配问题、能力、区分问题、观测量、停止条件和预留数 | 无 | `research_approach.external_introduction`（`source_urls`/`asset_sha256` 作为稳定身份，2 或 3 个 `reserved_followups` 及理由） |
| 预留来自原 20 个名额；容量同时扣除已登记名额和未兑现预留；兑现只扣一次；执行前取消退回；路线结束或目标完成释放 | 窗口只统计已登记的 ticket | 窗口账本 `reservations`：`committed = used + outstanding`；跟进票兑现预留时总占用不变；执行前取消的票自动退回预留；路线 `ended` 或目标 `answered/achieved` 时通过 `window_releases` 释放；关窗时结算，并在历史中记录 `reservation_settlement` |
| 首次引入前要有容量容纳初次节点和全部预留，并为贡献义务留位 | 只有“最后位置必须包含 ablation”的规则 | 规划时在副本上按正式登记的方式试算；如果引入后占满窗口而贡献义务尚未满足，则拒绝 |
| 改名、重复引入、重建 approach 不重获额度；跨窗口不重复获取 | 无 | 身份（规范化 URL 和模型哈希）在 lineage 的所有窗口中查重，换名称冲突即拒绝；同一 approach 在新窗口不再获得初始预留 |
| 低分不能单独终止；终止要有证据 | 结束 approach 只需 reason | 结束带 `external_introduction` 的路线必须提供 `stop_basis`（硬约束不可满足、核心机制被反证、目标已完成、无受支持的下一步），并引用证据节点 |
| 预留用完后不自动续；recovery 分开计数 | — | 兑现上限为预留数，超出部分按普通名额计；recovery 仍不计入窗口名额 |

## 2. 修改内容

- schema：`research_approach.external_introduction`、transition 的 `stop_basis`、`exploration_window.reservations`/`reservation_settlement`、`work_plan.window_reservations`/`window_releases`。
- `scripts/policy_core/exploration.py`：新增 `identity`、`redeemed`、`outstanding`、`committed`、`introduced_identities`、`reserved_approaches` 和 `release`；`register` 负责预留的登记、兑现、释放和容量检查；`finish_window` 结算预留；context 中的 `remaining` 扣除预留，并给出 `reserved_followups`。
- `scripts/policy_core/campaign.py`：`_depth_tickets` 提前分配最终票号，由 `_reservation_changes` 生成预留和释放，并在副本上试算容量和贡献义务；`register_plan` 传入预留。
- `scripts/policy_core/research.py`：`STOP_CATEGORIES`，结束外部引入路线时检查 `stop_basis`。
- 角色和文档：`search_policy.md`、`agent_contracts/research_agents.md`、`docs/exploration-windows.md`；Codex 投影已同步。
- 测试：新增 `tests/test_approach_reservations.py`（6 项）。

## 3. 验收结果

| 验收条件 | 结果 | 证据 |
| --- | --- | --- |
| 1. 初次实验加预留的容量不足时拒绝；其他路线不能占用已预留容量 | 通过 | `test_initial_and_reserved_followups_must_fit_and_hold_their_capacity`（已用 18 时 1+2 超额被拒；已用 17 时可以引入，之后其他路线被拒，本路线跟进可用）；`test_an_outstanding_contribution_obligation_keeps_its_position` |
| 2. 兑现、取消、失败、重复提交、路线终止都不重扣、不漏退；改名不能重置 | 通过 | `test_redeem_cancel_fail_replay_and_end_are_each_charged_once`、`test_renaming_or_reintroducing_never_resets_the_opportunity`（含关窗结算和新窗口不再获得额度） |
| 3. 低分加 continuation 可以继续；反证和硬约束停止有效；Anchor 门槛没有放宽 | 通过 | `test_low_scores_continue_while_refutation_and_constraints_stop_and_the_anchor_bar_holds`、`test_ending_an_external_route_needs_evidence_not_a_low_score` |

验证：全量 513 项通过（383 s）；变异检查中，忽略未兑现预留使 3 项失败，取消兑现（重复扣减）使 2 项失败；文档测试、`git diff --check` 和 Codex 同步检查均通过。

SPIRAL2 只读检查：当前窗口 2（0 个 ticket）在没有 `reservations` 字段时正常加载和校验，`remaining=20`。另外观察到一个既有行为（不是本批引入）：窗口 2 开窗时没有记录贡献义务，下一次 plan 会把 7 个过期机制登记为必需的 ablation；按本批规则，这个义务在引入外部方法时会额外占用一个名额。

## 4. 限制

- approach 只在启用 Catalog 时存在；未启用时 portfolio 没有 approach，也就没有预留。
- 预留只随路线的初次实验一同授予；只声明 `external_introduction` 而不安排初次实验，不会产生预留。
- “优先安排未兑现的磨合”只体现在角色说明和 context 中，不由代码强制排序。
