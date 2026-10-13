# 批次 01 验收记录：提取共享交接接口并验证现有闭环

- 基线：`agent/root` @ `2cffaac`。前置批次：无。
- 范围：只修改交接接口和必要的 prefactor。本批不新增 advance，不修改候选池、Curate、checkpoint 或任何研究规则。
- 授权边界：只使用临时 campaign 和合成数据，未启动正式实验，未调用 evaluator/oracle，未推进 SPIRAL/SPIRAL2。

## 1. 服务器实际代码与四份最终 prompt 的差异

### 本批处理

| 差异 | 服务器原状 | 本批结果 |
| --- | --- | --- |
| 三种交接各自实现 | `bind_idea_command`、`bind_intent_command`、`bind_blueprint_command` 各自读取响应、校验、提交，只有 Blueprint 有 receipt | 统一由 `bind_handoff` 驱动：请求身份 → 冻结响应 → 专属校验 → 日志/提交 → 下一阶段请求；三个 `Handoff` 子类各自保留校验 |
| 已接受的方法提案重试 | 相同响应重试报 `already has a method proposal` | 返回 `already_bound: true`，不写入；不同提案仍拒绝 |
| 已接受的 intent 重试 | 每次重试都会重新校验并提交，产生新的 `intent_bound` 事件和 sequence | 相同响应直接回放，snapshot/events/slot 文件字节不变 |
| intent 修订可追溯性 | 新 intent 直接覆盖 ticket，事件只记录机制前 120 字 | 每次修订都有 `revision`；旧响应和规范化结果进入 `history`，旧 apply 请求保留；已被替代的响应不能再次绑定 |
| 评估开始后的冻结 | 只检查 `seed-*/summary.json` 或 `execution.json`；封印后、首个 summary 写出前仍可换 intent | 同时检查 `candidate-seal.json`，与 contract“首次正式 replica 前封印”一致；smoke 不触发冻结 |
| 中断恢复 | intent 提交前已写 slot reservation，提交前中断会让 reservation 与 snapshot 不一致，重试也无法恢复 | reservation 镜像改到提交后的后续步骤；任意中断点重试同一响应即可完成，且不会重复提交 |
| 下一阶段请求 | bind-intent 返回 apply brief；bind-idea 不生成 draft plan 请求 | bind-idea 在 `next_request` 返回 draft plan 请求，与 `brief --role draft` 路径相同 |
| 三种状态 | 无统一表达 | `accepted`/`committed`/`complete`；`status.pending_bindings` 列出未完成的绑定 |

### 后续批次处理（本批只记录）

| 差异 | 位置 | 负责批次 |
| --- | --- | --- |
| Catalog 关闭时，已完成的 Discovery/Development 收轮再执行 `close-round` 会再收一轮。临时 campaign 实测 round 1→2，且没有新 ticket；Depth 有防护 | `scripts/graph_policy.py:1418` 只防护 Depth；plan/close 事务位于 `catalog/` 下（`:214`、`:1480`），仅在 Catalog 启用时生效 | 02 |
| `compact_focus` 调用两次 | `scripts/graph_policy.py:683`、`:761` | 07 |
| Selector 的 `node_dossiers`/`curate_view` 与 `evidence_view` 重复 | `scripts/graph_policy.py:1594-1595`；`scripts/policy_core/contexts.py:280-281` | 07 |
| plan 阶段没有结构化障碍反馈；draft intent 可在未绑定方法提案时绑定（现有测试依赖此行为，本批未收紧） | `IntentHandoff.accept` | 07 |
| apply 阶段的 `response_path` 与 plan 相同（`responses/T-ROLE.json`），apply 确认可能覆盖 plan 响应文件。日志已保存被接受的原始响应，历史不会丢失 | `_write_brief` | 08 |
| apply 完成仍是单行 `implemented_intent` | `agent_contracts/research_agents.md:65` | 08 |
| recovery 要求 debug 原样输出原 Intent | `scripts/policy_core/agents.py:179` | 05 |
| 外部资产检查按 lineage 范围；trial/potential/literature_follow_up 仍在 | `scripts/graph_policy.py:531` 等 | 03、04 |
| catalog_review 按固定轮数触发 | `scripts/policy_core/reviews.py:33` | 10 |
| 无统一 `advance` 入口 | — | 11、12 |

## 2. 修改内容

- `scripts/policy_core/handoffs.py`：新增请求身份函数 `ticket_role`、`request_phase`、`response_path`、`request_path`，新增 `formal_evaluation_started`、`read_response`、`BindingJournal` 和三种状态常量。`INTENT_ROLE` 移到这里，`graph_policy.INTENT_ROLE` 保留为别名。
- `scripts/graph_policy.py`：新增 `Handoff` 基类、`bind_handoff` 驱动、`pending_bindings`，以及 `MethodProposalHandoff`、`IntentHandoff`（catalog 规范化抽出为 `_catalog_intent`，规则不变）、`BlueprintHandoff`（保留原 receipt 布局、清理顺序和 marker）。三个 bind 命令改为一行包装，CLI 参数不变。`_write_brief` 改用共享请求身份，同内容请求的路径与改动前一致。`status` 增加 `pending_bindings`。
- 文档：新增 [handoff-boundaries.md](../handoff-boundaries.md)，列出服务入口、三种状态以及 plan/next/brief/bind/execution-started/assemble/finalize-record/close-round/reselect-anchor/human 的提交边界、冻结文件身份、提交前后的写入和重试键。另外更新 `program.md`、`contract.md`、`docs/research-operations.md` 和 `agent_contracts/research_agents.md`。角色的研究职责没有变化，`.claude/agents` 无需修改，Codex 投影检查通过。
- 测试：新增 `tests/test_shared_handoffs.py`（10 项）。`tests/test_research_handoffs.py` 有一处随设计变更调整：原“迟到绑定”用例使用的 intent 恰好与已绑定内容完全相同，新契约下这是回放而不是错误。现改为提交一个不同的 intent（仍须以 `active reserved` 拒绝），并另行断言相同响应的回放不写任何文件。

