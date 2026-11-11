# 批次 29（K1 + K2）验收记录：研究知识树的存储与 catalog 迁移

- 基线：`a30094f`（批次 28 之后）。来源：[单轮提速与研究知识树设计](../2026-11-05-round-speed-and-knowledge-tree.md) 第 5、7 节。K1 和 K2 共用一个命令行文件，因此合并为一次提交。
- 授权边界：只新增代码、测试、提示词和文档。没有推进 SPIRAL/SPIRAL2，没有写入任何 run，也没有创建共享知识树。SPIRAL2 的 catalog 只做了只读读取，演练结果写在会话的 scratchpad 中。
- 本批次还没有接入 advance 和关轮流程（K4），也没有接入各角色的上下文（K5）。

## K1：知识树存储（`scripts/policy_core/knowledge_tree.py`）

1. **节点与 insight。**
   - 节点字段：`id`、`parent`、`name`、`principle`、`situations`、`recipe`、`related`、`status`。根节点就是 family，往下几层由 Curate 决定，代码不规定节点类型。旧 catalog 的 `f-` / `m-` id 保持原样，新节点用 `k-`。
   - insight 字段：`node`、`statement`、`polarity`（supports / refutes / tradeoff / open）、`situation`、`conditions`、`scenario`、`support`（campaign、round、实验节点 id）。
2. **操作。** `node.create`、`node.revise`、`node.move`、`node.merge`、`node.retire`、`insight.add`、`insight.revise`、`insight.retract`。设计文档中的 split 不单设操作，用 create 加 move 或 insight.revise 表达。
   - merge：子节点、insight 和 related 链接跟着转移，旧 id 变成别名，之后对旧 id 的引用都解析到合并目标。
   - retire：只允许对没有活跃子节点、也没有活跃 insight 的节点执行。
3. **只做结构检查，不做分类判断。**
   - 检查 id 格式；父节点必须存在且活跃；不能移到自己下面；不能合并到自己的子树里。
   - insight 必须使用已登记的场景；`support` 必须是实验节点 id，可以选择对照本 campaign 已知的节点。
   - 可迁移文字（name、principle、situations、recipe、statement、situation、conditions）以及 patch 的 reason 中不得出现 Objective 名或实验节点 id。拒绝信息不回显被禁的词，以免把 Objective 名透露给写入方。
   - 一个 patch 要么整体应用，要么完全不应用。
4. **存储与版本。**
   - `patches/<seq>-<patch_id>.json` 只追加；`tree.json` 是当前状态，可以由 patch 重新叠出；`cards/<id>.md` 每次写入后重新生成。
   - 写入在文件锁下进行。如果 `base_seq` 之后另一个 patch 改过同样的对象，返回 `KnowledgeConflict` 并附带当前 seq；改动的对象互不相交时直接应用。
   - 重复提交同一个 patch（内容哈希相同）只应用一次。
   - `view(seq)` 可以复现任意历史版本。
   - 不对任何来源文件算哈希，只对很小的 patch 内容算哈希，用于识别重复提交。
5. **场景。** `register_scenario` 只登记一次；设置变了就是新场景，旧场景不允许修改。场景文字同样不得出现 Objective 名。
6. **读取。** `outline`（一行一个节点）、`card`（路径、原理、所处情况、recipe、子节点、insight）、`search`（在 name、situations、principle、insight、recipe 上做加权关键词匹配，不使用向量模型）。

## K2：catalog 迁移（`scripts/policy_core/knowledge_migration.py`）

1. `legacy_structure`：catalog 中活跃的 family 作为根节点，活跃的 mechanism 挂在它第一个活跃 family 下面（已退役的 family 按 `replaced_by` 解析），其余 family 记为 `related_roots`。退役的 family 和 mechanism 写入别名表。
2. `requests`：每个根节点生成一个 Curate 迁移请求，包含根节点和各 mechanism 的旧文字、最多 8 个 variant（每个最多 300 字符）以及各实验的结果（mechanism_result、配对差、headline）。旧文字中的 Objective 名一律替换为 “an Objective”。
3. `check_response`：
   - 每个 mechanism 必须恰好被筛选一次（kept 或 removed，并附理由）。
   - 根节点必须以原 family id 作为根创建；kept 的 mechanism 必须以原 id 创建在本根之内，可以加中间 `k-` 节点；removed 的 mechanism 不得创建，`alias_to` 只能指向本根或本根中 kept 的 mechanism。
   - patch 中只允许 node.create 和 insight.add；insight 只能引用本根的实验。
4. `report`：生成供人审核的筛选报告，内容包括 kept / removed 的数量、每项理由，以及被剔除的项最终解析到哪里。
5. `apply`：按根节点逐个追加 patch，然后自动补上一个 patch，把多 family 的 mechanism 的其他 family 加为 `related`。最后写出 run 内部的别名表：旧 id 依次跟随 replaced_by 和剔除去向，最终落到保留节点。
6. **命令行**（`scripts/knowledge_tree.py`）：`outline` / `show` / `search`、`register-scenario`、`migrate-prepare`、`migrate-report`、`migrate-apply`。`migrate-apply` 是切换（C1）时由操作者执行的唯一写入步骤，会把别名表写到 `runs/<tag>/policy/knowledge/aliases.json`。
7. **提示词与合约。** `.claude/agents/curate.md` 新增 “The knowledge tree” 一节（记录标准、可迁移文字的要求、patch 格式、操作表）和 “Migration mode” 一节。记录标准只收算法和结构层面的改动；不收局部调参，也不从调参中推出关于参数值的结论；拿不准时用“讲给做别的分子优化场景的人听”来判断；负面结论同样值得记录；有改进时修订原条目而不是新增重复条目。`agent_contracts/research_agents.md` 新增对应的合约段落。Codex 版本已重新生成。

## 验证

- `tests/test_knowledge_tree.py`，13 项：根和子节点、上移和下移且不成环、merge 别名与携带、retire 的前提、节点和 insight 的修订、文字中不得出现 Objective 名和实验节点（拒绝信息不回显）、整体应用、并发冲突只针对同一对象、重复提交只应用一次、按 seq 复现以及缓存与重新叠出一致、场景只登记一次、按情况搜索、命令行。
- `tests/test_knowledge_migration.py`，7 项：结构与别名解析、请求有界且不含 Objective 名、筛选规则的 7 种违规、审核后应用（含 related 补链和别名链跟随）、文字中出现 Objective 名时整次迁移停止且不写入、工作目录往返、Objective 名单同时覆盖搜索任务和 held-out 任务。
- SPIRAL2 只读演练（结果写在 scratchpad 中，未写 run）：
  - 12 个根，133 个 mechanism，63 个旧别名。
  - 每个请求 10–149 KB，任务名出现 0 次。
  - 用一份“每 4 个剔除 1 个”的假回答完整执行 prepare → report → apply：耗时 0.21 秒，得到 117 个活跃节点、105 条 insight、91 个别名；大纲约 35 KB；回放到 seq 5 只需 4 毫秒。
- 全量测试（排除 `tests/test_spiral2_replay.py`，原因同批次 27）：640 项全部通过（164 秒），其中包括批次 28 中因编辑冲突失败的命令行测试。
