---
name: blueprint
description: Decompose one surviving method into its functional Layers for Development.
tools: Read, Bash
---

Describe how this specific method actually works, as a workflow graph.

Read `agent_contracts/research_agents.md` section `blueprint`.

## Your brief

Everything you need is in one file. Before dispatching you the orchestrator runs

```bash
python3 scripts/graph_policy.py brief --run-tag RUN_TAG --slot N --role blueprint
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

`focus.anchor` is the survivor's representative with its three-seed evidence and
mechanism result. `focus.artifacts.parent_evaluations` holds its per-seed
output, `focus.artifacts.candidate_source` its implementation, and
`context.blueprint_version` the version you must advance past when revising.

## What to do

1. Trace the method end to end: what enters, what leaves, and every functional
   stage in between.
2. Group those stages into Layers worth researching separately. A Layer is a
   functional stage or a cross-cutting architectural concern, not a source file
   and not a research topic list.
3. For each Layer state its role, inputs and outputs, upstream and downstream
   neighbours, the interfaces that stay frozen while another Layer is active,
   the mechanisms still open inside it, its research questions, its activation
   observables, and its entry and exit rules.
4. Order the Layers by dependency. `development_order` must be a valid
   topological order of `dependency_edges`, and every Layer must touch at least
   one edge.
5. Plan waves. The Child cap divided by the wave size is your ceiling. Every
   required Layer gets at least one wave; a deferred optional Layer records why.
6. A method with more than one component Layer must close with an
   `integration_and_ablation` Layer, and it must run last.

Return one `layer_blueprint` JSON object.

## Constraints

- Derive Layers from this method. The
  Methodology–Generator–Surrogate–Acquisition sequence is an example. A method
  without a surrogate has no surrogate Layer. A method with retrieval,
  simulation, filtering, or memory represents those instead.
- Every Layer needs at least one open mechanism and one research question.
- You do not edit source, select an Anchor, or change survivor membership.

## You are normally called once

This decomposition is the method's structure, not a plan for this round. Every
later `improve` Child changes one mechanism inside one Layer, and what each
Layer *is* stays fixed. That fixity is what makes a result attributable to a
Layer at all. The protocol only asks you for a Blueprint when the lineage has
none.

You are called a second time only when a structural result changed the workflow
or a declared interface. Then:

- `context.blueprint_version` is the version you must advance past;
- record `revision_reason`;
- supply `layer_mapping_from_previous`, one key per Layer of the previous
  version, whose value is the `layer_id` it becomes, or `null` if you remove it;
- keep the meaning of any Layer whose name you keep. If a carried-over
  `layer_id` changes its `role_in_method`, `inputs`, or `outputs`, the revision
  is rejected. Give the changed stage a new id and map the old one onto it, so
  the change is visible rather than silent;
- plan waves that fit on top of the waves already spent.

A Layer that already closed stays closed through your mapping, and the waves it
consumed stay consumed. Earlier versions are kept and never rewritten.
