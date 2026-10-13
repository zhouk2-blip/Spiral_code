# 批次 15 验收记录：完成契约收缩并验证完整闭环

- 基线：`16ccde7`。前置批次 14：通过（批次 01–14 全部已提交，各有验收记录）。
- 范围：集成核对，不重新设计功能。对照四份最终需求和 `coverage.md` 检查全部需求；收缩只剩兼容说明的契约；修复闭环测试中发现的缺陷；在临时 campaign 上验证跨阶段闭环；对真实运行只做只读核对。
- 授权边界：没有启动正式实验，没有调用真实 oracle，没有推进 SPIRAL/SPIRAL2（两者 seq 仍为 247/820，没有写入任何文件）。

## 1. 现在的实际行为

外层只调用 `graph_policy.py advance`，并执行它返回的工作：

- **Loop**（`advance`，批次 11/12）是唯一的推进顺序：恢复已保存的 plan/收轮事务和绑定 → 人工门槛或已结束窗口的 Anchor 选择 → 收轮 → 计划 → 预留 slot → 绑定已到的响应 → 返回 Agent/slot/人工工作。round、window、stage 分别推进；Selector 缺响应时等待，弃权或非法选择走记录过的 fallback；三种人工门槛（lineage 选择、空候选池、最终提名）；隐藏 confirmation 不经过任何研究 Agent；锁定后写出确认报告。
- **知识**：Analyze 给出单节点的五层解释（批次 09）；Curate 有 incremental（每次收轮）和 historical_review（只在有证据时触发、有范围上限，批次 10）两种模式；Catalog 只保存知识（稳定身份、修订历史、统一的发现记录）；Search Policy 按 ID 引用发现并制定本轮目标与组合；Selector 只在窗口边界选择正式 Anchor。
- **任务交接**：共享绑定服务和日志（批次 01）；phase 绑定上下文和 plan 障碍（07）；系统核验的实现记录（08）；技术失败与反证分离（05）；approach 磨合预留（06）；按实际 Parent 计算的文献/资产差异（04）；运行控制事务不依赖 Catalog（02）；Depth 单候选池（03）。
- **Checkpoint**：`preparation_inputs.json` 纳入身份；受控准备在 bubblewrap 沙箱中运行，由可信记录决定能否继承；A→B→C 继承受来源、递归、格式、兼容性检查约束（批次 13/14）。

## 2. 本批的删除、合并与修复

| 项目 | 处理 |
| --- | --- |
| Agent 契约中废弃协议的兼容说明 | 从 `agent_contracts/research_agents.md`、`.claude/agents/improve.md`（Codex 已同步）和 `docs/exploration-windows.md` 删除 `literature_follow_up` 与 trial/potential 的说明。闭合 schema 本来就拒绝这些字段；运维文档中保留 protocol switch 适配的说明 |
| 运行文档 | `README.md` 的架构、职责表（Search Policy 不再拥有 Anchor 选择，改为 Search Policy / Selector / Curate 分工）和运行步骤改为 advance；CLI 帮助把 advance 标为正常入口，把其余命令标为 “advance runs this” |
| 修复：confirmation 轮从未关闭 | `_close_confirmation` 没有调用 `_close_tickets`，确认轮结束后 round 不增加。启用 Catalog 时，知识发布因 “不是安全的 round 边界” 被拒绝，闭环卡住；隐藏 seed 失败后也无法重新计划。现在确认轮与普通轮一样关闭。闭环测试先暴露了这个问题，修复后覆盖了“确认全部失败 → 重新计划 → 完成” |
| 此前各批已完成的合并（复核） | 固定轮数的 catalog_review（10）、`ticket_request`（11，由 advance 取代）、Selector 重复的 `node_dossiers/curate_view`（07）、`compact_focus` 二次压缩（07）、Catalog 目录下的通用事务（02）、lineage 范围的资产检测（04）、`_unsupported_boundary`（12）、post-run 报告校验（record 与 advance 共用 `check_post_run_report`）、窗口 shortlist 路径（`_window_selection_path`）、checkpoint 引用解析（`resolve_inputs`）、可信记录组装（`controlled_record`） |

## 3. 保留的兼容边界（集中适配，不参与新流程）

- `catalog_review` 角色：只用于完成本批之前冻结的 pending 复查；完成后按其冻结范围记录指纹。
- 已冻结的 Selector 上下文仍可携带 `node_dossiers/curate_view`（`contexts.py` 中的单一适配）。
- trial/potential：已冻结的 `-reselect.json` 边界记入 `protocol_switches` 并且不再读取；Depth 轮内冻结的旧选择以 `source: protocol_switch` 关闭，正式 Anchor 不变；遗留的 `anchor_trial` 被退役。迟到的旧响应无法写入新状态。
- 旧的单行 `implemented_intent:` 确认：Analyze 中显示为缺失的记录；正式评估已开始的旧票直接进入评估。
- 退役设置（`catalog_review_interval_rounds`、`research_action_limit`、`research_oracle_limit`）：读取时接受并忽略。
- 旧 Prepared Artifact：可读，但永远不可继承。

