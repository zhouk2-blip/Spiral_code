# 批次 12 验收记录：用 advance 跑通 Research in Depth、人工门槛与 confirmation

- 基线：`dd22ab8`。前置批次 11：通过。
- 范围：在批次 11 的唯一入口上接通 Depth 的普通轮次、窗口结束与 Anchor 选择、人工门槛等待、隐藏 confirmation 和 campaign 已结束的结果。候选池（批次 03）、窗口预算与磨合预留（批次 06）的规则不变，不恢复 trial/potential/literature_follow_up。
- 授权边界：只使用临时 campaign 和合成数据；对 SPIRAL、SPIRAL2 仅做只读的步骤判断（替换写入函数，并核对没有新文件）。

## 1. 核实到的差异

| 最终需求 | 服务器原状 | 本批结果 |
| --- | --- | --- |
| 同一个 advance 完成 Depth 正常轮次、窗口选择和确认 | 批次 11 对 Depth baseline 之后的边界返回 `unsupported` | `unsupported` 状态删除。advance 在已收轮的边界依次判断：人工门槛 → 已结束窗口的 Anchor 选择 → 收轮 → 计划；Depth 普通轮次与其他阶段走同一条路径 |
| 普通收轮不改 Anchor/窗口；容量用尽或合法提前结束，先完成贡献义务/settled 检查再交给 Selector；选择后开新窗口不增加 round | 规则已在 `close_round`（20 个位置用完后 `end_window`）、`plan`（`window_end`）和 `reselect_anchor_command` 中 | 复用这些规则。窗口为 `awaiting_selection` 时 advance 调用 `reselect-anchor`（冻结 shortlist 和 context，等待 Selector，校验或 fallback，开新窗口，不增加 round）。计划步骤的标识带上窗口号，同一 round 在新窗口里重新计划不会被误判为无进展 |
| Selector 缺响应时等待；合法选择、保留、弃权、非法 fallback 分别记录；空候选池 | 规则已有；空候选池时 reselect 报错 | 缺响应时返回同一请求 id，不做任何 fallback；空候选池（冻结的 shortlist 没有候选）返回人工门槛 `empty_candidate_pool`（`select_anchor` 或 `stop_research_in_depth`），advance 不替人选择 |
| 人工门槛有明确的等待结果；advance 不选 lineage、不开始或停止 Depth、不代替人做科学动作 | 只有 `awaiting_human_selection` 一种 | 三种门槛：`lineage_selection`（写好 dossiers）、`empty_candidate_pool`、`final_nomination`（停止 Depth 之后等待提名）。每种都给出允许的动作和应用命令；门槛处重复调用不改变状态 |
| confirmation 与已结束状态完整；隐藏规则保持 | `plan` 在 confirmation 阶段仍会询问 Search Policy；confirm 要手动执行 | confirmation 计划不再询问任何研究 Agent；隐藏 seed 的票不生成 Molecular/Analyze 请求；campaign 锁定后 advance 写出 confirmation 报告，返回 `complete` 和报告路径 |
| 非法 Search Policy 决策按角色协议退回 | `plan` 在使用决策时出错（例如不合法的窗口结束）只报错，不指明请求 | `plan_command` 拆出 `_plan_locked`；使用 Search Policy 决策时出的错会在异常上附带该请求的 request/response 路径（异常类型不变），advance 把它作为带 `rejection` 的 Agent 工作退回 |
| 恢复与 Catalog 解耦；优先原冻结请求/版本；迟到旧响应无效 | 已有冻结 shortlist/context、事务恢复 | 复用。测试中 reselect 在提交前崩溃后，重试使用同一个冻结 shortlist，选择只应用一次；已消费请求的迟到回答不会改变 Anchor 或窗口 |

## 2. 修改内容

