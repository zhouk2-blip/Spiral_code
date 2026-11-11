# 批次 28（P1）验收记录：Research in Depth 不做局部调参

- 基线：`2bf2a6c`（批次 27 之后）。来源：[单轮提速与研究知识树设计](../2026-11-05-round-speed-and-knowledge-tree.md) 第 4.3 节；用户要求“improve agent 的 prompt 里要禁止那种局部调参的无用功”，Search Policy 负责决定下一轮探索和改进的方法。
- 授权边界：只改代码、测试、提示词和文档。没有推进 SPIRAL/SPIRAL2，没有启动正式实验。SPIRAL2 只做了只读检查。

## 改动

1. **代码：任何 Parent 上的数值重调都会被拒绝。**
   - 原规则是“每个 Parent 允许一次 `parameter_adjustment`，重调之后不能再重调”（`exploration.check_retunes`）。现改为 `exploration.refuse_retunes`：凡是声明 `mechanism_change.relation = parameter_adjustment` 的新组合位置一律拒绝，Anchor Parent 也不例外，因为 Anchor 上的位置同样可能带 continuation。
   - `_check_mechanism_change` 中“重调之后不能再重调”的分支已删除，因为新位置已不可能是重调。
   - 历史记录仍然有效：schema 的 enum 保留了 `parameter_adjustment`，并加上说明；历史上的重调节点仍可以通过机制层面的改动作为 Parent。
   - 这条检查放在 `check_continuation` 之后，所以 refuted Parent 上的重调仍然先得到原来那条“refuted its mechanism”的报错。
2. **提示词：改动必须是算法或结构层面的。**
   - `.claude/agents/improve.md` 新增 “Algorithmic and structural changes only” 一节，列出禁止的局部调参：只改数值参数、硬编码常数或分子/子结构名单、为了让候选含有或避开某种元素或子结构而加的 filter/gate、针对某个 Objective 表现定制的规则。同时列出允许的方向：提议算子、选择/采集/分配规则、代理模型或分子表示、反馈/记忆/回放结构、搜索流程、整体方法替换或机制融合、结构组件的 ablation。新机制自身的参数要在评估前一次定好并说明理由。如果冻结的任务实质上是调参，improve 返回 `requires_scope_change` 类型的 plan obstacle，不去实现。
   - `.claude/agents/search_policy.md`：Search Policy 负责决定下一轮探索和改进什么，每个位置必须是算法或结构层面的改动，不能安排局部调参；同一轮的位置方向不同，刻意重叠时要写 `parallel_rationale`。relation 列表中去掉了 `parameter_adjustment`，原来“每个 Parent 允许一次重调”的说法删除。
   - Codex 版本由 `scripts/sync_codex_agents.py` 重新生成。
3. **合约与文档：** `agent_contracts/research_agents.md`（improve 和 search_policy 两节）、`contract.md`（Research Graph Protocol）、`docs/exploration-windows.md` 同步修改。

## 验证

- `tests/test_exploration_windows.py`：原来的 “numbers are retuned once per parent” 改为 `test_a_numeric_retune_is_not_a_research_position`。它覆盖三点：普通 Parent 和 Anchor 上的第一次重调都被拒绝；历史重调节点仍能读取；历史重调节点可以通过 `different_mechanism` 作为 Parent。refuted Parent 的原有测试不变，仍然通过。
- `sync_codex_agents.py --check` 通过。
- SPIRAL2 只读检查：历史 Search Policy 回答中只有 1 个位置声明过 `parameter_adjustment`（`search_policy-08dab82e15e4`），由于 enum 保留，它仍能通过 schema；当前唯一未结束的 ticket 的 relation 是 `obstacle_intervention`，不受影响。新规则只在之后的组合入库时生效。
- 全量测试（排除 `tests/test_spiral2_replay.py`，原因同批次 27）：633 项中 632 项通过。唯一的失败是当时尚未提交的 K1 命令行测试：运行期间该测试和 CLI 正在修改，属于编辑冲突；修改完成后单独运行通过，并在批次 29 的全量测试中复核。P1 相关的 `test_exploration_windows`、`test_documents`、`test_agent_contracts` 共 132 项全部通过。