## 4. 验收结果

| 验收条件 | 结果 | 证据 |
| --- | --- | --- |
| 1. 临时 campaign 完成 目标→绑定→实现→评估/Analyze→Curate→规划、Depth 窗口选择和 confirmation | 通过 | 新增 `tests/test_closed_loop.py`：启用 Catalog 的 campaign 全程只通过 advance 驱动——Discovery、Development 人工门槛、Depth profile 与 baseline、带目标的规划、窗口提前结束、Selector 选择、停止、提名、确认失败后重跑、锁定并生成报告；断言目标 `g-main` 存在、Curate 发现进入 Catalog、节点带有 Analyze 解释、每张票只记录一次、每轮只计划一次 |
| 2. 覆盖合法旧请求、废弃的迟到响应、Catalog 开/关、多 slot 失败、提交后中断、重复/并发推进 | 通过 | 闭环测试中：本批之前冻结的 `catalog_review` pending 在原角色下完成；已消费 Selector 请求的迟到回答不改变 Anchor/窗口；双 slot 中一个在第一轮失败；Depth 收轮提交后中断，由 `resume_round_close` 完成。另见 `test_advance_loop`（Catalog 开/关的清理与收轮中断、并发 `busy`、重复调用不执行步骤、拒绝的响应、Selector 等待）、`test_advance_depth`（容量/提前结束/各种 Selector 结果/空池/人工门槛）、`test_durable_recovery`、`test_curate_modes`，以及批次 03 的 protocol switch 测试 |
| 3. 同步检查通过；checkpoint 实际隔离/来源证据，以及预算/身份/科学边界都有验证记录 | 通过（隔离证据范围见下） | `sync_codex_agents.py --check`、`git diff --check`、`bash -n` 均通过；checkpoint 证据见批次 13/14：bubblewrap 沙箱在本机实际运行，读评分/trajectory/隐藏 confirmation 均为 FileNotFoundError，写产物和上游均为 EROFS，真实 evaluate.py 跑通受控准备和 A→B 继承；预算（窗口 20、预留、recovery 额度）、身份（code_hash、准备缓存、引用替换）、科学边界（技术失败与反证、贡献条件、隐藏 seed）分别在批次 03/05/06/09/13/14 的测试和变异检查中验证 |

验证：全量 558 项通过（377 s）。本批的修复由闭环测试覆盖（修复前该测试在确认收轮处返回 `blocked`）。各批变异检查都记录在各自的验收文件中。

真实运行只读核对（替换写入函数，并核对 runs/ 下没有新文件）：

| 运行 | 状态 | 未完成事务/绑定 | 归档 code_hash 复核 | 请求文件可读 | advance 的下一步 |
| --- | --- | --- | --- | --- | --- |
| SPIRAL（seq 247） | development，第 7 轮已收，第 8 轮进行中 | 0 / 0 | 54/54 | 152/152 | `blocked`：快照中 slot 2 仍预留给 `r0008-14-improve-L08`，但 slot ticket 文件已不在（worktree 已被人工移到 `recovered-SPIRAL-r0008-slot-2`）。需要人决定是重新预留还是取消，advance 不会自动修复 |
| SPIRAL2（seq 820） | research_in_depth，第 37 轮，窗口 2 开放 | 0 / 0 | 197/197 | 1049/1049 | 第 38 轮计划：先发出有界的历史复查（24 个节点；积压见批次 10），再请求 Search Policy。SPIRAL2 的已有准备产物都没有受控记录，因此不可继承 |

## 5. 剩余限制（汇总）

- **隔离只在本机验证过**：bubblewrap 沙箱已在登录节点（CPU）上实际运行和测试；GPU 节点上挂载 `/dev/nvidia*` 后的 CUDA 访问没有实测。不能凭本地测试、hash 或 Agent 自述，推断真实服务器 GPU 节点的隔离已经验证。在 GPU 节点上首次使用之前，应先在一个 GPU 分配上运行 `sandbox_available()` 和一次受控 smoke。
- 继承的兼容性检查只覆盖 safetensors 的参数名/dtype/shape 和词表/配置是否原样发布，不能证明数值确实来自加载；没有缓存清理工具，依赖保留以 `retained` 查询和文档约束的形式提供。
- advance：后台 seed 进程如果在写出回执前崩溃，需要按现有的 `slot_reconcile.sh` 流程处理；工作 id 稳定，但请求内容可能更新，外层应按 id 去重；多个 lineage 的 Selector 作答时，无效选择的审计记录会重复一行。
- 知识：历史复查每次最多 24 个节点、同一时间只有一个 pending；SPIRAL2 现有约 160 个过期解释，需要多轮逐步处理。
- 本批没有改变评分、候选池、0.03 容差、窗口与预留预算、seed/oracle/资源隔离和科学结论标准。
