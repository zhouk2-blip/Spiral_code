# 批次 22 验收记录：留出任务评估、取消 Research Brief 与 must_preserve、方法诊断指导、Anchor 选择看机制潜力

- 基线：`7352d74`（批次 21）。
- 来源：用户的四条要求。
  1. 每选出一个新 Anchor，先用所有 slot 在额外的 benchmark（Osimertinib MPO、Amlodipine MPO）上跑 8 个 seed，然后再开下一轮。结果只用来追踪泛化。
  2. 去掉 Research Brief 和 must_preserve，人只通过 Round Injection 介入。
  3. Analyze、Curate、Search Policy 增加方法诊断的指导，不新增必填字段、schema 校验或配额。
  4. 不再追加额外 seed（原计划的批次 22 已取消）。
  5. Anchor Selector 加入"机制潜力"，分数容忍度从 0.03 放宽到 0.05。
- 授权边界：
  - SPIRAL2 上只用两种方式验证：`status`，以及在已关闭的第 41 轮上调用一次 `advance`，它只返回留出评估的工作项，snapshot 不变。
  - 留出评估跑在 GPU 上，用的是 Osimertinib/Amlodipine 的 oracle，不占用 campaign 的预算。
  - 没有规划第 42 轮。

## 1. 留出任务评估

### 套件定义
- `heldout_tasks.json`：套件名为 "Held-out generalization"，任务依次是 `osimetrinib_mpo`、`amlodipine_mpo`。poli 的任务名就是 osimetrinib。
- `evaluation_contract.py`：
  - 新增 `HELDOUT_OBJECTIVES` 和 `suite_objectives()`，按套件校验任务顺序；
  - 其他套件仍然按 benchmark 的五个任务校验。
- `evaluate.py`：`load_config`、任务执行和打印都改为按套件取任务列表。

### 单个 seed 的评估：`scripts/heldout_eval.sh RUN_TAG NODE SEED`
- 环境：从节点归档的 `requirements.lock` 和 wheelhouse 建一个节点级 venv，用 flock 保证只建一次。
- 参数：预算、超时和资源取自 research_in_depth 冻结下来的设置；oracle 反馈批量固定为 10。
- 输出：写到 `runs/RUN_TAG/heldout/NODE/seed-S/`。
- 并发：每个 seed 持有一把锁，同一个 seed 不会同时跑两份。
- 异常退出：如果被杀时还没写 summary，就补写一条失败的 summary。

### 结果记录：`scripts/policy_core/heldout.py`
- 按任务分别记录分数。
- 失败的 seed 也算结果，不重跑；它已经完成的任务分数照样计入。
- 成功的 seed 如果缺少后来加进套件的任务，会重跑。
- `scripts/heldout_report.py` 按 Anchor 打印每个任务的均值、标准差和 n，以及跨任务的均值。

### 接入 `advance`（`loop._heldout_step`）
- 触发条件：轮次已关闭、处于 Research in Depth、profile epoch 已 baseline、Anchor 有归档的 `optimize.py`、仓库里有 `heldout_tasks.json`。这五条都满足时，`advance` 先返回留出评估工作项（`kind: slot`、`step: heldout`），每个 slot 一个 seed。
- 正在跑的 seed 以 `waiting` 形式返回，它占用的 slot 不会再分配给别的 seed。
- 8 个 seed 都有结果后才开始规划下一轮。
- 隔离：
  - 没有任何 agent 上下文读取这些结果；
  - Anchor 选择不使用它们；
  - Candidate 的 guard 和策略检查会拒绝出现留出任务名和 `heldout_tasks.json` 的代码。

### 文档
- `program.md` 新增 "Held-out evaluation" 一节和 `step: heldout` 的工作项说明。
- `contract.md` 和 `README.md` 各加一段说明。

## 2. 去掉 Research Brief 与 must_preserve
- Schema：
  - `human_action` 枚举删去 `revise_research_brief`；
  - 删去 `research_brief` 和 `must_preserve` 两个属性。
- `campaign.py`：
  - `research_direction()` 只保留 `selected_lineage`；
  - 删除 `_human_revise_brief` 及其规范化函数。
- `graph_policy.py`：Search Policy 和 Anchor Selector 的上下文、以及 status 的 `human_guidance`，都不再含这两项。
- 文档和 prompt：统一说明人只通过 Round Injection 介入，Agent 可以给出理由拒绝。
- SPIRAL2 的影响：
  - 历史事件里的 `human_revise_research_brief` 只是日志，不会被回放；
  - snapshot 里残留的空值键不影响读取。

## 3. 方法诊断指导（只改 prompt）
- **Analyze**：新增 "Method diagnosis" 一节。
  - 结合搜索轨迹和 molecular 报告，找出限制当前方法的搜索行为，比如持续局部精修、骨架坍缩、代理模型排序不准。
  - 诊断要附上实测证据，并指出可能解决问题的方法类型；证据不足时要明确说明。
  - 诊断写进 `finding_summary.insights`。
