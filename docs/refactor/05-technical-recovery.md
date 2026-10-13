# 批次 05 验收记录：区分技术失败并由系统复用 recovery Intent

- 基线：`25d1657`。前置批次 03：通过。
- 范围：Analyze 对技术失败和科学反证的区分、Depth recovery 的资格与 Intent 来源、debug 的修复记录、continuation 的约束依据。其他阶段的 recovery 沿用原协议。
- 授权边界：只使用临时 campaign；对 SPIRAL2 只读扫描。

## 1. 核实到的差异

| 最终需求 | 服务器原状 | 本批结果 |
| --- | --- | --- |
| 导入、加载、路径、接口、依赖错误导致目标机制没有执行时记为 inconclusive，并引用实际日志 | 角色契约把 `refuted` 定义为“机制未激活”，把技术失败和科学反证混在一起；没有结构化的失败记录 | `analysis_report.execution_failure`（`kind`、`mechanism_executed`、`summary`、`log_refs`、`affected_tasks`）；`mechanism_executed: false` 时只能是 inconclusive；`log_refs` 必须来自该票实际的执行日志（brief 中给出，record 时再核验）；节点在 `activation_evidence` 中保存该记录。`refuted` 改为“机制运行了且证据否定，或科学 falsifier 触发” |
| 缺失观测用 unmeasurable/null；部分 task 失败不抹掉其他证据 | 已有 `unmeasurable` | 角色说明明确；部分失败使用 `mechanism_executed: true` 加 `affected_tasks` |
| 真实 refuted 不能被同机制 recovery 绕过；模型没加载的 inconclusive 可以修复 | recovery 只看 `execution_status`；执行成功但模型未加载的节点无法 recovery；refuted 只在 continuation 路径中间接被挡 | `exploration.technical_failure`：执行失败，或 inconclusive 且 `execution_failure.mechanism_executed=false`；Parent 为 refuted 时直接拒绝 |
| 原 Intent、mechanism_signature、来源链选择和一致性校验由可信代码负责 | 直接复制 Parent 的 Intent | `recovery_source` 回溯到原始失败节点，并逐个检查链上每个 recovery 节点是否携带原 Intent |
| debug 只补充修复记录 | debug 必须原样输出完整原 Intent | 新载荷 `recovery_repair`（失败来源和日志、修复动作和文件、`preserves_mechanism`、保持依据、未解决障碍）；系统绑定原 Intent 并把修复记录存入 ticket，apply 和 Analyze 的 context 都能看到；旧的完整 Intent 响应仍兼容；其他 Intent 被拒绝；`preserves_mechanism: false` 被拒绝，并提示改作 improve；正式评估开始后修复记录也冻结 |
| continuation 要说明约束依据；布尔自述不算证据 | 只有布尔字段 | 新增 `constraint_basis`；新计划必须提供（schema 中为可选，已冻结的旧票仍可读） |
| 每个原始失败节点最多两次 recovery，不占 20 名额；正常文献改进可以超过两代 | 已实现 | 复用，测试保持通过 |

## 2. 修改内容

- schema：`analysis_report.execution_failure`、`recovery_repair`、`continuation.constraint_basis`。
- `scripts/policy_core/agents.py`：Analyze 的技术失败校验。
- `scripts/policy_core/evidence.py`：节点保存 `execution_failure`。
- `scripts/policy_core/exploration.py`：新增 `technical_failure` 和 `recovery_source`；recovery 资格检查；continuation 必须给出 `constraint_basis`。
- `scripts/policy_core/campaign.py`：recovery 票使用 `recovery_source`。
- `scripts/graph_policy.py`：`IntentHandoff` 接受修复记录（`committed` 同时比较修复记录）；新增 `_execution_logs`，用于 Analyze brief 和 record 校验；brief 带上 `recovery_repair`。
- 角色和文档：`analyze.md`、`debug.md`、`search_policy.md`、`improve.md`、`agent_contracts/research_agents.md`、`docs/exploration-windows.md`、`program.md`；Codex 投影已同步。
- 测试：新增 `tests/test_technical_recovery.py`（5 项）；窗口测试的 continuation helper 补上 `constraint_basis`。

## 3. 验收结果

| 验收条件 | 结果 | 证据 |
| --- | --- | --- |
| 1. 模型没加载的 inconclusive 可以技术修复；真实 refuted 不会被同机制 recovery 绕过 | 通过 | `test_unloaded_model_is_recoverable_but_refutation_is_not`（科学上的 inconclusive 同样不能 recovery）；`test_an_unexecuted_mechanism_is_inconclusive_with_its_log` |
| 2. 两次 recovery 额度按原始失败源计数；正常文献改进可以超过两代 | 通过 | 已有的 `test_recovery_preserves_intent_and_has_separate_two_attempt_limit`、`test_more_than_two_literature_iterations_and_unbounded_depth`；新增 `test_recovery_chain_must_carry_the_original_intent` |
| 3. debug 的简短响应和合法的旧完整响应都保持原 Intent/hash；非法的机制替换被拒绝 | 通过 | `test_short_repair_and_legacy_full_intent_keep_the_original_identity`（在真实 CLI 绑定路径上验证：修复记录和旧完整响应的 hash 都等于原 Intent；改变机制和不保持机制的修复都被拒绝） |

验证：全量 507 项通过（325 s）；变异检查中，恢复旧的只看执行状态的资格规则使 2 项失败，忽略 `execution_failure` 使 3 项失败；`git diff --check` 和 Codex 同步检查通过。

SPIRAL2 只读扫描：有 1 个历史 root 节点（`n-77c41c9bc036`）同时记录为 `buggy` 和 `refuted`，这正是旧定义造成的混淆。该记录保持只读，不改写；它属于 Discovery 阶段，不受 Depth recovery 规则影响。另有 9 个执行失败但机制为 `confirmed` 的节点，属于部分失败保留其他证据的情况。

## 4. 限制

- `recovery_repair` 保存在 ticket 和绑定日志中；写入节点归档的实现记录由批次 08 完成。
- `log_refs` 只按该票执行日志路径的精确字符串核验，不解析日志内容。
- Discovery/Development 的 recovery 仍由 debug 输出修复用的 research_intent（原协议）。
