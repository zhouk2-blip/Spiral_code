# 批次 26 验收记录：干预失败不等于方向结束，取消 ablation 比例

- 基线：`49fd4ca`（批次 25 之后）。来源：用户要求修正 Research in Depth 中“实验失败就关闭整个方向、反复从 Anchor 重开”的行为，并取消 ablation 的比例分配。以服务器代码为准，复用批次 19、20 已放宽的门槛。
- 授权边界：只改代码、测试和文档。没有推进 SPIRAL/SPIRAL2，没有启动正式实验，没有修改本地副本。SPIRAL2 只做了只读检查，检查脚本拦截了所有写操作。

## SPIRAL2 中观察到的问题（只读）

- 84 个 approach 中有 81 个已结束，其中 68 个只做过 1 次实验。只有 9 个带 `stop_basis`，即带外部引入的路线。其余结束只需要一句理由，例如“中间预测失败”。
- 115 个 Depth 实验中有 46 个是 ablation（40%）。最新一次 Search Policy 在 `allocation_rationale` 里先引用了“一半 structural、四分之一 probe/ablation、四分之一 conservative”的先验，再说明为何偏离。
- 已登记的 falsifier 常写成路线终止条款，例如“低于 +0.002 就结束这个 recipe，任何结果都不能挽救”。Analyze 提示词也要求它“解释路线为何必须停止”。
- 当前 catalog 的 159 个条目中，158 个 `latest.mechanism_result` 为 confirmed，只有 1 个是 refuted。可见多数路线是因为分数没有改善而结束，并不是机制被否定。13 个被否定的 Depth 节点中，只有 1 个后来被用作 Parent。

代码层面，批次 20 已经允许 refuted 节点经 continuation 作为 Parent。真正一刀切的是提示词和契约里的“Stop refuted or unsupported routes”，以及结束 approach 时不要求任何范围证据。

## 改动

1. **冻结与防刷分护栏保留，并补上换名和调数。** 已绑定的 Intent、参数、观测、falsifier 和评估配置仍不可改写。continuation 新增必填的 `mechanism_change`，在 `exploration.check_continuation` 中检查：
   - `relation` 取 `different_mechanism`、`obstacle_intervention`、`extends_parent_mechanism` 或 `parameter_adjustment`，并给出 `parent_mechanism`、`child_mechanism`、`distinction`（为什么不是换名或调数）和 `inherited_capabilities`。
   - Parent 机制被否定时，只接受 `different_mechanism` 或 `obstacle_intervention`。`different_mechanism` 的 `mechanism_ids` 若只包含 Parent 已测过的 identity，会被拒绝（换名不是新机制）。
   - 每个 Parent 只允许一次 `parameter_adjustment`，统计范围包括历史节点、当前 ticket 和同一 portfolio。调参节点不能再接调参。
   - 继承能力只能引用 Parent 或其代码祖先，且不能是机制未执行或未经 Analyze 的节点，即不能声称继承尚未实现的能力。
   - 绑定 Intent 时，`different_mechanism` 不得沿用 Parent 的 `mechanism_signature`（忽略大小写和标点）。
2. **原始失败结论随 Child 保留。** ticket 新增 `continuation_parent`，记录规划时 Parent 的 mechanism_result、是否技术失败、eligibility、均值和配对差、mechanism_ids、signature，以及 Parent 自己的 continuation 关系。Child 同时保留 Parent、机制变化和代码继承关系。
3. **四种结果分开记录，“干预失败”与“方向结束”分开。**
   - `ResearchStore.update` 中，任何 approach 或 goal 转为 `ended` 都要有 `stop_basis`。它包含 category、已知 evidence_node_ids、reason，以及新增的 `scope`：说明证据为什么覆盖整个方向，而不只是被测试的干预。原来只有外部引入的路线才需要。
   - `core_mechanism_refuted` 必须引用科学否定的证据：被引用节点的结果是 refuted，或在 direct_behavior、downstream_behavior、contribution 层有 counterexample，且执行层不是 counterexample。只有分数下降或技术失败的节点会被拒绝。
   - approach 用 `goal_completed` 结束时，其 goal 必须已在本次或之前 answered/achieved。goal 本身不能用 `goal_completed` 结束。
   - suspend 和 block 仍然只需要理由。历史上已结束的路线不重新校验。
