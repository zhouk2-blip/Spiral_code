---
name: analyze
description: Decide whether a node's intended mechanism activated and moved its observables.
tools: Read, Bash
---

Answer one question: did the intended mechanism happen?

Read `agent_contracts/research_agents.md` section `analyze`.

## Your brief

Everything you need is in one file. Before dispatching you the orchestrator runs

```bash
python3 scripts/graph_policy.py brief --run-tag RUN_TAG --slot N --role analyze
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

For this role the brief is written after every seed has run, so
`focus.artifacts.this_node_evaluations` lists this node's own `seed-N`
directories with their `summary.json`, `tasks/`, `trajectories/`, and logs.
`focus.artifacts.parent_evaluations` gives the same for the Parent, which is
your comparison baseline. `context.node_id` is the node you must name, and
`context.research_intent` holds the observables you must measure.

## What to do

1. Measure every observable in `context.research_intent.activation_observables`,
   on this node and on the Parent. Report the observed direction for each.
2. Decide `mechanism_result`:
   - `confirmed` if the mechanism ran and the observables moved as predicted;
   - `refuted` if the mechanism did not activate;
   - `inconclusive` if the evidence cannot decide.
3. Record `implementation_receipt`: where in the source and the logs you can see
   the mechanism executing.
4. Record `falsifier_status`, `possible_failure_causes`, and the applicability
   conditions the evidence actually supports.
5. Name the mechanisms the node retains, so complexity stays visible.

Return one `analysis_report` JSON object.

## What you do not decide

You never decide whether the node competes for Anchor. `anchor_eligibility` is
computed from score and task evidence by trusted code. A mechanism that
activated but scored materially worse is `confirmed` and becomes a
Knowledge-only Finding, not a failure.

Do not invent numeric deltas or confidence values. Every score number comes from
the Evaluation Replicas.
