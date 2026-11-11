# 批次 36（I1a）验收记录：setup 不再挡住研究 agent

- 基线：`f2ebfb7`（批次 35 之后）。来源：[单轮提速与研究知识树设计](../2026-11-05-round-speed-and-knowledge-tree.md) 第 4.4 节。r0079-01 的实测时间线：setup 用了 9 分钟，plan 请求要等它结束才发出。
- 授权边界：只改代码、测试和文档。没有推进 SPIRAL/SPIRAL2，也没有在真实仓库里执行 setup。

## 改动

1. **`scripts/slot_setup.sh`** 分两段：
   - **前台（秒级）：**
     - 建 worktree，继承 Parent 源码，chmod。
     - 检查 lock，把 lock 拷到 staging。
     - root 节点（没有 Parent）在这一步写出初始 `requirements.in`，这样 agent 开始工作前这个声明文件已经存在，不会被后台安装覆盖。
     - 写入 slot 状态 `building`。advance 只看到状态文件就会派发研究 agent，所以 plan、apply、implement 可以立即开始。
   - **后台：**写入 `.slots/slot-N.env`（`installing`，含 pid），然后用 nohup 启动 `scripts/slot_environment.sh` 并立即返回。
2. **`scripts/slot_environment.sh`（新增）：**
   - 负责 node wheelhouse 拷贝与校验、base wheelhouse 校验、建 venv、校验 lock、安装、`record_ready`、assets hydrate。
   - 每一步在 `.slots/slot-N.env.log` 中记录 UTC 时间。原来的 setup 日志没有分步时间，无法判断时间花在哪一步（见 analysis.md）。
   - 成功时把标记写为 `ready`；任何一步失败，由 ERR trap 写为 `failed`。
3. **advance**（`loop.environment_wait`）：只有 smoke 要等环境装好。
   - `installing` 且进程仍在：返回 waiting。
   - `failed`，或进程已经不在：返回 blocked，附日志路径。
   - 没有标记，或标记为 `ready`：照常执行 smoke。旧的 slot 和测试 Operator 都没有这个标记，因此行为不变。
4. **其他：**
   - finalize 清理 slot 时，一并删除 `.env` 和 `.env.log`。
   - `candidate_dependency.sh`（`sync_node`）在安装尚未完成时拒绝改动依赖，避免和后台安装同时写同一个 venv。
   - `program.md` 的 Build 一节同步更新。

## 验证

- `tests/test_advance_loop.py` 新增 1 项：
  - 环境 `installing` 且 pid 存活时，smoke 不再出现在 work 中，而是一个未阻塞的 waiting。
  - `failed`，以及 pid 已经不存在的 `installing`，都报告为 blocked。
  - 改为 `ready` 之后，smoke 照常下发。
- 两个脚本都通过了 `bash -n` 语法检查。为了不在活跃的 SPIRAL2 仓库里创建 worktree，没有端到端执行这两个脚本，所以切换（C1）后的第一轮需要检查 `.slots/slot-N.env.log`，确认各步骤的耗时，以及标记最终变为 `ready`。
- 完整全量测试（含 `tests/test_spiral2_replay.py`，去掉 Slurm 作业环境变量）：677 项全部通过（306 秒）。
