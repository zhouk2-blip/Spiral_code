# SPIRAL molecular optimizer contract

Draft, Improve and Debug submit a single `optimize.py` in the worktree named in the task spec. Use the public libraries already installed in the optimizer environment. Candidate execution is offline. The evaluator owns the oracle, benchmark identities, seed panels and budget ledger.

## Benchmark

The evaluator restarts the same algorithm on each of five independent maximization tasks. Each task starts with ten scored molecules. Up to 290 new valid, unique proposals can be evaluated, for a total of 300 oracle evaluations per task. The seed score is the mean of the five final task-best scores. Search compares optimizers across the campaign’s Search seeds.

Generate molecules de novo. The unlabeled corpus can inform the generator. Screening a fixed library, using external model weights or baseline code, importing an oracle, reading benchmark files and carrying labeled state between tasks are outside the implementation scope. Seed the optimizer’s randomness from the supplied seed and respect the assigned device and task timeout.

## `optimize.py` protocol

Implement both commands.

```sh
python optimize.py prepare --corpus PATH --artifact-dir DIR --seed INT --device DEVICE
python optimize.py run --artifact-dir DIR --device DEVICE
```

`prepare` may read the unlabeled corpus and write reusable artifacts only under the given directory. If no preparation is needed, accept the arguments and exit successfully. In `run`, treat prepared artifacts as read-only. Read one JSON object per line from stdin. Write and flush one suggestion per line on stdout. Send diagnostics to stderr.

| Message | How to handle it |
| --- | --- |
| `init` from evaluator | Read `protocol_version`, `seed`, `suggestion_batch_size`, `initial_observations` (SMILES and score), `budget_remaining`, `corpus_path`, `artifact_dir` and `device`. Initialize task-local state and send the first batch. |
| `suggest` from optimizer | Send `{"type":"suggest","smiles":[...]}` with exactly the announced number of SMILES strings, including the last batch. For registered observables, record the values behind the decision before its scores arrive. The evaluator saves the suggestion alongside its subsequent feedback. |
| `observe` from evaluator | Update state from `accepted` entries (`smiles`, `canonical_smiles`, `score`), `rejected` entries (`smiles`, `reason`), `evaluations_used`, `budget_remaining` and `best_so_far`. Send the next batch while budget remains. At zero, wait for `stop`. |
| `stop` from evaluator | Exit successfully without another line on stdout. |

Identity is canonical isomeric SMILES. Invalid molecules, duplicates (including within the batch) and valid molecules beyond the remaining budget are returned as `invalid`, `duplicate` or `budget_full` and do not consume oracle calls. A malformed suggestion, an early exit, exceeding the proposal limit or a timeout can fail the run. The operator schedules smoke and formal evaluation.

## Plan obstacle

In an author’s `plan` phase, if the assigned experiment cannot be carried out as specified, return a single `plan_obstacle` object. Set `obstacle` to `infeasible`, `insufficient_evidence` or `requires_scope_change`. State the concrete reason in `explanation`, cite known `evidence_node_ids`, describe the smallest `requested_change`, and list the affected `blocked_fields` (for example `parent`, `goal`, `mechanism_targets`, `assets` or `budget`).

## Implementation receipt

In `apply`, write one `implementation_record` to the supplied `response_path`, outside the optimizer worktree. Read `/ticket_id` and `/intent_hash` with the supplied `input_command`. For Debug the issued hash identifies the bound repair.

```json
{
  "ticket_id": "<issued ticket>",
  "intent_hash": "<issued hash>",
  "status": "implemented",
  "changes": [{"path": "optimize.py", "locator": "<literal source text>", "summary": "<what this code implements>"}],
  "observable_sources": [{"observable": "<exact registered name>", "path": "optimize.py", "locator": "<literal source text>"}],
  "deviations": [],
  "missing": []
}
```

Give a real source locator for every change and every registered observable. List any deviations and missing work accurately. Only a completed implementation can proceed to evaluation. If the response is rejected, correct the working source or receipt and resubmit at the same path.
