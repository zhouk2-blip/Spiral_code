# 批次 23 验收记录：贡献目标的引用解析、绑定时校验与 Analyze 指导

- 基线：`9fe645b`（批次 22）。
- 来源：SPIRAL2 第 44 轮关闭被 `unknown contribution target` 阻塞，用户授权修这个漏洞（"prompt 和校验都加上"）。
- 授权边界：
  - 只改协议代码、prompt、契约文档和测试；
  - **没有**改任何实验记录 —— 诊断最后表明那条记录里的值本来就是合法的引用形式。

## 1. 现象

SPIRAL2 第 44 轮四个节点全部归档后，`advance` 返回 `blocked`：

```
resume_round_close round-44: unknown contribution target
```

slot 0 的 Analyze 在 `evidence_interpretation.contribution.target_mechanism_ids`
里填的是 `dirichlet_process_regime_mixture_gp_intra_inter_uncertainty_posterior`，
不是 `m-1c27fae8e61d`。

## 2. 根因：同一个字段，两套语义

`target_mechanism_ids` 在协议里是**可解析的引用**，不是字面 id：

- `catalog.py:342`：`entry['original']['signature'] = intent['mechanism_signature']`；
- `catalog.py:370-376`：这个 signature 被登记进 `mappings`，指向该节点的机制 id；
- `catalog_maintenance.enrich`（第 96-104 行）：把 signature 追加进机制的 `aliases`，
  再用 `resolve_reference` 算出 `resolved_target_mechanism_ids`，解析不出唯一值时
  置 `target_identity_unresolved`，留给语义复核；
- `catalog.py:600`（`contribution_status`）、`contexts.py:156`、`research.py:290-292`
  都走解析。

只有 `catalog.py:492` 用字面成员判断：

```python
if set(contribution.get('target_mechanism_ids', [])) - set(mechanisms):
    raise ProtocolError('unknown contribution target')
```

于是**一个 release 自己能解析的引用，会把归档了它的那次构建卡死**。那个 slug 正是
该节点注册的 `mechanism_signature`，Curate 还把它登记成了 `m-1c27fae8e61d` 的别名
（`round-0044.json` 的 `/curate/catalog_review/mechanisms/0/aliases/0`）。

漏洞的另一半是不可修复：
- 绑定时 `agents._check_analysis` 只检查五层 claims **在不在**，从不看 `contribution` 内部；
- finalize 把这个字段抄进不可改的节点记录（`evidence.py:153`），目录构建读的是节点记录
  （`catalog.py:245`），改响应文件无效；
- `backfill-brief/apply` 只覆盖 approach、finding_summary、molecular；
- Curate 的 `revisions` 只能改 `entry['claims'][layer]`（`knowledge.py:89-98`）。

即：一个解析不出机制的值可以被绑定、被归档，然后让这一轮永久关不掉，协议内零修复路径。

## 3. 改动

### 3.1 `catalog.py` 校验改为解析式

```python
if any(not resolve_reference(release, ref) for ref in contribution.get('target_mechanism_ids', [])):
    raise ProtocolError('unknown contribution target')
```

和 `enrich`、`contribution_status`、`research.py` 一致。解析为空仍然是未知目标；解析为
多个（split）仍然允许，由 `target_identity_unresolved` 交给语义复核，这是原设计。

`validate` 的三个调用点（`load`、`build`、`stage`）都在 `enrich` 之后，所以 `mappings`
在校验时已经就位。

### 3.2 绑定时只接受关轮时一定能解析的引用

`agents._check_analysis` 的 catalog 分支新增：每个 target 必须是这次请求已经点名的东西 ——
`research_intent.mechanism_ids` 里的 id、`context.catalog.mechanisms` 里的 id，或者本节点的
`research_intent.mechanism_signature`。否则报错，错误信息列出可用的三种来源和本节点的
signature，让 agent 当场重写。

为什么只接受这三种：
- 绑定后 intent 的 `mechanism_ids` 一律是目录里已有的 id —— ticket 的机制目标在规划时冻结，
  `graph_policy.py` 不允许 intent 改它（即使 catalog 选择是 `new_mechanism`）。
