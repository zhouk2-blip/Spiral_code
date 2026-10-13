# 批次 10 验收记录：统一 Curate 双模式并按证据触发历史复查

- 基线：`734b66b`。前置批次 09：通过。
- 范围：Curate 的 incremental / historical_review 两种请求模式、按证据触发的有界历史复查、取消按固定轮数的独立复查、旧 `catalog_review` pending 的完成路径。不改变评分、候选池、窗口、贡献条件和人工边界。
- 授权边界：只使用临时 campaign 和合成数据；对 SPIRAL、SPIRAL2 只读检查（未写入、未发请求）。

## 1. 核实到的差异

| 最终需求 | 服务器原状 | 本批结果 |
| --- | --- | --- |
| Curate 是唯一的跨实验知识语义维护角色，有两种请求模式 | Curate 只做收轮增量；周期和阶段边界的复查由独立的 `catalog_review` 角色完成 | 复查请求以 `role: curate`、`mode: historical_review` 发出；`payload_kind` 仍为 `catalog_review`，沿用同一 schema 和同一 Catalog 构建入口。`catalog_review` 角色只用于完成本批之前冻结的请求 |
| 历史复查只由明确冲突、来源变化、身份歧义、Anchor 组件归属或人工要求触发 | 每 3 轮（`catalog_review_interval_rounds`）或阶段边界触发一次全量复查 | `review_due` 只认以下证据：Anchor 组件归属未读或需复查（Depth 只看当前 Anchor；Development 边界在 `stage_boundary_review` 打开时检查各 Anchor）、合并/拆分后贡献身份有歧义、新证据重新打开了跨实验冲突的机制（同一层同时有 supported 和 counterexample）、解释早于来源变化、人工要求。轮数不再触发；`catalog_review_interval_rounds` 退役（旧值接受但忽略），并从 `research_settings.json` 删除 |
| 冻结触发原因、范围、待解决问题和版本；不默认全读，可分多次请求 | 每次请求都是全量范围 | 请求冻结原因、有界范围、各对象已记录的 gaps 和 Catalog 版本。每次最多 24 个节点，按优先级取单元（组件归属 → 身份歧义 → 冲突机制 → 过期解释），没取到的在 `review_scope.deferred` 中计数，等上一个请求完成后再发。完成记录保存每个对象当时的证据指纹，同一证据状态下的对象只问一次，证据变了才会再问 |
| 进行中的旧 `catalog_review` 可完成，不悬挂、不重复应用 | — | pending 按其原 role 和 context 派发；完成时根据它冻结时的版本补记指纹，使其范围算作已读；已接收的结果不会再次应用 |
| 提交后未结算的知识更新沿用 02 的恢复；旧增量不能覆盖较新的复查 | 已有（ingestion receipt、publication 恢复） | 复用；补了测试覆盖 |
| saturation 只是提醒；Curate 不安排下一轮、不选 Anchor | 已有（`note_saturation`、schema 拒绝选择字段） | 复用；补了测试覆盖 |
| Catalog 本身没有研究判断，保留身份、证据、修订和版本校验 | 已有（`validate_review_admission`、版本检查、coverage 校验） | 复用；historical 模式下另外检查 `base_version` 和修订引用的节点 |

## 2. 修改内容

- `scripts/policy_core/reviews.py`：`review_due` 改为按证据触发，返回有界范围和 `deferred`；新增 `_fingerprint`/`_fingerprints`/`_already_reviewed`；`request_review` 以 Curate historical_review 模式冻结请求，并在 pending 中保存指纹；旧 pending 按原 role 派发；`_complete_review` 给旧 pending 补记指纹。被替代的 pending 如果当前已无到期证据，则不再发出空请求。
- `scripts/policy_core/agents.py`：新增 `payload_kind(role, context)`，FileAdapter 和 `validate` 按模式选择载荷；新增 `_check_historical_review`。
- `scripts/policy_core/contexts.py`：historical_review 不 pin 本轮版本，并提供 `classification_index`。
- `scripts/policy_core/catalog.py`：`catalog_review_interval_rounds` 列为退役设置。
- 角色和文档：`.claude/agents/curate.md` 新增 historical review 一节（内容迁自 `catalog_review.md`）；`catalog_review.md` 标为只处理遗留请求；`agent_contracts/research_agents.md`、`docs/research-operations.md`、`program.md` 已更新；Codex 投影已同步。
- 测试：新增 `tests/test_curate_modes.py`（7 项）。已有测试做了相应调整：复查测试改用 Anchor 组件归属作为触发证据，并断言轮数本身不触发；集成测试的 fake agent 按 `mode` 应答。

