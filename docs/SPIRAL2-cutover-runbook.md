# SPIRAL2 切换操作手册：单轮提速与研究知识树

> 历史记录。共享知识树和迁移命令已退役。当前 campaign 使用[独立假设树](hypothesis-tree.md)。

本手册把 [单轮提速与研究知识树设计](2026-11-05-round-speed-and-knowledge-tree.md) 落到正在运行的 SPIRAL2 上。由操作者执行；开发过程中没有改动 `runs/SPIRAL2`。

## 0. 部署后立即生效的部分（不需要开关）

拉取 `agent/root`（至少到 `ce9c321`）后，下面这些在下一次相应步骤时就会生效，在一轮中途部署也是安全的：

| 改动 | 何时生效 |
|---|---|
| smoke 每个 Objective 只跑一个 batch（批次 27） | 下一次 smoke |
| 新组合不再接受 `parameter_adjustment`，prompt 禁止局部调参（批次 28） | 下一次组合入库 |
| catalog 不再重读未修改的来源（批次 31） | 下一次关轮 build/publish |
| setup 后台安装环境，agent 先开始（批次 36） | 下一次 slot setup |

其余部分都需要在**已结算的轮次边界**上逐项打开（第 2–5 步）。

## 1. 选好边界

1. 让当前轮次按旧流程关轮，也就是出现 `round_evidence_closed` 之后。
2. advance 接着会为下一轮发出 Search Policy 请求。**此时暂停 orchestrator**，不要回答这个请求。
3. 确认状态：

   ```bash
   python3 src/protocol/graph_policy.py status --run-tag SPIRAL2
   ```

   要求：没有 `pending_transactions`，没有 `pending_bindings`，没有已预留的 slot，所有 ticket 都已结束。
4. 如果 `runs/SPIRAL2/policy/catalog/reviews/PENDING.json` 中还有未完成的历史回顾，记下来；接入知识树之后，自动触发的历史回顾不再进行。

## 2. 接入知识树并迁移 catalog

1. 写场景描述（例如 `scenario.json`，只写这几个字段；预算、资源和评分由代码自动填写）：

   ```json
   {
     "scenario_id": "mol-denovo-300",
     "domain": "molecular_optimization",
     "summary": "从固定的初始分子出发生成新分子（SMILES）；黑盒标量目标，求最大；每个目标独立冷启动，优化器不知道目标是什么",
     "objective": {"type": "black_box_scalar", "direction": "maximize", "task_identity_visible": false},
     "prior_data": {"unlabeled_corpus": "GuacaMol v1 train SMILES", "external_models": "Research in Depth 阶段允许"}
   }
   ```

2. 接入。这一步登记场景并写入 `runs/SPIRAL2/policy/knowledge/settings.json`：

   ```bash
   python3 src/protocol/knowledge_tree.py enable --run-tag SPIRAL2 --tree knowledge/molecular-optimization --scenario scenario.json
   ```

3. 生成迁移请求，每个在用的 family 一个，共 12 个：

   ```bash
   python3 src/protocol/knowledge_tree.py migrate-prepare --run-tag SPIRAL2 --scenario-id mol-denovo-300 --out migration/SPIRAL2
   ```

4. 对每个 `migration/SPIRAL2/requests/<family>.json`，用迁移模式运行 Curate（见 `src/tool/roles/curate.md` 的 “Migration mode” 一节），把回答写到 `migration/SPIRAL2/responses/<family>.json`。这 12 个请求互相独立，可以并行运行。
5. 生成筛选报告，**由人审核**：

   ```bash
   python3 src/protocol/knowledge_tree.py migrate-report --out migration/SPIRAL2
   ```

   逐项查看 `migration/SPIRAL2/screening.md` 中被剔除的 mechanism 及理由：调参、硬编码和元素 filter 应被剔除，算法和结构层面的改动应被保留。不同意的地方，修改对应的回答后重新生成报告。
6. 写入知识树，并生成 run 内部的别名表：

   ```bash
   python3 src/protocol/knowledge_tree.py migrate-apply --run-tag SPIRAL2 --out migration/SPIRAL2 --tree knowledge/molecular-optimization
   python3 src/protocol/knowledge_tree.py outline --tree knowledge/molecular-optimization
   ```

## 3. 打开其余开关

写入 `runs/SPIRAL2/policy/catalog/settings.json`（如果文件已存在，合并进去）：

```json
{"anonymize_objectives": true, "single_phase_implement": true, "compact_planning_context": true}
```

| 开关 | 作用 |
|---|---|
| `anonymize_objectives` | 设计类角色看到的是 `objective-A…E` 和匿名视图（批次 35） |
| `single_phase_implement` | 新的 RiD improve/ablation 一次完成 plan 和 apply，brief 精简（批次 37、38） |
| `compact_planning_context` | Search Policy 请求精简（批次 38） |

第 1 步里写出的那个 Search Policy 请求是旧上下文。打开开关后，advance 会写出一个新请求，旧请求不再使用，不要回答它。

## 4. 恢复运行

恢复 orchestrator，继续调用 `python3 src/protocol/graph_policy.py advance --run-tag SPIRAL2`。orchestrator 需要处理一类新的 work：`kind: agent, step: knowledge, role: curate, mode: node`，也就是每个节点评估结束后的 Curate（见 `program.md`）。

## 5. 第一轮要检查的内容

| 检查项 | 预期 |
|---|---|
| `.slots/slot-N.env.log` 和 `.slots/slot-N.env` | 每一步都有时间戳，标记最终为 `ready`；记录下安装各步骤的耗时 |
| 从预留 slot 到 implement 请求发出 | 一分钟以内，不再等 setup |
| implement 请求的大小 | 约 0.3–0.4 MB；同一个 ticket 只有一个 `-implement-` 请求，不会因其他 slot 的绑定而重新生成 |
| smoke | 1–3 分钟，调用次数为 5 × (10 + batch) |
| 设计类角色的请求 | `grep -E 'zaleplon_mpo\|deco_hop\|drd2_docking\|median_2\|sitagliptin_mpo'` 无匹配 |
| 每节点 Curate | 每个研究节点记录后发出一次；`runs/SPIRAL2/policy/knowledge/curate/<ticket>.json` 为 `accepted` |
| 关轮 | 不再出现整轮的 Curate 请求；catalog 的 build/publish 在几分钟内完成 |
| Search Policy 请求 | 约 1.4 MB，包含 `context.knowledge` 的大纲和 `tried_here` |
| 一轮总时长 | 记录“计划下发 → 下一轮计划下发”，与 analysis.md 中的 4 小时 40 分比较 |

## 6. 回退

- 删除 `runs/SPIRAL2/policy/knowledge/settings.json`，就回到整轮 Curate 和历史回顾的流程。知识树本身保留不动。
- 把 `catalog/settings.json` 中的三个开关设为 `false`，就恢复两阶段 plan/apply、真名和完整请求。已经标记为 `single_phase` 的 ticket 仍按 implement 完成。
- 第 0 步中的改动没有开关；需要的话，用 `git revert` 回退对应提交。