## 3. 验收结果

| 验收条件 | 结果 | 证据 |
| --- | --- | --- |
| 1. 方法提案→根节点设计、Intent→apply、Blueprint→Development 链路完成 | 通过 | `test_method_proposal_reaches_root_design_apply_and_record`：idea → draft plan 请求带完整方法提案 → intent → apply（`bound_intent`/`intent_hash`）→ 合成 staging → analyze → 真实归档路径（仅替换 git）→ 节点记录。`test_blueprint_reaches_development_and_its_layer_scoped_apply`：Blueprint 完成并释放 slot，下一轮 Development improve 的 apply 带 Blueprint 和 active Layer。另有全流程 e2e 测试（至 hidden confirmation 锁定）通过 |
| 2. 非法 Parent/目标/机制变更被拒绝；已接受响应重试不再绑定、不覆盖冻结历史 | 通过 | Parent/身份：被篡改的 reservation `parent_node_id` 被拒；跨 Layer 观测量被拒。目标：catalog 管理的 Depth ticket 更改 `goal_id`、`mechanism_ids`、`catalog_version` 均被拒，且 snapshot/events 不变。机制：封印后改 intent 被拒，smoke 后允许修订。被拒绝的请求不改动 snapshot、events、slot 文件和绑定日志（逐字节比较）。重试与修订覆盖：相同响应回放、修订留痕、被替代响应拒绝、提交前/提交后中断恢复、无日志的旧绑定回放、旧 Blueprint receipt 回放 |
| 3. 给出可复用服务入口和提交边界，不改变研究规则 | 通过 | `bind_handoff`/`HANDOFFS`/`pending_bindings`/`handoffs.*` 请求身份；[handoff-boundaries.md](../handoff-boundaries.md)。全量测试通过，研究规则、阈值、预算和人工门槛均未改动 |

### 验证命令与结果

| 检查 | 结果 |
| --- | --- |
| 改动前全量 `unittest discover -s tests -t .`（`SPIRAL_SITE_PUBLISH=0`） | 465 项通过，320 s |
| 改动后全量 | 475 项通过，321 s，无失败或跳过 |
| 文档与契约相关测试（文档编辑后重跑） | 133 项通过 |
| 变异检查：恢复旧冻结判断 / 取消回放 | 分别有 1 项、4 项新测试失败，说明测试能发现回退 |
| 真实 CLI（临时 repo）：init→plan→next→bind-idea/bind-intent、重试、修订、被替代响应、缺失响应、status | 符合预期；退出码 0/1 正确；每种事件只记录一次 |
| SPIRAL policy 的临时副本：`status`；旧协议下已绑定的 running ticket 被识别为已提交 | 通过，副本 snapshot 未变 |
| `scripts/sync_codex_agents.py --check`、`git diff --check`、slot 脚本 `bash -n` | 通过 |
| 真实运行 | SPIRAL 仍为 seq 247/round 7，SPIRAL2 仍为 seq 820/round 37；`runs/`、`.slots` 中没有比批次文件更新的文件 |

## 4. 兼容与切换

- CLI 命令和参数不变。返回 JSON 只增加字段（`binding`、`next_request`、`already_bound`）；bind-intent 的 apply brief 字段仍在顶层。
- 无需迁移：没有日志的旧绑定由 snapshot 识别，相同响应回放时补建日志；旧 `blueprint_bindings` receipt（包括提交前就写了 `outcome` 的中断记录）可回放、可恢复。
- `requests/` 中同内容请求的路径不变；历史请求、响应和归档都没有改写。

## 5. 未解决的问题与限制

- Catalog 关闭时重复 `close-round` 会多收一轮（见上表，属于批次 02）。本批只在临时 campaign 中确认并记录，没有修复，因为修复需要改动收轮事务，超出本批范围。
- draft intent 不要求先绑定方法提案，现状保留（批次 07）。
- apply 阶段的响应路径与 plan 共用。日志保存了被接受的原始响应，但如果编排器在 apply 改写该文件后重试 bind-intent，仍会因文件内容不同而失败，这与改动前的行为相同（批次 08）。
- `pending_bindings` 只覆盖当前 snapshot 中的 ticket；更早轮次的未完成日志不会列出（这些 ticket 在下一次 plan 时已被替换）。
- 本批不提供 advance。`bind_handoff` 是供批次 11 使用的入口，尚未被 Loop 调用。
