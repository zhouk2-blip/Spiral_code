# 批次 27（S1）验收记录：smoke 每个 Objective 只跑一个 batch

- 基线：`eafbb2b`。来源：[单轮提速与研究知识树设计](../2026-11-05-round-speed-and-knowledge-tree.md) 第 3 节。
- 授权边界：只改代码、测试和文档。没有推进 SPIRAL/SPIRAL2，没有启动正式实验。SPIRAL2 只做了只读统计。

## 问题

`evaluate.py` 只在 `args.budget is None` 时把 smoke 预算降到最小值，但 `slot_run.sh` 总是传入 stage profile 的 `--budget 300`。SPIRAL2 全部 341 个 smoke 记录都是 1500 次调用（5 个 Objective × 300，fake oracle），墙钟约为正式 seed 的 80–95%，例如 n-a6cb628fa07e 的 smoke 用了 942 秒，seed-0 用了 1030 秒。

## 改动

1. `evaluate.py`：`--smoke` 总是使用 `initial_evaluations + 1 × suggestion_batch_size` 的预算（原来是 2 个 batch），并忽略调用方传入的 `--budget`。帮助文本中写明了这一点。
2. `scripts/slot_run.sh`：只在正式 replica 时传 `--budget`，smoke 不再传。
3. `contract.md`：smoke 的描述改为“十个初始观测加一个 batch”。
4. 原计划的超时预估没有实现。SPIRAL2 全部 4845 次正式任务运行中没有一次超时（Research in Depth 的单任务时限为 7200 秒，最长的一次为 6304 秒），而只跑一个 batch 时分不开启动耗时和单 batch 耗时，硬性判失败容易误杀。设计文档已同步更新。

## 验证

- `tests/test_candidate_bundles.py` 的 smoke 运行改为像 `slot_run.sh` 原来那样传入 `--budget 300`，断言总调用次数为 55（5 × (10 + 1)），以覆盖这个回归。改动前的代码在这种调用下会得到 1500 次。
- 全量测试：620 项通过（163 秒）。`tests/test_spiral2_replay.py` 被排除：它在真实 SPIRAL2 上执行完整的 catalog build，要对约 488 GB 来源文件算哈希，超过 25 分钟，正是后续批次要去掉的路径；本批次不涉及 catalog。
