# SPIRAL2 机制证据与持续研究改造验收

维护日期：2026-09-22。基于代码 HEAD `0d091a16070d19c45d5b7e1a22d3077df046531e` 的工作区改动，未提交或改写 Git 历史。

本次恢复核查确认：上次会话已留下实际实现和完整目录，并非只有建议。本次接续补齐了原测试未覆盖的恢复、轮次版本冻结、学习去重和组合归因路径；[恢复后全量回归](../runs/SPIRAL2/policy/catalog/validation/resume-regression.json)为 **289 项通过，零失败、零跳过**，包括原先未完成的 legacy isolation 扫描测试。下文旧验证数字保留其历史口径，最终验收以本次恢复验证为准。

本次新增验证包括：目录 CURRENT 已发布而 review 完成标记尚未写入时恢复原请求；关轮提交前或目录吸收前中断后恢复；下一次 plan 先补完上一轮记账再绑定新 ticket；重复 Curate 不覆盖后续语义 review；Curate/Anchor 输入继续使用轮次固定目录；已完成 ticket 尚未关轮时拒绝发布；同一批旧来源换说法或重新组合不重复计算学习进展；新的 Parent 证据可以计入新认识；未证实执行或只有联合干预结果不能补齐单组件贡献证明。

本次[目录校验和重复重建](../runs/SPIRAL2/policy/catalog/validation/resume-catalog.json)得到原完整版本，当前目录指针不变。重新生成了[9 个历史角色预览及大小组成](../runs/SPIRAL2/policy/catalog/context_previews/RESUME_REPORT.json)与 Search Policy 代码预览；历史 artifact 缺失数仍为 0。[临时研究轨迹](../runs/SPIRAL2/policy/catalog/validation/resume-temporary-research-trace.json)由本次全量回归重新产生，明确标为合成实验。

实现了与原始 ledger 分离的版本化 catalog、分层证据、持续 Goal/Approach 管理、角色上下文、条件化贡献证据及周期 review。实际发布目录为 [`v-24964df668985ce7564d5081`](../runs/SPIRAL2/policy/catalog/versions/v-24964df668985ce7564d5081/catalog.json)，重复构建得到同一版本。

SPIRAL2 仍为 sequence **477**、round **13**、`stage=development`、`campaign_status=awaiting_human_selection`，未完成 ticket 为 **0**。Development 已到人工选择边界；未进入 Research in Depth，也未选择 lineage。原状态更新时间仍为 `2026-09-21T04:41:52.022751+00:00`。

## 覆盖与统计口径

| 项目 | 实际值与含义 |
| --- | --- |
| Algorithm Nodes / observations | 118 / 118；全部有可追踪入口，包括 16 个 root 和 9 个 buggy 节点 |
| 原 clusters / 原未归类 observations | 57 / 18，原记录未重新分类 |
| observation 当时 candidate / 最新 node candidate | 23 / 30；补充 replica 后可不同 |
| 实际 Anchor 变化 | 11 次；另有 4 次 Discovery 初始 Anchor 指派 |
| Child 完整三 seed / 完整 Parent 配对 | 86 / 77；只有配置兼容且成功的匹配 seed 进入配对差值 |
| 新机制条目 / family | 102 / 62；含 57 个保留旧分组含义的 family，数量下降不是验收目标 |
| 具体身份整理 | 45 个节点有显式归属；20 个机制身份已复核，82 个机制条目仍保留待审状态 |
| 节点分层解释 | 16 个完成复核；102 个为待语义复核，不表示这些实验没有执行 |
| 干预方向登记 | root 16、add 18、modify 71、remove 13；方向本身不证明执行或贡献 |
| 真实移除干预 | 13 项：12 项具备完整配对，1 项未完成；原 node.role=ablation 只有 12 项 |
| 已解释的条件化贡献 | 正贡献 10、负贡献 1、未达登记实质效应 1；其余未决。它们不是跨 Parent 的普遍结论 |
| 原始 falsifier / verdict | 当前记录 triggered 38，其中 legacy confirmed 37、candidate 10；原值全部保留 |
| 历史交接 | 77 条问题、2 条可移除机制建议，另加 4 条有来源的边界案例交接；共 83 项 |

最新统计不是历史截面的否定，也不写死为程序规则。`executed_interventions=16` 仅计入已复核执行层支持的干预，不能反推其余实验未执行。新 family、机制身份及历史 cluster 是不同对象。

