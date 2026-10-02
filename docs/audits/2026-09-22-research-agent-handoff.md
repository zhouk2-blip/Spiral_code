**研究 agent 上下文交接审计｜2026-09-22**

审计对象是当前工作区，包括未提交修改。审计期间仓库另有更新，因此对受影响链路重新读码、生成请求并复测；最终基准 HEAD 为 `c8e6a7f8c8f0f5d2270608df12eb1d3bacc8ff2b`，受审文件版本以附件 SHA-256 为准，不能仅用 HEAD 代表。报告采用复核后的结论。本轮仅新增本报告和复现附件，没有修改运行代码、提示词、schema、研究规则或真实实验记录，没有启动 GPU、Evaluator、Candidate 或 oracle，也没有推进真实 campaign。

结论：当前的“精简上下文＋按需证据索引”已覆盖全部 11 个角色。原先 Improve 的字段名问题、Analyze 只有三个上下文字段的问题，在当前版本不成立。主要缺陷位于状态更新后的 brief 刷新、报告路径约定、slot 生命周期、结果身份校验，以及 accepted replica 与实际材料版本的对应。新版归档已正确处理 replication 的新 seeds 和无 worktree 的 finalization 恢复；这两项不列为当前缺陷。

本报告列出 **14 项当前问题：6 项 P1、7 项 P2、1 项 P3 文档同步问题组**。P1 表示正常流程可能阻断关键交接或混淆实验身份；P2 表示特定阶段/异常边界的交接缺陷或证据可达性问题；P3 表示已有可用替代材料，但读取说明不准确。没有把“未内嵌全部历史”“合法 null”“本地缺少历史材料”本身算作缺陷。

**1. 审计材料与复现入口**

- [复现脚本](./2026-09-22-handoff-evidence/reproduce.py)：17 组定向核查，所有 campaign 写入新的 `/tmp/spiral-handoff-probes-*`，不调用真实实验；finalize 测试调用实际 node_archive._finalize，仅替换 Git；不调用外部发布 launcher。setup 测试只进入实际占用检查。
- [结构化复现结果](./2026-09-22-handoff-evidence/results.json)、[实际 brief 字段映射](./2026-09-22-handoff-evidence/role-field-map.json)、[brief 样例](./2026-09-22-handoff-evidence/brief-samples)、[全局 request 样例](./2026-09-22-handoff-evidence/request-samples)。样例中的绝对路径指向生成时的临时 campaign；重新运行脚本会生成新的路径。
- [受审源文件哈希](./2026-09-22-handoff-evidence/source-hashes.json)、[现有测试输出](./2026-09-22-handoff-evidence/unittest-filtered.log)。当前现有套件 305 项全部通过：主批次 304 项，加上单独补测的 1 项；[补测输出](./2026-09-22-handoff-evidence/unittest-current-supplement.log)。原因见第 6 节。

