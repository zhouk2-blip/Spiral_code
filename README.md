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

## Run a campaign

On Linux with `uv` on your PATH, choose a name and prepare the campaign from the repository root.

```bash
./scripts/bootstrap.sh run_tag=demo
```

Bootstrap prepares the evaluator and optimizer environments, the GuacaMol corpus and the named archive (`runs/demo/` by default). It prints the next work as JSON, followed in the terminal by a `claude` command and a `codex` command. **Run either command** to open that client in the checkout with a prompt for this campaign. If the client is already open in the checkout, paste the prompt into the chat. The prompt includes the run tag, archive path and operator guide. Setup can run on a login node with internet access. Formal scoring requires a Slurm GPU allocation. [Bootstrap script](scripts/bootstrap.sh)

To supply your own settings, run `./scripts/bootstrap.sh run_tag=demo settings=path/to/settings.json`. The example uses four lineages, four children per round and three search seeds. Each parent can be selected for up to three rounds. All siblings together count as one use. Rerunning bootstrap with the same tag resumes the campaign using its saved settings. Set `SPIRAL_RUNS_DIR` to choose a different archive directory. [Example settings](config/campaign_settings.example.json)

For manual dispatch from the terminal, use the evaluator environment.

```bash
source .evaluator-venv/bin/activate
python spiral.py demo advance
```

`advance` returns the next work items. For an agent item, pass its `task_spec` to the named agent. For an evaluator slot, run its `argv`. Call `advance` again when work finishes. Use `python spiral.py demo status` to inspect progress. When nomination is offered, run `python spiral.py demo nominate NODE_ID`, then `advance` to get the confirmation command. [Operator guide](src/tool/program.md)

## Follow an experiment

Start with `runs/demo/campaign.json` for the parent choice, registered hypotheses, per-seed scores and Curate's findings. Each role's frozen input is under `requests/`, and its original reply is under `work/responses/`. The evaluated source is at `nodes/NODE_ID/optimize.py`. Use `python spiral.py demo locate NODE_ID` to find the evidence available to the research agents, or open the dashboard with `python src/dashboard/server.py serve --run-tag demo --port 8765`.

| Where to look | What it does |
| --- | --- |
| [spiral.py](spiral.py) | Runs `advance`, dispatches work and launches evaluations. |
| [agent_inputs.py](src/agent_inputs.py) | Builds role requests from the current experiment and its evidence. |
| [agent_outputs.py](src/agent_outputs.py) | Determines which role is ready, validates replies and updates the hypothesis tree. |
| [workflow.py](src/workflow.py) | Persists campaign state, settles scores and freezes the human nomination. |
| [Claude roles](.claude/agents/) · [Codex roles](.codex/agents/) | Define each research agent's responsibilities, inputs and outputs. |
