# 讨论与材料索引

本索引按研究决定合并了工作区内的讨论与重复的会话分支。相邻仓库和 PDF 的链接适用于两个工作目录与论文提纲并排存放的布局。旧快照的统计沿用原材料的轮次与口径。

| 阶段或问题 | 可回查的项目会话、材料 | 留下的决定或待验证问题 |
| --- | --- | --- |
| 早期协议与证据 | [原始设计与词汇](../design/)、[逐项重构记录 01–38](../refactor/)、[研究设计](../research-design.md)、[交接审查](../audits/2026-09-22-research-agent-handoff.md)；会话《修复机制集群与上下文》《Research in depth》 | 分开执行成功、机制激活与性能；保留反例、适用条件与归因。跨阶段命名以后来的阶段协议为准。 |
| 实现自由与继承 | [候选包设计](../2026-10-02-research-freedom-and-candidate-bundles.md)、[外部集成审查](../2026-10-04-external-integration-audit.md)、[继承与打包](../candidate-bundles.md)；会话《调整 improve 的外部模型权限》 | 继承实际 Parent 的代码、依赖与资产。早期 Depth 支持联合替换方法，本次决定将每个 Improve Child 收紧为一次机制实验。Finetune 同时遵守选定 Layer 的范围。 |
| 选谁继续、何时换 Anchor | 会话《LOOP》《Agent执行闭环》《梳理论文立足点与研究方向》；[窗口规范](../exploration-windows.md)、[11 月 4 日提纲](../../../SPIRAL%20Paper%20Outline.pdf)、[选择机制核对](../../../SPIRAL_expeiment/docs/agent-search-selection-evidence-2026-11-10.md) | 比较候选生成、选择与持续深化。分别追踪正式 Anchor、实际 Parent 和全局最佳。门槛消融与替换选择者回答不同问题。 |
| 研究记忆的演化 | 会话《TREE》《代码实施》《查找项目评估方式》；[知识树历史方案](../knowledge-tree.md)、[11 月 5 日方案与决策记录](../2026-11-05-round-speed-and-knowledge-tree.md)、[当前假设树](../hypothesis-tree.md) | 从机制归类转向有出处的条件性主张、交叉引用与祖先综合。知识展示、跨 campaign 迁移和本次实验的事前登记各有边界。 |
| 什么才算方法改进 | 会话《Design Bayesian optimization research…》《design new campaign route》《discovery》；[论文定位和历史例子](../../../SPIRAL_expeiment/docs/paper-positioning-related-work-2026-11-03.md) | GA 前瞻和 LOL-BO 迭代用于解释“改变哪个决定”。Idea 可以提出多个机制构成的完整架构。Improve 用每个 Child 检验一个有科学意义的机制。一次正式实验固定一份 Candidate，后续想法经下一次计划进入实验。 |
| 角色边界与最新决定 | 会话《切换到 hypothesis_structure 分支》及本次确认；提交 `2f49dbd`、`846764a`、`03e745e`、`58426d0`；[角色原稿](../../.claude/agents/)、[调度程序](../../src/tool/program.md)、[分支流程图](../design/campaign-flow.html) | 研究者定问题，Orchestrator 派工，科研角色做科学判断。保留固定版本的后台请求。取消独立 Research Strategy。每个方向可组合多篇论文，Draft 直接实现完整设计并形成 root。可运行的论文原方法作为 root 的可选附加评估，root 按绝对分晋级。 |
| 验证与运行成本 | [单轮耗时审计](../analysis.md)、[研究运维](../research-operations.md)、[多轮合成重放](../../tests/test_hypothesis_campaign.py)、[历史迁移](../../tests/test_hypothesis_adoption.py)、[实现与封存](../../tests/test_implementation_record.py) | 区分历史实测、可重复的协议测试和未来的实证研究。比较吞吐时统一使用“计划到下一次计划”的口径。 |
