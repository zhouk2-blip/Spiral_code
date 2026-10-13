# 批次 14 验收记录：跑通 A→B→C 无标签继承与产物生命周期

- 基线：`64909a2`。前置批次 13、12：通过。
- 范围：在批次 13 的受控产物和身份能力之上开放 checkpoint 继承：来源限制、递归核验、Child 只读加载、兼容性检查、可信记录、成本记录、依赖保留，以及与现有 setup/seal/执行/归档链路的接入。没有新增 checkpoint Loop、缓存、账本或 oracle 累计协议。
- 授权边界：只用临时目录、合成无标签语料和假 oracle；对 SPIRAL2 只读查询。

## 1. 核实到的差异

| 最终需求 | 批次 13 状态 | 本批结果 |
| --- | --- | --- |
| 来源限于实际代码 Parent 或其祖先链；通过公开 search preparation 定位；拒绝隐藏 confirmation、任意路径、run scratch/trajectory/学习输出 | 一律拒绝上游输入 | `graph_policy.checkpoint_sources` 只读取节点归档中搜索 seed 的执行记录（双重排除隐藏 seed，按配置的 seed 顺序排列）；`check_preparation_inputs` 要求来源节点在代码祖先链上、产物属于该节点的公开搜索准备，并且 bound intent 登记了同名输入及其 full/partial 方式。引用只能写产物身份，不能写路径，所以 run scratch、trajectory 和学习输出无法被引用 |
| 递归核验 artifact/receipt、允许输入、资格、文件哈希、只读和循环；未知/缺记录/污染祖先/越界文件明确拒绝 | 只检查直接引用 | `prepared_artifact.resolve_inputs` 是唯一的解析接口（封印前、准备前和审计共用）：完整性与只读状态、内容和文件哈希、可检查的格式（safetensors 解析头部并对照文件大小，JSON、文本；pickle 一律拒绝）、可信记录，并沿记录中的上游逐层核验，发现循环、缺失或不可继承的祖先就拒绝 |
| 固定 Parent 引用 → Child prepare 只读加载 → 继续训练或原样导出 → 发布 Child 自己的产物 → Session 从 Child 产物启动 | — | 沙箱只额外挂载已核验的上游文件，以只读方式挂在 `/preparation-inputs/NAME/`，路径映射由 `SPIRAL_PREPARATION_INPUTS` 提供，看不到 Parent 的任何可写路径。Child 发布自己的 Prepared Artifact；Objective Session 只挂载 Child 自己的产物，不挂载上游 |
| 检查格式、表示、词表、参数键/形状；部分加载与 bound intent 一致并记录采用/丢弃；缺失/损坏/不兼容明确失败 | — | Child 必须写 `preparation-load.json`。可信代码 `check_load` 要求：每个上游参数都被采用或丢弃，full 模式不能丢弃；采用的参数必须以相同 dtype/shape 出现在 Child 的 safetensors 中；采用的词表或配置文件必须原样发布。不满足时不发布产物，准备按不兼容失败，不会静默随机初始化。partial 模式必须在声明中写明原因，并在 intent 中登记 |
| 首个正式 replica 前固定；默认按 search seed 顺序选择；replica/replication/confirmation 不变 | 声明随 seal 冻结 | `scripts/preparation_inputs.py add` 选择配置顺序中第一个可继承的公开搜索产物；每个 search seed 各自准备，引用同一组固定的上游产物，并在记录中注明共享初始化 |
| oracle 学习状态只留在 Session；复制/重命名/重新登记不能获得资格 | Session 只读挂载 | 复用；手工复制的缓存条目会因身份或记录不符被拒绝 |
| Child 缓存身份包含全部上游引用；命中缓存仍检查资格、完整性和约束；两代以上同样有效 | 声明在身份中 | 复用；每次评估在使用缓存之前都会重新解析整条上游链，祖先缺失时即使 Child 已有缓存也会拒绝 |
| 复用审计记录上游投资与 Child 新增成本 | — | 可信记录的 `investment` 包含本次准备时间和整条上游链的准备时间；每个 seed 的 `candidate_execution.json` 记录 upstream 身份 |
| 依赖保留；归档保留声明与来源链；大权重不入 Git；来源缺失时报错，不冷启动 | — | `prepared_artifact.retained` 和 `preparation_inputs.py retained` 计算归档声明依赖的全部产物（含祖先）。目前没有缓存清理工具，只会隔离完整性损坏的产物；文档要求任何清理都排除这个集合。归档保留声明和可信记录，权重留在缓存中 |
| 接入 advance 的 setup/执行/归档链路 | — | 检查发生在 `slot_run.sh` 封印前的 `slot_receipts check --changes`（advance 给出的 seed 工作会经过这里）和 evaluator 准备前；per-ticket brief 在 `focus.artifacts.preparation_sources` 中列出可继承的来源。没有新增 Loop |
| 并发发布和缓存租约沿用原实现 | — | 复用；测试中两个并发的相同准备只发布一次 |

