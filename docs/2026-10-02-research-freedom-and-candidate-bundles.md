# 2026-10-02：Research in Depth 的研究自由度与节点代码包

今天把 Research in Depth 从“沿着初始方法做局部调整”扩展为“从当前节点出发，观察瓶颈、研究已有方案，再提出和验证改进”。选中的 lineage 保留起点、单父节点历史和累计投入；进入 C 阶段后，初始方法不再限制后续研究方向。

## 研究规则怎么改了

- C 阶段的新 improve 在绑定 intent 前必须记录 `literature_review`：实际查询、来源、发现、适用条件和结论。可以复用已有节点的文献调查，但要引用节点并解释为何仍然适用。检索没有找到有用方案时可以如实记录空结果。
- improve 在实现过程中仍可继续检索。发现需要改变原来的干预时，先重新规划和绑定 intent，再评估。
- 遇到有证据的瓶颈，可以替换完整方法。`method_change` 记录原方法、新方法和原因，并引用实际 Parent。为替换所必需的联动改动算一次共同干预；其结果只能说明整体替换的效果，不能单独归因给每个组件。
- Development 继续遵守 Layer 和 Blueprint 约束；debug 只修复失败，ablation 保持消融范围。种子、任务隔离、oracle 预算、计算限制和评估协议继续由框架控制。

对应修改在 `contract.md`、`context.md`、`redesign.md`、`program.md`、`agent_contracts/research_agents.md`、Research Intent schema，以及 Claude/Codex 的 improve、search_policy、draft、debug 提示中。历史实验和已经冻结的 intent 没有被改写。

## 每个节点现在拥有什么

节点代码包包含 `optimize.py`、`external/`、`assets.json` 和 `requirements.in`。入口可以直接 import 节点内的 external 实现；配置文件按 `__file__` 定位，因为运行时工作目录是新的 Session scratch。

`candidate_bundle.py` 统一处理这些文件的枚举、哈希、复制和模型资产校验。新增文件、外部实现、模型选择和依赖声明都会进入 Node 身份与准备缓存身份。归档和父节点继承会复制整个代码包；发布的 Parent diff 也包含外部文件。旧的单文件节点保留原有 Code Hash。

外部 Python 实现和入口一样检查直接 oracle 导入、隐藏任务名称和评估器访问。代码包拒绝符号链接、特殊文件和常见的未注册模型权重。guard 的编辑范围同步扩展到代码包，并检查路径不能通过 `..` 越出允许目录。归档会记录匹配框架 Git 忽略规则的外部配置；发布也保留节点自有的 `external/cache/` 等目录，避免把实际代码或配置误当成框架缓存排除。临时字节码和环境目录继续排除。

## 环境和外部模型怎么使用

每个节点继续使用自己的 uv 环境。Base 是初始环境，不是子节点永久的版本约束。子节点先按 Parent lock 重建，再根据自己的依赖声明升级、降级或删除包。`scripts/candidate_dependency.sh` 现在会解析完整声明、取得公开 binary wheels、验证版本和哈希、离线同步环境，并检查依赖兼容性。解析也限定为 binary wheels，不执行 source distribution 构建。子节点更新不会修改 Base 或 Parent 环境。构建状态记录声明和锁的哈希；直接改声明后，要先同步环境再评估。

外部模型在可信构建阶段通过 `scripts/candidate_asset.py` 注册和下载。清单记录固定来源、版本、SHA-256、大小、许可证、训练数据来源和用途，并要求明确声明没有 benchmark 标签或答案。通过校验的权重保存在共享的 `.candidate-assets/objects/` 中，按内容哈希定位，设置为只读。节点继承清单和固定模型选择；权重不重复放进每个节点或 Git 分支。

运行时通过 `SPIRAL_EXTERNAL_ASSETS` 取得已验证的本地模型路径，继续离线执行。可以训练、微调、进行上下文学习或推理，但当前任务的有标签适配只能使用该 Objective Session 已经付费获得的观察，不能借此调用额外 oracle 或引入目标答案。