- `scripts/graph_policy.py`：advance 新增 `_boundary`（人工门槛和窗口选择）、`_window`、`_reselect_anchor`、`confirm` 步骤，隐藏 seed 票跳过研究 Agent；删除 `_unsupported_boundary`/`_depth_opening`；抽出 `_window_selection_path`（reselect 与 advance 共用）；`plan_command` 拆为加锁外壳和 `_plan_locked`，并为被拒绝的 Search Policy 决策附带请求路径；confirmation 阶段不再询问 Search Policy。
- `scripts/policy_core/loop.py`：状态枚举去掉 `unsupported`，步骤枚举加入 `reselect_anchor`、`confirm`。
- 文档：`program.md` 改为以 advance 作为所有阶段的正常运行方式（round/window/stage 的区别、三种人工门槛、confirmation），旧命令只作兼容和调试；`docs/exploration-windows.md` 说明由 advance 调用 reselect-anchor。
- 测试：新增 `tests/test_advance_depth.py`（3 项）；`test_advance_loop` 的 Depth 开启测试改为在第一个窗口的 Search Policy 请求处结束。

## 3. 验收结果

| 验收条件 | 结果 | 证据 |
| --- | --- | --- |
| 1. 普通收轮、容量用尽、合法提前结束三种情况分别正确推进 round/window/stage | 通过 | `test_ordinary_closes_keep_the_window_and_capacity_hands_it_to_the_selector`（10 个以上普通 Depth 轮次，窗口一直是 1，Anchor 不变；20 个位置用完后为 `capacity_exhausted`；选择后 round 不变、窗口变为 2）；`test_early_end_and_every_selector_outcome`（每个窗口一批之后由 Search Policy 用 `window_end` 提前结束，选择后 round 不变、窗口加一） |
| 2. Selector 等待/合法/弃权/非法和空候选池按协议处理；选择应用重试不重开窗口 | 通过 | 同上两项：缺响应时同一 id、不扣预算、不选择；弃权和非法选择都走 fallback，但只有非法选择记一次 `anchor_decision_rejected`；合法选择改变 Anchor；提交前崩溃后重试只应用一次，`reselect-anchor` 再次调用返回 `already_applied`；迟到的回答不起作用。空候选池见第 3 项 |
| 3. 人工门槛、最终 confirmation 与 campaign 已结束结果完整；预算、恢复、迟到旧响应的边界有效 | 通过 | `test_empty_pool_waits_for_a_human_then_confirmation_completes_the_campaign`：空候选池 → 人工门槛且重复调用不改变状态；停止 Depth → `final_nomination`；提名后 advance 跑完隐藏 seed 复评、收轮、写出报告并返回 `complete`；没有任何研究 Agent 请求涉及 confirmation 票；之后重复调用不执行任何步骤 |

验证：全量 546 项通过（504 s）。7 项变异检查中 6 项被测试发现：去掉窗口选择步骤（3 项失败）、隐藏结果交给 Agent、空候选池不作为人工门槛、不写 confirmation 报告、confirmation 阶段询问 Search Policy、去掉提名门槛。未被发现的一项是计划步骤标识里的窗口后缀：只有当同一次调用中 Selector 的回答事先已经存在时才会用到，属于防御性措施。`git diff --check` 和 Codex 同步检查均通过。

真实运行只读检查：SPIRAL2（seq 820，窗口 2 开放）的下一个确定性步骤是第 38 轮的计划（这一步会先请求批次 10 的有界历史复查，然后请求 Search Policy），检查中没有执行；SPIRAL 仍因 slot 2 预留不一致返回 `blocked`。两个运行都没有新文件。

## 4. 限制

- 计划步骤标识中的窗口后缀没有测试覆盖（见上）。
- 当 Selector 需要为多个 lineage 作答时，重复执行 close-round 会为同一个无效选择多写一行审计记录（原有行为，见批次 11）。在 Depth 窗口边界只有一个 lineage，不受影响。
- 人工门槛只列出协议要求必须由人决定的三种情况；`revise_research_brief`、`round_injection`、`adjust_budget`、`acknowledge_saturation`、Depth 中任何时候的 `select_anchor`/`stop_research_in_depth` 仍在已收轮边界随时可用，advance 不会因为它们而等待。
- checkpoint 尚未启用（批次 13、14），准备路径保持现状。