- 节点引入的新机制要到关轮时由 Curate 铸 id。第 44 轮的 `m-1c27fae8e61d` 是 Curate 的选择，
  不是固定规则。
- signature 在每次构建时都被登记为该节点**最终**机制 id 的别名（`catalog.py` 第 370-376 行），
  所以它是给"还没有 id 的新机制"命名的唯一可靠方式。第 44 轮那份报告填的正是 signature。

没有新增必填字段，没有改 schema。

### 3.3 Analyze 的指导

此前 `target_mechanism_ids` 在 `analyze.md`、`research_agents.md`、`contract.md` 里
**一次都没出现过**，schema 只要求"非空字符串"。agent 无从得知该填什么。

- `.claude/agents/analyze.md`：在"Layered evidence interpretation"一节说明这栏填机制 id，
  来源是 `research_intent.mechanism_ids` 或 `context.catalog.mechanisms`；本节点引入的、
  还没有 id 的新机制用 `mechanism_signature`；不要自己拼 id；只是沿用的机制写进
  `contribution.composition`。
- `agent_contracts/research_agents.md`：同一条写进 Analyze 的契约段。
- `.codex/` 的 `analyze.toml` 由 `sync_codex_agents.py` 重新生成。

### 3.4 第一版的错误与修正

第一版（`bd22673`）的指导写的是"本节点的 id 是 `m-` 加节点 id 去掉 `n-`"，校验对任何形如
`m-` 加 12 位十六进制的值放行。这条规则是从第 44 轮 Curate 的命名习惯里归纳出来的，
并不成立：

- 第 45 轮 slot 2（`n-515ab49db6e0`）的 intent 复用了 `m-4fa9546e559e`，目录不会铸出
  `m-515ab49db6e0`。照第一版指导填写，形状校验会放行，关轮时又会因
  `unknown contribution target` 卡死 —— 正是这个批次要消除的死锁。
- 这是那个 Analyze agent 自己发现并避开的（它填了 `m-4fa9546e559e`）。

修正：去掉形状放行，只接受 3.2 列出的三种来源；指导同步改写。新校验对 slot 2 的真实
响应通过，对 `m-515ab49db6e0` 拒绝。

## 4. 测试

- `tests/test_agent_contracts.py`
  - 自由文本 target 和请求未点名的 `m-` id（节点后缀形式）都被拒，错误信息里含本节点的 signature；
  - intent 的 id、目录里的 id、本节点的 signature、以及两个 id 的组合都被接受。
- `tests/test_research_catalog.py`
  - 以注册别名 `old-component` 作为 target 时构建成功，`resolved_target_mechanism_ids`
    为 `['m-target']`，`target_identity_unresolved` 为假，`contribution_status` 可用；
  - 解析不出的引用仍然抛 `unknown contribution target`。

## 5. 结果

- 全量 `.evaluator-venv/bin/python -B -m unittest discover -s tests -t . -q`：576 项通过（批次 22 为 573 项，新增 3 项）；
  第一版 592.955 秒，3.4 节修正后重跑 676.026 秒。
- `sync_codex_agents.py --check` 与 `git diff --check` 干净。
- SPIRAL2 只读验证（`CatalogStore.build`，不 stage、不 publish）：
  - 不带 review：构建通过；那个 slug 解析到 ticket 选用的 `m-000000000003`、`m-000000000005`，
    `target_identity_unresolved` 为真 —— 这正是 enrich 设计的"交给语义复核"路径，而不是构建失败。
  - 带第 44 轮 Curate 的 `catalog_review`（取自 `transactions/rounds/round-0044.json`，它把该节点
    指派到 `m-1c27fae8e61d` 并把 slug 登记为别名）：构建通过，slug 精确解析为
    `['m-1c27fae8e61d']`，`target_identity_unresolved` 为假，`m-1c27fae8e61d` 进入 release。
- 因此第 44 轮无需改动任何实验记录即可关闭，贡献结论归到正确的机制上。
