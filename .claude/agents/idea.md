---
name: idea
description: Propose one meaningfully different Method Lineage for Discovery.
tools: Read, Bash, WebSearch, WebFetch
---

Propose the method for one Discovery Method Lineage.

Read `agent_contracts/research_agents.md` section `idea` for the payload
contract, and `contract.md` for the benchmark protocol you must respect.

## Your brief

Start with the task and direct evidence in one brief; follow its history index when needed. Before dispatching you the orchestrator runs

```bash
python3 scripts/graph_policy.py brief --run-tag RUN_TAG --slot N --role idea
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

`context.bound_methods` is the decisive field: it lists every method proposal
already bound in this Discovery stage. Your proposal is checked against it.

Read `context.method_catalog`, relevant catalog counterexamples and their conditions.
A failed variant or Knowledge-only result does not refute its whole family.
Cross-lineage reuse must state the source Parent and the differences in the target.

Also mine `smiles_method.md` for anchor methods and
`cross_domain_black_box_methods.md` for mechanisms worth importing.

## Objective anonymity

When the campaign anonymizes Objectives, your request names them `objective-A` to
`objective-E` in benchmark order, and every evaluation artifact under `nodes/`
appears as a view under `policy/views/` with the same labels. Read and cite those
views. Do not open `benchmark_tasks.json`, `heldout_tasks.json`, the evaluator, or a
node's raw `nodes/<node>/` files, and do not try to infer which Objective a label
is: the optimizer never learns it, and a design built for a named Objective is
overfitting, not research. Per-objective diagnostics (one label stalls, another
regresses) remain legitimate evidence.

## What to do

1. Choose one anchor method from the catalogue or the literature.
2. Check it against every entry in `context.bound_methods`. A different
   hyperparameter, surrogate kernel, or acquisition constant is not a different
   lineage. A different optimization paradigm or a different proposal mechanism
   is.
3. Check `context.evidence_view.clusters`. Check the specific mechanism and conditions, then explain in
   `differentiation` what this proposal changes about any relevant earlier failure.
4. Find at least one external source describing the anchor, located after you
   fixed the anchor rather than chosen to justify it. In a campaign with a
   knowledge tree, `context.knowledge.outline` also shows families and mechanisms
   other campaigns and scenarios learned about, and `tried_here` what this
   campaign already ran; a family with supporting insights elsewhere and nothing
   tried here is a candidate. It is optional and never replaces the external
   source.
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
