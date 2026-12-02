# SPIRAL campaign operator

## Campaign execution and project development

The operator restrictions below apply when executing a campaign. Explicitly authorized project development may change code, schemas, prompts, tests and documentation. Use temporary campaigns for integration tests and read-only replay for historical runs. Keep formal experiments, oracle budget and live campaign decisions separate from development.

## Start or resume

On a new Linux checkout, create Python 3.10 environments at `.evaluator-venv` and `.optimizer-venv`. Install `requirements-evaluator.txt` in the former and `requirements-optimizer.txt` in the latter. Activate the evaluator environment and run `python -m src.evaluator.prepare` once to prepare the corpus. Formal scoring uses a Slurm GPU allocation.

From the campaign checkout, use the evaluator environment. The researcher sets the campaign question, lineage count, round slots and evaluation settings.

```sh
python spiral.py RUN_TAG init --settings config/campaign_settings.example.json
python spiral.py RUN_TAG advance
```

For an existing campaign start with `advance`. Use `status` for a read-only overview. Set `SPIRAL_RUNS_DIR` or pass `--runs-dir DIR` before the subcommand for a custom archive.

## Handle the work returned by advance

- For `kind: agent`, dispatch the named research subagent with its `task_spec` and any `rejection`. Track its stable work ID to avoid duplicate dispatch while it runs. The agent uses `input_command` with the field selectors in its prompt and writes its original JSON to `response_path`. The role owns the scientific decision.
- For `kind: slot`, execute the supplied `argv`. Agents that implement an optimizer work on the assigned `optimize.py`. Evaluation uses the frozen source. Reuse the recorded seed results on retry.
- Call `advance` again when an agent or evaluator finishes. A rejection goes back to the same author and response path. When a human nomination is offered, act only on the researcher's selection with `python spiral.py RUN_TAG nominate NODE_ID`. Run the confirmation work returned by `advance`.
- When `advance` reports `complete`, the campaign is closed. If it reports `blocked`, inspect the campaign record and report the blocking result.

## Experiment order

1. Idea proposes one distinct optimizer per configured lineage (`lineages`). Draft registers its plan, implements the root, and returns its implementation record.
2. The evaluator runs smoke and then the Search seeds. Analyze interprets each root, and Curate summarizes the initialization evidence.
3. Searcher chooses `explore` or `exploit` across the eligible lineages. It selects one analyzed Parent with rounds remaining and assigns a distinct question and an explicit intervention direction to each of the configured `slots`. Improve registers and implements one change per Child on that Parent’s code. The evaluator, Analyze and Curate repeat for each round.
4. All launched seeds settle before Analyze and Debug receive a failure. Successful replicas remain recorded, and only a complete successful panel receives a score. Debug repairs the technical fault while preserving the registered design. Infrastructure failures retry the same evaluation. The evaluator controls the seed panel, budget, batch size and timeout.

The [role files](../../.claude/agents/) define inputs and outputs. For an Analyze response, run the task spec's `validate_command` on the draft before publishing it. The confirmation panel is private. Search roles use the evidence supplied in their request or the task spec's `locate_command`.
