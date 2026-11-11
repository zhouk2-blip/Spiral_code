# 批次 37（I1b）验收记录：Research in Depth 的 improve 一次完成 plan 和 apply

- 基线：`468a9bb`（批次 36 之后）。来源：[单轮提速与研究知识树设计](../2026-11-05-round-speed-and-knowledge-tree.md) 第 4.2 节；用户原话：“请求生成、方案绑定、实现完成这三步，在目前有 advance 的情况下能否就变成一步，就是把不同的计划分发到不同的 slot，确认它们是不同的方向”。
- 授权边界：只改代码、测试、提示词和文档。没有推进 SPIRAL/SPIRAL2。开关默认关闭，SPIRAL2 中已有的 ticket 不受影响。

## 改动

1. **开关 `single_phase_implement`**（研究设置，默认关闭）：打开后，plan 会把 Research in Depth 中新建的 improve 和 ablation ticket 标记为 `single_phase`。这个标记在规划时写入 ticket，所以中途切换开关不会改变已经在跑的 ticket。research_ticket 的 schema 增加了这个字段。
2. **新的 `implement` 阶段**（`handoffs.request_phase`）：
   - 只要 ticket 是 `single_phase`，它就只有这一个阶段，在评估前一直是 implement。
   - 回答写在 `responses/<ticket>-improve-implement.json`。
   - brief 的 `payload_kind` 为 `implement_response`。
   - brief 使用完整的规划上下文，并带有 worktree，因为 setup 先于研究 agent 完成（批次 36）。
3. **`bind_implement_command`**（同时提供命令行 `graph_policy.py bind-implement`）：
   - 回答是 plan obstacle 时，按 plan 的方式绑定：取消 ticket，退回 window 名额。
   - 否则先校验 `implement_response`（必须同时有 `research_intent` 和 `implementation_record`），再依次绑定：
     - intent：复用现有的 intent 校验和 journal；与已绑定的相同时视为已绑定；不同时，在正式评估前算作新的 revision。
     - 实现记录：`ticket_id` 和 `intent_hash` 由代码根据刚绑定的 intent 填入，再走现有的实现记录校验，逐项对照实际文件和代码 Parent。
   - 每次绑定的回答指纹都记录在 `policy/implement_bindings/<ticket>.json`。advance 用它判断某个回答是否已经绑定过。
4. **方向不重复只检查一次：** `single_phase` ticket 的上下文不再带 `pending_intents`。方向是否重复，已经在 Search Policy 的组合入库时检查过（批次 28 之前就有的 `research.py` 检查）。这样 brief 不会因为其他 slot 先绑定而重新生成（原分析：224 个 improve ticket 中有 66 个出现过多个 plan 请求指纹），绑定时也不会因为 `pending_intents` 被拒。
5. **不变的部分：** intent 仍在 smoke 和正式评估之前绑定，并在 Candidate seal 时冻结；smoke 失败、或者实现记录为 `blocked` / `incomplete` 时，回到同一个 implement 阶段，在同一路径修正。Discovery、Development 和 recovery 仍然保留 plan 和 apply 两个阶段。
6. **提示词与文档：**
   - `ticket_roles.md` 新增 “Implement: plan and apply in one request” 一节；`improve.md` 新增 `implement` 一节。
   - `program.md` 的分派表新增一行。
   - Codex 版本已重新生成。

## 验证

- `tests/test_advance_loop.py` 新增 1 项端到端测试：走完 Discovery 和 Development，由人选定 lineage 并进入 Research in Depth，然后打开开关。
  - improve ticket 只收到一个 implement 请求，`payload_kind` 为 `implement_response`，回答路径以 `-improve-implement.json` 结尾。
  - 这个 ticket 记录完成后，没有任何 plan 或 apply 请求；`intent_bound` 和 `implementation_recorded` 事件各出现一次；implement journal 存在；advance 执行了 `bind <ticket>:improve:implement`。
  - 测试用的 Operator 新增 implement 回答：先做 plan 的 intent，再完成实现，并去掉记录中的 `ticket_id` 和 `intent_hash`。
- 完整全量测试（含 `tests/test_spiral2_replay.py`，去掉 Slurm 作业环境变量）：678 项全部通过（284 秒）。
