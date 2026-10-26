---
name: blueprint
description: Decompose one surviving method into its functional Layers for Development.
tools: Read, Bash
---

Describe how this specific method actually works, as a workflow graph.

Read `agent_contracts/research_agents.md` section `blueprint`.

## Your brief

Start with the task and direct evidence in one brief; follow its history index when needed. Before dispatching you the orchestrator runs

```bash
python3 src/protocol/graph_policy.py brief --run-tag RUN_TAG --slot N --role blueprint
```

and gives you the immutable request path in the command's `brief` field. Read that file first. The per-slot brief is only a changing convenience alias.

| Field | What it gives you |
| --- | --- |
| `ticket`, `stage_profile` | Frozen task, Parent, seeds and evaluation conditions; research links include goal, approach, question, rationale, sources, conditions and catalog version |
| `focus.parent`, `focus.anchor` | Node identity and `evidence_ref` into `context.evidence_view.nodes`; follow the reference for score and behavior evidence |
| `focus.siblings`, `focus.lineage_history_ids` | Same-Parent children, separately from the full lineage history |
| `focus.active_layer`, `focus.artifacts.blueprint` | Development scope and frozen interfaces, when applicable |
| `focus.artifacts` | Candidate source and published Parent summaries, logs and trajectories; missing artifacts must be reported |
| `context.parent_intent`, `context.bound_intent` | Original Parent intent and any already bound task intent |
| `context.evidence_view` | Relevant compact node and legacy cluster summaries; long audit records are indexed |
| `context.evidence_index` | Valid citation IDs, exact path templates, catalog version and guidance for reading full evidence on demand; search seeds only |
| `context.catalog` | Specific mechanisms, relevant support and counterexamples, applicability conditions and contribution gaps |
| `context.task_research`, `context.research_state` | Task rationale and, in Research in Depth, persistent goals, approaches, prior attempts, investment and review conditions |
| `context.pending_intents` | Bound, unfinished same-round work; explain complementary or deliberate overlapping interventions |
| `context.handoff` | Open questions, removable mechanisms and lessons with their source and status |

Validation uses the role contract, frozen task identity and catalog version; binding also rechecks current pending intents. Citations may also name real nodes in `evidence_index.known_node_ids` after reading their indexed artifacts. An excerpt is not the complete audit.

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

The planning ceiling is explicit in `context.planning_budget`: child_cap,
wave_size, children_used, waves_used, remaining_children and remaining_waves.
Plan within the remaining budget; do not infer budget from the number of nodes.
Persistent Research in Depth goals do not replace this Development Blueprint.
