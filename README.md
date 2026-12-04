# SPIRAL · Multi-lineage search for molecular optimizers

The `explore_exploit` branch implements **lineage-level exploration and exploitation**. Each lineage starts with a different optimizer design. Every round, Searcher reads the results across lineages and the shared hypothesis tree, chooses one previously evaluated optimizer as the parent, and assigns experiments to its children.

![SPIRAL workflow showing lineage initialization, parent selection by Searcher, evaluation and Debug, and the shared research record feeding the next round.](assets/research-workflow.png)

## How a round works

1. **Initialize the lineages.** Idea proposes a distinct design and an initial hypothesis for each lineage. Draft implements each root in a single `optimize.py`. The Evaluator runs a smoke check and the search seeds. Analyze inspects the decision traces, and Curate summarizes the evidence before Searcher makes the first selection.
2. **Choose one parent and a strategy.** Searcher compares measured, analyzed parents with rounds remaining. It can **explore** an open question, such as whether a finding transfers between lineages, or **exploit** evidence for a specific improvement. Either strategy can revisit an earlier parent. Each child gets its own question, hypothesis IDs and intervention direction (`add`, `modify`, `remove` or `validate`). All children in that round start from the same parent code.
3. **Run the experiments.** Improve registers a prediction and changes one mechanism per child. The Evaluator scores the frozen version of each child's `optimize.py`. If the optimizer fails, Analyze and Debug receive the same sealed evidence. Debug repairs the implementation and sends it back through evaluation. Infrastructure failures retry the same evaluation.
4. **Update the research record.** Analyze checks whether the predicted change appeared in the traces and how the scores moved. Curate records supporting evidence, counterexamples and suggested next tests against the relevant hypotheses. Searcher uses that record to plan the next round. At a closed round, a researcher can nominate a measured optimizer for final confirmation on hidden seeds.

The **code lineage** records which optimizer a child was built from. The **hypothesis tree** records which claim the experiment tested. A child can use a finding from another lineage while keeping its selected parent as the code and score baseline.

## Benchmark

Each search seed runs five tasks with a budget of 300 oracle calls per task, including the ten starting molecules. The score for one seed is the mean of the five final Top-1 scores. The optimizer's score is the mean across the complete search seed panel. If a seed fails, the successful replicas remain in the record and the optimizer receives no overall score.

After Curate closes rounds 5, 10, 15 and so on, `advance` checks the highest search score across all lineages and rounds, including the roots. At the first checkpoint it tests the leading node on **Osimertinib MPO** and **Amlodipine MPO**. Later checkpoints run only when a different node strictly beats the best search score previously tested. A tie or a returning leader costs no extra oracle calls. Initialization counts as round 0.

Each checkpoint uses the same eight seeds (0–7), with 300 oracle calls per task and seed. The per-task and overall means are saved in `runs/RUN_TAG/private/heldout/NODE_ID/summary.json`. Searcher continues to use the five-task search score. Final confirmation evaluates the human nominee on those five tasks with hidden seeds.

Campaigns pin the evaluator version at their first formal score. Resume an already scored campaign from the checkout used for that score. To use this schedule with a campaign pinned to an earlier version, bootstrap a new run tag.

## Run a campaign

### 1. Bootstrap the named campaign

From the repository root on Linux with `uv` on your PATH, run the following command. Replace `demo` with your run tag.

```bash
./scripts/bootstrap.sh run_tag=demo
```

Bootstrap prepares the Python environments and GuacaMol corpus, creates `runs/demo/` and returns the first Idea task. Run the same command again to resume that campaign. Setup needs internet access on the first run. Formal scoring requires a Slurm GPU allocation. [Bootstrap script](scripts/bootstrap.sh)

To use your own settings, append `settings=path/to/settings.json`. The example uses four lineages, four children per round and three search seeds. Each parent can be selected for up to three rounds. All siblings together count as one use. [Example settings](config/campaign_settings.example.json)

### 2. Start the orchestrator in Claude Code or Codex

Run **one** of the two launch commands printed by bootstrap (`claude` or `codex`). Each opens an interactive session with the run tag, archive path and operator instructions already filled in. Use the printed command when you set `SPIRAL_RUNS_DIR` to a custom archive.

If Claude Code or Codex is already open in this checkout, paste this **orchestrator prompt** for `runs/demo/`. Replace `demo` with the same tag you gave bootstrap.

> Run campaign `demo` as the orchestrator. Follow `src/tool/program.md`. Start with `.evaluator-venv/bin/python spiral.py demo --runs-dir runs advance`. Dispatch each agent task to its named project subagent, run each evaluator slot, and call `advance` again as work finishes. Leave the final nomination to the researcher.

To check progress from a second terminal, run `.evaluator-venv/bin/python spiral.py demo status`. [Operator guide](src/tool/program.md)

## Follow an experiment

Start with `runs/demo/campaign.json` for the parent choice, registered hypotheses, per-seed scores and Curate's findings. Each role's frozen input is under `requests/`, and its original reply is under `work/responses/`. The evaluated source is at `nodes/NODE_ID/optimize.py`. Use `python spiral.py demo locate NODE_ID` to find the evidence available to the research agents, or open the dashboard with `python src/dashboard/server.py serve --run-tag demo --port 8765`.

| Where to look | What it does |
| --- | --- |
| [spiral.py](spiral.py) | Runs `advance`, dispatches work and launches evaluations. |
| [agent_inputs.py](src/agent_inputs.py) | Builds role requests from the current experiment and its evidence. |
| [agent_outputs.py](src/agent_outputs.py) | Determines which role is ready, validates replies and updates the hypothesis tree. |
| [workflow.py](src/workflow.py) | Persists campaign state, settles scores and freezes the human nomination. |
| [Claude roles](.claude/agents/) · [Codex roles](.codex/agents/) | Define each research agent's responsibilities, inputs and outputs. |
