# 批次 17 验收记录：复查连续处理、被拒退回与公式变化不算新证据

- 基线：`49f3d8b`（批次 16）。起因是 2026-10-13 在 SPIRAL2 上测试新架构时发现的三个问题：第 38 轮的计划被 172 个过期节点的历史复查挡住，整个 GPU 作业都花在了复查上。
- 授权边界：没有启动实验，没有调用 oracle，没有推进 SPIRAL/SPIRAL2。对 SPIRAL2 只做了只读构建（seq 仍为 821，PENDING 仍为空，runs/ 下没有新写入的文件）。

## 1. plan 先做完所有到期的复查（a）

- 问题：每份复查最多 24 个节点。原来 plan 每次只处理一份复查，处理完就去问 Search Policy。下一次调用时，剩下的复查又到期，复查改变了 catalog，上一份 Search Policy 请求就作废了。SPIRAL2 因此浪费了一次约 35 分钟的 Search Policy。
- 改动：`reviews.resolve_due` 应用已到的复查响应后，立即请求下一份到期的复查，直到没有到期的复查才返回。plan 改为调用它，所以两份复查之间不会再做计划或问 Search Policy。
- 测试：
  - `test_curate_modes`：同一次调用在应用答复后立即发出下一份请求。
  - `test_advance_loop`：两份到期复查之间，advance 不做计划，返回的是下一份复查。

## 2. 被拒的复查退回 Curate（b）

- 问题：复查响应如果在 catalog 构建或准入检查中被拒（例如引用了仓库代码这类不存在或外部的来源），错误不带响应路径，advance 只能报 `blocked`。其他角色被拒时，advance 返回带拒绝原因的 work。
- 改动：
  - `request_review` 在版本核对、准入检查和构建中被拒时，给错误附上 Curate 的请求和响应路径，advance 因此返回同一 id、带 `rejection` 的 work。
  - 构建期间账本变化不是响应的问题，改为单独的 `catalog.LedgerChanged`，不退回给 Curate。
- 测试：
  - 原有的 4 个被拒用例（版本不符、引用未知节点、无来源的覆盖、未经搜索决定的身份准入）都核对了退回路径，并新增一个来源哈希不符的用例。
  - `LedgerChanged` 不退回。
  - advance 层面：被拒的复查以同一 id 退回，修正后 plan 正常进行。

## 3. 公式新增输入不算新证据（c）

- 问题：`65d114b`（2026-10-02）把 Candidate bundle 和 Parent bundle 加进了 `evidence_revision` 的输入。证据文件没有变化，但版本号全变了，SPIRAL2 的 197 个节点中有 172 个被标为过期，需要逐份语义复查。
- 改动：
  - 每个条目新增 `interpretation_inputs`，按输入分项记录解读读过的证据摘要。输入共 7 项：节点记录、搜索 replicas、代码、Parent 记录、Parent replicas、Candidate bundle、Parent bundle。两个 bundle 即使为空也会记录。
  - 过期的判断：已记录的某项输入摘要变了，条目就过期。后来的公式新增的输入如果记录里没有，首次见到时作为已读处理。
  - 没有分项记录的旧条目：解读版本等于当前完整版本，或等于 2026-10-02 前公式（`LEGACY_INPUTS`）在当前输入上的值时，视为读的就是现在的证据。否则仍按原规则保持过期，直到复查。
- `evidence_revision` 的公式不变，复查完成记录中的指纹仍然有效。
- 测试：`test_research_catalog` 新增一项，覆盖以下情况：
  - 旧公式条目在 bundle 纳入后不过期；
  - 已被标为过期的条目（SPIRAL2 的状态）被清除；
  - 旧公式覆盖的输入真的变了，条目仍过期；
  - 有分项记录后，bundle 文件变化或首次出现都算新证据；
  - 后来公式新增的输入在首次见到时作为已读。

## 4. 验证

- 全量 558 项通过（`.evaluator-venv`，`SPIRAL_SITE_PUBLISH=0`）：批次 16 的 555 项，加本批新增的 3 项（另有 2 项原有测试补充了断言）。
- 变异检查 7 项全部被测试发现：
  - plan 只处理一份复查；
  - `resolve_due` 只请求一次；
  - 拒绝时不附路径；
  - 账本变化也退回 Curate；
  - 不做旧公式比较；
  - 新增输入算作变化；
  - bundle 不记录空值。
- SPIRAL2 只读构建（新规则，不写入）：
  - 当前 CURRENT（`v-da49f87a…`）有 25 个过期条目，重建后为 0。
  - 以复查前的版本 `v-37c62abd…` 为上一版重建，172 个过期条目全部清除，没有一个是真实的证据变化，与 8 份复查的结论一致。
  - 在已存的 49 个 catalog 版本中，197 个节点的 Candidate bundle 记录从未变化过。

## 5. 结果与限制

- SPIRAL2 的 CURRENT 仍记录着 25 个过期标记，新规则在下一次构建 catalog 时才生效。在那之前，下一次 plan 仍会先请求一份复查（24 个节点），这份复查生效时的构建会清除其余条目。要省掉这一份复查，可以在安全边界执行一次 `research_catalog.py build` 和 `publish`。这会写入 SPIRAL2 的 catalog，但不改变 seq，需要另行授权。
- 公式新增输入不再算证据变化，但改变某项已有输入的计算方式仍会被当作变化。
- 旧条目的回溯判断假设 Candidate 目录归档后不再改变。SPIRAL2 中已验证。
