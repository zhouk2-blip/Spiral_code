# 批次 24 验收记录：绑定时校验被引用的证据路径，并解封第 46 轮

- 基线：`daa4b82`（批次 23）。
- 来源：SPIRAL2 第 46 轮关闭被 `missing or external catalog source` 阻塞，用户授权
  "改吧，然后绑定校验也一起补上"。
- 授权边界：
  - 协议代码、prompt、契约文档、测试；
  - 外加一次经授权的数据修复：把第 46 轮已冻结的 close 事务里那份过时的 Curate review
    换成 Curate 自己的修正版。**没有**改任何实验记录、节点记录或目录版本。

## 1. 现象

第 46 轮四个节点全部归档、Curate 交出 review 之后，`advance` 返回 `blocked`：

```
resume_round_close round-46: missing or external catalog source nodes/n-c4c934fd6a68/seed-0/trajectories
```

Curate 在三处引用位点上引的是**轨迹目录**，而不是目录里的 `.jsonl` 文件。

## 2. 根因：规则只在构建时存在，而答案在构建前就被冻结了

`CatalogStore.build`（`catalog.py:455`）要求每一条进入 release 的科学来源都是运行目录
下的真实文件：

```python
path = (self.policy.parent / relative).resolve()
if not path.is_relative_to(self.policy.parent) or not path.is_file():
    raise ProtocolError(f'missing or external catalog source {source}')
```

这条规则是对的 —— 目录没有 sha256，也没有可复核的内容。问题在于它**只**存在于构建时：

- `agents.validate` 从不看 `sources`，所以绑定时放行；
- `close_round_command` 先把 Curate 的回答写进 `transactions/rounds/round-0046.json`
  并 `commit`，再调用 `_finish_round_close` 去构建目录；
- `_resume_round_close` 之后每次都重放事务里那份**已冻结**的 review。

于是 Curate 在响应文件里改对了，也没有用：重放读的是事务。`repair-close-review` 治不了
这一类 —— `close_recovery._correction` 只处理 `source_hashes` 里形如
`policy/research/*/CURRENT.json` 的可变指针，而这次的 review 里没有任何这样的条目。

这与第 44 轮（批次 23）是同一个结构性缺口，只是上移了一层：**一个绑定时不校验、构建时才
校验的字段，一旦被冻结进 close 事务，这一轮就没有协议内的修复路径。**

历史重放还显示它不是孤例：第 39 轮 slot 3 的 Analyze 报告在 claims 里引了 17 个
日志/轨迹**目录**，当时之所以没炸，只是因为 Curate 在 `interpretations` 里整体覆盖了
那个节点的 claims（`catalog.py:287`：`override` 优先于 Analyze 的解释）。

## 3. 改动

### 3.1 `agents.py`：绑定时校验被引用的路径

新增 `cited_sources(record)`（纯函数，收集一条记录在 schema 声明的位置上引用的路径）
和 `_check_cited_sources(kind, payload, root)`；`validate`/`request` 新增关键字参数
`sources_root`，给出运行目录时才做这项检查。拒绝信息经 `request` 的既有机制带上
`request_path`/`response_path`，所以写错引用的那个角色当场就能改。

精度上有两个必须避开的误判，两条都来自对 SPIRAL2 全部历史回放的实测：

- **`sources` 这个字段名不止一种含义。** `research_updates.goals[].sources` 和
  `approaches[].sources` 装的是节点 id（Agent Search Policy 的用法），
  `literature_review.sources` 装的是 URL 对象。所以只在声明了证据路径的三种 payload
  子树上检查：`catalog_review` 整体、`curate_report.catalog_review`、
  `analysis_report.evidence_interpretation`。
- **schema 留空的字段里什么都可能有。** `evidence_claim` 有且只有五个无约束字段 ——
  `observed`、`prediction`、`value`、`parent_value`、`threshold`（全 schema 扫描确认）。
  agent 在 `observed` 里嵌套写 `sources`、`source_hashes` 是常见做法，里面装的往往是
  节点 id 或自由文本。这五个字段不下钻。

检查本身与构建时一致：去掉 `#fragment`，相对运行目录解析，要求 `is_relative_to(root)`
且 `is_file()`。

还有第三条，是实测逼出来的：**Analyze 的绑定发生在它自己那个节点被发布之前。**
`check_post_run_report` 在 `ledger.record` 和 `handoffs.archive_replica_refs` 之前跑，
所以此刻 `policy/nodes/<own>.json`、`nodes/<own>/`、`policy/replicas/<own>/` 都还不存在 ——
而 `analyze.md` 恰好就是建议引用这些路径的。全历史重放：不豁免会误拒 **3493 条**自引用，
第 47 轮会立刻卡死。因此 `analysis_report` 豁免它自己节点的这三类路径（留给构建时校验），
其余一律检查。豁免后重放，不合法引用正好只剩第 39 轮那 6 个 **Parent** 目录。

### 3.2 调用点

- `graph_policy.check_post_run_report`（`sources_root=paths.run`）—— 覆盖 Analyze；
  `advance` 发 finalize 前和 `record` 时各跑一次，两次都在归档之前。
