# SPIRAL 的论文贡献可以落在哪里

2026-11-30 定向文献核对。优先考虑一个可检验的问题：研究 agent 在决定给哪个已运行的优化器追加预算时，其对某项机制的判断，能否在当前得分之外提供预测价值？SPIRAL 已经具备事前登记、实现封存、运行轨迹和代码谱系，可用来观察一次判断如何影响选择，也可衡量沿该路线继续研究后取得什么结果。[项目定位与历史结果](project-vision/README.md) · [假设与实现的对应关系](hypothesis-tree.md) · [探索窗口与实际 Parent](exploration-windows.md)

## 目前能写进结果的两项观察

以下是对 SPIRAL2 已发布快照 `d202539b` 的重新计数。快照生成于 2026-11-11 UTC，第 81 轮，共 346 个节点，仍处于 Research in Depth。它记录的是历史协议。在这份快照里，五任务平均最终 Top-1 的最高分是 0.613803，来自三个搜索种子；最终提名后的独立确认仍是另一项评价。[固定版本的快照](https://raw.githubusercontent.com/zhouk2-blip/Spiral-site/d202539b6f621f6cee962ef6bbaf9cf6894e999e/data/SPIRAL2/state.json)

**机制判定和得分经常分离。** 取 L01 深度阶段的 181 个 `improve` 节点，保留实际代码父子都为 `ok`、都有种子 0/1/2 的分数且 `profile_epoch` 相同的 171 对，共涉及 46 个不同的 Parent。按归档的机制判定和子节点相对实际 Parent 的平均最终 Top-1 方向交叉统计如下。每格单位是代码改动，同一父节点和搜索种子可反复出现。行标签是当时分析角色的事后判断，独立复核其准确性仍有研究价值。[快照数据](https://raw.githubusercontent.com/zhouk2-blip/Spiral-site/d202539b6f621f6cee962ef6bbaf9cf6894e999e/data/SPIRAL2/state.json)

| 归档机制判定 | 分数上升 | 持平 | 下降 | 总计 |
| --- | ---: | ---: | ---: | ---: |
| confirmed | 27 | 0 | 75 | 102 |
| refuted | 8 | 3 | 52 | 63 |
| inconclusive | 4 | 0 | 2 | 6 |

持平使用 `1e-12` 的数值容差。若把绝对变化不超过 0.002 视为相近，`confirmed` 行为 25 上升、2 相近、75 下降。第 36 轮提供了一个可检查的例子：在实际送测的样本上，预测均方误差从 0.00810 降至 0.00735；在固定选择条件的对照中，4,350 次选择里有 2,216 次改变。最终分数却由 0.59645 降至 0.54867。该例显示局部预测、下游选择与最终目标可以给出不同评价。要测量机制证据在分数之外的预测价值，仍需在知道续研结果前记录判断。[第 36 轮原始节点](https://raw.githubusercontent.com/zhouk2-blip/Spiral-site/d202539b6f621f6cee962ef6bbaf9cf6894e999e/data/SPIRAL2/nodes/n-0142fbe4db04.json)

**正式参照留任期间仍有实质分叉。** 第 73–77 轮，L01 的正式 Anchor 在窗口开始与结束均为 `n-cf8d309c06de`。20 个深研节点实际从 12 个不同的代码 Parent 出发，其中 16 个从 Anchor 以外的 Parent 出发。这说明只看 Anchor 更换次数会漏掉实际研究决策。历史轨迹仍无法告诉我们当时落选的路线在相同投入下会怎样。[窗口与父子关系快照](https://raw.githubusercontent.com/zhouk2-blip/Spiral-site/d202539b6f621f6cee962ef6bbaf9cf6894e999e/data/SPIRAL2/state.json)

<details><summary>从下载的 state.json 复算两项观察（Python 标准库）</summary>

```python
import json
from collections import Counter
from pathlib import Path

state = json.loads(Path('state.json').read_text(encoding='utf-8'))
nodes = {node['id']: node for node in state['nodes']}
depth_nodes = [node for node in nodes.values()
               if node['lineage_id'] == 'L01' and node['stage'] == 'research_in_depth']
counts = Counter()
for child in depth_nodes:
    parent = nodes.get(child['parent'])
    if child['operator'] != 'improve' or parent is None:
        continue
    if child['status_key'] != 'ok' or parent['status_key'] != 'ok':
        continue
    if child['seeds'] != [0, 1, 2] or child['seeds'] != parent['seeds']:
        continue
    if child['profile_epoch'] != parent['profile_epoch']:
        continue
    if child['score'] is None or parent['score'] is None:
        continue
    delta = child['score'] - parent['score']
    direction = 'up' if delta > 1e-12 else 'down' if delta < -1e-12 else 'tie'
    counts[child['mechanism_result'], direction] += 1
print(counts)

window = next(w for w in state['lineages']['L01']['exploration_history']
              if w['opened_round'] == 72 and w['closed_round'] == 77)
parents = [node['parent'] for node in depth_nodes
           if window['opened_round'] < node['round'] <= window['closed_round']]
print(window['anchor'], window['selected_anchor'], len(parents),
      len(set(parents)), sum(p != window['anchor'] for p in parents))
```

</details>

## 最接近的先例

| 工作 | 作者实际检验了什么 | SPIRAL 还可以检验什么 |
| --- | --- | --- |
| HypoExplore | 神经架构搜索同时记录实现谱系和实验更新的假设记忆。在相同初始架构上，实验分别移除假设相关组件，并比较其父节点规则、贪心、随机、DGM 和探索退火。 | 在同一个**中途决策点**给被选与落选路线相同续研预算，直接测量它们的后续价值。按事先预测的可观测行为，分析选择正确或错误的原因。[原文 §3 和 §4.2、图 5](https://arxiv.org/html/2604.12999#S4.SS2) |
| Huxley–Gödel Machine | 在自改进编码 agent 上测量当前得分与后代改进潜力的错位，用已观测后代的成功情况估计分支价值，并比较不同选择方法。 | 对相同已评分候选，检验选择者能否在看到后代之前，从机制与决策证据识别值得投入的路线；同时比较只用当前分数和已有后代记录的预测。[原文 §3–4](https://arxiv.org/html/2510.21614) |
| AgenticSciML | 保留高分方案，另请选择者投票提名有潜力的方案，也允许选择当下得分较低的父节点。在一项任务上对照相关知识检索、关闭检索、随机检索。 | 固定可见的原始证据和上下文预算，检验按假设整理的反例、成立条件和下一项检验是否使 agent 更善于判别特定路线。已有工作也报告了知识检索消融。[原文 Methods 与 Knowledge Base Ablation](https://www.nature.com/articles/s44387-026-00102-5) |
| Kernaut | 在提交程序前注册机制与行为预测。后端冻结程序并验证、评分，作者可核对声明和实际行为。 | 系统抽取正负案例，估计预登记的机制有多少得到代码、行为和终点的逐层支持，哪些证据能预测后续改进。[原文附录 A.4](https://arxiv.org/html/2610.10394v1) |
| *Evaluating Autonomous LLM Agents Across Molecular Prediction and Optimization Benchmarks* | 作者报告五个 Codex agent 在 PMO 上开发并评价了优化器。分子优化器作为 agent 研发产物已经有直接领域先例。 | 在匹配的预算、起始观测、可用信息和指标下，评价 SPIRAL 产物的独立增益。现有五任务、300 次调用、最终 Top-1 的结果，适用范围是这一特定协议。[作者预印本介绍](https://www.deeporigin.com/papers/evaluating-autonomous-llm-agents-across-molecular-prediction-and-optimization-benchmarks/) · [PMO 原论文](https://proceedings.nips.cc/paper_files/paper/2022/hash/8644353f7d307baaf29bc1e56fe8e0ec-Abstract-Datasets_and_Benchmarks.html) · [SPIRAL 评价协议](../src/tool/contract.md) |

## 最有区分度的实验

预先选取多个互不依赖或足够分散的研究快照，封存候选、历史证据与评分种子。让选择者在看到未来运行前登记首选及一项可验证的行为预测。给多个候选分配相同的后续实现机会，固定改进 agent、任务、种子与预算，最终用独立种子评价。这样既可比较“看分数”和“还看机制证据”选出的路线在相同预算下达到的**绝对终点**，也可用父子差值衡量从各起点出发的**改进幅度**。两个读数可以给出不同排序。分支共用历史时，以快照为配对单位；一次后续实现只能提供该路线的一次观测。还可单列无可运行实现、预测没有激活、行为改变但终点无增益三类结果。这个设计回应了 HypoExplore 的整条搜索曲线比较，以及 HGM 的后代潜力估计。[HypoExplore 图 5](https://arxiv.org/html/2604.12999#S4.SS2) · [HGM §4.1](https://arxiv.org/html/2510.21614) · [项目实验提议](project-vision/README.md)

历史归档适合先做描述性论文或案例研究。节点的实际 Parent 与当时的正式 Anchor 可以分别追踪，也已经有机制触发但终点收益未获支持的个例。若要写发生率，应先冻结抽样框、证据缺失的处理规则和独立复核标准；若要写结构提高了搜索效率，还需真实 agent 的配对分叉。新分支的协议重放和历史 campaign 的科研结果分别注明所用版本。[历史证据与节点出处](../../SPIRAL_expeiment/docs/paper-positioning-related-work-2026-11-03.md) · [项目定位中的实现与实验证据](project-vision/README.md)

本次按自动算法设计中的父节点选择、后代改进潜力、假设记忆与选择消融、PMO 优化器的自动研发四类问题定向检索，并核对作者论文、原刊或作者机构页面。另回查了既有定位中的直接先例 DeepScientist（累计发现与想法筛选）和 HACO（以 agent 与人为高层引导搜索科研方法）。这是判断投稿主张的近邻清单，优先权仍需系统检索。[DeepScientist §3–4](https://arxiv.org/html/2509.26603v1) · [HACO §3](https://arxiv.org/html/2606.22866v1)