复现命令，从仓库根目录执行：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 docs/audits/2026-09-22-handoff-evidence/reproduce.py "$PWD"
python3 -B scripts/sync_codex_agents.py --check
```

复现脚本打印 `PROBE_OUTPUT`，目录中保留结果和所有临时请求。`verified` 表示报告描述的行为已复现，**不表示该链路正确**。修复后，针对旧缺陷的断言应改为新的验收断言。

**2. 完整角色—输入—输出映射**

下表用 `R = <repo>/runs/<RUN_TAG>`、`P = R/policy`、`W = <repo>/.worktrees/slot-N`、`S = W/runs/staging` 表示路径。`T` 是 ticket ID，`H` 是 context 内容哈希前 12 位。`C` 表示下面定义的公共上下文；表中“必需”是角色履职所需的读取约定，不表示仓库已经存在输入 schema。

程序唯一的角色注册表为 [scripts/policy_core/agents.py:26](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/agents.py:26)，共 11 个角色；backfill 和 context-preview 是辅助入口，不是另外两个研究角色。`.claude/agents/*.md` 是角色源，`.codex/agents/*.toml` 是投影；本次 `sync_codex_agents.py --check` 通过。当前运行调度是主 agent 执行 `program.md`；仓库没有自动启动这些研究 agent 的 Python 调度器，也没有实现一个会自动更新 brief 的 `apply` 子命令。

| 角色及入口 | 必需的输入/读取约定 | 条件输入、合法空值 | 原始材料的定位 | 输出位置/格式 | 实际绑定、读取及后继 |
| --- | --- | --- | --- | --- | --- |
| **idea**；draft ticket 的 `brief --role idea` | `ticket`、`stage_profile`、`context.lineage_id`、`bound_methods`、`method_catalog`、C；读取已绑定方法以判断差异 | 首批 `bound_methods=[]`、节点/cluster 为空合法；无 Parent/Anchor 合法 | C 的索引；仓库 `smiles_method.md`、`cross_domain_black_box_methods.md`；角色/benchmark contract 路径 | `P/responses/T-idea.json`，`method_proposal` | `bind-idea --input` 读取显式传入的文件并写入 snapshot 的 `lineages[L].method_proposal`；之后重新生成 draft brief，进入 `focus.method_proposal`。长文本缺口见 F10 |
| **draft plan/apply**；draft ticket | plan：绑定的 `focus.method_proposal`、冻结 `stage_profile`、`context.minimum_mean_effect`、C；apply：**最新 `context.bound_intent`**、candidate source | root 的 `focus.parent/anchor=null`、无 `parent_intent` 合法；Discovery 无 Blueprint/active layer；plan 时尚无 `bound_intent` 合法 | `focus.artifacts.candidate_source = W/optimize.py`；公共 contract 路径；相关历史走 C | plan：`P/responses/T-draft.json`，`research_intent`；apply：改 candidate source，并返回 `implemented_intent: ...` 一行 | `bind-intent --input` 更新 snapshot/slot ticket；评估执行 W 的源代码。没有自动重写 brief，也没有机器可读的 plan/apply phase，见 F02 |
| **improve**；improve/ablation ticket | Parent 原 intent、父节点证据、当前机制、冻结 profile、C；apply 读取 bound intent | Discovery 只有 screening seed 合法；Development 有 Blueprint/active layer；Research in Depth 无这两者；ablation 的任务方向由 ticket/绑定 intent 给出 | `parent_source`、`parent_evaluations`、C 的 node/observation/published 索引；Development 的 blueprint 文件 | plan：`P/responses/T-improve.json`，`research_intent`；apply：W/optimize.py 和一行执行/阻塞说明 | `bind-intent` → 刷新后 brief → apply → slot_run；F02、F06 影响此链路 |
| **debug**；recovery ticket | 失败的 `focus.parent`、完整 `context.parent_intent`、父节点失败 summary/log、最小修复范围 | 无 Blueprint 的 Discovery/Depth 合法；失败报告中某个 summary/trajectory 不存在时只能使用现有日志，不得假定成功 | `parent_source`、`parent_evaluations[*].directory/run/summary`；C | `P/responses/T-debug.json`，`research_intent`；提示词还要求修改 W/optimize.py | `bind-intent` → 再评估 → record；有失败 summary 的 recovery 已构造验证；无 summary 的失败会更早卡在 assemble，见 F08。提示词没有 draft/improve 那样明确拆成两次 plan/apply 调用 |
| **molecular**；每节点评估后显式 `brief --role molecular` | `context.node_id/task_ids/molecular_digest`；`this_node_trajectories`；引用核查使用 `context.citation_trajectory_paths` | Parent 可无；`tasks_without_trajectories` 中的任务应省略；无可读分子时可跳过；comparison 允许不完整 | 本轮 S 的 search-seed trajectories；已发布 Parent trajectories；C。replication 路径有 F05 | brief 指向 `P/responses/T-molecular.json`；program 又要求写 `S/molecular.json`；`molecular_report` | Analyze 只读 response 副本；assemble 优先 staging，再 fallback response；record 再校验并写 node 的 `molecular_assessment`。见 F04、F12 |
| **analyze**；molecular 后显式 `brief --role analyze` | `context.node_id/research_intent`、当前实现和本轮 seed 材料、Parent 对照（若存在）、C、`comparison` | `molecular_assessment=null` 合法；root 无 Parent；Development scope 在 `focus.active_layer` 和 blueprint 文件；`context.blueprint` 不生成；replication/baseline 继承原 intent | `this_node_evaluations` 是 seed **目录列表**；`parent_evaluations` 是对象列表；candidate/parent source；C；可用时 `code_parent_comparison` | `P/responses/T-analyze.json`，`analysis_report`；program 要求另交 `S/analysis.json` | assemble **只读 S/analysis.json** → result.analysis → record 校验 observable/node ID → node.activation_evidence / layered interpretation → Curate、后续研究。见 F03 |
| **blueprint**；Development blueprint ticket | `context.lineage_id/blueprint_version/planning_budget`、代表节点实现和证据、已有版本（修订时）、C | 初版 blueprint_version 可无；ticket 无 seeds；未选 active layer 合法；`context.blueprint` 并不生成 | Parent 发布实现/每 seed 证据；正常 setup 后 candidate_source 是同一实现的 worktree 副本；`focus.artifacts.blueprint`、`blueprint_versions` 定位既有版本 | `P/responses/T-blueprint.json`，`layer_blueprint` | `bind-blueprint` schema＋lineage/version/layer budget 校验 → `P/blueprints/L-vNNN.json`，snapshot 记录版本 → 后续 improve/debug/focus；只释放逻辑 slot，未清 worktree，见 F07 |
| **search_policy**；Research in Depth 的 `plan` 全局请求 | `selected_lineage/current_anchor/global_objective`、slot 数、role weights、C、`research_state`；首次还读 `open_profile_epoch/allowed_oracle_batches` | optional_research_brief 可 null，must_preserve 可空，round injection 可 null；初始 goals/approaches 可空；首个 policy 之后先 baseline | C 的完整证据索引和固定 catalog 版本；`research_state.history_path` 是研究状态 **CURRENT 指针文件**，需继续打开其版本文件 | `P/requests/search_policy-H.json` → `P/responses/search_policy-H.json`；`search_policy` | FileAdapter 读同一 response；校验后更新 ResearchStore、生成/冻结 portfolio、绑定 goal/approach/mechanism/source 等；初次开 profile epoch 并生成 baseline。见 F11 |
| **curate**；`close-round` 全局请求 | `context.round/new_observations`、C；managed 模式读 catalog 并返回增量解释 | 新 observations 可以是失败/未充分比较的节点；immutable observation 可能早于补充 replicas；`activation_evidence/replica_scores` 不直接内嵌于精简 new_observations | `evidence_index.observation_path_template`、node/published 模板；完整本轮 intent 内嵌；历史 catalog 版本可定位 | `P/requests/curate-H.json` → `P/responses/curate-H.json`；`curate_report` | legacy：立即 apply_curate_report，写 cluster/observation；managed：保存 last_curate_report，Anchor 决策后 finish_round，写 `P/catalog/curate/<hash>.json` 并发布 catalog/handoff；同轮固定版本的边界见第 5 节 |
| **anchor_selector**；Development/Depth `close-round` 全局请求 | shortlist、current_anchor、node_dossiers、global_objective、curate_view、C | Discovery 不调；active_layer 在 Depth 为 null；brief/injection 可空；catalog/research_state 依运行阶段 | `P/shortlists/round-NNNN-L.json`；C 的节点/原始证据和 catalog；node_dossiers 是摘要 | `P/requests/anchor_selector-H.json` → 对应 responses；`anchor_decision` | FileAdapter → shortlist/引用/约束校验 → campaign.close_round 决策或既有确定性 fallback → anchor history/report；managed 使用冻结的 round pin，本轮新 Curate 解释留待发布后使用，见第 5 节 |
| **catalog_review**；managed plan 前/finish_round 边界/`research_catalog.py review` | 冻结 `catalog_version/review_reasons/review_scope/classification_index/evidence_index`；读原 intent、比较双方和必要日志 | review reasons 按配置触发；没有 CURRENT catalog 时不走 managed 链路；证据不足必须保持 gap；无 ticket/focus/stage_profile 合法 | C 的 catalog_path 和原始节点路径；claim source 相对 **R**；`P/catalog/reviews/PENDING.json` 固定版本 | `P/catalog/reviews/requests/catalog_review-H.json` → 同层 responses；`catalog_review`，prompt 要 base_version，schema/consumer 允许省略 | request_review 校验版本 → CatalogStore.build/stage/publish → CURRENT、LAST、completed；下一轮 pin 版本后提供给所有角色。独立 CLI pending 返回 2；经 graph_policy plan 返回 3 |

公共上下文 **C** 来自 [scripts/policy_core/contexts.py:59](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/contexts.py:59)，每个研究角色都会获得，不能只看 `_raw_agent_context()` 的某个分支就下结论：

| 字段 | 实际类型、含义和继续读取要求 |
| --- | --- |
| `evidence_view` | object；`nodes` 是按 node ID 索引的相关节点摘要，`clusters` 是相关 legacy cluster 摘要；`observations/blueprints/blueprint_history={}` 是**有意省略**；不是全部历史 |
| `evidence_index` | object；known_node_ids/known_cluster_ids 是合法引用 ID 列表；node/observation/cluster 模板指向 JSON **文件**，published 模板指向节点**目录**；使用模板前须代入相应 ID；catalog_path 可 null |
| `catalog`、`handoff` | object；legacy 的 catalog.version 可 null、列表可空；managed 的 catalog 是特定版本的精简内容；handoff 只来自已发布版本；完整记录可从 catalog_path 读取 |
| `parent_intent`、`bound_intent` | Parent 存在时前者是完整 intent；本 ticket 已绑定且角色不是 Analyze 时生成后者。Analyze 使用完整 `research_intent`。字段未生成与“生成后值为 null”应分开处理 |
| `pending_intents` | list；其他已绑定、未终结 ticket 的简要 intent；用于并行干预检查，不是最终历史 ledger |
| `task_research` | object；goal_id/approach_id/question/mechanism_ids/source_node_ids/conditions/rationale/catalog_version/combination。非 managed 或不适用时成员可 null，不表示缺少一项实验条件 |
| `evaluation_conditions` | object；辅助解释 stage、profile epoch、tasks、search seeds；明确说明 **per-ticket stage_profile 才是权威** |
| `research_state` | 仅选定 lineage 后的 Research in Depth 生成；goals/approaches/account/blocker、相关 experiments、recent_progress、history_path、review_due、limits；人类 selection_rationale 不传入 |

同名字段不能互换：`context.active_layer` 在 draft/improve/debug 是 **layer ID 或 null**；`focus.active_layer` 是 layer **对象或 null**；Anchor Selector 的 `context.active_layer` 是 layer **对象或 null**。`focus.parent/anchor` 常是 `{node_id, evidence_ref}`，不能当完整节点；当节点未进入相关摘要时也可能保留一个独立摘要。`context.method_catalog` 是已绑定 lineage 的摘要**列表**，不是 `smiles_method.md` 文件内容。

公共路径及生命周期如下，生产者位于 [scripts/graph_policy.py:473](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:473)、[scripts/graph_policy.py:600](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:600)、[scripts/policy_core/contexts.py:126](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/contexts.py:126)：

| 字段/文件 | 文件或目录；生成时点与有效期 |
| --- | --- |
| `.slots/slot-N.ticket.json`、`.slots/slot-N.brief.json` | ticket/brief 文件；共享主仓库的 slot 路径；next 写 ticket，brief 命令才写 brief；不是按 run 隔离。F06 说明身份和复用问题 |
| `P/requests/T-role.json` | per-ticket brief 的归档副本；每次 brief 会覆盖同名文件，plan/apply 未分版本。归档中的 staging 地址不是永久地址 |
| `focus.artifacts.worktree/candidate_source` | W 目录 / W/optimize.py 文件；正常先 setup，再交 build 角色；finalize 后 W 会删除。idea/blueprint 是否需要 setup 由 runbook 控制 |
| `parent_source/parent_node_dir` | R/nodes/Parent/optimize.py 文件 / 节点目录；不存在时明确 null；root 的 null 合法 |
| `parent_evaluations` | `list[object]`，成员为字符串 seed、directory，以及实际存在时的 summary/run 文件路径；不是一个 JSON 文件路径 |
| `this_node_evaluations` | `list[str]`，S/seed-N **目录**；须额外打开 summary、run.log、tasks、trajectories；筛选 search seeds；replication 误选 published 见 F05 |
| `this_node_trajectories/parent_trajectories` | `list[str]`，具体 JSONL 文件；当前/Parent 源不同；看见 Parent trajectory 不等于它自动属于 current-node 的 cited_smiles 白名单 |
| `curate_observations/mechanism_clusters/blueprint_versions` | **目录路径**；需枚举或使用对应 ID 模板，不是已内嵌内容；尚无历史时目录可能尚未创建 |
| `focus.artifacts.blueprint` | Development 已存在 Blueprint 时的具体版本 JSON 文件；其他情况 null；初版 blueprint 角色没有“上一版”可读 |
| `benchmark_contract/role_contract` | 主仓库的绝对文件路径，避免工作目录切换影响；全局角色说明仍按仓库相对路径读 contract |
| `research_state.history_path` | ResearchStore 的 CURRENT 指针；按该指针继续读取 versions 中的状态，不能把路径字符串当历史内容 |
| catalog claim 的 `sources` | 相对 **R**，例如 `policy/nodes/n-....json`、`nodes/n-.../seed-N/run.log`；不是相对 W、P 或 shell cwd；CatalogStore 校验文件位于 run 内并限制 search evidence |

通过正常 CLI 生成时，brief、response_path 和大多数 artifact/index 路径是绝对路径。即使 agent 在 W 内读取，绝对地址仍有效。`program.md` 的 `runs/staging/*.json` 则没有这个性质，见 F03/F04。真实研究 agent 的 OS 身份、平台权限提示及子进程 cwd 未在本次调用；仅凭角色配置允许 Read/Bash 不能宣布真实权限验证通过。

**3. 已确认问题及最小修复建议**

**F01｜P1｜record 未核对命令 ticket 与 result 的身份、seed 和绑定 intent**

- **影响/触发：** 主 agent 搬运了其他 ticket 的结果，或 slot 残留旧 result。
- **期望与实际：** 消费端应确认结果属于当前冻结任务；实际对 ticket_id/lineage/stage/Parent/layer 等仅 `setdefault`，并用 result 自带 research_intent 校验 Analyze。已有值与当前 ticket 不同也不会被这一层拒绝；完成时以 result 实际提供的 seeds 计算 completed_seeds。
- **生产者/消费者：** [scripts/policy_core/execution.py:287](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/execution.py:287) 生成 result；[scripts/graph_policy.py:895](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:895)、[scripts/graph_policy.py:918](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:918)、[scripts/graph_policy.py:951](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:951)；[scripts/policy_core/campaign.py:1726](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/campaign.py:1726)。
- **行为/验证：** R03 把 L01/ticket A 的 result 交给 `record --ticket B`（L02）；B 被标记完成，node 仍属于 L01，并保留 A 的 intent。当前 record 对 seed 集的缺少比对是静态确认；新版正常 replication 发布路径已改正，不能再用旧 shell 行为描述它。底层仍有 code hash/replica 校验，不能据此推断这层身份关联已检查。
- **最小修复：** record 前核对 run/ticket、lineage、stage/profile、Parent/reused node、绑定 intent 和**本 ticket 要求的 seed 集**，拒绝不匹配。用 ticket＋结果指纹实现相同输入的幂等重试；不要用宽松 setdefault 替代交接校验，也不要破坏合法 replication/recovery 的现有身份语义。

**F02｜P1｜bind-intent 更新 ticket，却不刷新 apply 将读取的 brief**

- **影响/触发：** 按 `program.md` 执行 draft/improve plan → bind-intent → apply，继续传原 brief。
- **期望与实际：** apply 必须读规范化后的绑定 intent；bind 只更新 snapshot 和 reservation。原 brief 无 bound_intent，且 `ticket.research_intent` 被 brief 主动去除。managed bind 还会补齐/规范化机制和研究关联，不能认为 plan 返回 JSON 就等于绑定结果。
- **生产者/消费者：** [scripts/graph_policy.py:657](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:657)、[scripts/graph_policy.py:739](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:739)、[scripts/graph_policy.py:752](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:752)；[scripts/policy_core/contexts.py:156](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/contexts.py:156)；[.claude/agents/draft.md:69](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/draft.md:69)、[.claude/agents/improve.md:89](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/improve.md:89)；调度 [program.md:89](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/program.md:89)、[program.md:102](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/program.md:102)。没有实现自动 apply 调用或自动 rebrief。
- **行为/验证：** R01：旧 brief 字节对应内容不变，reservation 已含 intent，但旧 context 仍无 bound_intent；显式再执行 brief 后修复。当前 `response_path`、归档 request 也未区分 plan/apply 版本。
- **最小修复：** bind 成功后重写/失效旧 brief，并把新路径和 intent 指纹交给 apply；至少在 runbook 中强制 bind → rebrief → apply。为请求标明 plan/apply phase，避免只给一个同时包含两段说明的角色和一份无阶段字段的 brief。

**F03｜P1｜Analyze 的 response_path 不是 assemble 的读取位置**

- **影响/触发：** Analyze 按角色说明只向 brief.response_path 写 JSON。
- **期望与实际：** [.claude/agents/analyze.md:38](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/analyze.md:38) 要求写 response_path；[scripts/graph_policy.py:661](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:661) 给 `P/responses/T-analyze.json`；assemble 在 [scripts/graph_policy.py:872](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:872) 只读 `S/analysis.json`，没有 fallback/导入步骤。
- **人工交接位置：** [program.md:151](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/program.md:151) 明确要求主 agent 将 Analyze JSON 写到 `runs/staging/analysis.json`。这是确实存在的**自然语言搬运要求**，不是可靠的程序化复制；同一 runbook 的 brief 段还要求 agent 写所命名的 response_path。相对 `runs/staging` 的 cwd 未固定，在主仓库 cwd 下也不是 S。
- **行为/验证：** R02 写 advertised response，assemble 得到 `analysis=null`，成功 draft 的 record 在 [scripts/graph_policy.py:906](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:906) 被拒绝。baseline/replication 没有相同强制 analysis 门槛，不应认为一定会及时报错。
- **最小修复：** 选择一个规范输出路径，brief 与 assemble 共用解析器；或增加明确的 ingest/copy 命令，验证 ticket/node/intent 后原子写入 S。runbook 使用生成的绝对目标地址，不能靠主 agent 猜 cwd。

**F04｜P2｜Molecular → Analyze 与 Molecular → assemble 读取不同副本**

- **影响/触发：** 主 agent 只遵守 program 的 staging 写入要求；或 response 和 staging 都存在但内容不同。
- **期望与实际：** [program.md:134](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/program.md:134)、[program.md:139](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/program.md:139) 表示先有 molecular 报告再生成 Analyze brief；但 Analyze 只读 `P/responses/T-molecular.json`，assemble 则优先 `S/molecular.json`，再 fallback response。
- **生产者/消费者：** [.claude/agents/molecular.md:40](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/molecular.md:40)、[scripts/graph_policy.py:379](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:379)、[scripts/graph_policy.py:873](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:873)；record 在 [scripts/graph_policy.py:925](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:925) 消费组装后的 molecular。
- **行为/验证：** R02：只写 staging 时，Analyze 的 molecular_assessment 为 null；双副本分别含 RESPONSE REPORT / STAGING REPORT 时，Analyze 看到前者，record 的输入包含后者。
- **最小修复：** 与 F03 共用规范报告路径或显式导入器；多个副本存在时校验内容指纹，不能让不同消费者采用不同优先级。Analyze 输入注明报告原文路径，并在报告绑定后重新生成。

**F05｜P1｜活动 replication 的 focus 指向旧 published seeds，而 digest/comparison 指向本轮 staging**

- **影响/触发：** replication ticket 已携带目标 node_id，且该节点目录已经发布。
- **期望与实际：** post-run agent 需要刚运行完的 ticket seeds；`agent_focus()` 只以 node_id＋published 目录存在为条件，覆盖 this_node_evaluations/trajectories。它把“节点曾发布”当成“这次 ticket 已发布”。与此同时 context 的 digest、citation paths、comparison 来自当前 S。
- **生产者/消费者：** [scripts/graph_policy.py:564](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:564) 对照 [scripts/graph_policy.py:423](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:423)、[scripts/graph_policy.py:452](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:452)；[.claude/agents/analyze.md:40](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/analyze.md:40)、[.claude/agents/molecular.md:30](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/molecular.md:30)。
- **行为/验证：** R05：ticket `[1,2]`；focus 仅列 published `seed-0`；molecular digest 却列 `1,2`。文件都真实存在，不是“本地没有实验数据”造成的假阳性。会分析错 panel，并可能产生 digest 与轨迹引文冲突。
- **最小修复：** 根据 ticket 执行/发布状态及 seed 归属选材料；活动 ticket 优先列本轮 staging；需要合并历史 seeds 时明确区分历史和本轮来源，不能单靠 node 目录存在决定。

**F06｜P1｜slot 复用和跨 run 入口缺少身份/新鲜度校验**

- **影响/触发：** 旧角色晚到的 bind、slot 被 next 重新分配、或命令 run-tag 与全局 `.slots` 中的 reservation 不一致。
- **期望与实际：** brief/assemble/bind 应核对 reservation 属于该 run、ticket 仍活动且 snapshot 的 slot_reservations 一致；实际 brief 直接取 slot 文件中的 ticket，旧 brief 不随 next 失效；bind-intent 允许已完成 ticket，并会覆盖该 ticket 原 slot 的当前 reservation。
- **生产者/消费者：** [scripts/graph_policy.py:312](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:312)、[scripts/graph_policy.py:627](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:627)、[scripts/graph_policy.py:700](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:700)、[scripts/graph_policy.py:755](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:755)、[scripts/graph_policy.py:828](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:828)；require_ticket 只检查存在，见 [scripts/graph_policy.py:124](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:124)。
- **行为/验证：** R04：新 ticket 已占 slot 时，旧 completed ticket 再 bind，slot 文件被旧 ticket 覆盖，但 snapshot 仍把 slot 指向新 ticket；另一个空 run 也可生成该外来 ticket 的 idea brief，输出写到另一个 run 的 responses。单独“历史 brief 留存”不是缺陷，缺陷是活动入口不验证它与当前 reservation 的关联。
- **最小修复：** reservation 明确 run_tag/任务版本；所有 slot 入口核对 `(run, slot, ticket, status)` 与 snapshot。终态 bind 拒绝，或只允许指纹一致且不覆盖 slot 的幂等返回；next 失效旧活动 brief，dispatch 传带 ticket/版本的固定路径。

**F07｜P1｜Blueprint 完成后只释放逻辑 slot，按 runbook 创建的 worktree 未清理**

- **影响/触发：** 按通用步骤对 blueprint ticket 执行 setup，然后 bind-blueprint，再复用该 slot。
- **期望与实际：** [program.md:65](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/program.md:65) 统一先 setup，[program.md:110](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/program.md:110) 表示 bind blueprint 后 ticket 完成；`bind_blueprint_command` 完成状态和释放 SlotPool 后不删除 W/旧 reservation/brief；无 seed 的 blueprint 不能直接套用正常 assemble/finalize。
- **生产者/消费者：** [scripts/slot_setup.sh:42](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/slot_setup.sh:42)；[scripts/graph_policy.py:796](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:796)；下次 [scripts/slot_setup.sh:15](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/slot_setup.sh:15) 拒绝 occupied slot。
- **行为/验证：** R13 建立 setup 后应存在的临时 W，真实 bind-blueprint 后 ticket 已 completed，但 W 仍在；实际下一次 setup shell 退出 1：`slot_setup: occupied slot 0`。未实际安装候选环境。
- **最小修复：** 增加无评估 ticket 的显式完成/清理路径；或者 blueprint 分支不建 W、直接用 published candidate_source。二者都要同步 runbook 和 brief，不能只释放逻辑 slot。

**F08｜P2｜没有 summary 的失败无法从 parse 交接到 record/recovery**

- **影响/触发：** 超时/kill/崩溃发生在 summary 写入前；run.log 或部分 trajectories 可以已经存在。
- **期望与实际：** slot_parse 将无 summary 的 124/137/143 写为 retryable；assemble 完全不读 parsed.env，只枚举 summary，因无 replica 或缺 seeds 拒绝。debug 的失败 Parent 需要先有 ledger node，现有主链未把这些失败材料转换成可记录的失败结果。
- **生产者/消费者：** [scripts/slot_parse.sh:24](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/slot_parse.sh:24)、[scripts/slot_parse.sh:31](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/slot_parse.sh:31)；[scripts/policy_core/execution.py:393](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/execution.py:393)；[scripts/graph_policy.py:839](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:839)、[scripts/graph_policy.py:851](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:851)；[.claude/agents/debug.md:40](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/debug.md:40)。
- **行为/验证：** R06 有 retryable parsed.env、run.log、部分轨迹，仍报 `slot 0 produced no evaluator summary`，ticket 留在 running。对照 R12：合法失败 summary 可以 record，并生成能读到父日志和完整 intent 的 recovery/debug brief。
- **最小修复：** 由可信执行层持久化真实退出状态/已有资源信息，并支持失败结果的组装；没有测得的 score/oracle 数保持缺失，不能编造成功 receipt。将原始失败日志交给现有 recovery 规则，保留现有预算和重试上限。

**F09｜P2｜持久化 replica 的 logs_and_artifacts 仍指向已删除的 staging**

- **影响/触发：** 正常首次 finalize 成功并清理 W。
- **期望与实际：** 持久化记录应指向发布后的材料；assemble 传入 S/seed-N，replica_from_summary 将该绝对地址写进 logs_and_artifacts，ledger 原样保存，finalize 后删除 W。
- **生产者/消费者：** [scripts/graph_policy.py:848](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:848)、[scripts/policy_core/execution.py:283](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/execution.py:283)；[scripts/policy_core/evidence.py:486](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/evidence.py:486)；[scripts/node_archive.py:158](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/node_archive.py:158)。
- **行为/验证：** R14 调用新版正常首次 _finalize：published run.log 存在，但持久化 replica 的 logs_and_artifacts 不存在。新 brief 的 Parent 路径会重新推导 published 地址，因此不能声称所有后续角色都读不到；坏的是原始 replica 提供的这一地址。
- **最小修复：** 发布时将权威持久化路径解析为 R/nodes/node/seed-N，或存 run-relative 稳定地址；staging 地址若需留审计，应单独命名，不作为现行 artifact locator。

**F10｜P2｜根 Draft 的绑定方法被截断，却没有完整 proposal 的直接定位路径**

- **影响/触发：** 合法 method_proposal 字符串超过 800 字符，关键方法约束在后半部分；尤其是尚无任何 node 的首个 root。
- **期望与实际：** Draft 用 `focus.method_proposal` 实现已绑定的方法；compact_focus 对字符串截断，并加“full text in source”。完整 proposal 只在 snapshot/原始 bind 输入；brief 没有 proposal 原文路径、snapshot 路径或等价方法条目的完整索引。method_catalog 只有名称/root/anchor，首个 root 的 known_node_ids 为空。
- **生产者/消费者：** [scripts/graph_policy.py:675](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:675)、[scripts/graph_policy.py:502](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:502)；[scripts/policy_core/contexts.py:176](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/contexts.py:176)、[scripts/policy_core/contexts.py:217](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/contexts.py:217)；[scripts/policy_core/catalog.py:79](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/catalog.py:79)；[.claude/agents/draft.md:47](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/draft.md:47)、[.claude/agents/draft.md:59](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/draft.md:59)。
- **行为/验证：** R11 绑定 1616 字符 thesis，brief 只剩 824 字符（含截断标记），尾部约束完全消失；合法 bind --input 文件路径未传入，尚无 node 可从 index 恢复。通过猜测目录找到 snapshot 不等于具备明确交接。
- **最小修复：** 对本 ticket 的核心 proposal 保留全文，或持久化独立 proposal 文件并提供 method_proposal_ref/hash。历史 bound_methods 仍可摘要。相同原则适用于 `context.molecular_assessment` 的长文本摘要：当前 raw 报告读取地址应显式传给 Analyze；Blueprint/node 摘要已有原文路径，不需要因此全部展开历史。

**F11｜P2｜Search Policy schema 允许省略字段，消费者却直接索引**

- **影响/触发：** 搜索请求中有已知 cluster，合法 JSON 省略非 required 的 curate_findings_used。
- **期望与实际：** schema 允许省略；`_check_search_policy` 在 cluster 非空时使用 `payload["curate_findings_used"]`，抛 KeyError，未进入正常 AgentContractError 契约拒绝。
- **生产者/消费者：** [schemas/research_protocol.schema.json:2054](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/schemas/research_protocol.schema.json:2054)、[schemas/research_protocol.schema.json:2076](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/schemas/research_protocol.schema.json:2076)；[scripts/policy_core/agents.py:411](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/agents.py:411)。
- **行为/验证：** R07 先通过 validate_payload(search_policy)，再在相同 payload 的 agents.validate 上复现 `KeyError('curate_findings_used')`。无 cluster 时绕过该索引，故普通空历史测试不暴露。
- **最小修复：** 按现有可选语义读取 `(payload.get('curate_findings_used') or [])`，仍校验实际提供的引用；无需为了修复崩溃把协议字段改成 mandatory。

**F12｜P2｜Molecular 的实际引文校验上下文在 live/backfill/空证据边界不一致**

- **影响/触发 A：** backfill 报告引用 request.artifacts.trajectories 中真实存在、但未进入 bounded digest 的分子。
- **期望与实际 A：** 当前角色允许 digest 或可信 search trajectory 引文；live 提供 citation_trajectory_paths，backfill 虽把完整轨迹路径交给 agent，apply 校验却只传 digest，漏传可信路径。
- **影响/触发 B：** digest.tasks 为空但仍提交有 per_task/cited_smiles 的报告；实际因 `if known_tasks` 条件同时跳过任务与引文核查，而不是将可引用集合视为空。
- **生产者/消费者：** [.claude/agents/molecular.md:34](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/molecular.md:34)；[scripts/graph_policy.py:423](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:423)、[scripts/graph_policy.py:1369](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:1369)、[scripts/graph_policy.py:1438](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:1438)；[scripts/policy_core/agents.py:299](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/agents.py:299)。正常 finalize 是 **copy** staging 后 record，此时 staging 仍在；没有把正常 record 错判为必然空 digest。
- **行为/验证：** R15：40 条实际轨迹中的第 20 条不在 digest，live 校验加可信路径后接受，backfill_apply 却拒绝。R10：空 digest 下 `NOT_IN_ANY_TRAJECTORY` 通过现有 schema 和角色校验。无分子时按 runbook 跳过角色可避免 B，但消费边界本身未拒绝错误材料。
- **最小修复：** 由可信生产者统一生成/保存任务、digest、search trajectory 清单；live/record/backfill 使用一致的引用解析器。空证据允许明确的无证据报告或跳过，不能允许生成不存在的 per_task 化学证据；禁止 response 自己授权路径。

**F13｜P3｜角色说明和调度文档仍有局部输入承诺过度/类型不准确**

| 触发与影响角色 | 说明期望 / 当前实际；定位 | 验证与最小修复 |
| --- | --- | --- |
| root Analyze | [.claude/agents/analyze.md:49](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/analyze.md:49) 无条件要求在 Parent 测量；root 的 focus.parent=null、parent paths 为空，comparison 无 Parent。这是合法 root，不能补一个虚构 Parent | R02/root 样例＋静态 prompt；明确 Parent 不存在时用注册的绝对/定性判据并标 N/A，禁止伪造 parent_value |
| Analyze/Blueprint 的通用输入表 | [.claude/agents/analyze.md:26](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/analyze.md:26)、[.claude/agents/blueprint.md:26](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/blueprint.md:26) 列 context.blueprint；这两个 raw 分支没有它。Analyze 表中还列 bound_intent，但实际专用键是 research_intent（[scripts/policy_core/contexts.py:156](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/contexts.py:156)） | R08、blueprint 样例；按角色修正文案。Development scope 已在 focus.active_layer 和 focus.artifacts.blueprint 提供，**不是需要注入完整历史 Blueprint** |
| Curate 读取 new_observations | [.claude/agents/curate.md:23](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/curate.md:23) 称每项含 activation evidence、replica scores；compact_context 在 [scripts/policy_core/contexts.py:109](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/contexts.py:109) 未内嵌这两项，保留全文 intent 和证据索引 | 实际 Curate request；改称摘要，明确通过 observation/node 模板打开原件。数据有定位路径，不算原始证据丢失 |
| Discovery improve 和通用 runbook | [.claude/agents/improve.md:41](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/improve.md:41)、[program.md:81](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/program.md:81)、[agent_contracts/research_agents.md:78](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/agent_contracts/research_agents.md:78) 泛称三 seed 证据；实际 screening 阶段父节点通常只有一个 search seed | Discovery fixtures 和 [scripts/policy_core/campaign.py:481](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/campaign.py:481)；改为“目前已完成的 seeds，完整性见 ticket/profile/comparison”，不能因此补跑预算外 seeds |
| Analyze 的 comparison 语义 | [.claude/agents/analyze.md:129](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/.claude/agents/analyze.md:129) 泛称 actual code-Parent pairing；replication/baseline 的 comparison 实际标记 same_node_replication/same_code_profile_baseline；真正祖先对照在可用时的 code_parent_comparison | R05/R09＋[scripts/graph_policy.py:434](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:434)；提示词按 baseline_type 分支，避免将同码复评解释为新增机制的因果对照 |
| 路径对象的使用 | Analyze 的 `parent_evaluations` 被称为“same”目录材料，但其类型为对象列表；molecular 的 tasks_without_trajectories 在 digest 下，提示词未始终写全路径 | 实際 brief；给出短输入示例，明确 `.directory/.summary/.run`、`context.molecular_digest.tasks_without_trajectories` |
| 新 catalog_review 调度 | [program.md:49](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/program.md:49)、[program.md:99](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/program.md:99) 只列 Search Policy/Curate/Selector；实际 plan 可先请求 Catalog Review（[scripts/graph_policy.py:195](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:195)）。finish_round 把 review pending 转为返回对象（[scripts/policy_core/reviews.py:120](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/reviews.py:120)），close-round 未上报该对象；下一次 plan 会恢复 pending | 静态链路；补充该角色、请求目录与 CLI exit 2 / graph_policy exit 3 的区别。不要声称 close-round 的新 review 一定在本次返回中交付；继续 plan 时有恢复路径 |
| “验证的是同一个 context 对象” | 多个 prompt 和 [scripts/graph_policy.py:345](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:345) 这样描述；bind 实际重建当前 context，record Analyze/Molecular 也只传专用校验字段，而不是冻结 brief 的整个 context | 静态 producer/consumer；改为准确的“同一契约、明确的快照/版本”，并给绑定材料加指纹。并行新 intent 在 bind 时重新检查可以合理，但不能宣称输入绝不变化 |

这些文案问题同步存在于对应 Codex 投影中；投影一致不等于两套提示词与代码一致。最小修复是在 `.claude` 源中按角色/阶段修改后重新同步，不要求补齐无用字段。它们与 F02/F03 这类功能断点分别计数，避免把同一根因多次升级。

**F14｜P2｜同 seed 的后续 accepted attempt 没有进入 Parent 材料路径解析**

- **影响/触发：** 同一 code hash/intent 的失败 replica 随后恢复成功；新旧 attempt 使用相同 seed。此条件下 ledger 支持替换 replica 并增加 attempt，不算额外独立 seed。
- **期望与实际：** 新版 publish_local 正确保留初始归档，并把新结果放进 `R/nodes/node/attempts/T/`；同名 root seed 目录已存在时不会覆盖。ledger 此时可记录新 attempt 成功，但 `_seed_artifacts`、`_trajectory_files` 和 published seed 枚举仍只找 `R/nodes/node/seed-*`，没有按已接受 replica 定位 attempt。
- **生产者/消费者：** [scripts/node_archive.py:73](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/node_archive.py:73)、[scripts/node_archive.py:79](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/node_archive.py:79)；[scripts/policy_core/evidence.py:99](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/evidence.py:99)、[scripts/policy_core/evidence.py:133](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/evidence.py:133)；[scripts/graph_policy.py:587](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:587)、[scripts/graph_policy.py:600](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:600)；Parent brief 使用这些解析结果。
- **行为/验证：** R17 通过正常临时 root 失败 → recovery 路径，用相同代码和 intent 记录成功重试；ledger replica 状态为 ok，accepted attempt 的 summary 也为 ok，但 Parent 列表中的 summary 仍为 retryable，列表没有任何 attempts 地址。原始文件都存在，因此不是数据缺失。
- **最小修复：** 在 replica 上保存对应 accepted attempt/ticket 的稳定材料引用，统一用于 Parent summaries/logs/trajectory 枚举、引用校验和 backfill。保留初始归档不变，但不能把初始 seed 目录永远当成当前接受结果；不改变 seed 独立性或 recovery 预算。

**4. 原有四条线索的结论**

| 线索 | 当前结论 | 依据 |
| --- | --- | --- |
| Improve 读 focus.mechanism_clusters，实际在 context.evidence_view.clusters | **已修复**（当前版本不存在旧引用） | 两套角色提示词已统一到 compact evidence/index/catalog；idea 还明确读 context.evidence_view.clusters。`focus.artifacts.mechanism_clusters` 仍存在，但它是正确命名的 cluster **目录地址**，不是旧 focus 字段。同步检查通过 |
| Analyze 只提供 node_id/research_intent/molecular_assessment | **已修复**（该描述只覆盖 raw 分支，不覆盖最终上下文） | `_raw_agent_context` 在 [scripts/graph_policy.py:372](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:372) 确实较小，但 agent_context（[scripts/graph_policy.py:404](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/graph_policy.py:404)） 必经 compact_context，随后还增加 comparison/citation paths/evidence layers。R02/R08 已构造最终 brief。按需索引可以替代全量历史，不应填满 observations/blueprints；剩余问题是 F13 文案和 F04/F05 特定交接 |
| Analyze response_path 与 assemble 位置不同 | **仍存在** | F03。program.md:149 有自然语言要求主 agent 写 staging，但不存在明确自动复制/转换、身份校验或绝对目标路径，因此不能归为“有可靠交接步骤” |
| bind-intent 后 brief 可能过期 | **仍存在** | F02/R01。ticket 和 reservation 更新，旧 brief/归档 request 不更新；显式 rebrief 能修复，但 program 的 plan → bind → apply 没有要求这一步 |

其他状态变化也已追踪：bind-idea 后按 runbook 新生成 draft brief 能读到绑定方法；Blueprint 后续新 ticket 的 context 能获取版本，但 slot 清理有 F07；全局 FileAdapter 用 context 哈希避免把不同上下文的 response 混用；Catalog Review 用 PENDING 固定版本，版本失效时重新发请求；managed ticket 的 catalog_version 用 round pin 固定。这些机制确实存在，不能和 per-slot 固定文件名的过期风险混为一谈。

**5. 合法省略、内容/地址边界与未确认缺陷**

已确认存在的可靠交接：`slot_finalize.sh` 现委托 [scripts/node_archive.py:100](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/node_archive.py:100)。新 seed replication 会追加 attempt 并复制新增 seed 目录，record 使用该 attempt 的 result（R05：ledger 为 `[0,1,2]`、本 ticket completed_seeds 为 `[1,2]`）；artifact_published marker 能校验身份/结果指纹，并在 worktree 已删时跳过重复 assemble/record（R16）。[scripts/node_archive.py:31](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/node_archive.py:31) 直接从父归档及 lock 验证/继承代码，不再依赖历史 source.ref 分支可用。这些属于已具备可靠程序化步骤。

managed Curate/Anchor Selector 明确读取同一个 round pin（[scripts/policy_core/contexts.py:72](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/policy_core/contexts.py:72)），[docs/research-design.md:55](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/docs/research-design.md:55) 解释了完成 round 前不能发布新 catalog。R08 确认本轮 Curate lesson 不进入同轮 Selector、在 close 完成后发布给后续 planning；本报告将其按有意冻结边界处理，不作为确定缺陷，也不建议为补字段而提前发布 catalog。若未来要求 Selector 消费本轮额外建议，应另行明确接口，不能悄悄改变冻结语义。


| 场景 | 本次判定 |
| --- | --- |
| 尚未评估的 idea/draft/improve/blueprint | this_node_evaluations/trajectories 为空是正常的；本轮 evidence 尚未生产。candidate_source 必须在需要实施/读代码前由正常 setup 或专用 published 分支准备 |
| root 无 Parent | null/空路径合法，parent_intent 不生成合法；应修正 Analyze 的无条件 Parent 文案，不应伪造父证据 |
| Discovery screening | 一个 seed 是协议前置阶段，comparison 的 full-search-panel 不完整标记正常；不能将其解释为一次本应三 seed 的任务漏跑 |
| Development | improve/debug 获得 context.blueprint 和 layer ID；focus 提供层对象和 Blueprint 文件。Analyze 不内嵌 Blueprint，但通过 focus 能定位，正常普通 child 下足以做局部机制检查 |
| Research in Depth | 无 Blueprint、active layer 合法；全局 objective、可选研究 brief、task_research、persistent research_state 替代其作用。R09 验证未泄露 audit-only 的 selection_rationale |
| baseline | 使用新 profile epoch 重评同码、继承原 intent、有显式 same_code_profile_baseline。不能自动当作新机制 intervention；R09 已验证 |
| replication | 继承原 intent/节点身份合理；历史 observation 保持 immutable，可能只描述首批 seed，index 也明确提示这一点。需要最新 panel 时读 node/replicas/published 材料；F05 的活动 ticket 路径问题和 F14 的 accepted-attempt 路径问题需另外处理 |
| 全失败但有合法 summary | 可没有 molecular/analysis；record 不把 execution failure 当成科学反驳，debug 的失败 Parent/日志可以建立（R12）。无 summary 则是 F08 |
| 部分任务缺轨迹 | tasks_without_trajectories 记录缺口，角色应省略该任务；没有五份 per-task 分子说明不自动算缺陷。空 digest 的错误报告仍被接受是 F12 的独立校验问题 |
| Confirmation | 当前 digest、显式 trajectory/seed 枚举及 research catalog 以 search evidence 为限。没有为“字段齐全”补入 hidden seeds；本次未实际生成真实 hidden-seed 实验或读取它们的内容 |
| 历史 brief 的 worktree 不存在 | 历史 slot 已清理可以正常发生；[scripts/research_catalog.py:18](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/scripts/research_catalog.py:18) 的 preview 有 published-path 恢复逻辑，并标 preview_only。它不是 live brief builder，不能据此宣称 F05 已修复；F09 的持久化 locator 则本应在清理后有效 |
| 临时 fixture 未安装环境/未执行 setup | 部分 build 阶段样例只有路径字符串，不能用当时 candidate_source 不存在推断生产路径错误。R05/R13/R14 特意建立了正常交接前置材料，问题在这些前置条件满足后仍发生 |
| 只有摘要、原件在 index | node/cluster/Blueprint 的摘要有相应原文路径，属于有意分层读取；F10 的本 ticket method proposal 没有同等原文定位，才列为缺陷 |
| 字段中的外部研究文献 | 本次不验证文献内容、模型方法优劣或 agent 科学判断。idea 的外部检索义务由真实角色执行，本次使用静态 fixture，不进行该研究任务 |

对 Analyze 的最小充分上下文，本次判断是：**完整绑定 intent＋当前实现＋本轮原始 logs/summary/observable 材料＋存在时的 Parent 对照＋明确 scope/comparison＋可选 molecular 报告与历史索引**。普通未发布 child 在正常前置条件满足时，这些材料主要已通过 context/focus 交付。正确修复方向是上述路径、版本和条件分支，而不是把所有历史 nodes/clusters/observations 全部塞回 Analyze。

**6. 验证范围、测试盲区和剩余不确定性**

| 验证层次 | 已完成 | 限制 |
| --- | --- | --- |
| 静态完整链路 | 11 个角色源与 Codex 投影；program/contract/research agent contract；graph_policy brief/bind/assemble/record/plan/close-round/backfill；contexts/agents/evidence/execution/reviews/catalog/research；slot 脚本；schema 与测试 | 静态审计不等于真实研究 agent 一定按文案操作 |
| 实际上下文构造 | 全部 7 个 per-ticket 角色及 4 个全局角色都有生成样例；Discovery/root、Development、Depth、replication、baseline、recovery、无 summary 边界均覆盖 | 使用现有临时 campaign fixtures；并未对每个角色与每个阶段做笛卡尔积测试，不对协议不调度的组合作“缺字段”判定 |
| 定向复现 | R01–R17 全部完成；包括实际 node_archive._finalize、setup 的占用检查、跨 ticket/跨 run/late bind、路径切换、backfill 引文 | 定向 finalization 探针的 Git 为替身且不启动发布 worker；现有 archive/publication 测试另使用临时 Git 仓库和本地 bare remote。真实平台崩溃/挂载/并发条件仍需集成环境验证 |
| 现有测试 | 当前 305 项全部通过（主批次 304＋单项补测 1）；含 FileAdapter、managed integration、catalog/research/reviews、node_archive/publication 及 SPIRAL2 的 5 项只读 replay | 初版 isolation 检查递归扫描整个本地环境而中止；新版已改为 Git 文件枚举。主批次沿用一次内存 skip，随后单独运行新版该项并通过。没有修改测试文件；两个日志一并提供 |
| 已有真实材料 | SPIRAL2 replay 已运行且通过，CatalogStore 只读构建和检查其证据来源 | 没有把所有历史节点每条 trajectory 都重新审查；不据此宣称所有真实 artifact 路径或历史 agent 输出都健康 |
| 实际平台权限 | 路径构建与绝对/相对解析已静态追踪；临时文件在审计进程中可读；角色配置和 hook 已阅读 | 没有启动真实研究 subagent；真实用户/权限沙箱、agent cwd、GPU 节点挂载和并发 slot 访问仍需环境验证 |

现有测试并非全是内部构建函数测试：FileAdapter 的真实 request/response 握手、按需读取 observation、catalog pinning 等确有覆盖。但仍有以下交接盲区：

- [tests/test_campaign_end_to_end.py:100](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/tests/test_campaign_end_to_end.py:100) 的 evaluate 仍直接生成 fixture intent/analysis/result；[tests/test_campaign_end_to_end.py:169](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/tests/test_campaign_end_to_end.py:169) 的 publish 自行追加 seed 目录。新增 [tests/test_node_archive.py:28](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/tests/test_node_archive.py:28)、[tests/test_node_archive.py:51](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/tests/test_node_archive.py:51) 已验证新 seed 归档和 marker 恢复，不能再说这些边界没有测试；但它们没有把同 seed 后续 attempt 的 accepted replica 再交给 brief 的 Parent 路径解析器，F14 因此仍未覆盖。
- [tests/test_campaign_end_to_end.py:416](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/tests/test_campaign_end_to_end.py:416) 主要核对字段存在，[tests/test_campaign_end_to_end.py:441](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/tests/test_campaign_end_to_end.py:441) 在同一个 ticket 上轮流生成多个角色的 brief；它没有模拟 agent 按 prompt 将 JSON 写入 response_path，再由实际 assemble 消费。
- 模拟评估在构造 result 前重新从 reservation 取绑定 intent（[tests/test_campaign_end_to_end.py:124](/projects/standard/adeshwal/shared/zhou2577/SPIRAL/tests/test_campaign_end_to_end.py:124)），主动避开旧 brief，因而没有覆盖 F02。
- backfill 现有短轨迹样例的分子通常都落在 digest 内，没有验证“request 给出了整条轨迹、校验端却漏掉该路径”的边界。
- schema 校验覆盖输出形状，不存在与 11 个角色读取约定完全对应的 brief/request 输入 schema；JSON 合法不能证明输出和正确 ticket、正确版本或正确材料绑定。

建议后续修复的验收顺序：先覆盖 F01 的结果身份和 F05/F14 的材料版本选择，再覆盖 F02/F03/F04 的“agent 只按给定路径读写”契约；随后补 slot/Blueprint/失败恢复边界；最后补摘要原文定位和文档条件分支。验收使用临时 campaign、真实入口及模拟 evaluator 输出即可，不需要改变研究协议、评分、预算、selection/fallback 规则，也不需要消耗真实 oracle。