4. **条件性后续方向。** approach 可以记录 `contingent_followups`（trigger、next_mechanism、expected_observable、stop_condition）。它们不授权任何运行。结果出来后，由 Search Policy 对照真实证据复核，并作为新 position 注册，带新的 continuation 和 Intent。
5. **有依据的纵向继续。** 同一 lineage、当前 epoch、评估和 Analyze 完整的节点都可以作为 Parent。分数低于 Anchor、不在 Anchor 候选内、或只有性能上的 task_safe 回退，都不会单独禁止继续。新测试覆盖这三种情况同时出现的节点。无可检验调整时的报错改为只拒绝该 position，不再写“stop a route”。
6. **取消 ablation 比例。**
   - 删除 `_SETTING_DEFAULTS` 中的 50/25/25 和“权重之和为 1”的校验。`deep_research_default_role_weights` 仍可读，但标为 deprecated 并被忽略，这样 SPIRAL2 冻结的 settings 和 `settings_hash` 不变（已只读核对）。
   - 示例配置和 `campaign_settings.mycamp.json` 删去该项，做法与 `recovery_attempt_limit` 先例相同。
   - Search Policy 的上下文不再有 `role_weights`。
   - portfolio 的 `role` 改为可选的旧标签，并被忽略：Depth ticket 的 role 等于 kind，标签不能再把 improve 变成 ablation。
7. **ablation 由 Search Policy 按问题安排。**
   - `kind: ablation` 或 `intervention_direction: validate` 的 position 必须带 `ablation_basis`：question、evidence_gap（附 evidence_node_ids）、decision_effect。
   - 启用 catalog 时，若每个目标机制在该 Parent 上都已有适用的贡献证据（新函数 `catalog.answered_contribution`，基于 `contribution_status`），该 probe 会被拒绝并退回 Search Policy。只要有一个目标没有适用证据，问题就仍然开放。unresolved 的结论不算已回答。
   - 窗口内的 `ablation_required` 建议保持不变，只说明它不是每轮配额。
8. **improve 只做冻结任务。** Depth 的 improve ticket 若没有冻结 direction，绑定 `remove` 或 `validate` 会被拒绝，需要时应返回 `requires_scope_change` 的 plan obstacle。Search Policy 冻结的 `remove` 仍然可以。
9. **提示词与文档同步。**
   - `search_policy`、`improve`、`analyze`、`anchor_selector`（Codex 版本由 `sync_codex_agents.py` 重新生成）。
   - `research_agents.md`、`ticket_roles.md`、`contract.md`、`program.md`、`redesign.md`、`docs/exploration-windows.md`。
   - Analyze 只说明本次结果解决了哪个干预、对 approach 还留下什么，不把单个 falsifier 扩大成整条路线的结论。
   - 缺少贡献证据时，贡献保持“不确定”，不能为了少做 ablation 而宣称已验证。

## 验证

- 新增 12 项测试：
  - `test_exploration_windows` 6 项：refuted Parent 的四种关系、低分且 task 回退的 Parent、继承能力、调参次数、kind 即 role、ablation_basis。
  - `test_research_process` 2 项：方向结束的范围证据、条件性后续不授权运行。
  - `test_agent_contracts`、`test_research_catalog`、`test_campaign_state_machine` 各 1 项。
  - `test_research_campaign_integration` 1 项（托管 campaign）：上下文无 `role_weights`；已回答的 ablation 被退回 Search Policy，且附带 response_path；improve 不会自行变成 probe。
- 原有测试的 fixture 改为新契约：depth policy 去掉 role，ablation 带 basis；continuation 带 mechanism_change；结束路线带 scope。原测试中“refuted Parent 上只调温度”的 continuation 改为 obstacle_intervention，因为它正属于新规则要拒绝的情况。
- 变异检查：逐条撤销 21 条新规则，每次都有测试失败。
- SPIRAL2 只读检查：
  - 37 个历史 search_policy 响应全部仍通过 schema 校验；
  - 冻结 settings 重新规范化后 hash 不变；
  - 新上下文约 3.27 MB，不含 `role_weights`；
  - 当前 3 个 ablation ticket 的目标在 Anchor 上没有已适用的贡献证据，所以不会被新规则拒绝。
- 全量 598 项通过（基线 586 项加新增 12 项），约 11 分钟。
