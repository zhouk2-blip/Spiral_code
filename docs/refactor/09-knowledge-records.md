# 批次 09 验收记录：用统一发现记录接通 Curate 到 Search Policy

- 基线：`e19fc16`。前置批次 08：通过。
- 范围：Evaluate → Analyze → Curate → Search Policy 的分层、Curate 的显式修订、统一发现记录、新知识的单一主表示，以及发现→交接→研究目标的 ID 追溯。不改变评分、候选、窗口、贡献条件和人工边界。Curate 双模式与取消固定轮数复查由批次 10 处理。
- 授权边界：只使用临时 campaign；对 SPIRAL2 只读重建 Catalog（`build` 只读，未 stage/publish）。

## 1. 核实到的差异

| 最终需求 | 服务器原状 | 本批结果 |
| --- | --- | --- |
| Analyze 是五层单节点解释的原始来源；Curate 默认引用 | Catalog 在没有 review 覆盖时已经采用 Analyze 的 `evidence_interpretation`；但 Curate 的 `interpretations` 会整体替换节点解释，且不留记录（SPIRAL2 有 90 次此类整体覆盖） | 新 Curate 响应不得整体替换已有 Analyze 解释（context 标记 `analysis_interpreted`）；改一项结论必须用 `catalog_review.revisions`：节点、层、当前状态、新结论、证据、原因、条件。Catalog 条目保存修订历史（旧结论、新结论、证据、原因、条件、review hash），节点报告字节不变；同一 review 重复构建不会重复追加 |
| lessons/open_questions/removable_mechanisms 统一为发现记录 | 三种列表分别存放，形状各异 | `knowledge.findings_from_report`：新的 `findings` 字段，加上对旧列表的边界转换（保留原 ID 公式），统一为同一种记录（稳定 ID、kind、content、来源、条件、状态）；Catalog 的 `handoffs` 存放这些记录（字段名为兼容保留）；context 的 handoff 通过 `knowledge.as_finding` 把历史形状规范化为发现记录 |
| handoff 和规划按 ID 引用 | Search Policy 的 `curate_findings_used` 只接受 cluster ID | 也接受发现 ID（`evidence_index.handoff_ids`）；研究目标/approach 新增 `finding_ids`，`ResearchStore.update` 校验其存在 |
| 新知识采用一种主表示；旧 cluster 只读 | `cluster_updates` 是 Curate 的必填项 | 启用 Catalog 时 Curate 不再需要 `cluster_updates`；未启用 Catalog 的旧 campaign 仍以 cluster 为主表示并要求提供；已有 cluster 文件和 `evidence_view.clusters` 仍可读 |
| 处理覆盖状态与机制支持程度分开 | 已有 `unread/needs_recheck/inspected_unresolved/interpreted`，与 claim status 分离 | 复用，未改 |
| 版本固定、来源 pin、幂等 receipt，旧增量重试不覆盖更晚的复查 | 已有（`finish_round` 的 receipt 和 `already_published`） | 复用；修订必须写明当前状态，过期的修订被拒绝 |

## 2. 修改内容

- 新增 `scripts/policy_core/knowledge.py`：`findings_from_report`、`finding_id`/`legacy_id`、`as_finding`、`apply_revisions`。
- `catalog.py`：构建时应用修订并携带修订历史。`reviews.py`：`finish_round` 写入统一发现记录。`contexts.py`：发现视图；Curate 观测带上 `analysis_interpreted`。`agents.py`：Curate 校验（模式相关的 cluster 要求、禁止整体替换、修订和发现的来源）；Search Policy 接受发现 ID。`research.py` 和 `graph_policy.py`：校验 `finding_ids`。
- schema：`curate_report.findings`（`cluster_updates` 改为可选）、`catalog_review.revisions`、`research_goal/research_approach.finding_ids`。
- 角色和文档：curate、analyze、search_policy 和 `agent_contracts/research_agents.md`；Codex 投影已同步。
- 测试：新增 `tests/test_knowledge_records.py`（6 项）；把一个集成测试从整体覆盖迁移到显式修订（同一场景、相同断言）。

## 3. 验收结果

| 验收条件 | 结果 | 证据 |
| --- | --- | --- |
| 1. 不重填 Analyze 也能入库并供 Search Policy 引用；跨实验反例形成综合修订，原报告字节不变 | 通过 | `test_analyze_is_cited_and_a_cross_experiment_revision_keeps_the_original`；迁移后的 `test_counterexample_redirects_to_a_combination_without_completing_goal` |
| 2. 发现→handoff→研究目标可追溯同一个 ID；贡献、组件归属和目标检查仍然有效 | 通过 | `test_a_finding_keeps_one_id_through_handoff_and_research_goal`；贡献、composition 和目标完成的已有测试全部通过 |
| 3. 重复旧增量不重复入库、不覆盖新版本；旧 cluster 和报告可读 | 通过 | `test_repeating_a_close_neither_reingests_nor_overwrites`、`test_legacy_lists_keep_their_ids_and_stored_records_read_as_findings`、`test_a_revision_must_name_the_claim_it_replaces` |

验证：全量 529 项通过（337 s）；变异检查中，让修订失效使 2 项失败，取消整体替换保护使 1 项失败；`git diff --check` 和 Codex 同步检查均通过。

SPIRAL2 只读重建（299 s，未写入）：197 个条目除新增的空 `revisions` 字段外全部不变，553 条历史 handoff 校验通过，Search Policy 视图把它们规范化为 `open_question`/`lesson` 发现记录。由于新增字段，下一次真实发布的 Catalog 版本号会变化。

## 4. 限制

- 发现记录仍存放在 Catalog 的 `handoffs` 键下（为兼容保留名称），没有另建并行存储。
- 只对本轮新节点（带 `analysis_interpreted` 标记）禁止整体替换；历史复查的范围规则由批次 10 处理。
- Anchor Selector 的 `curate_findings_used` 仍只接受 cluster ID。
