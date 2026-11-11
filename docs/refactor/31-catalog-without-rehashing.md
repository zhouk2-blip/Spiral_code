# 批次 31（K4a）验收记录：catalog 不再重复读取来源文件

- 基线：`b16854d`（批次 30 之后）。来源：用户在 2026-11-05 的决定（选项 1）：catalog 保留为 campaign 内部的证据索引，research state 的 goal 完成判定、ticket 入库、ablation 去重和 findings 引用都还依赖它的条目；但不再读取来源文件的内容来算哈希。Curate 不再给它做分类（分类改由知识树承担，见批次 32）。
- 授权边界：只改代码、测试和文档。没有推进 SPIRAL/SPIRAL2，没有写入任何 run。SPIRAL2 只做了只读 build。

## 问题

每轮的 catalog build 都对 manifest 中的每个来源文件算一遍 sha256，publish 时又全部再算一遍。SPIRAL2 第 78 轮约 16,670 个文件、488 GB，build 用了 28.5 分钟，publish 用了 22.7 分钟。而第 79 轮相对上一版只新增了 414 个文件、修改了 1 个。

## 改动（`scripts/policy_core/catalog.py`）

1. **`source_digest(path, previous, since_ns)`：**
   - 上一版 release 扫描来源之后没有修改过的文件（判据是 mtime 早于扫描起点），直接沿用上一版记录的摘要，不读文件。
   - 修改过的文件保持原来的摘要类型：原来按内容记录的仍按内容比对；原来用 stat 指纹的仍用 stat 指纹。这样迁移前后的摘要不会只因类型变化而让节点解释变成 stale。
   - 新文件：不超过 1 MB 的按内容算 sha256，内容相同的重写不算变化；更大的文件（日志、scratch 审计）用 `stat:<size>:<mtime_ns>` 指纹，不读内容。
   - 只看 mtime，不看 ctime：chmod 这类只改元数据的操作不算修改，不会误判为变化。
2. **扫描起点：**
   - 每次 build 记录开始扫描的时间，stage 时写进 `COMPLETE.json` 的 `sources_scanned_at_ns` 字段。release 内容本身不变，所以版本 id 仍然稳定。
   - 下一次 build 从 `scanned_since(version)` 起判断，即扫描起点减去 10 分钟的时钟余量（共享文件系统上的跨主机时钟偏差）。
   - 旧 release 没有这个字段，就用 `built_at` 减去余量。旧 release 在 publish 时已经读过并验证了所有来源，所以 `built_at` 之前没有修改过的文件，其内容就是当时验证过的内容。
3. **publish：** 每个来源仍检查是否存在，但只有在本版扫描之后修改过的文件才重新比对摘要。其余文件不再读取。
4. **不变的部分：** ledger 文件（snapshot、nodes、replicas、curate）在 build 前后仍按内容比对，用来发现 build 期间的并发写入。requirements.lock 仍按内容算哈希，因为它同时作为 replica 的 `environment_lock_hash`。Curate 提交的 `source_hashes` 校验和关轮修复路径不变。

## 验证

- `tests/test_research_catalog.py` 新增 4 项：
  - 未修改的来源沿用原摘要：build 只读取 ledger 文件，manifest 不变；publish 读取 0 个文件。
  - build 之后修改过的来源会阻止 publish。
  - 摘要类型保持连续：新的大文件不读内容；按内容记录过的文件改动后仍按内容比对；stat 指纹会随修改变化。
  - 旧 release 用 `built_at` 减余量作为起点。
- SPIRAL2 只读 build（未 stage、未 publish，不写任何文件）：
  - 耗时 118 秒，原来 build 一项就要 28.5 分钟。
  - 读取内容的文件 4012 个、0.85 GB，主要是 ledger 的前后比对，以及新增的小文件。
  - 16,670 个旧路径中有 16,669 个沿用原摘要；新增 376 个路径，其中 126 个是 stat 指纹。
  - 条目数从 337 增至 340，没有任何节点解释新变成 stale。
- 全量测试（排除 `tests/test_spiral2_replay.py`，并去掉 Slurm 作业环境变量）：653 项全部通过（175 秒）。`tests/test_spiral2_replay.py` 单独运行，5 项全部通过，用时 75 秒；它在真实 SPIRAL2 上按 review 执行完整 build，以前要 25 分钟以上。从本批次起，全量测试不再需要排除它。