第一次正式 replica 前，`scripts/candidate_snapshot.py` 冻结完整代码包和依赖锁。后续 replica、结果组装和归档检查同一身份；开始正式评估后不能继续改包或换模型。最终 Confirmation 复用被提名节点的冻结模型，可以在执行前补齐缺失权重。Smoke 只做执行检查。

完整命令和文件格式见 [Candidate bundles](candidate-bundles.md)。

## 验证与当前边界

已验证完整代码包身份、父子继承、准备缓存失效、模型来源和内容检查、下载失败的原子清理、Session 重启、离线本地导入，以及实际 uv 环境中的升级、降级和删除。验证结果如下，专项回归有重叠，不累加为独立测试数量：

| 验证 | 结果 |
| --- | --- |
| 全量 `unittest discover -s tests -q` | 404 项通过，713.357 秒 |
| 最后一次节点包、归档、研究交接、发布和 catalog 专项回归 | 89 项通过，52.599 秒；包含后来补充的两项边界测试 |
| 文档引用、guard 和 agent 合约回归 | 83 项通过，9.051 秒 |
| CPU evaluator smoke | 成功加载注册的合成模型及 external 模块，完成五个独立任务；使用 fake oracle，`standard=false` |
| Python 编译、shell 语法、Claude/Codex 提示投影、`git diff --check` | 通过 |

全量测试启动后，最后增加了入口编码错误和 Git 忽略规则下外部配置归档的两项测试。因此最终工作树收集到 406 项测试；全量那轮执行了 404 项，最后的专项回归覆盖了新增测试和收尾修改。发布测试只使用临时仓库与本地 Git remote。

复现全量检查：

```bash
.evaluator-venv/bin/python -m unittest discover -s tests -q
```

最后的专项命令：

```bash
.evaluator-venv/bin/python -m unittest \
  tests.test_candidate_bundles tests.test_node_archive tests.test_research_handoffs \
  tests.test_publication tests.test_publication_branches \
  tests.test_research_catalog tests.test_catalog_maintenance -q
.evaluator-venv/bin/python -m unittest \
  tests.test_documents tests.test_guard tests.test_agent_contracts -q
```

这次是框架开发，没有运行真实 campaign、选择 lineage 或消耗真实 oracle 预算，也没有安装 TabPFN、TabICL 或宣称模型带来了分数提升。节点目前仍使用 Python 3.10；编译依赖需要兼容 wheel，依赖更高 Python 版本或不同硬件的模型仍需另行解决。

训练数据来源和文献查询属于可审阅的记录。哈希保证使用的是哪些字节，不能证明不透明模型从未见过 benchmark 答案；查询记录也不等于协议自动重做过检索。本次保留 cooperative-Candidate 信任模型，并要求来源不清的模型不能被当作已证明无污染。

## Dashboard 展示补充

节点详情新增 Literature review 区块，沿用现有信息区块、来源列表和文本样式。展示已观察到的瓶颈、检索结论、论文或模型来源，以及各来源的发现和适用条件；查询词默认折叠。复用调查会标注 Reused literature review，并提供已有来源节点的跳转。没有找到有用来源的检索会如实显示空结果；卡片中的 recorded 表示 intent 中提交的记录。

声明方法变化的节点还会显示原方法、拟采用的方法和原因；完整替换标为 Method replacement。旧节点没有对应记录时隐藏这些区块，切换节点会清除上一条内容。`dashboard/server.py` 的节点投影向实时视图和静态导出提供同一组字段，展示逻辑位于 `dashboard/static/app.js`，结构位于 `dashboard/static/index.html`。

Dashboard 的专项验证如下，使用临时合成 campaign 和本地静态导出，没有推进真实实验：

| 验证 | 结果 |
| --- | --- |
| `tests.test_dashboard`、`tests.test_export_site` | 29 项通过，1.141 秒 |
| Firefox 无头浏览器检查 | 18 项断言通过，包含检索卡片、折叠查询、复用节点跳转、方法替换、旧节点清理、空结果和安全文本及链接展示 |
| 实际页面截图检查 | 新区块与现有 inspector 样式一致 |
| Python 编译、`git diff --check` | 通过 |

复现后端及导出检查：

```bash
.evaluator-venv/bin/python -m unittest tests.test_dashboard tests.test_export_site -q
```
