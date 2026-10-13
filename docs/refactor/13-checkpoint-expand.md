# 批次 13 验收记录：扩展 bundle 身份并贯通可信 preparation 发布

- 基线：`4b024c6`。前置批次 08：通过（批次 09–12 也已完成）。
- 范围：按 expand–contract 扩展现有 Candidate bundle 和 Prepared Artifact。新增可选的 `preparation_inputs.json` 声明；加入受控（沙箱）preparation，并由可信记录决定产物能否被继承；提供上游引用的解析接口。本批不开放 checkpoint 继承（批次 14），不建新的缓存、服务或登记框架。
- 授权边界：只用临时目录和假 oracle；对 SPIRAL/SPIRAL2 只做只读的 code_hash 复核。

## 1. 核实到的差异

| 最终需求 | 服务器原状 | 本批结果 |
| --- | --- | --- |
| 可选的 `preparation_inputs.json`：逻辑名称、来源节点、Prepared Artifact ID/内容哈希、安全相对文件路径/哈希、用途 | 无 | `candidate_bundle.read_preparation_inputs`：严格 schema，要求固定的 64 位 SHA-256 身份（不允许 `latest`）、安全相对路径（不允许绝对路径、`..`、反斜杠）、非空用途；不接受额外字段，因此 `unlabeled`、`inheritable` 之类的自述会被拒绝 |
| 纳入 code_hash、snapshot、Parent diff、seal、归档和准备缓存身份；不含机器绝对路径；源码不变而权重变化也改变身份 | bundle 由 optimize.py、external/、assets.json、requirements.in 组成 | 声明加入 `ROOT_FILES`，因此自动进入 code_hash、snapshot（也会清除过期的声明）、seal、归档和 Prepared Artifact 身份；`bundle_changes.parent_changes` 新增 `preparation_inputs`（新增/删除/变更的引用）。更换引用的内容哈希会改变节点和准备缓存身份。没有声明的节点身份不变：SPIRAL/SPIRAL2 的 251 个已归档节点 code_hash 全部一致 |
| 继承须显式固定；正式评估后不可替换；replicas/replication/confirmation 沿用 | seal 冻结整个 bundle | 复用：声明属于 bundle，seal 之后修改会被拒绝；replication/confirmation 重跑的是同一归档 bundle |
| `assets.json` 只表示公开外部资产 | 是 | 不变；本地 checkpoint 只能出现在 `preparation_inputs.json` 中 |
| 复用 `.candidate-cache`、manifest、哈希、锁、原子发布、只读和损坏隔离 | 已有 | 复用 `PreparedArtifactStore`；受控准备在身份中加入 `preparation: controlled-v1`，因此不会与之前未受控的准备共用缓存条目；可信记录写在 manifest 的 `preparation` 字段中 |
| 在既有 preparation 入口集成受控输入隔离；资格只来自执行证明 | `LocalSubprocessAdapter` 是协作式信任模型，只设置 cwd、离线变量和代理 | 有 `preparation_inputs.json` 的 Candidate 走受控路径：`prepare` 在 bubblewrap 命名空间沙箱中运行（全部命名空间独立、没有网络、清空环境变量；只读挂载系统目录、Candidate 解释器、只含其自有文件的私有只读副本、无标签语料和已核验的公开资产；只有私有 staging 和 scratch 可写）。可信代码把挂载内容（按类型和内容身份，不写机器路径）和生成记录写进 manifest。`inheritance_status` 只依据这份记录判断资格 |
| 禁止读取 oracle、标注、评分、历史日志/trajectories、隐藏 confirmation 和未登记的宿主机缓存 | 未隔离 | 这些路径在沙箱中根本不存在（测试中读取都得到 FileNotFoundError） |
| 无法落实隔离时拒绝授予资格；普通旧节点按既有协议运行 | — | `sandbox_available` 通过实际运行一次沙箱来判断。没有声明的节点照旧运行；有声明但没有上游输入时，如果沙箱不可用，就按协作式协议运行，产物不可继承；有上游输入时则拒绝启动 |
| 保留源码/配置的来源审查；hash 完整性不等于无泄漏证明 | 只审查 .py 文件 | 受控 Candidate 的配置和数据文本也要通过同样的 evaluator 内部引用和隐藏任务名审查；文档和 contract 说明哈希只能证明用的是哪些字节 |
| 注册 → seal → 受控 prepare → 可信发布 → Session 只读启动 → 归档 | — | 受控 Candidate 的 Objective Session 也在同一沙箱中运行，Prepared Artifact 以只读方式挂载，写入和 chmod 都返回 EROFS；scratch 用完即删。每个 seed 的 `candidate_execution.json` 记录 `preparation`（是否声明、是否受控、沙箱状态）以及产物的记录哈希和资格，随 seed 目录一起归档 |
| 旧产物没有可信资格，保持可读但不可继承 | — | 没有受控身份标记或可信记录的产物一律不可继承；Candidate 自己写入的 `eligibility.json` 不起作用 |
| 声明非空但批次 14 尚未完成时，明确拒绝启动 | — | `prepared_artifact.resolve_inputs` / `require_inputs` 是唯一的引用解析接口：产物未发布、内容哈希不符、文件不在产物中或不可继承时，给出具体原因；全部通过时，仍以“checkpoint 继承尚未启用”拒绝。封印前（`slot_receipts check --changes` → `check_preparation_inputs`）和 evaluator 准备前（`preparation_plan`，结果记为 preflight failure `preparation_inputs`）都会执行这项检查 |

