# 批次 30（K3）验收记录：Curate 逐节点写入知识树

- 基线：`bc77a42`（批次 29 之后）。来源：[单轮提速与研究知识树设计](../2026-11-05-round-speed-and-knowledge-tree.md) 第 5.5 节，以及用户的要求：“每次 evaluate 结束，curate 需要根据 analyze 的结果，把 insight 添加到 tree 里；添加中间节点、添加叶子还是更新中间节点，都由 curate 决定，这由它的 prompt 决定”。
- 授权边界：只新增代码、测试、提示词和文档。没有推进 SPIRAL/SPIRAL2，没有写任何 run 或共享知识树。
- 本批次还没有接入 advance 和关轮流程，那是批次 31（K4）的内容。

## 改动

1. **新的回答格式 `knowledge_curation`**（schema）：
   - `tree_decision` 取 `recorded` 或 `skipped`，`reason` 写明理由。
   - 选 `recorded` 时附 `patch`（`reason` 和 `ops`；ops 的 `op` 限定为知识树的 8 种操作，具体结构在追加时由知识树检查）。
   - 可选 `findings`，是只在本 campaign 内使用的 findings，不进共享树。
   - finding 的结构抽成 `curate_finding`，由 `curate_report` 和 `knowledge_curation` 共用，`curate_report` 原有的形状不变。
2. **`agents.payload_kind`：** Curate 在 `mode: node` 时回答 `knowledge_curation`。对应的检查规则：recorded 必须附 patch；skipped 不能附 patch；findings 只能引用本 campaign 已知的实验节点。
3. **`scripts/policy_core/knowledge_campaign.py`（run 侧）：**
   - `policy/knowledge/settings.json` 字段固定为 `tree`、`scenario_id`、`read_foreign`、`write`，文件存在即视为启用。
   - `due`：列出开放轮次中已经记录、尚未被 Curate 接受的研究节点，kind 限于 improve、ablation、draft；replication、baseline 和 recovery 不在其中。
   - `open_request`：为每个 ticket 的每次尝试写一个冻结的请求，放在 `requests/curate-node-<ticket>-<n>.json`。之后其他节点写入知识树也不会改写这个请求，避免了过去 plan 请求反复重新生成的问题。
   - 请求只放宏观分数和与 Parent 的配对差，去掉了各 Objective 的分数；所有文字中的 Objective 名都替换掉。请求中还包括树的大纲、相关节点的卡片（旧 mechanism id 经迁移别名解析）、各报告的路径，以及本 campaign 的实验节点列表。
   - `accept`：校验回答后由代码追加 patch，作者字段记录 campaign、ticket 和节点。被拒绝时抛出 `CurationRefused`，并附上同一个 response 路径，让 Curate 在原处修正。如果是因为另一写入方改了同一对象而冲突，就开一次新的尝试，新请求附说明，并基于当前的树。`write: false` 的 campaign 只能选 skipped。
   - `round_report`：由本轮各节点的 findings 拼成一份符合 `curate_report` 格式的报告，saturation 固定为 open 并说明原因。
   - `pin_round`：每轮只写一次，记录本轮读取的树序号。
4. **提示词与合约：**
   - `.claude/agents/curate.md`：开头说明知识树 campaign 不再有逐轮请求和历史回顾。新增 “Node mode” 一节：说明请求内容和回答格式；insight 放在已有节点、新叶子、新中间节点，还是借这次结果调整结构，都由 Curate 自己决定；被否定的预测如果说明了“这个方向在什么情况下行不通”，也是 insight；冲突时基于新的树重写。
   - `agent_contracts/research_agents.md` 中有对应段落。
   - Codex 版本已重新生成。

## 验证

- `tests/test_knowledge_campaign.py`，9 项：
  - due 的范围：只含本轮已记录的研究节点；未启用时为空。
  - 请求冻结：不含 Objective 名和各 Objective 分数；旧 id 通过别名找到树节点；其他写入不会改写已开的尝试。
  - recorded 追加 patch 后节点离开 due 列表，skipped 也算已处理，round_report 符合 schema，重复接受不产生变化。
  - 4 种被拒的回答都在同一路径修正；Objective 名被拒且错误信息不回显。
  - 冲突开新尝试，新请求附说明并基于当前树。
  - 只读 campaign 不能 recorded；未回答时为 pending；pin 只写一次；设置字段封闭；node 模式的 payload 映射正确，选择类字段被拒。
- 全量测试（排除 `tests/test_spiral2_replay.py`）：649 项全部通过（216 秒）。
  - 这次会话运行在 Slurm 作业内（作业 5802297）。带着 `SLURM_JOB_ID` 运行时，约 56 项测试会读取真实的 GPU 分配并报 “cannot resize execution slots”，与本批次无关，是测试原有的环境敏感问题。
  - 因此按无作业环境运行：`env -u SLURM_JOB_ID -u SLURM_JOBID`。
