# 批次 03 验收记录：切换为单 Anchor 与统一候选池

- 基线：`6b93544`（批次 02 已验收）。前置批次 02：通过。
- 范围：Research in Depth 的选择契约。Development 的候选规则、equivalence margin 和排序不变；评分、任务安全、seed/oracle 隔离不变。
- 授权边界：只使用临时 campaign；对 SPIRAL2 只做只读回放。

## 1. 核实到的差异

| 最终需求 | 服务器原状 | 本批结果 |
| --- | --- | --- |
| 窗口 20 名额，跨 round/分支/代际共享；失败计数；执行前取消退款；Anchor/replication/recovery 不计；close-round 不重选、不补满 | 已实现（`exploration.py`） | 复用，未改 |
| 只维护一份 candidates，下限为 `mean_anchor − 0.03` | 0.004 等价层，加上带 `potential_basis` 的 0.03 潜力层（`potential_candidates`、`waived_gates`、`gap_to_*`） | 只保留一个池：`score_tolerance=0.03`，`score_floor` 固定相对正式 Anchor；删除 potential 分层、waived_gates 和分差转换 |
| Selector 区分事实与假设；选择较低分候选要说明取舍和具体后续检验 | 只有通用 rationale；潜力需 `potential_basis` | 窗口选择必须提供 `selection_evidence`（`observed_facts`、`unverified_hypotheses`、`evidence_node_ids`）；低于正式 Anchor 或最高分候选时还要 `score_tradeoff` 和 `follow_up_test`；agent 定义列出六个理由方向 |
| fallback 按分数、源码复杂度、节点 ID 排序；空池不提升 | fallback 先按 waived_gates 优先级排序 | 删除 waived_gates 优先级；空池仍需人工 `select_anchor` 或 `stop_research_in_depth` |
| 人工选择用 `selection_rationale` | 超出 0.004 时要求 `potential_basis` | `potential_basis` 被 schema 拒绝；`select_anchor` 必须给出 `selection_rationale`；基础门槛、配对安全和 0.03 下限不变 |
| 彻底删除 trial | schema、校验、`_anchor_outcome`、`_apply_anchor`、reselect、context、dashboard 中都还有 trial/depth_selection 兼容分支（当前代码已不再生成 trial） | 全部删除：action 枚举、`trial_candidates`、`anchor_trial`、`depth_anchor_selection`、`potential_basis` 定义；lineage 不再写 `anchor_trial`；dashboard 只标注正式 Anchor 路径 |
| 新契约身份检查，迟到的旧结果不能写入 | 无 | 窗口 shortlist 带 `contract: depth-single-pool-v1`；没有该标识的 shortlist 不能被校验或消费。新 shortlist 冻结为 `...-window-WWWW-selection.json`；旧的 `...-reselect.json` 记入 `policy/protocol_switches/`，不再读取，因此旧请求的迟到响应无路可回。Depth 轮内旧协议冻结的 pending 选择以 `source: protocol_switch` 收轮，正式 Anchor 不变；遗留的 `anchor_trial` 移入 lineage 的 `protocol_switches` |
| Analyze 不加 promising/research_potential | 无此字段 | 保持 |

服务器切换检查：SPIRAL2 没有 `anchor_trial`、没有 pending 选择、没有旧契约的 reselect shortlist；窗口 2 开放且 0 个 ticket；没有相关进程在运行。没有需要终止的任务。完成的实验和日志保持只读，未改动。

## 2. 修改内容

- `scripts/policy_core/campaign.py`：
  - 新增 `DEPTH_SCORE_TOLERANCE`、`DEPTH_SELECTION_CONTRACT` 和 `RETIRED_SELECTION`。
  - `_build_window_shortlist` 改为单池；新增 `_window_basis_rejection`；`_anchor_rejection`、`resolve_anchor`、`_fallback_anchor`、`_anchor_outcome` 和 `_apply_anchor` 去掉 trial/potential 分支。
  - `close_round` 以 protocol switch 关闭旧协议的 Depth pending 选择；`open_exploration_window` 退役遗留 trial。
  - `reselect_anchor` 只接受新契约；人工选择改用 `selection_rationale`；`require_anchor_reselection(require_ended=...)`。
- `scripts/policy_core/exploration.py`：开窗时不再写 `anchor_trial`。
- `scripts/policy_core/agents.py`、`contexts.py`：Selector 校验只针对窗口 shortlist；删除无效的 trial context 代码。
- `scripts/graph_policy.py`：`reselect-anchor` 使用新冻结文件名并记录协议切换；Depth pending 选择不再调用 Selector。
- `schemas/research_protocol.schema.json`：删除 trial/potential 定义和字段，新增 shortlist 契约字段和 `selection_evidence`（有针对性的编辑，+19/−197 行）。
- `dashboard/server.py`：只标注正式 Anchor 路径。
- 文档和角色：`docs/exploration-windows.md`；`contract.md`、`agent_contracts/research_agents.md`、`.claude/agents/anchor_selector.md`、`redesign.md` 中重复的 Selector 规则段统一替换为同一新段落；Codex 投影已同步。
- 测试：重写 6 个编码旧行为的测试，新增 CLI 切换测试，fixtures 新增 `window_decision`。

## 3. 验收结果

| 验收条件 | 结果 | 证据 |
| --- | --- | --- |
| 1. Anchor=0.600 时 0.570 通过、0.569 被排除；窗口最高分上升不改变边界 | 通过 | `test_one_pool_admits_scores_within_tolerance_of_the_formal_anchor`：最高分从 0.65 升到 0.9，`score_floor` 和候选不变；有配对任务回退的节点即使分数最高也被排除；`selection_evidence` 和低分取舍规则生效 |
| 2. 普通收轮不改 Anchor/window；选定后只开新窗口，不额外增加 round | 通过 | `test_early_end_is_boundary_only_and_new_window_does_not_advance_round`（新增 Selector 来源断言）、`test_rounds_restart_and_wide_branching_share_twenty_positions`、`test_reselection_freezes_context_restarts_idempotently_without_round_advance` |
| 3. 旧 trial/potential action 和迟到结果被拒绝；合法请求仍可恢复；Development 行为不变 | 通过 | `test_retired_trial_and_potential_contracts_cannot_change_the_anchor`、`test_cutover_retires_a_boundary_frozen_by_the_old_protocol`（旧文件和迟到响应字节不变，未被消费）、`test_a_depth_selection_frozen_by_the_old_protocol_keeps_the_formal_anchor`、`test_development_refuses_retired_trial_actions_and_keeps_its_contract`；Development shortlist 形状和上限测试、全流程 e2e 通过 |

真实数据只读回放（SPIRAL2，无写入）：窗口 2 的 `anchor_mean=0.5965`，`score_floor=0.5665`，候选只有正式 Anchor `n-1744a1494180`。窗口 1 的 6 个节点都在下限以下，与当时人工保留 Anchor 的决定一致。

## 4. 限制

- `mean_leader` 仍作为描述字段保留在 Depth shortlist 和报告标签中，不参与准入。
- Selector 的 context 仍包含重复的 `node_dossiers`/`curate_view`（由批次 07 处理）。
- 外部方法的磨合预留（批次 06）尚未实现；当前窗口容量只计已登记的票。
