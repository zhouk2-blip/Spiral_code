# 单轮提速与研究知识树：最终设计

日期：2026-11-05。状态：设计已定，尚未实施。依据：[单轮耗时分析](analysis.md)，以及本次对 `runs/SPIRAL2` 第 78–79 轮的只读复核。本文没有修改代码、配置或 campaign 状态。

## 1. 目标

Research in Depth 一轮（本轮计划下发 → 下一轮计划下发）目前平均约 **4 小时 40 分钟**。本设计做五件事：

1. 修掉 smoke 用满预算的 bug，smoke 只跑一个 batch。
2. 把“请求生成 → 方案绑定 → 实现完成”合成一个 implement 阶段，方向是否重复只在 Search Policy 入库时检查一次。
3. 在 Search Policy 和 improve 的 prompt 中禁止局部调参。
4. 用一棵可迁移的**研究知识树**替换 catalog：不算哈希，不每轮重建，由 Curate 在每个节点评估结束后写入 insight。
5. 设计类 agent 的 brief 里不再出现任务身份。

预计一轮降到约 2 小时 15 分到 2 小时 45 分（见第 8 节）。这是估计值，不是已验证的运行时间。

## 2. 现状实测

### 2.1 一个 ticket 的时间线（r0079-01，UTC）

| 步骤 | 时间 | 耗时 |
|---|---|---:|
| 计划下发、预留 slot | 22:32:05 | — |
| `slot_setup.sh` | 22:32:53 → 22:41:56 | 9.0 分钟 |
| plan 请求生成（3.2 MB） | 22:42:37 | 等 setup 结束才发出 |
| plan agent 回答 | 22:51:37 | 9 分钟 |
| bind-intent | 22:52:45 | 1 分钟 |
| apply agent 回答 | 23:05:45 | 13 分钟 |
| bind-implementation → 开始执行 | 23:07:03 → 23:08:05 | 2 分钟 |
| smoke | 23:08 → 23:23:49 | 15.7 分钟 |
| 3 个 seed（含间隔） | 23:23:49 → 00:22:42 | 59 分钟 |
| Molecular | 00:22:55 → 00:33:43 | 11 分钟 |
| Analyze | 00:34:55 → 00:51:56 | 17 分钟 |
| finalize → `ticket_recorded` | 00:53:47 → 00:57:37 | 4 分钟 |

### 2.2 第 78 轮关轮到第 79 轮计划（UTC）

| 步骤 | 耗时 |
|---|---:|
| 最后一个 `ticket_recorded`（20:58:54）→ Curate 请求 | 3 分钟 |
| Curate agent（请求 1.5 MB，回答 1.0 MB） | 13 分钟 |
| catalog build（16,670 个来源文件、约 488 GB 全量 sha256） | 28.5 分钟 |
| catalog publish（再全量 sha256 一遍） | 22.7 分钟 |
| Search Policy agent（请求 4.7 MB） | 18.5 分钟 |
| 计划下发（22:32:05） | 5 分钟 |
| **合计** | **约 93 分钟** |

### 2.3 设计问题

