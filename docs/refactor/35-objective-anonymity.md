# 批次 35（T1）验收记录：设计类角色看不到 Objective 的名字

- 基线：`85678be`（批次 34 之后）。来源：[单轮提速与研究知识树设计](../2026-11-05-round-speed-and-knowledge-tree.md) 第 6 节；用户原话：“agent 在做设计脚本的时候不能知道 task，这个优化脚本是根据初始点用来生成好的 molecule，它不能 overfit”。
- 授权边界：只改代码、测试、提示词和文档。没有推进 SPIRAL/SPIRAL2，没有在 SPIRAL2 中生成视图。开关默认关闭，所以对 SPIRAL2 没有行为变化。

## 改动

1. **`scripts/policy_core/anonymity.py`**
   - `labels`：按 benchmark 顺序把搜索任务标为 `objective-A…`，held-out 任务统一标为 “a held-out objective”。
   - `anonymize`：替换 key 和文本中的名字。不区分大小写；字母和数字算作词的边界，所以 `audit-seed-0-deco_hop.json` 会被替换，`xdeco_hop` 不会。
   - `present`：请求中凡是本 run 下 `nodes/<node>/…` 的路径（绝对或 run 相对）都改为 `policy/views/<node>/…`，并生成对应的视图：目录整体镜像（跳过 `.git`、`.venv`、`wheelhouse`、`__pycache__`）；1 MB 以内的文本复制并替换名字；其他文件用硬链接。本 run 之外的路径不改写。重复调用结果不变。
   - `same`：两边都经过同一套标签后再比较。
2. **接入：**研究设置新增 `anonymize_objectives`，默认关闭。打开后：
   - idea、draft、improve、debug 的 brief：`ticket`、`focus` 和 `context` 三部分都换成匿名形式（`_write_brief`）。
   - Search Policy 的请求上下文（plan）匿名，它的校验也用这份匿名上下文。
   - Analyze、Molecular、Curate 和 Anchor Selector 不变。
3. **比较改为不受标签影响：**
   - improve 照抄的 continuation（`agents._check_intent`）。
   - 冻结的 ticket 字段（`_catalog_intent`），比较一致时保存原值。
   - Search Policy 重新提交的 goal（`ResearchStore.update(labels=…)`）：只是改写成标签形式时，不算 criteria 修订，并保留原文；真正的改动仍然需要理由。
4. **提示词与合约：**
   - `ticket_roles.md`（draft、improve、debug 都会读）、`search_policy.md` 和 `idea.md` 新增 “Objective anonymity” 一节：读取和引用视图；不打开 benchmark 定义、evaluator 和原始节点目录；不去推测标签对应哪个 Objective；按标签做诊断仍然可以。
   - `research_agents.md` 新增共享规则第 4 条，引用示例改为 `<objective>`。
   - `contract.md` 不再列出任务名，改为“按 `benchmark_tasks.json` 的顺序”，并说明设计类角色看到的是 `objective-A` 到 `objective-E`；评估输出格式的示例也不再写出名字。
   - Codex 版本已重新生成。
5. **局限（写在设计文档和模块说明中）：**这不是沙箱。agent 仍有 shell 读权限，worktree 里也有 `benchmark_tasks.json`；防护靠请求、视图和合约规定。

## 验证

- `tests/test_anonymity.py`，5 项：
  - 标签顺序，held-out 统一标签。
  - key 和文本按词边界替换。
  - 经标签比较时，照抄的副本与原值一致，换成别的标签则不一致。
  - 视图：路径改写（绝对、相对、ledger 不改、本 run 之外不改写）；文本副本替换了名字；二进制和大文件是同一个 inode；视图里没有任何文件名含有任务名；重复调用结果不变。
  - 开关默认关闭。
- `tests/test_agent_contracts.py` 新增 1 项：经标签照抄的 continuation 通过；换成别的 Objective 的标签被拒。
- `tests/test_research_process.py` 新增 1 项：goal 只是改写成标签形式时保留原文，revision 不增加；真正的改动仍然要求写理由。
- `tests/test_advance_loop.py` 新增 1 项：打开开关后，用托管 campaign 跑完整的第 1 轮。所有设计类角色的 brief 中任务名出现 0 次；Analyze 的 brief 仍然用真名；这一轮照常关闭。
- SPIRAL2 只读检查（只在内存中替换，不生成视图）：r0079-01 的 plan brief（3.2 MB）中有 799 处任务名，替换后为 0，耗时 0.46 秒；其中有 132 个节点产物路径会改成视图路径。
- 完整全量测试（含 `tests/test_spiral2_replay.py`，去掉 Slurm 作业环境变量）：676 项全部通过（239 秒）。