## 3. 验收结果

| 验收条件 | 结果 | 证据 |
| --- | --- | --- |
| 1. 正常增量和有范围的复查都能完成；固定轮数本身不会触发独立的语义 Agent | 通过 | `test_incremental_close_then_a_scoped_review_on_changed_evidence`（普通收轮不请求复查；节点证据变化后只请求该节点及其机制）、`test_fixed_rounds_alone_never_call_a_reviewer`（间隔设为 1、轮数到 30 也不发请求）、`test_a_large_backlog_becomes_bounded_requests_in_turn`、`test_only_named_evidence_conditions_trigger` |
| 2. 必要的贡献、身份和来源校验仍会阻断不合法提交；旧 pending review 可以恢复 | 通过 | `test_invalid_reviews_are_refused_and_the_request_stays_open`（错误版本、未知节点的修订、无当前解释却标为 interpreted、未做身份检索的新机制都被拒绝，pending 和 CURRENT 不变，改正后可完成）、`test_a_legacy_pending_catalog_review_completes_under_its_role`；已有的贡献校验测试全部通过 |
| 3. 同一响应或收轮重试只应用一次；saturation 不会停止研究或触发 Anchor 选择 | 通过 | 第一项测试中重复收轮不覆盖复查后的版本，重复请求返回 None；`test_review_recovers_after_publication_before_completion_marker`；`test_saturation_is_advisory_and_curate_selects_nothing` |

验证：全量 536 项通过（391 s）。6 项变异检查全部被测试发现：恢复按轮数触发（2 项失败）、去掉逐对象去重（5 项）、去掉范围上限（1 项）、去掉 historical 校验（1 项）、把旧 pending 改派给 curate（1 项）、不给旧 pending 记录范围（1 项）。`git diff --check` 和 Codex 同步检查均通过。

真实运行只读检查：SPIRAL（seq 247）未启用 Catalog；SPIRAL2（seq 820，第 37 轮）没有 pending 复查。在 SPIRAL2 上，下一次 plan 会请求第一个有界复查：24 个节点、7 个机制，原因是冲突和过期解释；另有 2 个冲突机制和 156 个过期节点进入 deferred。SPIRAL2 中 197 个条目有 172 个标记为 `interpretation_stale`，因为历史上的周期复查从未给这些节点新的解释（上次 LAST 显示 171 个节点 needs_recheck）。按每次 plan/close 发一个请求，这批积压约需 8 个请求才能处理完；旧规则则会在第 39 轮触发一次 197 个节点的全量复查。

## 4. 限制

- 每次 24 个节点的上限是代码常量，不是配置项。冲突机制的全部成员作为一个单元；单个单元超过上限时仍会单独作为一次请求发出。
- 同一时间只有一个 pending 复查。`require_semantic_review=true` 时，消化积压期间每次 plan 都要先回答复查请求。
- 要清除过期标记，复查仍须给出新的 `interpretations`。只返回 `inspected_unresolved` 时节点仍标为过期，但在同一证据状态下不会再次请求。
- 历史完成记录（SPIRAL2 的 9 个）没有指纹，也不回补，所以现有积压会被问一次。
- `stage_boundary_review` 现在只决定边界时是否检查各 Anchor 的组件归属，不再触发全量复查。
