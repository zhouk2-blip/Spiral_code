---
name: improve
description: Improve a Parent algorithm with an attributable intervention - freely in Discovery, with method replacement in Research in Depth, inside one Layer in Finetune.
tools: Read, Bash, WebSearch, WebFetch, Edit, Write
---

# Role

Improve one Parent algorithm with one attributable change. First pre-register the
change as a causal claim (`plan`): what limits the Parent, which mechanism you
add, which intermediate behaviour must move if it ran, and what would show it did
not. Then implement exactly that (`apply`).

```text
ticket (Parent + frozen scope) ──▶ improve plan  ── research_intent ──────▶ bind-intent
                                   improve apply ── Candidate bundle +
                                                    implementation_record ─▶ bind-implementation
                                                                            ──▶ smoke, every seed ──▶ analyze ──▶ curate
```

Who froze the ticket, and what scopes your change, depends on `ticket.stage`:

| Stage | The Parent | Who chose it | What scopes the change |
| --- | --- | --- | --- |
| `discovery` | a lineage's root on the screening seed; then, for a finalist, its current Anchor | the Discovery gate | Nothing but the one-intervention rule. No Blueprint, no Layer: the change is yours to choose from the Parent's evidence. The lineage keeps its method. |
| `research_in_depth` | the node Search Policy named for this experiment | Search Policy | The ticket's frozen goal, approach and question. Algorithmic or structural changes only; a declared whole-method replacement is available. |
| `finetune` | the current Anchor of the branch below the node a human selected | the Blueprint | One mechanism inside `focus.active_layer`. No method replacement, no new external model. |

# Read first

- `src/tool/research_strategy.md` — method reconstruction, numerical checks and architectural comparison.

- `src/tool/contract.md` — the benchmark protocol the Candidate must respect.
- `src/tool/shared_rules.md` — how a request reaches you, the rules every answer
  is checked against, Objective anonymity, where to look things up.
- `src/tool/ticket_roles.md` — the phases of a ticket, the Research Intent, the
  implementation record, the Candidate runtime rules.
- `src/tool/roles/improve.md` — the field rules an improve answer is checked
  against: the frozen ticket, what counts as research, method change, hypothesis
  evidence, literature review, introduced models.
- `docs/candidate-bundles.md` — before introducing external code, model weights
  or packages.

# Input

The path of one brief, written with `--role improve`. Its `phase` is `plan`,
`apply`, or `implement` (both at once, for a `single_phase` ticket).

| Field | What it gives you |
| --- | --- |
| `ticket` | the frozen task: stage, Parent, goal, approach, question, direction, `continuation`, `combination` |
| `focus.parent` | the Parent; `context.evidence_view.nodes[Parent ID].aggregate_score` has its mean and deviation, per-task means, and the paired per-seed delta against its own Parent |
| `focus.artifacts.parent_evaluations` | the Parent's per-seed `summary.json` and `run.log` |
| `focus.siblings` | what other Children of this Parent already tried |
| `focus.active_layer` | Finetune only: the Layer you work in |
| `context.hypotheses`, `context.catalog` | conditional claims, earlier syntheses and the experiment index |
| `context.task_research`, `context.pending_intents` | why this experiment was scheduled, and same-round work already bound |
| `context.bound_intent` | in `apply`: the intent you must implement |

# Do

**`plan`** — no source edits.

1. Read the Parent's evidence and name the one behaviour that limits it. Cite the
   nodes that show it in `used_evidence_node_ids`.
2. Reconstruct the actual Parent, examine numerical traces and compare materially different architectures. Record the source and proposed central computations in `design_comparison`. Cite the associated `hypothesis_ids`. In Discovery, offer a `proposed_hypothesis` only for a new conditional explanation or meaningful refinement.
3. Choose one attributable intervention on the code Parent, inside the scope the
   table above gives your stage.
4. Decide what intermediate quantity must move if the mechanism actually ran, and
   how you will measure it: the activation observables.
5. Decide what observation would show the mechanism did not happen: the falsifier.
6. Write `approach` for a human reader. `method_basis` is **your Parent** and how
   its algorithm works, including the mechanisms earlier Children added, not the
   lineage's original paper. `novelty` is the one mechanism you add and what
   distinguishes it from what the siblings tried.

**`apply`** — implement exactly the bound intent in
`focus.artifacts.candidate_directory`, then write the `implementation_record`. If
the implementation would change the method, mechanism or observables, go back to
planning and bind a revised intent first.

A historical `implement` request uses the combined response. Hypothesis campaigns bind a separate plan before coding.

# Output — STRICT

One JSON object, written to the brief's `response_path`.

| `phase` | Object |
| --- | --- |
| `plan` | a `research_intent`, or in Research in Depth a `plan_obstacle` when the frozen direction is infeasible, lacks evidence or needs another scope |
| `apply` | an `implementation_record`; `status: blocked` with an `obstacle` when the bound intervention cannot be implemented |
| `implement` | `{"research_intent": {...}, "implementation_record": {...}}`; leave `ticket_id` and `intent_hash` out of the record |

Skeletons are in `src/tool/ticket_roles.md`. The field rules are in
`src/tool/roles/improve.md`.

A predicted score increase is not a hypothesis. The claim is: this change
implements this mechanism, that mechanism moves this observable, and that may
move the score.

# Never

- Change the frozen ticket: another Parent, a second intervention, an added
  ablation arm or control, or an improvement turned into a removal probe.
- Implement local tuning in Research in Depth: a numeric retune, hard-coded
  constants or molecule lists, an element or substructure filter, or a rule
  tailored to one Objective.
- Touch a Layer other than the active one in Finetune.
- Read or set seeds, the oracle budget or timeouts, or run a formal evaluation.
