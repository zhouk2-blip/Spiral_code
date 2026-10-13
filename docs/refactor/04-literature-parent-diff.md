# 批次 04 验收记录：贯通文献来源与 Parent 资产差异检查

- 基线：`7bc3bd2`。前置批次 01：通过。
- 范围：文献复用来源、Parent 相对的模型和依赖差异、删除 `literature_follow_up`。保留 `assets.json` 表示公开资产；本批不涉及本地 checkpoint。
- 授权边界：只使用临时 campaign；对 SPIRAL2 只做只读回放。

## 1. 核实到的差异

| 最终需求 | 服务器原状 | 本批结果 |
| --- | --- | --- |
| reused 必须读取真实节点 review 或 ticket 冻结的 review；已知 ID 不是来源证明 | 只检查 compact view 中的节点；节点不在 view 中就直接放行 | `literature.check_reuse` 通过可信 `evidence_index` 读取原记录；不存在、无 review、记录缺失、越界路径和循环都被拒绝 |
| Parent 没有 review 时沿代码祖先解析，并引用实际持有 review 的节点 | 无 | `review_holder` 沿代码祖先查找（检测循环）；brief 提供 `inherited_literature`（持有节点、祖先链、完整记录路径）；引用无 review 的 B 时，提示应引用其祖先 A |
| 历史来源只证明来源存在；当前采用要说明元素、实现、偏离和适用条件 | 无适用条件要求 | reused review 只能携带所引用 review 中的 sources；每个 adoption 必须给出 `applicability`（schema 新增可选字段，reused 时必填） |
| 资产和依赖差异相对实际代码 Parent，lineage 历史不能代替 | `_external_additions` 与整个 lineage 的资产和依赖并集比较，兄弟用过的模型会漏检；只比较 SHA 集合；锁文件和声明混在一起比较 | 新增 `bundle_changes`：按名称、内容、用途和来源区分模型的新增、替换、用途变化、改名和移除；声明与声明比较，锁与锁比较。新增、替换、用途变化的模型，新增或改规格的声明，以及锁中新增的包需要 review；移除、改名和锁版本漂移只报告 |
| 缓存命中与科学依据分开 | 无 | brief 中给出 `cached_assets` 和 `lineage_asset_uses`，只作为可复用证据，不免除 review |
| 绑定和正式评估前两个时点 | 只在 assemble/record 时检查，即在评估之后 | `check_candidate_changes` 共用一条规则：绑定时（计划 + 当前文件）、`slot_run.sh` 封印前（`slot_receipts.py check --changes`，smoke 和正式运行都执行）、assemble/record 兜底。intent 必须在 `new_assets`/`new_dependencies` 中登记引入的项，apply 无法临时加入模型 |
| 删除 `literature_follow_up` | schema 和 context 中仍有 | 已删除，新 intent 携带该字段会被拒绝。SPIRAL2 的 197 个节点中没有任何节点使用该字段，也没有依赖它的进行中任务，无需终止 |

## 2. 修改内容

- 新增 `scripts/policy_core/bundle_changes.py`：Parent 相对差异的唯一实现。
- `scripts/policy_core/literature.py`：新增 `node_reader`、`review_holder`、`inherited_review` 和 `check_reuse`。
- `scripts/graph_policy.py`：用 `_parent_changes` 替代 `_external_additions`；新增 `check_candidate_changes`，在绑定、assemble 和 record 时调用；improve brief 带上 `inherited_literature`。
- `scripts/slot_receipts.py`：新增 `--changes`；`scripts/slot_run.sh` 在封印前调用。
- `scripts/policy_core/contexts.py`：去掉 `literature_follow_up`。
- schema：删除 `literature_follow_up`，新增 adoption 的 `applicability`。
- 文档和角色：`.claude/agents/improve.md`、`agent_contracts/research_agents.md`、`docs/candidate-bundles.md`、`contract.md`、`docs/exploration-windows.md`、`program.md`；Codex 投影已同步。
- 测试：新增 `tests/test_literature_parent_diff.py`（10 项）；更新 1 个 reused 契约测试（要求 applicability）和 1 个函数名。

## 3. 验收结果

| 验收条件 | 结果 | 证据 |
| --- | --- | --- |
| 1. A 有 review、B 无、C 继承 B 时能引用并核验 A；索引中但无 review 的节点被拒绝 | 通过 | `ReviewProvenanceTest`：A 不在 compact view 中，从索引记录读取后通过；引用 B 被拒并提示 A；索引中无 review 的 X 被拒；记录缺失、来源越界和循环都被拒 |
| 2. 兄弟模型首次进入本分支、配置变化、依赖变化和 apply 后新增都被检测到 | 通过 | `ParentDiffTest`、`test_binding_and_pre_seal_check_the_same_parent_relative_rule`（apply 后新增的依赖在封印前和 record 时都被拒绝） |
| 3. 绑定和正式评估前两个时点都有检查；合法缓存复用和连续多代迭代可工作 | 通过 | `test_cached_weights_and_reused_sibling_review_are_legal`；`test_a_model_the_parent_already_carries_needs_no_new_review`（Parent 已有的模型和单纯移除都不触发） |

验证：全量 502 项通过（326 s）；变异检查中，恢复旧的“只看 compact view”逻辑使 3 项测试失败，取消登记要求使 2 项失败；文档测试、`git diff --check`、`bash -n`、Codex 同步检查均通过。

SPIRAL2 只读回放（无写入）：
- 7 个历史 reused review 的来源和持有节点核验全部通过。其中 5 个缺少新的逐 adoption `applicability`，按新契约在新绑定时会被拒绝；历史记录不重新校验、也不改写。
- 3 个节点相对其代码 Parent 引入了模型（如 `tabpfn_v2_mean`），三者都有 review。

## 4. 限制

- 只比较模型资产元数据和依赖；`external/` 中的模型配置文件变化属于代码 diff，本批不把它单独作为触发条件。
- 引入项登记按名称、SHA 或包名匹配，不判断 review 内容是否在科学上覆盖了该模型（仍由 review 的 adoption/applicability 和 Analyze 审计负责）。
- `inherited_literature` 只出现在 Depth improve 的 brief 中；Discovery 和 Development 的规则不变。
