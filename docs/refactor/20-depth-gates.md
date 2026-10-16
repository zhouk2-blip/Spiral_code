# 批次 20 验收记录：放宽 Research in Depth 的流程门槛

- 基线：`7f6ac59`（批次 19）。来源：约束审计中对研究限制最大的流程规则，按用户要求放宽。基准完整性相关的约束不变：oracle 预算、任务无关的候选代码、隐藏的确认 seed、从头生成、离线运行。
- 授权边界：只改代码、测试和文档，没有推进 SPIRAL/SPIRAL2。

## 改动

1. **Anchor 资格不再要求机制"已确认"。** 窗口 shortlist 和人工选择保留以下门槛：
   - 同一 lineage、同一 epoch；
   - 3 个 seed 完整，receipt 有效；
   - 与 Anchor 的配对比较完整，各任务没有明显退步；
   - 均值不低于 Anchor 减 0.03。

   被否定或结论不确定的机制，只说明当初的预测没有成立，不影响按分数选择该节点。
2. **机制被否定的节点可以继续当 Parent。** 条件是提供 continuation，且可测试、约束可满足。recovery 仍然只修技术故障，不修复被否定的机制。
3. **去除实验义务改为建议性。** 它不再占用最后几个位置，也不再阻止提前结束窗口。上下文仍通过 `ablation_required` 和 `ablation_satisfied` 提示。窗口里如果出现明显更好的节点，Search Policy 可以提前结束窗口，让 selector 采用它。
4. **停滞或进展受阻时的 bottleneck review 改为建议性：**
   - 上下文字段改名为 `bottleneck_review_recommended`；
   - Search Policy 不提供 review 也能规划；
   - improve Ticket 不再被强制要求文献审查。

   主动提供的 review 仍会校验。文献审查的其他触发条件不变：`literature_basis`、`method_change`、新资产、新依赖。
5. 每 8 个动作一次的进展复核（只需写决定和理由）保持不变。

## 验证

- 原来锁定旧门槛的测试改为验证新行为，并新增 2 项（另有 1 项由旧测试改写）：
  - 被否定机制的节点按分数进入候选；
  - 窗口可以在没有建议探针的情况下提前结束；
  - 停滞不再强制要求 bottleneck review，提供的 review 仍会校验。
- 变异检查：分别恢复 campaign、exploration、literature、graph_policy、contexts 中的旧门槛，每次都有测试失败。
- 全量 568 项通过（批次 19 的 566 项加新增 2 项；另有 9 项原有测试改为验证新行为）。
- 文档已同步：`anchor_selector.md`、`improve.md`、`search_policy.md`、`research_agents.md`、`contract.md`、`exploration-windows.md`，以及 Codex 侧的 agent 定义。