1. **smoke 实际用满了预算。** [`evaluate.py:470`](../src/evaluator/evaluate.py#L470) 只在 `args.budget is None` 时把 smoke 预算降到“10 个初始点 + 2 个 batch”，但 [`slot_run.sh:84`](../server/slot_run.sh#L84) 总是传 `--budget 300`。SPIRAL2 全部 341 个 smoke 记录都是 1500 次调用（fake oracle），墙钟约为正式 seed 的 80–95%，例如 n-a6cb628fa07e 的 smoke 用了 942 秒，seed-0 用了 1030 秒。
2. **setup 挡住了 plan。** plan 不改源码，但 [`loop.py:324`](../src/protocol/policy_core/loop.py#L324) 要等 worktree 和 venv 都建好才派发 agent。
3. **plan 阶段几乎只是盖章。** Search Policy 的每个组合位置已有 13–16 KB，写了 objective、continuation（change、expected_observable、falsifier、mechanism_change）和 conditions。在 Research in Depth 的 225 个 ticket 中，plan 只产生过 2 次 plan_obstacle 和 1 次 intent 修订。
4. **方向是否重复被查了两次。** Search Policy 入库时由 [`research.py:390`](../src/protocol/policy_core/research.py#L390) 查一次，bind-intent 时又由 [`agents.py:355`](../src/protocol/policy_core/agents.py#L355) 用 `pending_intents` 查一次。别的 slot 一绑定，plan 请求的指纹就变了：224 个 improve ticket 中有 66 个出现过多个 plan 请求指纹。
5. **brief 过大。** plan brief 3.2 MB，其中 research_state 1.38 MB、evidence_view 0.83 MB、handoff 0.26 MB、catalog 0.2 MB，ticket 本身只有 23 KB。Search Policy 请求 4.7 MB。
6. **catalog 的成本随历史增长。** 每轮从完整 ledger 重建一份 release，对全部科学来源（包括大日志和 scratch 审计文件）在 build 和 publish 时各算一遍 sha256（[`catalog.py:230`](../src/protocol/policy_core/catalog.py#L230)、[`:474`](../src/protocol/policy_core/catalog.py#L474)、[`:580`](../src/protocol/policy_core/catalog.py#L580)）。`catalog/versions` 已存 98 份完整副本，共 3.5 GB。
7. **Curate 的工作量大多花在分类记账上。** 1 MB 的回答中，机制身份占 283 KB，source_hashes 占 211 KB，coverage 占 144 KB，真正的 findings 只有 268 KB。69 个 family 中有 57 个已退役、66 个仍是 `needs_review`。在用 family 的 boundary 是逐轮追加的文字，最长达 12 KB，满是节点 id，换一个场景无法使用。
8. **设计类 agent 能看到任务身份。** 在 r0079-01 的请求中，任务名在 plan brief 中出现 799 次，在 apply brief 中出现 132 次，在 Search Policy 请求中出现 1474 次，来源是 `per_task_mean` 和 `trajectories/<task>.jsonl` 路径。现有防护只拦住了 Candidate 代码按任务分支，并没有阻止 agent 知道任务。

## 3. Smoke

- smoke 的预算改为 `initial_evaluations + 1 × suggestion_batch_size`：每个 benchmark 只跑一个 batch，就进入正式评估。实现方式是 `slot_run.sh` 在 `--smoke` 时不再传入正式预算，或显式传入 smoke 预算。
- 实施时（S1）取消了原计划的超时预估：SPIRAL2 全部 4845 次正式任务运行中没有一次超时（Research in Depth 的单任务时限为 7200 秒，最长的一次为 6304 秒），而只跑一个 batch 时分不开启动耗时和单 batch 耗时，硬性判失败容易误杀。单任务时限仍由正式 seed 的截止时间执行。
- 代价：只在后期才出现的崩溃不会被 smoke 发现，会表现为正式 seed 失败，而失败的 seed 按协议记作结果。历史上 18 次任务失败中，“stop 之后未退出”或“stop 之后以非零码退出”这一类，一个 batch 的 smoke 仍然能够覆盖。
- 预计 smoke 从约 15 分钟降到 1–3 分钟。

## 4. 计划下发到开始执行

### 4.1 Search Policy 的职责

Search Policy 负责为下一轮探索要做哪些方法、要改进哪些方法：

- 它可以上网搜索论文、代码和方法，也可以搜索知识树（见第 5.6 节），或者两者都不用。
- 每个组合位置都必须是一个**算法或结构层面**的方向（见第 4.3 节），各位置之间方向不同。
- 方向是否重复，**只在组合入库时检查一次**：同一个 Parent 加同一个知识节点，必须附上 `parallel_rationale`，沿用 [`research.py:390`](../src/protocol/policy_core/research.py#L390) 现有的语义，只是把 `mechanism_ids` 换成知识节点 id。
- 每个位置可以带 `literature_basis`、`knowledge_basis`（可选），或者都不带。

### 4.2 implement 单阶段（只限 Research in Depth）

- improve ticket 只派发一个 agent。它读取冻结的组合位置和 Parent 代码，直接实现，一次交回：

  ```json
  {"research_intent": {...}, "implementation_record": {...}}
  ```

  如果无法实现，则交回 `{"plan_obstacle": {...}}`，或者交回 `status: blocked` 的实现记录。两者都沿用现有的取消 ticket 和退还 window 名额的路径。
- 新增一条合并后的绑定命令。它在一个事务里完成现有 intent 校验（不再检查 `pending_intents`）和实现记录校验（逐项对照实际文件和代码 Parent）。journal 仍然分别写入 `intent_bindings/` 和 `implementation_bindings/`，所以 Analyze 和 dashboard 不需要改。
- 冻结规则不变：intent 和实现都在 smoke 和正式 seed 之前绑定，并在 Candidate seal 时冻结。预注册要防的是“看到结果后再改假设”，这一点完全保留。seal 之前重新提交，就记作一个新 revision。smoke 失败时，带说明返回 implement。
- Discovery 和 Development 的 idea/plan/apply 流程不变。

### 4.3 禁止局部调参

写进 `.claude/agents/improve.md`、`.claude/agents/search_policy.md` 和 `agent_contracts/research_agents.md` 中对应的两节，并通过 `scripts/sync_codex_agents.py` 同步到 `.codex/agents/`。

**禁止作为一次研究实验的改动：**
- 只改数值参数，例如候选池大小、阈值、温度、步数、权重
- 硬编码常数、分子列表或子结构名单
- 加 filter 或 gate，让候选分子包含或避开某种元素或子结构
- 针对某个目标的观察结果定制规则

**允许的方向（算法或结构层面）：**
- 新增或替换提议算子
- 改变选择、采集或预算分配规则
- 改变代理模型或分子表示
- 改变反馈回路、记忆或回放结构
- 改变搜索流程（分阶段、重启、切换）
- 整个方法替换，或几个机制的融合
- 针对结构组件的 ablation

**配套规则：**
- 新机制里的参数要在实现时一次定好并说明理由，不能看了结果再调。这条沿用现有规则。
- improve 拿到的位置如果实质上就是调参，返回 `requires_scope_change` 类型的 plan_obstacle，不去实现它。
- 新的组合位置不再接受 `mechanism_change.relation = parameter_adjustment`（[`exploration.py:238`](../src/protocol/policy_core/exploration.py#L238)，schema 第 4860 行）。历史记录仍然有效。
- recovery（debug）修复技术故障时可以修数值问题。它不算研究实验，Curate 也不为它写入知识树。

### 4.4 setup 不再挡 agent

- **第一段（秒级）：** 建 worktree，继承 Parent 源码，建立数据链接，状态记为 `source_ready`，然后立即派发 implement。
- **第二段（后台）：** 装 Candidate venv，状态记为 `env_ready`。smoke 要等到 `env_ready` 才开始。
- 先给 `slot_setup.sh` 的每一步加上起止时间，弄清楚 wheelhouse 校验、依赖安装和 checkout 各占多少，再决定提速方式：用持久的 uv cache 做 hardlink 安装，或者按 lock 哈希复用一个只读 venv。大多数 ticket 的 lock 和它的 Parent 相同。

### 4.5 brief 瘦身

- **implement brief，目标 200 KB 以内：**
  - 冻结的组合位置
  - Parent 的 intent 摘要、Analyze 摘要和代码路径
  - 被引用知识节点的卡片
  - 文献规则和调参禁令
  - 其余内容只给路径，按需读取
- **Search Policy 请求，目标 1 MB 以内：**
  - 进行中的 goal 和 approach 给全文，已结束的只给一行加路径
  - 最近几轮的结果给全文，更早的只给索引
  - 知识树只给大纲
- **Curate 请求，目标 100 KB 以内**（见第 5.5 节）。

## 5. 研究知识树

### 5.1 定位

- 知识树是一份**可迁移的研究记忆**，记录算法和结构层面的机制，以及从实验中提炼出的 insight。其他 campaign 或场景想用就接入，可以读，也可以写回。
- **对设计类 agent 来说，读取是可选的**：它是网上搜索之外的另一条途径，不是必经步骤。
- **对 Curate 来说，写入是必须的**：每个研究节点评估结束后，Curate 都要处理这个节点，结果要么是写入，要么是明确跳过并给出理由。
- 整棵树里**不出现任何任务信息**，包括任务名和各任务的分数。优化脚本是根据初始点生成好分子的通用算法，知识树不能把它往具体任务上引，造成过拟合。

### 5.2 结构

- 树的根就是 family。往下有几层、哪一层算 mechanism，都由 Curate 决定，代码不规定节点类型。
- 参数级的 variant 不作为树节点。
- 每个节点只有一个主父节点。确实跨越多个原理的机制，用 `related` 做横向链接。`related` 只用于导航，不参与汇总。

**节点：**

```json
{
  "id": "m-000000000009",
  "parent": "f-…",
  "name": "…",
  "principle": "原理（中立语言）",
  "situations": ["它处理的研究情况，不涉及任务，例如：代理模型在高分区的不确定性塌缩"],
  "recipe": "目前已知最好的结构化实现方式",
  "insights": ["i-…"],
  "related": ["m-…"],
  "status": "active",
  "aliases": ["旧 id"]
}
```

节点是持续演进的：Curate 可以修订原理、situations 和 recipe，也可以把几条 insight 合并改写成一条更准确的。实验找到了更好的结构化做法时，就更新 `recipe`，这相当于这个知识节点被 improve 了。

**insight：**

```json
{
  "insight_id": "i-…",
  "node": "m-000000000009",
  "statement": "结论及原因（中立语言）",
  "polarity": "supports | refutes | tradeoff | open",
  "situation": "观察到这条结论时的研究情况",
  "conditions": "成立的前提，例如 batch=10、已有一个拟合好的代理模型",
  "scenario": "mol-denovo-300",
  "support": {"campaign": "SPIRAL2", "round": 79, "node_ids": ["n-…"]},
  "revises": null
}
```

`name`、`principle`、`situations`、`recipe`、`statement`、`situation` 和 `conditions` 中都不允许出现任务名和实验节点 id。实验节点 id 只能写在 `support` 里。

### 5.3 场景描述

```json
{
  "scenario_id": "mol-denovo-300",
  "domain": "molecular_optimization",
  "summary": "从固定的初始分子出发生成新分子（SMILES）；黑盒标量目标，求最大；每个目标独立冷启动，优化器不知道目标是什么",
  "objective": {"type": "black_box_scalar", "direction": "maximize", "task_identity_visible": false},
  "budget": {"oracle_calls_per_objective": 300, "initial_evaluations": 10},
  "resources": {"timeout_seconds_per_objective": "<来自 stage profile>", "gpus": 1},
  "prior_data": {"unlabeled_corpus": "GuacaMol v1 train SMILES", "external_models": "Research in Depth 阶段允许"},
  "metric": "最终 Top-1，在多个独立目标和多个 seed 上取平均"
}
```

- 设置相同的 campaign 共用同一个 `scenario_id`。SPIRAL 和 SPIRAL2 属于同一个场景。
- `scenario_id`、`domain`、`summary`、`objective` 和 `prior_data` 由人来写；`budget`、`resources` 和 `metric` 由代码从 settings 和 stage profile 自动填写。
- 场景描述中不写任务列表。batch 大小会随 profile epoch 变化，所以写在 insight 的 `conditions` 里。held-out 和 confirmation 的信息也不写进场景描述。

### 5.4 存储与版本

```text
knowledge/<tree>/              agent/root 不跟踪；在单独的 knowledge 分支上发布
  scenarios/<scenario_id>.json
  patches/<seq>-<patch_id>.json  只追加，一个 patch 一个文件
  tree.json                      当前状态，由 patch 叠出，可随时重建
  cards/<node_id>.md             给 agent 读的卡片，只重建被修改过的节点
  LOCK
```

- **patch 操作：** `node.create`、`node.revise`、`node.move`、`node.merge`、`node.split`、`node.retire`、`insight.add`、`insight.revise`、`insight.retract`。
- **每个 patch 记录：** `base_seq`、作者（角色、campaign、ticket）、时间和理由。
- **写入：** 加锁后追加。如果在 `base_seq` 之后，别人已经改过同一批节点，就把最新的树退回给 Curate 重写；没有冲突则直接应用。多个 campaign 同时写也是靠这一点保证安全。
- **版本：** 每轮只记录一个 `knowledge_seq`。复现时把第 1 个到第 N 个 patch 叠起来即可。不复制整棵树，**也不对任何来源文件算哈希**。
- **代码只做结构检查：**
  - id 存在，不成环，被合并或退役的 id 自动成为别名
  - 修订必须带理由
  - `support` 中引用的实验节点确实存在
  - 文字字段中不出现任务名和实验节点 id。任务名单由代码从本 campaign 的 benchmark 和 held-out 配置读取，agent 看不到
- 推送到 `knowledge` 分支是独立的发布任务，失败可以重试，不在一轮的关键路径上。
- 配置写在研究设置里（与现有 catalog 设置并列），不进入 campaign settings 的哈希：

  ```json
  {"knowledge_tree": {"path": "knowledge/<tree>", "scenario_id": "mol-denovo-300", "read_foreign": true, "write": true}}
  ```

  没有这项配置的旧 campaign 保持原来的 catalog 行为。

### 5.5 Curate：每个节点评估结束后写入

**时机：**
- 研究 ticket（improve、ablation、draft）`ticket_recorded` 之后，advance 为它发出一个 Curate 任务。这个任务不占 GPU slot，可以和其他 slot 上还在跑的 seed 并行。
- 几个 slot 可能几乎同时结束，比如 r0079-03 和 r0079-00 的记录时间只差 7 秒，Curate 会并行运行，靠第 5.4 节的写入机制处理冲突。
- baseline、replication 和 confirmation 不派 Curate。recovery 节点不写入知识树。

**输入（目标 100 KB 以内，去掉任务信息）：**
- 这个节点的 Analyze 和 Molecular 报告
- 它的组合位置和 `knowledge_basis`
- 与 Parent 的配对差值
- 整棵树的大纲，以及相关子树的完整卡片
- 其他卡片只给路径，需要时再读

**输出：**
- `tree_decision: recorded`，附 patch 列表：新增中间节点、新增叶子、更新节点（包括 `recipe`）、新增或修订 insight。或者
- `tree_decision: skipped`，附一句理由。
- 可选：只在本 campaign 内可见的 finding，供下一轮 Search Policy 使用。

**记录标准（写在 `.claude/agents/curate.md` 中，由 Curate 自己判断）：**
- 只记录算法或结构层面的改动及其 insight，范围与第 4.3 节允许的方向相同。调参、硬编码、元素或子结构 filter、按目标定制的规则、bug 修复、数值修复、只加观测量的改动，一律不记录，也不从中提炼与参数值相关的结论。
- 拿不准时，问自己：把这个改动讲给一个在做别的分子优化场景的人听，它是一个能复用的算法思路，还是只在这个设置下调出来的一个值或一条规则？
- 每次只提炼最有价值的 insight。负面结论（某个方向在什么情况下行不通、为什么）同样值得记录。
- 如果是对已有 insight 的修正或细化，就修订原条目，不新增重复条目。
- 加中间节点、加叶子还是更新节点，由 Curate 自己决定，代码不设规则。

**从原来的 Curate 中去掉：** `catalog_review`、`source_hashes`、`coverage`、`identity_decisions`、historical_review 模式、`saturation`，以及每轮一次的整体 Curate。停滞已由 [`research.py:80`](../src/protocol/policy_core/research.py#L80) 计算，window 层面的饱和提醒已由 [`exploration.py:491`](../src/protocol/policy_core/exploration.py#L491) 给出。Development 阶段的 Anchor Selector 改为读取本轮各节点 Curate 输出的合集。

### 5.6 读取

- **搜索命令：** `scripts/knowledge_tree.py search --run-tag TAG "<情况描述>"`。它在 situations、原理和 insight 的文字上做关键词排序，不使用向量模型。每个结果标出在本 campaign 的状态：
  - 试过（附结果）
  - 没试过
  - 只在外场景试过（附结论）
- **其他命令：** `outline`（整棵树，一个节点一行）和 `show NODE`（单个节点的卡片）。
- **各角色怎么用（都是可选）：**
  - **Search Policy：** 拿树的大纲和本 campaign 的覆盖情况，可以用当前情况去搜索，找出没试过的机制，用来继续改进或融合。
  - **idea：** 同上。
  - **improve：** 拿到被引用节点的卡片，也可以自己搜索。
  - **Anchor Selector：** 不变，仍引用 catalog 的机制 id（见 5.8a）。
- **用了树就要注明出处：** 在组合位置或 intent 里填写 `knowledge_basis: {insight_ids, node_ids, how_used}`。Analyze 会核对实现时是否照着做了，就像现在核对文献的采纳情况；Curate 会把新结果挂回被借鉴的节点。
- **literature review 规则的调整：** 停滞、阻塞、更换方法这三种情况，上网搜或搜知识树都算数；引入外部模型或依赖，仍然必须有网上来源（代码和权重的出处 URL）。
- **ticket 字段的变化（实施时按 5.8a 调整）：**
  - catalog 保留为内部索引，所以 `catalog_version` 和 `mechanism_ids` 仍是 catalog 的版本和机制 id；迁移时保留下来的 mechanism 在树中沿用同样的 `m-` id。
  - 每轮另外钉住一个 `knowledge_seq`；对树节点的引用写在 `knowledge_basis` 里。
  - 全新的机制不需要 `catalog_selection`，在内部 catalog 中先作为临时 id；出了结果之后，由 Curate 决定放在树的什么位置。

### 5.7 跨 campaign

- 外场景的 insight 只能当先验和启发，不能作为本 campaign 的证据，去支持 Anchor 选择、贡献判定或 `stop_basis`。
- 树中没有任务信息，所以不存在经由树泄露任务的路径。held-out 和 confirmation 的结果永远不写入。

### 5.8 campaign 内部数据

```text
runs/<tag>/policy/knowledge/
  index.json          实验节点 → 知识节点；“试过”状态和一行结果，由代码根据 ticket 引用和 Curate 的放置生成
  aliases.json        迁移时被剔除的旧 m-id → 最近的保留节点
  pins/round-NNNN.json  本轮的 knowledge_seq
  curate/<ticket>.json  每个节点的 Curate 回答
  findings/           只在本 campaign 内可见的 findings
```

### 5.8a catalog 的去留（实施时的决定，2026-11-05）

实施时发现 research state 依赖 catalog 中每个节点的证据条目和 findings：goal 和 approach 的完成判定、ticket 入库时的版本和机制校验、ablation 去重，以及 Search Policy 对 findings 的引用都要读它。用户选择保留 catalog，但只作为 campaign 内部的证据索引：

- catalog 由代码根据 Analyze 和 ledger 确定性地生成，Curate 不再给它做分类，分类改由知识树承担。
- 不再读取未修改来源的文件内容（批次 31）：沿用已记录的摘要；新的大文件用 stat 指纹。在 SPIRAL2 上，一次 build 从 28.5 分钟降到 118 秒，publish 只检查扫描之后修改过的文件。
- 知识树模式下，不再自动触发历史回顾。

### 5.9 新的关轮流程

```text
本轮研究节点全部记录完成，且每个都已完成 Curate
  → 固定本轮的 knowledge_seq
  → round_evidence_closed（不再派 agent；catalog 按增量方式 build/publish，约 2 分钟）
  → Search Policy
  → 计划下发
```

## 6. 任务匿名化

- 给设计类 agent（idea、draft、improve、debug、Search Policy）的请求中，任务一律换成本 campaign 内固定的匿名标签（按 benchmark 顺序为 `objective-A` 到 `objective-E`）。它们仍能看到“某个目标停滞了”这类诊断，但不知道目标具体是什么。
- 请求中凡是 `nodes/<node>/…` 下的评估产物，都改为指向 `policy/views/<node>/…` 下的匿名视图：小的文本文件复制一份并替换名字，大文件或二进制文件用硬链接。引用校验接受这些路径。
- 只有请求是匿名的；校验和 ledger 仍用真名。agent 从请求里照抄的冻结字段（continuation、ticket 的 question、conditions 等），以及 Search Policy 重新提交的 goal，在比较时两边都先经过同一套标签（`anonymity.same`）；比较一致时保留原始文本。
- Analyze、Molecular、Curate 和 Anchor Selector 读真名；Curate 的输入在写入知识树之前另外去掉名字（批次 30）。
- `contract.md` 不再列出任务名，改为指向 `benchmark_tasks.json`。设计类角色的合约禁止打开这个文件、`heldout_tasks.json`、evaluator 和节点的原始目录。
- 这一项由研究设置 `anonymize_objectives` 控制，默认关闭，在切换时（C1）的边界上打开，避免运行中途改变正在进行的请求。
- 这不是沙箱：agent 仍有 shell 读权限，可以直接读原始目录。防护靠请求、匿名视图和合约中禁止读取原始路径的规定。需要更强的隔离，要另外做沙箱。

## 7. SPIRAL2 迁移与切换

开发期间不改动 `runs/SPIRAL*`。切换按操作手册执行，由操作者完成，时间点选在第 79 轮按旧流程关轮之后的一个已结算边界。已冻结的轮次按原合约走完。

1. **导入结构：**
   - 12 个在用的 family 作为根节点。
   - 133 个在用的 mechanism 挂在根下：125 个只属于一个 family；另有 8 个属于多个 family，以第一个 family 作为主位置，其余记为 `related`。
   - 57 个已退役的 family 转成别名。
   - variant 不导入。
2. **筛选和提炼：** Curate 以迁移模式，对每个根各发一次请求，共 12 次，在后台运行。它用第 5.5 节的记录标准审查根下的每个 mechanism：合格的改写成中立语言并提炼 insight，不合格的不写入共享树。粗略的关键词扫描显示，有几个属于元素或结构 filter 一类（例如 “Source-relative sulfur-envelope signature introduction gate”）；398 个 variant 中至少有 66 个是明确的参数修改。实际数量以 Curate 的判断为准。
3. **人工审核：** 输出一份保留和剔除清单，每项附理由，由人审核。被剔除的 m-id 写入 `aliases.json`，这样 SPIRAL2 的 research_state 和旧 ticket 里的引用仍能解析。
4. **切换配置：** 写入 `knowledge_tree` 配置和场景描述。旧 catalog 的所有版本保留为只读，旧 ticket 里的 `catalog_version` 照常能解析。

## 8. 预计效果

| 段 | 现在（实测） | 改后（估计） |
|---|---:|---:|
| 计划下发 → 开始执行 | 36–45 分钟 | 15–20 分钟 |
| smoke | 约 15 分钟 | 1–3 分钟 |
| 3 个 seed | 约 55–60 分钟 | 不变 |
| Molecular + Analyze + finalize | 约 32 分钟 | 不变 |
| 最后一个记录 → 下一轮计划 | 约 93 分钟 | 约 22–25 分钟（最后一个节点的 Curate 3–5 分钟 + Search Policy 约 18 分钟） |
| **一轮合计** | **约 4 小时 40 分** | **约 2 小时 15 分 – 2 小时 45 分** |

一轮的结束时间取决于最慢的那个 slot，seed 墙钟在 900–2300 秒之间波动。

## 9. 实施批次

批次按顺序执行。每一批都要跑全量测试（`SPIRAL_SITE_PUBLISH=0 .evaluator-venv/bin/python -B -m unittest discover -s tests -t . -q`），在 `docs/refactor/` 中从 27 开始编号写验收记录，验证通过后提交。

| 批次 | 内容 | 验收 |
|---|---|---|
| S1 | smoke 预算改为一个 batch（超时预估已取消，见第 3 节） | smoke 的调用次数为 `10 + batch`，即使调用方传入正式预算也是如此 |
| P1 | 禁止局部调参：修改 improve 和 search_policy 的 prompt 与合约；新组合不再接受 `parameter_adjustment` | 调参类的位置被拒；历史记录可以读取 |
| K1 | 知识树存储：patch 操作、叠加、结构检查、加锁写入与冲突退回、`knowledge_seq`、卡片 | 成环被拒，别名能解析，冲突被退回，按 seq 复现一致，含任务名的 patch 被拒 |
| K2 | 迁移转换器、迁移模式的 Curate 请求、保留和剔除清单 | 对 SPIRAL2 的 catalog 做只读转换，结构对得上 |
| K3 | Curate 逐节点模式：请求、合约、schema、`curate.md` | 请求不超过 100 KB；必须二选一（recorded 或 skipped 并附理由） |
| K4 | advance 接入：记录完成后派 Curate；关轮前检查 Curate 都已完成；tree 模式下跳过 catalog 和整体 Curate；中断恢复 | advance 和关轮恢复的测试通过；关轮不再读取来源文件 |
| K5 | 读取侧：search/outline/show 命令、`knowledge_basis`、各角色的上下文、ticket 中的知识节点引用、入库时的方向检查、literature review 规则 | 各角色的 brief 正确；SPIRAL2 回放测试通过 |
| K6 | 跨 campaign：场景描述、读取外场景、只当先验的约束 | 能读取另一个 campaign 写入的树；外场景的引用不能用于 Anchor 选择 |
| T1 | 任务匿名化：brief、匿名视图、引用校验 | 设计类 agent 的 brief 中任务名出现 0 次 |
| I1 | implement 单阶段、setup 分两段及计时、brief 瘦身 | 计划下发到开始执行的时间下降；implement brief 不超过 200 KB |
| C1 | SPIRAL2 切换操作手册 | 由操作者执行 |
| K7（可选） | dashboard 和网站上的树视图 | — |

S1 和 P1 互不依赖，可以先做。T1 和 I1 都要改 `contexts.py`，所以放在 K5 之后。

## 10. 不在本次范围内

- 合并 Molecular 和 Analyze（可以省约 10 分钟，以后再评估）。
- 把 3 个 seed 串在同一个后台任务里，省掉轮询间隔（每个 ticket 约 1–4 分钟）。
- 在同一块 GPU 上并行跑多个 seed。
- Discovery 和 Development 阶段的 plan/apply 流程。

## 11. 风险

- **smoke 只跑一个 batch：** 后期才出现的失败会变成正式 seed 的失败。历史上没有出现过超时。
- **implement 合成一步后不再有单独的 intent 关卡：** 冻结点仍然在正式评估之前，journal 和 revision 都保留。
- **不再有每轮一次的整体 Curate：** 跨节点的综合交给 Search Policy 完成，它本来就要读本轮的全部结果。
- **知识树的质量取决于 Curate 的 prompt：** 结构可能频繁调整。缓解：patch 历史完整保留，每轮固定版本，同一轮内看到的树是稳定的。
- **任务匿名化不是沙箱。**
- **第 8 节的时间都是估计值：** 需要在切换后用实际轮次验证。

## 12. 决策记录

| 问题 | 决定 |
|---|---|
| smoke 跑多少 | 每个 benchmark 跑一个 batch；超时预估在实施时按数据取消 |
| plan 和 apply | 在 Research in Depth 中合并为一个 implement 阶段 |
| 方向重复检查 | 只在 Search Policy 入库时检查一次 |
| 局部调参 | 在 improve 和 Search Policy 的 prompt 中禁止；新组合不再接受 `parameter_adjustment` |
| catalog | 用知识树替换：保留 family 作为根，树结构由 Curate 维护，不算哈希 |
| 知识树的写入 | 每个研究节点评估结束后，由 Curate 写入或明确跳过；结构如何调整由它的 prompt 决定 |
| 记录标准 | 只记录算法或结构层面的改动；迁移时剔除不合格的旧条目 |
| 知识树的读取 | 可选，和网上搜索并列；用了就要填写 `knowledge_basis` |
| 任务信息 | 树中不出现；设计类 agent 的 brief 中做匿名化 |
| 存放位置 | `knowledge/` 目录，在单独的 `knowledge` 分支上发布 |
| literature review | 停滞、阻塞、更换方法时，上网搜或搜树都算；引入外部模型或依赖时，必须有网上来源 |

## 13. 实施状态（2026-11-05）

| 批次 | 验收记录 | 状态与偏差 |
|---|---|---|
| S1 | [27](refactor/27-smoke-one-batch.md) | 完成；超时预估按数据取消 |
| P1 | [28](refactor/28-no-local-tuning.md) | 完成 |
| K1 + K2 | [29](refactor/29-knowledge-tree-store-and-migration.md) | 完成；split 用 create + move 表达 |
| K3 | [30](refactor/30-curate-node-mode.md) | 完成 |
| K4 | [31](refactor/31-catalog-without-rehashing.md)、[32](refactor/32-knowledge-tree-in-advance.md) | 完成；catalog 保留为内部索引，不再重读来源（见 5.8a） |
| K5 | [33](refactor/33-knowledge-tree-readers.md) | 完成；`mechanism_ids` 仍是 catalog id，对树的引用写在 `knowledge_basis` |
| K6 | [34](refactor/34-knowledge-tree-across-campaigns.md) | 完成；树目录的发布暂为手动 |
| T1 | [35](refactor/35-objective-anonymity.md) | 完成；由 `anonymize_objectives` 控制，不是沙箱 |
| I1 | [36](refactor/36-setup-no-longer-blocks-agents.md)、[37](refactor/37-single-phase-implement.md)、[38](refactor/38-focused-briefs.md) | 完成；精简后 implement brief 约 0.37 MB，Search Policy 约 1.4 MB，都高于原定目标 |
| C1 | [SPIRAL2 切换操作手册](SPIRAL2-cutover-runbook.md) | 手册已写；由操作者执行 |
| K7 | — | 未做（可选） |