- `graph_policy.close_round_command` 的 Curate 请求（`sources_root=paths.run`）——
  在写事务之前。
- `reviews.request_review` 的 `historical_review`（`sources_root=policy.parent`）。
- `close_recovery.repair` 的冻结 Curate 交接（`sources_root=policy.parent`）。

不给 `sources_root` 时行为完全不变，所以不触碰任何既有 fixture。

### 3.3 角色指导

- `agent_contracts/research_agents.md` 共享规则第 2 条（"Cite real evidence"）补上：
  `sources` 是运行目录下某个**文件**的相对路径，可带 `#fragment`；目录不是证据，引
  `nodes/N/seed-0/trajectories/deco_hop.jsonl` 这样每一个读过的文件，不要引
  `nodes/N/seed-0/trajectories`；运行目录之外的路径和不存在的文件都会被拒。
- `.claude/agents/analyze.md`、`.claude/agents/curate.md` 各补一句同样的规则；
  `.codex/agents/{analyze,curate}.toml` 由 `sync_codex_agents.py` 重新生成。

### 3.4 第 46 轮的数据修复

Curate 已经把那份 review 改对了（`policy/responses/curate-a17c96342567.json`）。
结构化比对确认：26 个引用位点中只有 3 个变化，去掉的全部是那 6 个轨迹目录，新增的
30 条全部是 `.jsonl` 文件，`findings` 和 `saturation` 逐字节相同。

因此把 `round-0046.json` 的 `curate.catalog_review` 换成这份修正版，并且：

- 原事务备份在会话 scratchpad，原 `curate` 的 canonical hash
  `ea8722528c5bbe24ac5a6981f1ebcce452928ef0a4cb173caf987c4cbf881848` 记在
  `transactions/rounds/round-0046.source-repair.json` 里（含改动位点、去掉的目录、
  新增的文件、来源响应、修复后 hash `a04f0616...`）；
- `policy/events.jsonl` 追加一条 `round_close_citation_repaired` 事件；
- `snapshot.last_curate_report` 那份副本不动 —— 它是已 commit 的快照（sequence 1011，
  与活动快照一致）里的历史，第 46 轮不做 Anchor 选择，这一栏不参与任何决策，
  第 47 轮关闭时会被整体覆盖。

修复脚本在写入前自己验证了三件事：修正版通过 3.1 的新校验、原版被新校验拒绝、
两版除引用形式外完全一致。

## 4. 测试

- `tests/test_agent_contracts.py` 新增 `CitedSourceContractTest`（9 项）：
  - 文件、`policy/nodes/<node>.json`、带 `#fragment` 的路径都被接受；
  - 目录被拒，错误信息含该路径；
  - 运行目录之外（`../outside.json`、`/etc/hostname`）被拒；不存在的文件被拒；
  - 不给 `sources_root` 时不检查；
  - `curate_report` 和 `historical_review` 两种 Curate 模式都检查；
  - `observed`、`prediction`、`measurements[].value` 里的自由内容不被当成路径；
  - `search_policy` 的节点 id 式 `sources` 不受影响。
  - Analyze 自己节点的记录、归档和 replica 在绑定时尚未发布，被豁免；同一报告引用
    Parent 的目录仍被拒。
- 两处既有 fixture 随之收紧：
  - `tests/test_durable_recovery.py` 的层级解释此前引的是凭空的 `policy/nodes/fixture.json`，
    改为引该报告自己的节点记录；
  - `tests/test_curate_modes.py` 的 `source_hashes` 拒绝案例此前用一个不存在的文件去触发
    "review source changed"，而那条规则说的是**内容变了**。改为钉住一个真实存在的节点记录
    并给错摘要（仍走 `catalog.py:216`），另新增一条案例覆盖"钉住的根本不是文件"；
  - `tests/test_advance_loop.py` 里"被拒的 review 作为工作项退回 Curate"那条断言，拒绝
    理由从构建时的 `review source changed` 变成绑定时的"不是运行目录下的文件"，断言随之更新；
    该测试考察的是退回机制本身，不受影响。
- 历史回放（`verify_history.py`、`verify_analyze_own.py`，只读）：SPIRAL2 保存的 169 份决策里，
  新校验只拒 2 份 —— 正在卡住的第 46 轮 Curate review，和第 39 轮那份引了 Parent 目录的
  Analyze 报告（6 条引用）。零误判。

## 5. 结果

- 全量 `.evaluator-venv/bin/python -B -m unittest discover -s tests -t . -q`：585 项通过
  （批次 23 为 576 项，新增 9 项），503.775 秒。
- `sync_codex_agents.py --check` 与 `git diff --check` 干净。
- SPIRAL2 只读验证（`CatalogStore.build`，不 stage、不 publish）：用修正后的 review 构建
  通过，version `v-35c30e9c3dfd3b48a8382617`，228 个节点条目、129 个机制，本轮新立的
  `m-698a02f85be1` 进入 release。
- 第 46 轮据此关闭；此后同类错误在绑定时就被拒回写错引用的角色，不会再冻结进 close 事务。
