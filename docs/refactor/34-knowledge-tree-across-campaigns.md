# 批次 34（K6）验收记录：多个 campaign 共用一棵知识树

- 基线：`52e4b66`（批次 33 之后）。来源：[单轮提速与研究知识树设计](../2026-11-05-round-speed-and-knowledge-tree.md) 第 5.3、5.7 节。
- 授权边界：只改代码、测试和文档。没有推进 SPIRAL/SPIRAL2，没有为任何真实 campaign 启用知识树。

## 改动

1. **`knowledge_campaign.enable`**：把一个 campaign 接入知识树。
   - 先在树中登记场景，再写入 `policy/knowledge/settings.json`。登记失败（例如场景冲突、出现 Objective 名）时不写设置。
   - 再次接入时，设置相同则不做任何改变；设置不同则拒绝。
2. **`scenario_for`**：场景描述分两部分。
   - 人写：`scenario_id`、`domain`、`summary`、`objective`、`prior_data`。
   - 代码填写：`budget`（每个 Objective 的 oracle 次数取自 settings，初始点数取自 `benchmark_tasks.json`）、`resources`（Research in Depth 的单任务时限、GPU 数）和固定的 `metric` 说明。
   - 场景中不出现任何 Objective 名。设置变了就是一个新场景，同一个 id 不能改内容。
3. **命令行**：`scripts/knowledge_tree.py enable --run-tag … --tree … --scenario … [--no-read-foreign] [--read-only]`。
4. **文档**：新增 `docs/knowledge-tree.md`，内容包括目录结构、接入方式、接入后每轮的变化、读取命令、catalog 的迁移步骤，以及树目录单独发布的方式；README 中加了链接。
5. **“外场景的 insight 只能当先验”**：靠结构保证，不需要额外规则。Anchor 选择、贡献判定和 `stop_basis` 只接受本 campaign 的实验节点 id，insight id 无法进入这些字段。insight 的 `support` 只能由写它的 campaign 补充（批次 29）。

## 验证

- `tests/test_knowledge_cross_campaign.py`，3 项：
  - 接入时场景由 settings 自动补全；重复接入不变化，换设置被拒绝。
  - 预算不同的 campaign 不能沿用同一个场景 id，被拒绝时不写设置；场景中出现 Objective 名被拒绝；场景文件字段固定。
  - 两个 campaign 共用一棵树：第二个 campaign 的 improve 卡片显示第一个 campaign 的 insight（含 support 和场景），可以用 `knowledge_basis` 引用它；`--no-read-foreign` 的 campaign 只看到结构，看不到别人的 insight。
- 完整全量测试（含 `tests/test_spiral2_replay.py`，去掉 Slurm 作业环境变量）：668 项全部通过（232 秒）。
