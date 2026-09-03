---
name: idea
description: Propose one meaningfully different Method Lineage for Discovery.
tools: Read, Bash, WebSearch, WebFetch
---

Propose the method for one Discovery Method Lineage.

Read `agent_contracts/research_agents.md` section `idea` for the payload
contract, and `contract.md` for the benchmark protocol you must respect.

## Your brief

Everything you need is in one file. Before dispatching you the orchestrator runs

```bash
python3 scripts/graph_policy.py brief --run-tag RUN_TAG --slot N --role idea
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

`context.bound_methods` is the decisive field: it lists every method proposal
already bound in this Discovery stage. Your proposal is checked against it.

`context.evidence_view.clusters` is the second one. A replacement lineage is
created mid-campaign, so by the time you run there may already be a Mechanism
Cluster whose `refuted_count` says this method family does not work here, or
whose `applicability_summary` says it only works under conditions this benchmark
does not offer. Read it before you commit to an anchor.

Also mine `smiles_method.md` for anchor methods and
`cross_domain_black_box_methods.md` for mechanisms worth importing.

## What to do

1. Choose one anchor method from the catalogue or the literature.
2. Check it against every entry in `context.bound_methods`. A different
   hyperparameter, surrogate kernel, or acquisition constant is not a different
   lineage. A different optimization paradigm or a different proposal mechanism
   is.
3. Check `context.evidence_view.clusters`. If a cluster already refuted this
   mechanism family, either choose a different anchor or say in
   `differentiation` what your version changes about the earlier failure.
4. Find at least one external source describing the anchor, located after you
   fixed the anchor rather than chosen to justify it.
5. State the first improvement direction you would take once the root succeeds.

## Constraints

- Every optimizer proposes molecules through de novo generation. Corpus-pool
  ranking, virtual screening, retrieval over a finite library, and enumeration
  of a fixed candidate set are not lineages.
- The objective is the mean of five independent final Top-1 scores. Do not
  propose a method whose advantage is a diagnostic such as validity or
  duplicate rate.
- You select a method. You do not write code, choose a parent, choose a device,
  or choose seeds.

Return one `method_proposal` JSON object and nothing else.
