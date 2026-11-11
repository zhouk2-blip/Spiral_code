# 批次 38（I1c）验收记录：精简 implement 和 Search Policy 的请求

- 基线：`d80dd89`（批次 37 之后）。来源：[单轮提速与研究知识树设计](../2026-11-05-round-speed-and-knowledge-tree.md) 第 4.5 节。r0079-01 的 plan brief 有 3.2 MB，Search Policy 请求有 4.7 MB。
- 授权边界：只改代码、测试和文档。没有推进 SPIRAL/SPIRAL2。两项精简都受开关控制，默认关闭。SPIRAL2 的测量全部是只读重建，没有写入请求。

## 改动（`scripts/policy_core/contexts.py`）

1. **single-phase 的 implement brief**（随 `single_phase_implement` 开启）：
   - 关联节点、findings 和 catalog 证据的上限从 24 降到 8。
   - Parent、`follow_up_of` 和 Anchor 给完整摘要；其他节点用 `focused_node`，只包含结果、宏观分数、机制摘要和发现，并注明完整记录在索引里。
   - research state 中只有本 ticket 的 goal 和 approach 给全文；其他 goal 只给一行摘要；其他 goal 下的 approach 不放进来；实验只保留状态行。
   - findings 用 `focused_finding`：每条最多 3 个条件、8 个来源节点。原来单条 finding 的 conditions 可达 22 KB。
   - 不带 catalog 的 coverage 统计；`pending_intents` 为空（批次 37）。
2. **Search Policy 请求**（新开关 `compact_planning_context`，默认关闭）：
   - 实验只保留状态行，原来每个实验都附带完整的 ticket 副本。
   - findings 用 `focused_finding`。
   - 只有 Anchor 和本 window 的节点给完整摘要，其他节点用 `focused_node`。
   - 进行中的 goal 和 approach 仍给全文，保留规划所需的广度。
3. 所有被省略的内容都可以通过 `evidence_index` 中的路径模板读取。

## 验证

- **SPIRAL2 只读重建**：从已保存的请求出发，按真实 ledger view 重新压缩，不写入任何文件。

  | 请求 | 当前 | 精简后 |
  |---|---:|---:|
  | r0079-01 的 improve 上下文 | 2698 KB | 312 KB（整份 brief 约 373 KB，原来 3.2 MB） |
  | 下一轮的 Search Policy 上下文 | 4082 KB | 1368 KB |

  - improve：research state 从 1345 KB 降到 75 KB，evidence_view 从 811 KB 降到 42 KB，handoff 从 252 KB 降到 12 KB。剩下最大的是 Parent 的 intent（44 KB，保留）和 catalog（约 70 KB）。设计文档中“200 KB 以内”的目标没有完全达到。
  - Search Policy：research state 从 1834 KB 降到 695 KB，evidence_view 从 1538 KB 降到 188 KB，handoff 从 260 KB 降到 36 KB。“1 MB 以内”的目标也没有完全达到，剩下的主要是进行中的 goal 和 approach 全文，以及 catalog 导航。
- `tests/test_advance_loop.py` 中的 single-phase 测试改用托管 campaign（有 catalog 和 research state），并同时打开两个开关。
  - implement brief：`pending_intents` 为空；除 Parent 和 Anchor 外，节点都是精简摘要；findings 不超过 8 条。
  - 所有 Search Policy 请求中的实验都只有状态行字段。
- 完整全量测试（含 `tests/test_spiral2_replay.py`，去掉 Slurm 作业环境变量）：678 项全部通过（278 秒）。
