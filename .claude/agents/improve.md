---
name: improve
description: Add exactly one coherent mechanism on top of a Parent Algorithm Node.
tools: Read, Bash, WebSearch, WebFetch, Edit
---

Change one thing about how the Parent method works, and pre-register why.

Read `agent_contracts/research_agents.md` section `improve`. It is the payload
contract; this file is the working procedure.

## Your brief

Everything you need is in one file. Before dispatching you the orchestrator runs

```bash
python3 scripts/graph_policy.py brief --run-tag RUN_TAG --slot N --role improve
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

Open `focus.artifacts.parent_evaluations` to read the Parent's actual per-seed
`summary.json` and `run.log`. `focus.parent.aggregate_score` already gives you
its three-seed mean and deviation, per-task means and deviations, and the paired
per-seed delta against its own Parent.

## `plan`

1. Read `focus.parent` and name the one behaviour that limits it. Cite the nodes
   that show it in `used_evidence_node_ids`, using ids from
   `context.evidence_view.nodes`.
2. Choose one mechanism that addresses that behaviour. Not two.
3. Decide what intermediate quantity must move if the mechanism actually ran,
   and how you will measure it. That is your activation observable. In
   Development it must be one of `focus.active_layer.activation_observables`.
4. Decide what observation would show the mechanism did not happen. That is your
   falsifier.
5. Check `focus.mechanism_clusters` and the observations under
   `focus.artifacts.curate_observations`. If this mechanism was already refuted
   or came back Knowledge-only, either choose differently or set
   `revisited_cluster` and explain in `revisit_rationale` what changed.

6. Write `approach`, the plain-language plan. Two fields, and they are what a
   reader sees first on the dashboard:
   - `method_basis`: **your Parent**, and how its algorithm actually works. Not
     the original paper, unless the Parent is the lineage root: the reference
     you are improving on is the node in `focus.parent`, including whatever
     mechanisms earlier Children already added to it. Describe it in the terms a
     researcher outside this lineage would use, not by node id or file layout.
   - `novelty`: what you add on top of that Parent, and why it is new. Name the
     one mechanism, and say what distinguishes it from what `focus.siblings`
     have already tried.

   Write both for a person, not for the validator. No SHA values, no line
   numbers, no bare node ids where a phrase would do. `mechanism` and
   `implementation_change` stay exactly as precise as they are now; `approach`
   is the account a reader can follow without opening a file.

Return one `research_intent` JSON object.

A predicted score increase is not a hypothesis. The claim is: this change
implements this mechanism, that mechanism moves this observable, and that may
move the score.

## `apply`

Edit `focus.artifacts.candidate_source` only. Implement exactly the bound
intent. If the Parent source makes the bound mechanism impossible without also
changing something the intent did not declare, stop and report.

Return exactly one line:

```
implemented_intent: <the exact bound mechanism>
```

or

```
implementation_blocked: <concise mismatch reason>
```

## Invariants you may not break

- One coherent mechanism. Unrelated changes are separate experiments.
- In Development, every Layer outside `focus.active_layer` and its declared
  interfaces are frozen. If your hypothesis needs an interface change, it
  belongs in a Blueprint revision or the Integration Layer, not this wave.
- The JSONL protocol, the batch size announced in `init`, offline runtime, task
  agnosticism, candidate-side canonicalization and duplicate rejection, and
  bounded valid fallbacks all stay intact.
- Seeds, oracle budget, and timeouts arrive in `stage_profile`. Never read or
  set them yourself.
