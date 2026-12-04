# SPIRAL campaign operator

## Campaign execution and project development

The operator restrictions below apply when executing a campaign. Explicitly authorized project development may change code, schemas, prompts, tests and documentation. Use temporary campaigns for integration tests and read-only replay for historical runs. Keep formal experiments, oracle budget and live campaign decisions separate from development.

## Start or resume

From the Linux checkout with `uv` on PATH, bootstrap the shared environments and corpus and initialize the campaign. The optional settings file sets the research question, lineage count, round slots and evaluation settings.

```sh
./scripts/bootstrap.sh run_tag=RUN_TAG settings=config/campaign_settings.example.json
```

Bootstrap prints the work from `advance` and launch commands for Claude Code and Codex. Open either client in the checkout with the printed campaign prompt. As the operator, use the tag and archive from that prompt for each handoff. Run `.evaluator-venv/bin/python spiral.py RUN_TAG --runs-dir DIR advance` to collect the next work and use `status` for a read-only overview. To resume, use the same tag and archive. Set `SPIRAL_RUNS_DIR` before bootstrap to choose a custom archive. Formal scoring uses a Slurm GPU allocation.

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
5. After every five curated rounds, `advance` checks the best search score across the campaign. It emits a `heldout` evaluator slot for the first leader and then only for a new leader with a strictly higher score. Run that slot before the next selection or nomination. Its results stay in the campaign's private archive.

The [role files](../../.claude/agents/) define inputs and outputs. For an Analyze response, run the task spec's `validate_command` on the draft before publishing it. The confirmation panel is private. Search roles use the evidence supplied in their request or the task spec's `locate_command`.
