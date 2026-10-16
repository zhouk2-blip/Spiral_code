# 批次 19 验收记录：修复 Research in Depth 中 6 个与设计意图不符的限制

- 基线：`880705b`（批次 18）。来源：对 Research in Depth 全部约束的只读审计。以下 6 项与文档或设计意图不符，经抽查确认。
- 授权边界：只改代码、测试和文档，没有推进 SPIRAL/SPIRAL2。

## 修复

1. **oracle batch 大小在 Depth 阶段永远无法更改。** 错误信息说"更改会开启新 epoch"，但实际上没有任何入口能开启新 epoch。
   - 现在：窗口开始、还没有位置被占用时，Search Policy 的上下文给出 `open_profile_epoch=true`。若选择不同的值，就开启新的 profile epoch，下一轮先在全部 Search Seed 上重新评估 Anchor。基线采用后，这个窗口的 Anchor 和 epoch 一并更新，子节点从新基线出发。
   - 窗口内已有位置被占用后，batch 大小保持冻结，错误信息改为如实说明。
2. **去除实验义务混入自由文本目标。** close-round 构建视图时没有 catalog，于是退回到 Anchor 的自由文本组件名，这些目标永远无法被满足。
   - 现在：开启 catalog 时，close-round 的视图带上当前 catalog。catalog 窗口只保留 `m-` 机制 ID，SPIRAL2 窗口 2 里的 6 条文本目标会在下次打开窗口时被清除。
3. **超过 slot 数的 portfolio 位置被静默丢弃。** 现在会拒绝，并作为带原因的 rejection 退回 Search Policy。
4. **执行前取消的 Ticket 被计为已完成动作。** 这会推动停滞计数，导致强制审查。现在只有真正开始执行的 Ticket 才计数。
5. **Depth 的 replication 和 recovery 缺少 `mechanism_ids`，准入时被拒。** 现在自动继承被重跑或被修复节点的机制：优先取原意图中的 ID（recovery 必须复用原意图），其次取 catalog 中的分配。这只在 Research in Depth 生效；Discovery 和 Development 的 recovery 不受影响，第一版曾经影响到它们，被 `test_closed_loop` 发现。
6. **用正则禁止签名中出现 and、plus、逗号、&。** 这会拒绝正常的描述。现在删除这个过滤，"一个子节点一个连贯机制"保留为指导原则。

## 验证

- 新增 7 项测试，覆盖上述 6 项修复，其中第 1 项有单元测试和完整 advance 流程测试各一项。7 项变异检查全部被测试发现。
- 全量 566 项通过（批次 18 的 559 项加新增 7 项）。
- 文档：`search_policy.md`、`research_agents.md` 关于 batch 大小和 portfolio 长度的说明已更新，Codex 侧的 agent 定义已同步。
