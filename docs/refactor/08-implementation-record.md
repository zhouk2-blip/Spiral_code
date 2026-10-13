# 批次 08 验收记录：贯通实现记录、Analyze 与归档

- 基线：`cd8f8d7`。前置批次 07：通过。
- 范围：apply 阶段的结构化实现记录、可信核验、Analyze brief 和节点归档接入、对旧单行确认的兼容。不新增审查 Agent，不重复 smoke 或正式评估。
- 授权边界：只使用临时 campaign；对真实运行只读检查。

## 1. 核实到的差异

| 最终需求 | 服务器原状 | 本批结果 |
| --- | --- | --- |
| apply 结果是结构化实现记录（ticket、Intent 身份、状态、修改位置、观测量产生位置、偏离/缺项、smoke 引用） | 只有一行 `implemented_intent:`，且 apply 与 plan 共用一个响应路径（会覆盖 plan 响应） | 新载荷 `implementation_record`；apply 使用独立的响应路径 `responses/T-ROLE-implementation.json`；`bind-implementation` 通过批次 01 的共享服务绑定（日志、重试、修订） |
| 代码 hash、文件身份和实际修改由系统计算或核验，Agent 自报只是待验证声明 | 无 | 绑定时计算所有自有文件的摘要，并与代码 Parent 归档比对出新增/修改/删除的文件；声称修改的路径必须确实改变，locator 必须出现在文件中；每个注册观测量都要有可定位的来源；`implemented` 必须对应实际修改；`smoke_log` 必须是本票已有的 smoke 日志 |
| 完成状态与实际 candidate/smoke/执行一致，不能凭记录把失败标成成功 | — | 记录只是声明：节点的 `execution_status` 仍来自 replica；`blocked`/`incomplete` 在封印前被拒绝；记录之后代码再变也会在封印前被拒绝 |
| 接入 Analyze brief 和节点归档，按引用定位日志、观测和修改 | — | Analyze context 中有 `implementation_record`（记录、核验结果、路径），日志由批次 05 的 `execution_logs` 提供；核验后的记录写入 `runs/staging/implementation.json`，随归档发布；节点记录 `implementation_record` 保存状态、记录 hash、文件摘要和归档路径 |
| 缺少记录明示为历史缺失；兼容旧单行确认 | — | 没有记录时 Analyze 看到 `status: missing`，并注明这不是失败证据；没有记录的票可以照常封印和评估 |
| 记录与 seal/code_hash 绑定；重试和 slot 复用不串用 | — | assemble 只接受本票绑定、intent hash 一致、文件摘要与被评估文件一致的记录；遗留在复用 slot 中的其他票记录被拒绝；正式评估开始后记录冻结 |

## 2. 修改内容

- schema：新增 `implementation_record`；`algorithm_node.implementation_record`。
- `scripts/policy_core/bundle_changes.py`：新增 `bundle_files` 和 `file_changes`。
- `scripts/graph_policy.py`：新增 `ImplementationHandoff`、`_verify_implementation`、`check_implementation_ready`、`_assembled_implementation`、`_implementation_view`；新增 `bind-implementation` CLI；apply brief 的 `payload_kind` 和响应路径；record 时写入归档路径。
- `scripts/policy_core/handoffs.py`：`response_path` 区分阶段；`due_role` 在 implemented 后返回 None。`evidence.py`：节点保存记录摘要。`slot_receipts.py`：封印前检查实现记录。
- 文档和角色：`ticket_roles.md`、draft/improve/debug/analyze、`agent_contracts/research_agents.md`、`program.md`、`docs/handoff-boundaries.md`；Codex 投影已同步。
- 测试：新增 `tests/test_implementation_record.py`（4 项）。

## 3. 验收结果

| 验收条件 | 结果 | 证据 |
| --- | --- | --- |
| 1. Analyze 能定位注册观测量和实际代码；自报与文件不一致时被发现 | 通过 | `test_claims_are_checked_against_the_actual_candidate_and_reach_analyze`：未修改文件、找不到的 locator、缺失的观测来源、错误的 intent hash 都被拒绝；Analyze brief 包含核验后的记录和路径 |
| 2. 旧确认和缺记录的历史节点可读；未完成或失败不被误标为成功 | 通过 | `test_legacy_gap_is_explicit_and_unfinished_work_cannot_be_evaluated`、`test_an_implemented_claim_never_turns_a_failed_run_into_success` |
| 3. 归档、重试和 slot 复用不重复评估，也不串用记录 | 通过 | `test_archive_retry_and_slot_reuse_keep_records_with_their_ticket`：同一记录重试为 `already_bound`；记录后改代码在封印前被拒；归档文件与暂存记录一致；复用 slot 中其他票的记录在 assemble 时被拒绝 |

验证：全量 523 项通过（381 s）；变异检查中，跳过核验使 3 项失败，跳过 assemble 身份检查使 1 项失败；`git diff --check` 和 Codex 同步检查均通过。

真实运行只读检查：SPIRAL 中按旧协议进行的 `r0008-14-improve-L08`（slot 2）显示为明确的 `missing` 记录，不影响评估；SPIRAL 和 SPIRAL2 仍分别为 seq 247 和 820。

## 4. 限制

- locator 只做文本包含检查，不解析语法结构。
- 记录在 smoke 之前提交时，`smoke_log_present` 为 false；smoke 结果仍以 slot 状态和日志为准。
- 节点只保存第一张创建该代码的票的记录；replication 不另行生成记录。
