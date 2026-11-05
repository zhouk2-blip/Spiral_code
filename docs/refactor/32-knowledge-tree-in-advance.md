# 批次 32（K4b）验收记录：advance 和关轮接入知识树

- 基线：`6619af0`（批次 31 之后）。来源：[单轮提速与研究知识树设计](../2026-11-05-round-speed-and-knowledge-tree.md) 第 5.5、5.8a、5.9 节。
- 授权边界：只改代码、测试和文档。没有推进 SPIRAL/SPIRAL2，没有写入任何 run，也没有创建共享知识树。SPIRAL2 没有 `policy/knowledge/settings.json`，所以本批次对它不产生任何行为变化，要等切换（C1）后才生效。

## 改动

1. **advance 派发每节点的 Curate**（`scripts/policy_core/loop.py`）：
   - 在开放轮次中，研究 ticket 一记录完成就返回 `kind: agent, step: knowledge, role: curate, mode: node` 的 work，不占用 slot，与其他 slot 上的 seed 并行进行。
   - 回答到达后执行 `curate_node` 步骤，接受回答并追加 patch。被拒绝时，以同一个 id 带 `rejection` 返回；与其他写入方冲突时，返回的 work 指向一次新的尝试。
   - 本轮的 ticket 全部结束后，如果还有节点没有完成 Curate，就先返回这些 work，等全部完成后才关轮。
2. **Port 新增方法**（`scripts/graph_policy.py` 中的 `AdvancePort`）：
   - `curations(snapshot)`：列出待完成的节点 Curate。已经写好的尝试直接复用；只有在需要新开尝试时才构建 ledger view。
   - `curate(ticket_id)`：在 campaign 锁内调用 `knowledge_campaign.accept`。
3. **关轮**（`close_round_command`）：
   - 知识树模式下不再派发整轮的 Curate；如果还有节点没完成 Curate，就拒绝关轮。
   - 本轮报告由各节点的 findings 拼成（`knowledge_campaign.round_report`）。
   - legacy cluster 的写入（`apply_curate_report`）也跳过。
   - catalog 仍然在关轮时 build 和 publish（增量方式，见批次 31），本轮的 findings 照常进入 catalog 的 handoffs，供 Search Policy 引用。
4. **历史回顾**（`reviews.request_review`）：知识树模式下不再自动触发；人工请求（`manual=True`）仍然可用。plan 中的 `resolve_due` 和关轮后的 review 请求随之不再阻塞。
5. **plan**：知识树模式下，每轮都会把它读到的树序号写入 `knowledge/pins/round-NNNN.json`，同时记在 work plan 的 `knowledge_seq` 字段里。
6. **其他：**
   - `knowledge_campaign.open_attempt`：只读文件就能取得已开的尝试。
   - `.gitignore` 加入 `knowledge/`，共享树单独发布。
   - `program.md` 补充了新的 work 类型和知识树模式下的关轮流程；设计文档新增 5.8a 节，说明 catalog 的去留。

## 验证

- `tests/test_advance_loop.py` 新增 2 项，都用托管 campaign 和真实的 advance、finalize 路径：
  - **一个完整的 Discovery 轮次：**
    - 每个已记录的研究节点各完成一次 Curate，且都在 `round_evidence_closed` 之前被接受。
    - `curate_node` 步骤的执行次数等于节点数，没有写出任何整轮的 Curate 请求。
    - 第一个回答写入了 root 和 insight；第 1 轮钉住的序号为 0，即计划时树还是空的。
    - 回答中的 campaign findings 进入了 catalog 的 handoffs。
  - **被拒绝的回答**：以同一个 id、同一个 response 路径返回，修正之后被接受，记录为 skipped。
- 完整全量测试：660 项全部通过（237 秒）。这次包括 `tests/test_spiral2_replay.py`，没有排除任何测试；运行时去掉了 Slurm 作业环境变量（原因见批次 30）。
