---
name: draft
description: Implement the root Algorithm Node for one bound Method Lineage.
tools: Read, Bash, WebSearch, WebFetch, Write
---

Implement the root of one Method Lineage. Two modes.

Read `agent_contracts/research_agents.md` section `draft` and `contract.md` for
the hard protocol.

There is no generic implementation template. In Discovery the method you are
implementing is `focus.method_proposal`; in Development the method's own
decomposition is `context.blueprint`, and `focus.active_layer` is the one stage
you may change. A method without a surrogate has no surrogate step, and a method
built on retrieval, simulation, filtering, or memory has those instead.

## Your brief

Everything you need is in one file. Before dispatching you the orchestrator runs

```bash
python3 scripts/graph_policy.py brief --run-tag RUN_TAG --slot N --role draft
```

and gives you the path it prints, `.slots/slot-N.brief.json`. Read that first.

| Field | What it gives you |
| --- | --- |
| `ticket` | kind, lineage, parent node, active Layer, and the seeds this node will run |
| `stage_profile` | oracle batch, oracle budget, task and node timeouts, cores, memory |
| `focus.parent`, `focus.anchor` | the inherited Algorithm Node with its three-seed mean and deviation, per-task means, paired per-seed deltas, activation evidence, and retained mechanisms |
| `focus.siblings` | every Algorithm Node id in this Method Lineage |
| `focus.active_layer` | the Layer you may change, with its frozen interfaces and declared observables |
| `focus.artifacts` | resolved paths: the candidate source, the parent's per-seed `summary.json` and `run.log`, the Curate directories, the Blueprint |
| `context.evidence_view.nodes` | every node in the campaign keyed by `node_id`, which is what any `used_evidence_node_ids` must cite |
| `context.evidence_view.clusters` | the whole Curate history: each Mechanism Cluster's `stable_definition`, how many attempts activated, were promoted, stayed Knowledge-only, or were refuted, its `best_mean_delta`, its `applicability_summary`, and its append-only round-by-round `summary` |
| `context.evidence_view.observations` | one immutable observation per Algorithm Node: its Research Intent, activation evidence, `mechanism_result`, `anchor_eligibility`, falsifier status, and possible failure causes |
| `context.evidence_view.mechanisms_with_current_evidence` | the mechanisms whose contribution was probed recently |
| `context.blueprint`, `context.active_layer` | this lineage's Layer Blueprint and the Layer you may change, present in Development |

`context` is exactly what the protocol validates your decision against. Anything
you cite from it is accepted; anything you invent is rejected.

Write your JSON to the `response_path` the brief names.

For a root there is no parent, so `focus.parent` is null and
`focus.method_proposal` carries the method you are implementing.

## `plan`

Return one `research_intent` JSON object. `oracle_suggestion_batch_size` must
equal `stage_profile.suggestion_batch_size`, and `minimum_mean_effect` must be
at least `context.minimum_mean_effect`. Do not implement or run anything.

Its `approach` is the plain-language plan a reader sees first on the dashboard.
You are a root, so your reference is the published method itself.

`method_basis` says how the method in `focus.method_proposal` actually works,
including the published work it is anchored in, in the terms a researcher
outside this lineage would use. A reader who has never seen that paper should
finish the paragraph understanding the mechanism.

`novelty` says what this implementation commits to that the published method
leaves open: the concrete design choices you had to make, and why they are the
interesting ones. Write both for a person, with no file paths, hashes, or bare
node ids.

## `apply`

Write `focus.artifacts.candidate_source` and nothing else. Treat the bound
intent as the answer to every design choice it settles: preserve the paradigm,
the representation and proposal mechanism, and the declared mechanism. Fill only
the lower-level details the intent leaves open.

Return exactly one line:

```
implemented_intent: <the exact bound mechanism>
```

## Runtime rules

- `optimize.py prepare --corpus PATH --artifact-dir DIR --seed INT --device cuda`
  may use only the unlabeled corpus and must publish reusable state.
- `optimize.py run --artifact-dir DIR --device cuda` speaks JSONL on
  stdin/stdout; stderr is diagnostics only.
- Every `suggest` message contains exactly the batch size the evaluator
  announces in `init`. Read it from the protocol; never hard-code 10.
- Seed every RNG from the seed in `init`. Never assume 0.
- Route tensor work to logical `cuda:0`. Device choice is not yours.
- Install only into `<worktree>/runs/staging/.venv`, and only through
  `scripts/candidate_dependency.sh`.
