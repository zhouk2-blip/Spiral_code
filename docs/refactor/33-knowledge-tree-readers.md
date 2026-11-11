# 批次 33（K5）验收记录：各角色读取知识树（可选），以及 `knowledge_basis`

- 基线：`6a99c94`（批次 32 之后）。来源：[单轮提速与研究知识树设计](../2026-11-05-round-speed-and-knowledge-tree.md) 第 5.6 节，以及用户的要求：“知识树只是提供更多的一个途径而不是必须，agent 可以选择搜索网上或者是去搜索知识树”。
- 授权边界：只改代码、测试、提示词和文档。没有推进 SPIRAL/SPIRAL2。SPIRAL2 没有知识树配置，它的上下文和行为都不变。

## 改动

1. **上下文**（`contexts.compact_context` → `knowledge_campaign.reader_context`）：只有知识树 campaign 才会加上 `context.knowledge`。
   - Search Policy 和 idea：拿到树的大纲（`outline`），以及 `tried_here`，即本 campaign 的实验覆盖了哪些树节点。旧实验通过机制 id 加迁移别名对应到树节点；新实验通过它被接受的 Curate patch 所改动的节点对应。
   - improve、draft、debug：拿到本 ticket 目标节点和 `knowledge_basis` 所引节点的卡片。apply 阶段的上下文也保留 `knowledge` 和 `knowledge_basis`。
   - 都附带读取命令，并说明“可选，和网上搜索并列；外场景的 insight 只能作为先验”。
   - 读的是钉住的序号：规划读本轮关轮时钉下的序号（关轮时为下一轮写 pin），ticket 读它所在轮次的 pin，所以其他 campaign 之后写入也不会改变请求。没有 pin 时（第一次规划）读最新的树。
   - `read_foreign: false` 的 campaign 只看到本 campaign 的 insight。
2. **`knowledge_basis`**（schema 新增定义，`node_ids`、`insight_ids`、`how_used`）：
   - 可以写在 Search Policy 的组合位置、research ticket 和 research intent 里。
   - `campaign.plan` 把它从组合位置带进 ticket，`agent_context` 再把它带进角色的上下文。
   - `knowledge_campaign.check_basis` 要求：campaign 必须启用了知识树，至少引用一个节点或 insight，所引对象必须是树中的活跃对象（经迁移别名解析）。
   - 规划时不通过，拒绝退回 Search Policy；绑定 intent 时不通过，拒绝退回 improve。
3. **文献规则**（`literature.review_required`）：
   - 有引入的模型或依赖、或者有 `literature_basis` 时，仍然必须提交 literature_review。
   - 只因为停滞或阻塞（`require_literature_review`）、或者因为换方法才需要 review 时，可以改用 `knowledge_basis` 代替。
4. **`catalog_selection`**：在知识树 campaign 中，新机制不再需要它，会作为内部 catalog 的临时 id，由 Curate 在出结果后决定放到树中的哪个位置。如果提交了 selection，仍然照常校验。非树 campaign 不变。
5. **提示词与合约：**
   - search_policy：新增 “The research knowledge tree (optional)” 一节，内容是先描述当前情况，在树中找处理过类似情况、本 campaign 还没试过的机制，再拿来改造或融合，并在 `knowledge_basis` 中注明。
   - improve：新增可选读取、`knowledge_basis`、文献规则的替代条件，以及不再需要 `catalog_selection`。
   - idea：大纲里出现“其他地方有支持性 insight、本 campaign 还没试过”的 family，可以作为候选。
   - analyze：像审核文献采纳那样，审核 `knowledge_basis` 的采纳情况。
   - `research_agents.md` 中写入对应合约；Codex 版本已重新生成。
6. **设计文档**：第 5.6 节中 ticket 字段的写法按 5.8a 的决定修正：`mechanism_ids` 和 `catalog_version` 仍指向 catalog，对树的引用改写在 `knowledge_basis` 里；Anchor Selector 不变。

## 验证

- `tests/test_knowledge_campaign.py` 新增 4 项：
  - `knowledge_basis` 的四种情况：合法（含别名解析）、什么都没引、引了不存在的节点或 insight、campaign 没有知识树。
  - 各角色看到的内容：规划角色拿到大纲和 `tried_here`（旧实验经别名对应、新实验经 patch 对应）；钉住 pin 之后其他写入方写入的内容看不到；ticket 角色拿到卡片；analyze 拿不到。
  - `read_foreign: false` 时看不到外 campaign 的 insight。
  - 文献规则：树可以代替停滞和换方法时的 review，但不能代替引入外部模型或 literature_basis 时的 review。
- `tests/test_exploration_windows.py` 新增 1 项：`knowledge_basis` 从组合位置带到 ticket。
- `tests/test_advance_loop.py` 中的知识树轮次测试改为：draft 和 improve 的 intent 一律不提交 `catalog_selection`，整轮照常绑定和关轮。
- 完整全量测试（含 `tests/test_spiral2_replay.py`，去掉 Slurm 作业环境变量）：665 项全部通过（257 秒）。