- **Curate**：跨节点汇总这些诊断。反复出现且有证据支持的问题，整理成以 "Structural limitation:" 开头的 lesson，和分数升降类的发现分开，保留来源和适用条件。
- **Search Policy**：
  - 出现结构性限制时，优先从文献里找针对根因的方法，降低单纯参数和调度变体的优先级；
  - 有合理改进方向的新方法应该有连续几轮开发的机会；
  - 不设配额，也不规定轮数。
- improve.md、research_agents.md、exploration-windows.md 中关于"停止被驳倒的机制"的措辞已对齐。Codex 投影已同步。

## 4. Anchor 选择：机制潜力和 0.05 容忍度
- `campaign.DEPTH_SCORE_TOLERANCE` 从 0.03 改为 0.05。人工 `select_anchor` 的检查用的是同一个常量。已经冻结的 shortlist 保留各自记录的 `score_tolerance`，不受影响。
- `.claude/agents/anchor_selector.md` 的 "What to weigh" 新增 **Mechanism potential** 一项：
  - 一个新机制如果按预测激活了，按预期改变了搜索行为或生成的分子，或者针对的是 Curate 反复记录的 "Structural limitation:"，它可以比参数或调度变体带来的小幅分数优势更有价值。
  - 选一个分数较低的候选时，实测事实写进 `observed_facts`，预期的开发收益写进 `unverified_hypotheses`，放弃的分数写进 `score_tradeoff`，验证潜力的实验写进 `follow_up_test`。
  - 只是"结构上说得通"不够。
  - 没有新增字段。
- contract.md、research_agents.md、exploration-windows.md 中相同的段落一并更新：
  - 容忍度改为 0.05，边界例子改为 0.550 通过、0.549 排除；
  - 补上一句"机制潜力需有实测证据支持"。
- 顺带修正两处残留：
  - selector prompt 里的 "Next-scope compatibility" 还在引用已删除的 Research Brief，改为 Depth 阶段的研究目标和路线；
  - exploration-windows.md 里还写着批次 20 已取消的 "confirmed mechanism" 门槛。
- SPIRAL2 只读对比（窗口 2，Anchor 均值 0.5965）：
  - 下限从 0.5665 降到 0.5465，候选从 12 个增加到 13 个；
  - 新进来的是 `n-0a7915ec6f8d`（walk-length credit，0.5635）；
  - 另有 2 个节点因为配对任务回退被排除，与容忍度无关。

## 5. 第 42 轮 Round Injection
- 用户同意了草稿，以 zhou2577 的名义执行了 `round_injection`，编号 `inj-0042`。
- 内容：Mol GA 持续在少数继承骨架上做单原子精修；这一轮应从文献里找能从根本上改变这一点的方法（代理或排序模型、proposal 算子），而不是现有组件的参数或调度变体；新方法不要因为第一次结果就放弃。
- Search Policy 必须记录采用或不采用的理由。这条 Injection 只对第 42 轮有效。

## 验证
- 新增测试：
  - `tests/test_heldout.py`：
    - 套件配置合法，且与 benchmark 不重叠；任务顺序错了会被拒绝；
    - 失败、部分完成、套件扩充后需要重跑这几种情况；
    - 锁的判定。
  - `test_advance_depth` 新增两项：
    - 有留出套件时，Discovery 阶段不会触发；Depth 阶段在规划前，每个 slot 一个 seed；
    - 正在跑的 seed 以 `waiting` 返回，占用的 slot 不会再分配给别的 seed；
    - 失败的 seed 不重跑，它已完成的任务分数照样计入；
    - 测试里实际换了一次 Anchor，两个 Anchor 各跑 8 个 seed，每个只跑一次；
    - 所有 agent 请求里都不含留出评估的结果；
    - 没有套件时直接规划下一轮。
  - guard 和 Candidate 策略测试覆盖了两个留出任务名和 `heldout_tasks.json`。
  - 容忍度边界测试改为 0.550 通过、0.549 排除。
- 全量测试 573 项通过，`sync_codex_agents.py --check` 和 `git diff --check` 都干净。
- SPIRAL2 实测：
  - 在已关闭的第 41 轮调用 `advance`，返回 4 个 `heldout` 工作项，`performed` 为空，snapshot 不变；
  - 按返回的工作项分两批跑完 8 个 seed，第 42 轮没有被规划；
  - 只有 Osimertinib 时的旧结果保留在 `runs/SPIRAL2/heldout-osimertinib-only/`。同一个 seed 重跑，Osimertinib 分数完全一致（已对比 seed 0、1、2、3、6），说明按 seed 可复现。
- 当前 Anchor `n-1744a1494180`（从第 25 轮起任 Anchor）的留出结果，每个任务 8 个 seed：

  | 任务 | 均值 ± 标准差 |
  | --- | --- |
  | osimetrinib_mpo | 0.8044 ± 0.0162 |
  | amlodipine_mpo | 0.5905 ± 0.0250 |
  | 两个任务的平均 | 0.6975 ± 0.0147 |

  每个 seed 用时：Osimertinib 约 70 秒，Amlodipine 约 30 秒。