## 2. 修改内容

- `prepared_artifact.py`：递归的 `resolve_inputs`（`_checked_input`、`_ancestry`）、`safetensors_header`、`check_load`、`controlled_record`（evaluator 与测试共用的可信记录）、`retained`；去掉批次 13 的继承开关。
- `candidate_execution.py`：`PrepareRequest.upstream`；`_Sandbox.upstream` 只读挂载上游文件并记录；`preparation_plan` 返回解析后的上游。
- `candidate_bundle.py`：可选的 `load`（full/partial 及原因）；上游文件格式限制。
- `evaluate.py`：把上游传给沙箱，用 `controlled_record` 生成可信记录，审计中带上上游身份（不含机器路径）。
- `scripts/graph_policy.py`：`checkpoint_sources`、`_code_ancestry`、带来源/公开 seed/intent 登记检查的 `check_preparation_inputs`，以及 brief 中的 `preparation_sources`；`scripts/slot_receipts.py` 传入 snapshot。
- 新增 `scripts/preparation_inputs.py`（`sources`、`add`、`retained`）。
- schema：`research_intent.preparation_inputs`。
- 文档：`docs/candidate-bundles.md` 新增 “Inheriting an upstream checkpoint”；`agent_contracts/ticket_roles.md`、`.claude/agents/improve.md`（Codex 已同步）、`contract.md`。
- 测试：新增 `tests/test_checkpoint_inheritance.py`（5 项：真实沙箱中的 A→B→C、各类拒绝、写回和 seed 共享、来源规则、真实 evaluator 的 A→B）；`tests/test_preparation_inputs.py` 改为继承已开启后的断言。

## 3. 验收结果

| 验收条件 | 结果 | 证据 |
| --- | --- | --- |
| 1. 受控合成无标签 A→B→C 连续继承成功，上游文件不变；替换引用同时改变节点与缓存身份 | 通过 | `test_a_b_c_continue_unlabeled_preparation_and_the_reference_is_identity`（B、C 记录各自的上游和加载统计；A 的文件字节不变；C 的上游投资包含 A 和 B；记录中没有机器路径；C 改为引用 A 后 code_hash 和缓存身份都改变；C 的 Session 写产物得到 EROFS）、`test_b_prepares_from_a_through_the_evaluator_and_records_the_chain`（真实 evaluate.py） |
| 2. 污染祖先、oracle run checkpoint、路径越界/循环、缺失/损坏/不兼容都被拒绝，无法读取隐藏记录 | 通过 | `test_illegal_or_unusable_upstreams_are_refused`（旧产物、带 session scratch 的伪造记录、祖先被污染、损坏的 safetensors、循环、未发布、`../` 路径、pickle 格式、不兼容的形状、full 模式下丢弃参数都被拒绝且不发布任何产物；partial 模式被记录；祖先之后消失时，后代不会冷启动）、`test_sources_are_ancestors_public_search_runs_and_registered`（隐藏 confirmation seed 的产物、非祖先来源、未登记的 intent 都被拒绝；祖父节点是合法来源） |
| 3. Session/seed/task 不回流状态；replica/confirmation 固定引用；并发、缓存、归档与引用保留都通过 | 通过 | `test_preparation_cannot_write_upstream_and_seeds_share_one_fixed_reference`（在 prepare 中写上游得到 EROFS，上游不变；两个并发的相同准备只发布一次；不同 seed 各有产物但引用同一上游）；第 1 项中的 Session 写回测试和 `retained` 保留集合；seal 冻结声明（批次 13 测试） |

验证：全量 557 项通过（432 s）。8 项变异检查中 7 项被测试发现：不核验祖先、不检查格式、不比较形状、full 模式允许丢弃、上游以可写方式挂载、任意节点都可作为来源、忽略 intent 登记。只去掉一层隐藏 seed 过滤时测试不会失败，因为另一层仍然生效；两层都去掉时测试会失败。`git diff --check` 和 Codex 同步检查均通过。

真实运行只读检查：SPIRAL2 当前 Anchor 有 3 个公开搜索准备，全部是此前未受控的产物，因此都不可继承；需要从固定的合法输入重新做受控准备，才能开始继承。

## 4. 限制

- 兼容性检查只覆盖 safetensors 的参数名/dtype/shape，以及 JSON/文本文件是否原样发布；无法验证参数值是否真的来自加载（继续训练后数值本来就会改变）。参数改名后再加载的情况会被判为不兼容。
- `preparation-load.json` 由 Candidate 填写，可信代码只能用可检查的事实去核对它。
- 目前没有缓存清理工具，所以“依赖保留”的形式是 `retained` 查询加文档约束，而不是在删除时强制拦截。
- 恢复缺失的上游需要同一个产物身份和内容；训练不确定时，重新准备得到的产物内容会不同，只能重新声明。
- GPU 节点上的沙箱（`/dev/nvidia*`）仍未实测（见批次 13）。
