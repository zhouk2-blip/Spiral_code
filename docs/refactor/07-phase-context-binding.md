# 批次 07 验收记录：按 plan/apply/Analyze 分工构建绑定上下文

- 基线：`015701e`。前置批次 04、05：均通过。
- 范围：plan 继承冻结任务和结构化障碍反馈、按阶段构建上下文、只压缩一次、ResearchStore 快照、Selector 上下文去重、共享角色规则、供 Loop 调用的请求接口。不新建 Loop，不更换模型调用框架。
- 授权边界：只使用临时 campaign；对 SPIRAL 的副本只读回放。

## 1. 核实到的差异

| 最终需求 | 服务器原状 | 本批结果 |
| --- | --- | --- |
| plan 只补实验细节，不改冻结方向 | 规则只写在角色文件中；冻结字段的拒绝已有（批次 01 测试过） | 共享规则写入 `agent_contracts/ticket_roles.md`；冻结字段的拒绝不变 |
| 方向不可行、证据不足或需改范围时，返回结构化问题，不暗中换实验；反馈有界 | 无结构化通道 | 新载荷 `plan_obstacle`（仅 Research in Depth）：`bind-intent` 取消未开始的票、清理 slot 并退回名额；下一次 Search Policy 请求带 `plan_obstacles`，必须逐个给出 `obstacle_dispositions`；同一方向在一个窗口内被障碍阻止两次后必须修改或放弃；中断后可重试恢复 |
| Discovery draft 从绑定的 method_proposal 推导 | 没有方法提案也能绑定 draft intent（批次 01 记录的缺口） | 未绑定方法提案时拒绝绑定 draft intent |
| apply 用完整的规范化方案，历史按引用读取 | apply brief 与 plan brief 的上下文相同 | `contexts.apply_context`：保留完整 `bound_intent` 和 hash、Parent 意图、评估条件、Blueprint/active Layer、continuation/recovery、文献和资产约束、`evidence_index`，以及只含直接证据节点的 `evidence_view`；不再携带 pending_intents、handoff、research_state 和 catalog 证据列表 |
| `compact_focus` 只压缩一次 | `agent_focus` 和 `_write_brief` 各压缩一次，第二次会丢掉 Parent 的 literature_review/method_change/continuation | `agent_focus` 返回原始 focus，由 `_write_brief` 统一压缩一次；`compact_focus` 改为幂等，回放工具重复调用也不会再丢字段 |
| 一次上下文构建复用同一个 ResearchStore 快照 | `compact_context` 读取两次 | 只读取一次（测试中计数为 1） |
| Selector 从 evidence_view 读取，删除 node_dossiers/curate_view | 两份重复视图 | 新请求只有 `evidence_view`（候选节点和 cluster）；已冻结的旧 reselection context 原样使用 |
| 共用规则写在运行时可达的共享文档 | draft/improve/debug 有 9 段完全相同的内容 | 提取到 `ticket_roles.md`，brief 的 `focus.artifacts.shared_role_rules` 给出路径；角色文件只保留各自职责；idea 和 Blueprint 不合并 |
| 供统一 Loop 调用的接口 | 无 | `graph_policy.ticket_request(paths, slot)`：按 idea → plan → apply 或 blueprint 写出下一个请求，replication/baseline 返回 None |
| Analyze 可使用批次 08 的实现记录 | — | 本批不伪造，留给批次 08 |

另外修正了一处计费：执行前因障碍取消的票，研究账户不再按保守预留扣除 oracle（原逻辑只在没有 slot 时才退款）。

## 2. 修改内容

- `scripts/policy_core/contexts.py`：新增 `apply_context`/`APPLY_KEYS`；`compact_focus` 幂等；单一 research 快照；删除 Selector 的重复视图。
- `scripts/graph_policy.py`：`_write_brief` 只压缩一次并在 apply 阶段使用 apply 上下文；新增 `PlanObstacleHandoff`（带 slot 清理标记和恢复）；`bind_intent_command` 按响应类型分派；draft 需先绑定方法提案；新增 `ticket_request`；Search Policy 请求带上 `plan_obstacles`；`next` 识别被中断的障碍清理；`_cleanup_blueprint_slot` 改名为 `_cleanup_unevaluated_slot`。
- `scripts/policy_core/handoffs.py`：新增 `due_role`。`exploration.py`：新增 `OBSTACLE_LIMIT` 和 `check_obstacles`，`sync_tickets` 同步障碍信息。`campaign.py`：规划时检查障碍上限。`agents.py`：检查障碍处置。`research.py`：未开始的取消不计费。
- schema：新增 `plan_obstacle` 和 `search_policy.obstacle_dispositions`。
- 文档和角色：新增 `agent_contracts/ticket_roles.md`；精简 draft/improve/debug；更新 anchor_selector、search_policy、`research_agents.md`、`program.md`、`docs/handoff-boundaries.md`、`redesign.md`；Codex 投影已同步。
- 测试：新增 `tests/test_phase_context_binding.py`（6 项）；更新 3 个旧测试（Selector 字段改读 evidence_view；两个 draft 测试先绑定方法提案）。

## 3. 验收结果

| 验收条件 | 结果 | 证据 |
| --- | --- | --- |
| 1. 冻结方向正确传递；非法改变 Parent/目标/机制被拒绝；障碍以结构化结果反馈 | 通过 | `test_an_obstacle_returns_the_task_to_planning_without_a_silent_swap`（未知证据被拒、中断后恢复、票取消、名额退回、已绑定 intent 后再报障碍被拒）；`test_the_search_policy_must_dispose_of_obstacles_and_a_direction_is_bounded`；非法改变的拒绝沿用批次 01 的测试 |
| 2. apply 的完整 Intent/hash 一致，只压缩一次，文献、观测和约束可访问 | 通过 | `test_apply_carries_the_full_intent_and_constraints_once_compacted`、`test_compacting_a_compact_focus_changes_nothing`、`test_one_research_snapshot_per_context_build` |
| 3. Discovery、Development、Depth 各自的约束保持有效 | 通过 | `test_a_draft_derives_from_its_bound_method_and_the_loop_asks_in_order`（Discovery）；apply 保留 Blueprint/active Layer（Development）；Depth 的方法替换和组合入口由已有测试覆盖 |

验证：全量 519 项通过（352 s）；变异检查中，恢复重复压缩使 2 项失败，取消障碍处置要求使 1 项失败；文档测试、`git diff --check` 和 Codex 同步检查均通过。

SPIRAL 副本只读回放：真实运行中的 Development 票 `r0008-14-improve-L08`（按旧协议绑定）的 apply 上下文完整保留 bound intent、Layer 范围、Blueprint 和 Parent 证据。体积只从 72 KB 降到 69 KB：主体是 intent 自己引用的直接证据节点（30 KB）和 Development Blueprint（25 KB），两者都按设计保留。Depth 票有 research state、catalog 证据和 handoff，缩减会更明显，本批没有在真实 Depth 票上测量。

## 4. 限制

- plan 障碍只在 Research in Depth 中开放；Discovery/Development 的确定性规划没有 Search Policy 消费障碍，仍按原协议处理。
- apply 阶段的实施障碍要等批次 08 的实现记录来表达。
- `ticket_request` 只覆盖评估前的请求；评估后的 molecular/analyze 以及收轮由批次 11 的 advance 统一处理。