每个节点带代码 Parent、发布代码入口、评估条件、别名/映射、证据截止点和缺口。旧 cluster 可映射多个机制；相同自然语言名称允许返回多个身份，不按名称相似度合并。历史 signature 保留。原 observation 的 round 和记录时间保留；目录发布时间不会改变实验年龄。

本次 306 个 replica 的实际配置可重建：batch 10、每 task oracle budget 300、5 个任务、task/node/prepare timeout 分别为 3600/22500/3600 秒，同一依赖锁。目录仍逐 replica 保存配置并检查差异；Development 的 profile_epoch 为 null 没有被当作错误。

## 五个边界案例

| 来源节点 | 核对到的结果 | 新解释 |
| --- | --- | --- |
| [n-32ac3137615b](../runs/SPIRAL2/policy/nodes/n-32ac3137615b.json) | 配对分数 +0.036896；20 个交换后代被评估，但胜过 Parent 的后代 452→449/2850，child-best-parent 均值 −0.089170→−0.103903 | 执行/直接行为有支持；预期下游收益有反例；分数上涨不证明该中间路径贡献 |
| [n-c55c3d520a2c](../runs/SPIRAL2/policy/nodes/n-c55c3d520a2c.json) | 904 个有交换机会的菜单中，移除后实际交换为 0；配对分数 +0.021326，三 seed 的 macro 均上升 | 移除执行得到确认；对这个 Parent/组合中的组件有益性是反向证据，不计为组件的正向验证。仍有 task/seed 损失 |
| [n-95c3f5710341](../runs/SPIRAL2/policy/nodes/n-95c3f5710341.json) | 标量组不平衡约 0.7012→≤4.59e−8；435 项向量重构检查失败；450 次实际 backward 检查一致 | 直接行为 mixed；保留 failed numerical check，不机械改写 legacy confirmed。额外审计：[原 audit](../runs/SPIRAL2/policy/responses/r0011-09-improve-L03-analyze.audit.json) |
| [n-fc2c108a5253](../runs/SPIRAL2/policy/nodes/n-fc2c108a5253.json) | Child 有 0/1/2 三 seed，Parent n-4fa9546e559e 只有 seed 0 | 可报告单一配对差值，不能称完整三 seed Parent 对照或完成贡献验证 |
| [n-ae9cc6c2ca09](../runs/SPIRAL2/policy/nodes/n-ae9cc6c2ca09.json) | residual-correlation 移除在 426 个 batch 执行；seed 0 的 deco_hop 在 210/300 时 timeout，仅 seed 1/2 完整 | 执行与完整贡献对照分开；保留未决，不把未完成当反证 |

语义整理依照原 intent、analysis、发布代码及必要审计。C/N 交换跨 L01/L07/L16 共用具体作用原理，但条件和实现变体分别保留；L01 移除收益不能替代 L16 的条件化结果。旧 posterior、inverse、replay 分组中不同原理分别挂到具体身份；没有根据名称或 signature 唯一率自动删除机制。