## 2. 修改内容

- `candidate_bundle.py`：`PREPARATION_INPUTS`、`read_preparation_inputs`；`ROOT_FILES` 和 snapshot 纳入声明。
- `candidate_execution.py`：`CandidateProgram.controlled`；`sandbox_available`、`_Sandbox`（bubblewrap 参数、挂载清单、可信记录）、`preparation_plan`；受控路径下 `prepare` 返回沙箱记录，Objective Session 只读挂载产物；受控 Candidate 的配置审查；`_candidate_settings` 供沙箱内外共用；程序身份中加入 `preparation_inputs`。
- `prepared_artifact.py`：`PreparedArtifactSpec.controlled`、受控身份标记、manifest 中的 `preparation` 记录；`PreparedArtifact.preparation/controlled` 和审计记录；新增 `load`、`inheritance_status`、`resolve_inputs`、`require_inputs`，以及 `INHERITANCE_ENABLED = False`。
- `evaluate.py`：调用 `preparation_plan`，受控时由可信代码生成 producer 的记录（输入身份、生成信息、资格），所有审计记录都带上 `preparation`。
- `scripts/graph_policy.py`：`check_preparation_inputs`；`scripts/slot_receipts.py`：封印前检查；`scripts/policy_core/bundle_changes.py`：`preparation_changes`。
- 文档：`docs/candidate-bundles.md` 新增 “Controlled preparation and preparation inputs”；`contract.md` 信任模型；`agent_contracts/ticket_roles.md`。
- 测试：新增 `tests/test_preparation_inputs.py`（6 项，其中 4 项在本机真实运行 bubblewrap，1 项通过真实 `evaluate.py` 在假 oracle 上运行）。

## 3. 验收结果

| 验收条件 | 结果 | 证据 |
| --- | --- | --- |
| 1. 普通无引用节点仍可运行；新声明贯通 hash/seal/snapshot/归档，替换内容会改变身份 | 通过 | `test_the_declaration_joins_hash_snapshot_seal_parent_diff_and_preparation_identity`（单文件 Candidate 的扩展身份为空、准备身份不含受控标记；声明改变 code_hash 和准备身份；替换内容哈希再次改变两者；snapshot 包含声明并清除过期声明；seal 包含声明，seal 后修改被拒绝；Parent diff 报告新增引用）、`test_a_reference_must_be_fixed_relative_and_carry_no_self_declared_eligibility`；全量回归和 251 个归档节点的 code_hash 复核 |
| 2. 无上游的受控 preparation 能发布可信、不可变的产物；缺隔离或缺资格的继承声明在执行前明确失败 | 通过 | `test_a_controlled_preparation_publishes_an_inheritable_artifact_and_references_are_resolved`（只读产物，记录显示 bubblewrap、无网络、只有 artifact/scratch 可写；未发布、内容不符、文件不符、旧产物都给出具体原因；合格引用以“尚未启用”拒绝；封印前检查同样拒绝）、`test_without_a_sandbox_an_ordinary_declaration_runs_uncontrolled_and_inputs_are_refused`、`test_a_declared_candidate_prepares_and_runs_in_the_sandbox_and_bad_inputs_stop_it_first`（真实 evaluator：受控准备和 5 个 Session 正常完成并记为可继承；引用缺失时在任何准备开始之前就以 `preparation_inputs` 失败） |
| 3. prepare 读评分目录被阻断；run 回写发布目录被阻断；资格自述和旧缓存不获得授权 | 通过 | `test_scoring_reads_and_session_write_back_are_blocked_and_self_claims_grant_nothing`：受控 prepare 读取评分记录、trajectory、隐藏 confirmation 和 home 文件都得到 FileNotFoundError，语料可读；Session 写入和 chmod 产物目录都返回 OSError(EROFS)，产物完整性不变；未受控的准备能读到这些文件，因此连同它自写的 `eligibility.json` 一起被判为不可继承 |

验证：全量 552 项通过（481 s）。7 项变异检查全部被测试发现：声明不进身份、受控 prepare 不进沙箱、Session 可写产物、旧产物算作可继承、打开继承开关、受控与旧准备共用缓存身份、准备前不检查上游输入。`git diff --check` 和 Codex 同步检查均通过。

## 4. 限制

- 沙箱在本机（登录节点，CPU）上实测有效。GPU 节点上需要把 `/dev/nvidia*` 设备挂进沙箱，CUDA 驱动库来自 `/usr`；这部分没有在 GPU 节点上实测。如果 GPU 节点上沙箱无法启动，`sandbox_available` 会判定为不可用，没有上游输入的节点会回到协作式协议运行（产物不可继承）。
- 沙箱环境中不保留宿主机的 `LD_LIBRARY_PATH` 等模块变量；依赖这些变量的 Candidate 在受控模式下可能失败，需要改用 venv 中的库。
- 判断是否可继承依赖 manifest 中的可信记录。在协作式信任模型下，同一用户的非受控进程理论上可以篡改缓存目录；受控进程在沙箱里看不到缓存。
- 来源链（只能来自实际 Parent 或其已登记的代码祖先）、递归核验上游、Child 只读加载上游、依赖保留和成本记账，都属于批次 14。本批的上游引用总是被拒绝。