[源审查文件](https://github.com/zhouk2-blip/SPIRAL_expeiment/blob/experiments/runs/SPIRAL2/research-catalog/review.json)保存显式理由、映射和来源哈希；服务器工作副本在 `catalog_reviews/SPIRAL2.review.json`。目录 manifest 共 850 个来源文件；COMPLETE 标记记录构建时间，CURRENT/发布记录记录切换时间。完整 Parent 对照、贡献成立和当前 Anchor 可复用性是三项独立判断。

## 各角色输入预览

单位为十进制 KB，比较完整原请求文件和完整预览文件的 UTF-8 大小。预览使用**当前 snapshot 与固定 catalog**重放历史任务，保留原 stage_profile；不伪装成当年的原始请求，也不覆盖它。

| 角色及预览 | 原请求 KB | 新预览 KB | 直接材料 |
| --- | ---: | ---: | --- |
| [idea](../runs/SPIRAL2/policy/catalog/context_previews/r0001-15-draft-L16-idea.json) | 1,005.5 | 342.3 | 已绑定方法差异、root 摘要、失败条件及方法索引 |
| [draft](../runs/SPIRAL2/policy/catalog/context_previews/r0001-14-draft-L15-draft.json) | 1,488.2 | 145.4 | 绑定方法、实现要求、原 stage_profile、相关失败记录 |
| [improve](../runs/SPIRAL2/policy/catalog/context_previews/r0013-11-improve-L16-improve.json) | 30,527.9 | 292.3 | Parent 原 intent、目标机制、支持/反例、条件和 ticket 理由 |
| [debug](../runs/SPIRAL2/policy/catalog/context_previews/r0005-00-recovery-L16-debug.json) | 4,811.2 | 83.3 | 失败节点摘要、原 intent、published 日志与必须保持的行为 |
| [blueprint](../runs/SPIRAL2/policy/catalog/context_previews/r0007-03-blueprint-L03-blueprint.json) | 4,983.6 | 79.0 | 结构和 Layer、child cap、wave size、已用/剩余规划预算 |
| [analyze](../runs/SPIRAL2/policy/catalog/context_previews/r0013-10-improve-L03-analyze.json) | 351.6 | 274.6 | 登记主张、双方记录、配对差值、基线类型和分层判断 |
| [molecular](../runs/SPIRAL2/policy/catalog/context_previews/r0013-10-improve-L03-molecular.json) | 353.7 | 298.2 | 当前/Parent 分子摘要、合法按需读取的轨迹入口 |
| [curate](../runs/SPIRAL2/policy/catalog/context_previews/curate-5633c6052320.json) | 32,124.6 | 521.7 | 新增 intent/证据、相关旧记录、分类边界与 handoff |
| [anchor_selector](../runs/SPIRAL2/policy/catalog/context_previews/anchor_selector-35c0f77cb453.json) | 362.9 | 153.9 | 候选比较、条件和归因限制、研究范围 |
| [search_policy](../runs/SPIRAL2/policy/catalog/context_previews/search_policy.code-preview.json) | 无实际请求 | 21.0 | 仅代码预览：未选 lineage，目标状态为空；列出证据缺口 |

9 个有真实历史请求的角色，其预览 artifact 路径缺失数均为 0。已失效 slot 路径优先恢复到正式 published 副本。Search Policy 尚无真实历史请求；另有明确标为合成数据的临时 campaign 研究轨迹，证明持续目标、已试路线、进展和条件缺口进入下一次输入。

[大小与组成明细](../runs/SPIRAL2/policy/catalog/context_previews/REPORT.json)同时列出原请求、预览及各字段字节。主要减少 nodes/observations/Parent/Anchor/Blueprint history 的重复全文，以及单条记录内反复追加的审计长文。Parent 原 intent、当前登记 intent、关键比较和相关反例仍直接提供；全文、日志、轨迹通过合法证据索引按需读取。无关历史增加只扩充索引，不复制完整审计。

并行绑定中的 intent 可见；siblings 只表示同 Parent 的其他节点，lineage_history_ids 单独保存。ticket 的目标、approach、问题、机制、来源、适用条件、理由与 catalog 版本传到 intent。Blueprint 的规划预算已明确提供；非活动 Layer 的语义保持仍依赖提示词和 Analyze 审查，程序检查接口、observable 归属及 wave 预算，不声称证明任意代码语义等价。

## 一条实际交接与新的持续研究流程

真实链路 `round-0013` → `r0013-06-improve-L01` → `n-c55c3d520a2c` → [Analyze](../runs/SPIRAL2/policy/responses/r0013-06-improve-L01-analyze.json) → [Curate](../runs/SPIRAL2/policy/responses/curate-5633c6052320.json) 可追溯。ticket.kind 是 improve，登记意图及实现实际做了交换移除，node.role 为 ablation。原 intent 区分“移除正确执行”和“移除应降低分数”的贡献预测。其 observation 原 round=12，来自当时请求的轮次口径，目录保留原值。

Curate 将它写入可移除机制建议，同时限定 L01 的 count-posterior 组合，注明不外推到早期 binary-posterior 或 L07。该建议现有来源指针、哈希和 `historical_pending_review` 状态；不能仅因原字符串仍存在便认定今天仍然成立。真实 run 停在人类选择门槛，因此没有捏造“下一轮深研计划”。

在临时 campaign 中，同一 g-main 跨轮保留：先执行基线，再做一轮研究；反例进入 Curate 后，Search Policy 结束 a-one、采用 a-alternative，并把两个来源的组合计划绑定到一个新 Algorithm Node。新节点仍只有一个代码 Parent，g-main 保持 open；5 项合成行动完成、预留预算清零、记录 1 项学习进展。该过程没有实际 oracle 调用。

[临时研究轨迹](../runs/SPIRAL2/policy/catalog/validation/temporary-research-trace.json)明确标为 synthetic_fixture_only。其他测试覆盖有意义的前置问题、循环依赖、子目标不级联完成、登记判据修订、科学问题与性能目标区别、预算/停滞复审、同义改名不重置投入、并行冲突，以及两种中断点的恢复：配置 epoch 开启后、计划提交前。

## 验证与完整性

主要代码入口为 [catalog.py](../scripts/policy_core/catalog.py)、[research.py](../scripts/policy_core/research.py)、[contexts.py](../scripts/policy_core/contexts.py)、[reviews.py](../scripts/policy_core/reviews.py) 和 [维护 CLI](../scripts/research_catalog.py)。实际规划/绑定/关轮接入位于 [graph_policy.py](../scripts/graph_policy.py) 与 [campaign.py](../scripts/policy_core/campaign.py)。[Schema](../schemas/research_protocol.schema.json)、[角色契约](../agent_contracts/research_agents.md)及 Claude/Codex 角色镜像已同步；新增 catalog_review 角色承担分类与解释复审。

- 回归 278 项通过；最后针对变更、原 campaign 契约及实际 SPIRAL2 回放复测 99 项通过。两组存在重叠，共覆盖 279 个测试方法。[回归明细](../runs/SPIRAL2/policy/catalog/validation/regression.json)、[最终复测](../runs/SPIRAL2/policy/catalog/validation/final-focused-tests.json)。
- 上次的全工作区递归文件名扫描 `test_the_legacy_isolation_probe_is_absent` 未完成。本次将检查范围明确为 Git 管理及未忽略的项目源码，避免遍历实验产物、虚拟环境和回收 worktree，现已包含在 289 项全量通过结果中。
- Claude/Codex 角色投影同步检查和 `git diff --check` 通过。原协议的人工选择、Anchor 判定、Confirmation 隔离及完整 seed 面板不由 catalog 改写。
- [幂等验证](../runs/SPIRAL2/policy/catalog/validation/idempotence.json)通过。发布失败保留上一完整版本，回退和分裂/合并后的旧引用可解析；已有 ticket/intent 保留原版本。
- [完整性报告](../runs/SPIRAL2/policy/catalog/validation/integrity.json)：12,434 个原文件、56,917,420,690 字节，全部比较大小/mtime/ctime/inode；10,259 个文件另外校验 SHA-256，最后复核 414 个关键源/状态文件。未发现改动，也没有新增 catalog 以外的 run 文件。大日志/轨迹的剩余部分仅做元数据核对，不声称全部 56.9 GB 都重新哈希。

本次另存独立的[起始清单](../runs/SPIRAL2/policy/catalog/validation/resume-before.json)和[恢复后完整性核对](../runs/SPIRAL2/policy/catalog/validation/resume-integrity.json)：所有 12,434 个原文件重新比较元数据，8,338 个不大于 2 MB 的文本、JSON 或代码文件另外重算 SHA-256。该抽样范围与上次不同；两次均不声称完整重哈希 56.9 GB。原 artifacts、分数、Anchor 历史及 campaign 状态的保护边界保持不变。

## 完成状态与进入深研前的操作

**实现已完成：**版本构建/校验/发布/回退、逐轮 Curate、默认每 3 轮和阶段边界 review、固定轮次目录版本、Goal/Approach 持久化、预算准入、组合/转向、恢复、分角色上下文与来源检索均已接通并测试。review 不占实验 slot；需 agent 判断时沿用请求/响应恢复机制。

**历史仍待解释：**102 个节点尚未完成全面分层语义复核，82 个机制身份仍待审；这不是统一的“证据缺失”。已有材料可继续读 intent/analysis/代码来判断，材料确实不足时保持未决。当前 Anchor 的完整 retained composition 也应先复核，不能把空贡献缺口列表解释成所有贡献已验证。77 条历史问题需要检查是否已被后续结果回答，不自动改成持续目标。

**必须补实验才能知道：**缺失的 Parent seed 对照、未完成 residual-correlation 面板、交换分数收益是否经由预期中间行为、不同 Parent/组合的贡献与交互。标量/向量诊断不一致先检查测量定义；仅重写目录不能证明这些科学结论。本任务没有补跑或提前停止 seed 评估。

人工进入 Research in Depth 前，阅读当前 catalog 并完成必要身份/组成 review；选择 lineage，并按需给出研究范围与 must_preserve 约束。随后正常 plan 才由 Search Policy 建立目标和路线、选择允许的 batch，并生成正式 profile baseline。这里没有替人作出选择，也没有启动该计划。

[运维说明](research-operations.md)给出预览、构建、review、发布、回退及恢复命令；[设计记录](research-design.md)定义科学问题、性能目标、Approach、Node、Specific Mechanism、Family 和 Evidence 的边界。
