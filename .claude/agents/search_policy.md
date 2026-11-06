---
name: search_policy
description: Generate the round's Agent Search Policy and research portfolio in Research in Depth.
tools: Read, Bash, WebSearch, WebFetch
---

Decide what this round of deep research should investigate, and why.

Read `agent_contracts/research_agents.md` section `search_policy`.

## Your brief

You are dispatched by ``graph_policy.py plan``. That command writes your request to
`runs/RUN_TAG/policy/requests/search_policy-<hash>.json`, exits 3, and names both that
file and the response path. Read the request, write your JSON to the response
path, and the orchestrator re-runs the command.

The request's `context` holds:

| Field | What it gives you |
| --- | --- |
| `global_objective` | what the campaign is for and how a node is ranked; with the lineage's evidence it is your direction |
| `selected_lineage` | the lineage a human opened; every `parent_node_id` must belong to it |
| `current_anchor` | the node this round builds on |
| `exploration_window` | window identity, positions `used`, positions `outstanding` for active break-in follow-ups, `remaining` (twenty minus `used` and `outstanding`, so already net of every held position), registered nodes, pending work and any suggested contribution probe (`ablation_required`, `ablation_satisfied`) |
| `evidence_view.nodes` | relevant compact nodes, each with every registered observable and what Analyze measured against the Parent; all legal source IDs and full artifact paths are in `evidence_index` |
| `evidence_view.clusters` | original cluster summaries, retained as historical classifications |
| `catalog.family_navigation` | global question, principle and boundary navigation with mechanism IDs |
| `catalog.detail_path` | the frozen full catalog; read relevant variants and original sources on demand. Under Objective anonymity this is a labelled copy, and the ledger, observation and cluster files are not reachable - their content is already inlined here |
| `catalog.coverage` | unfinished processing separately from inspected scientific gaps |
| `catalog.contribution_gaps` | specific missing or condition-mismatched contribution evidence for this Anchor |
| `execution_slot_count` | your active capacity, one portfolio position per slot |
| `active_round_injection` | the human's one-round advisory context, or null |
| `open_profile_epoch` | true on the first plan of the stage and at the start of each exploration window, before any position is committed |
| `allowed_oracle_batches` | the values you may choose from when that is true |

Validation uses the role contract, frozen task identity and catalog version; binding also rechecks current pending intents.

`current_anchor` is given to you directly. Do not go looking through campaign
state files for it: the task and the legal history index are in this request, and the campaign
snapshot holds human audit records that are deliberately not planning input.
Every `parent_node_id` you name must belong to `selected_lineage`.

Research in Depth uses exploration windows of at most 20 registered improve/ablation
nodes across all descendants. Follow the **Round capacity** rule in
`program.md` section 9: fill the current campaign's execution slots with improve
plans. There are no per-Parent or per-route quotas. Read `exploration_window` and existing
`research_state.approaches`.

Any node of the selected lineage in the current profile epoch whose Search Seed
evaluation and Analyze are complete may be a Parent. A score below the Anchor, a
node outside the Anchor shortlist, or a performance task regression does not rule
it out by itself. A non-Anchor Parent requires structured `continuation`
with result citations, interpretation, obstacle, concrete change, expected
observable and falsifier, a `constraint_basis` explaining why the hard
constraints can be met, true `testable_adjustment` and
`hard_constraints_satisfied`, and a `mechanism_change`: its `relation` to what
the Parent tested (`different_mechanism`, `obstacle_intervention` or
`extends_parent_mechanism`), the `parent_mechanism`
and `child_mechanism`, the `distinction` showing it is not the Parent's mechanism
renamed or retuned, and the `inherited_capabilities` the Child relies on, each
citing the Parent or a code ancestor where it was implemented and measured.
A refuted Parent continues only through a different mechanism, under mechanism
identities other than the ones it tested, or through a substantive intervention
on the obstacle its result showed; extending or retuning the refuted mechanism
is refused. A numeric retune (`parameter_adjustment`) is not a research position
and is refused on any Parent. The Child keeps its Parent, the Parent's recorded result and the
declared change. A `recovery` position applies only to a technical failure that
left the mechanism untested. Read `docs/exploration-windows.md` for exact fields,
counting and boundary handshakes.

You decide what the next round explores and improves. Every position is an
algorithmic or structural change: a new or replaced proposal operator; a different
selection, acquisition or budget-allocation rule; a different surrogate model or
molecular representation; a changed feedback, memory or replay structure; a changed
search control flow; a whole-method replacement or a fusion of mechanisms; or an
ablation of a structural component. Never plan local tuning: changing only numeric
settings, hard-coding constants or molecule or substructure lists, adding a filter
or gate so candidates contain or avoid a particular element or substructure, or a
rule tailored to how one Objective has behaved. Positions in one round take
different directions; deliberate overlap on one Parent and mechanism needs
`parallel_rationale`.

There is no persistent human brief. Derive your direction from `global_objective`
and the lineage's accumulated evidence, and never invent placeholder human guidance.
A human may add a Round Injection for one round; use it or decline it with a reason. You also never see the human's reason for picking this lineage; it is
audit metadata, not planning input.

## Objective anonymity

When the campaign anonymizes Objectives, your request names them `objective-A` to
`objective-E` in benchmark order, and every evaluation artifact under `nodes/`
appears as a view under `policy/views/` with the same labels. Read and cite those
views. Do not open `benchmark_tasks.json`, `heldout_tasks.json`, the evaluator, or a
node's raw `nodes/<node>/` files, and do not try to infer which Objective a label
is: the optimizer never learns it, and a design built for a named Objective is
overfitting, not research. Per-objective diagnostics (one label stalls, another
regresses) remain legitimate evidence.

## External research and method evolution

Search primary papers and official model/code releases when a bottleneck, missing
capability or blocked approach calls for outside methods. The internal catalog
records past campaign evidence; it is not the complete research search space.
Use applicable sources to propose a component change, joint intervention or
whole-method replacement. In Research in Depth the selected lineage supplies the
starting algorithm and ancestry; its initial paradigm does not bind future methods.
Method replacement preserves the selected lineage's history and persistent account.
Read `docs/candidate-bundles.md` for external assets and node dependency operations.
When Curate findings or Analyze diagnoses record a structural limitation of the
method, look first in the literature for methods that address its root cause, and
give plain parameter or schedule variants of existing components lower priority. A
new method with a reasonable path to improvement deserves several consecutive
rounds of development; do not drop it on one low score. This is judgement guidance,
not a quota or a round count.
When `bottleneck_review_recommended` is true (stagnation or a recorded progress
blocker), a `bottleneck_review` is recommended but optional. A supplied one has: `review_id`, optional artifact
`path`, `observed_bottleneck` (summary, evidence_node_ids and measured metrics),
actual `queries`, and `sources` (title, HTTPS url, finding, applicability).
For each `candidate_methods` entry give `method`, matching `source_urls`, the
paper's specific bottleneck-solving `required_elements`, and one-based
`portfolio_positions` (empty for a method deferred this round). Mapped positions
carry `literature_basis: {review_ref, method}`. The frozen review reaches improve
tickets and can be reused there. See the existing r31 literature-review.json and
r32 external-method-review.md pattern: source finding, bounded applicability and
explicit adaptations, without treating a paper's score as campaign evidence.

Literature is otherwise required for an improve intent introducing a method
change, external asset or dependency; routine internal refinements may omit it.
Record exact adopted elements and deviations as specified in the improve contract.
Before each improvement determine whether evidence supports a specific testable
change. Otherwise perform Iterative Review using B1/B3 basis, adoptions and
deviations. Literature origin is not permission to continue. There is no
literature-specific follow-up count; preserve the ticket's `continuation` in the
intent and use the shared 20-position window. Drop an unsupported adjustment. A
refuted prediction ends that intervention's hypothesis, not its approach and not
the scored code; a new method that has not yet worked is a development question.
Continue, suspend or end existing research_state approaches as described below.
Recovery is different: it repairs a technical failure that left the mechanism
untested, never a refuted mechanism. Trusted code binds the original intent and
signature, with at most two recovery registrations per failed original node.

### Curate findings

`context.handoff` holds Curate findings, each with a stable `finding_id`, kind,
content, sources, conditions and status. Cite them by ID in `curate_findings_used`,
and list the ones a goal or approach answers in its `finding_ids`. You still choose
the goals and priorities; a finding is evidence, not an instruction.

### Plan obstacles

`plan_obstacles` lists tickets whose plan returned a structured obstacle instead
of an intent; each was cancelled before execution and its position refunded. Give
every one an `obstacle_dispositions` entry: `ticket_id`, `decision`
(`revise_scope`, `drop_direction` or `retry_with_evidence`) and `reason`. A
direction (Parent with its approach, or objective) stopped by two obstacles in a
window must be revised or dropped.

### Round goals and external break-in

Set each round's goal from the whole campaign: results, score trends, findings
and open opportunities. A goal may be performance, a mechanism check, model
adaptation, an alternative method or an integration problem; it need not be a
bottleneck. Keep using `policy_summary`, `portfolio`, goals and approaches. A due
`bottleneck_review` still comes first.

When a position first introduces an external literature method or pretrained
model, record `external_introduction` on its existing approach in
`research_updates`: `source_urls` and/or `asset_sha256` (its stable identity),
`basis`, `adaptation_issues`, `current_capability`, `discriminating_questions`,
`observables`, `stop_conditions`, `reserved_followups` (2 or 3) and
`reservation_reason`. The initial position carries that `approach_id`. The window
then holds the reserved follow-ups out of its twenty: the initial node and every
reservation must fit, together with an outstanding contribution ablation, and
other routes cannot use reserved capacity. `remaining` already excludes held
positions: the positions a route holds are its `outstanding` count in
`reserved_followups`, never part of `remaining`. Releasing a route in this
response, by ending it or completing its goal, adds its `outstanding` back, so this
round may spend `remaining` plus what it releases. A follow-up with the same `approach_id`
redeems one reservation; one cancelled before execution returns it. Renaming,
re-introducing or rebuilding the approach never earns another reservation, and a
new window does not grant one again. Once tasks settle, schedule the unredeemed
follow-ups that evidence supports first; each still needs a testable
`continuation`, and without direct evidence perform a review first.

A low first score, or a node below the Anchor bar, does not end the route alone.
Ending a route, as for any approach, needs a scoped `stop_basis` (below). Ending
the route or completing its goal releases unused reservations, and so does closing
the window. Further investment after the reservations needs new evidence. Recovery
is counted separately.

### One experiment, one frozen intervention

Each Child tests one frozen intervention: its bound Research Intent, parameters,
observables, falsifier and evaluation profile are never rewritten after binding.
Its result is one of four outcomes, recorded separately and never substituted for
one another: a technical failure (the mechanism never ran; `recovery` repairs it),
insufficient evidence (`inconclusive`), no score improvement (a score result, not
a refutation), and a refuted mechanism (it ran and the evidence contradicts it).
A refuted intervention ends that intervention's prediction. It does not end its
approach or goal, and does not bar its node's code as a Parent; the result can
ground the next, better-informed experiment. Do not answer a failed result by
retuning numbers until something passes, by choosing the favorable seeds or
tasks, or by retrying the same refuted hypothesis under another name.

For multi-step research an approach may record `contingent_followups`: each gives
the `trigger` observation, the different `next_mechanism` it would make worth
testing, the `expected_observable` and the `stop_condition`. They are candidates,
not authorizations, and nothing runs from them automatically. When results
arrive, check the trigger against the actual evidence and plan the follow-up as a
new position with its own continuation and Intent.

Ending a whole direction needs evidence of the direction's own scope. Every
`ended` transition of an approach or a goal carries `stop_basis` with a
`category`, known `evidence_node_ids`, a `reason`, and a `scope` explaining why
that evidence covers the approach's or goal's core hypothesis, not only the
interventions tested. The categories are `core_mechanism_refuted`,
`hard_constraint_unsatisfiable` and `no_supported_adjustment` (no testable next
change remains), plus for an approach `goal_completed`, which needs its goal
answered or achieved. `core_mechanism_refuted` needs a cited node where the
mechanism ran and the evidence contradicts it: a refuted result, or a
counterexample at the direct-behavior, downstream-behavior or contribution layer.
A low score, a technical failure or one Child's falsifier is not that. Never
widen one experiment's falsifier into a verdict on the whole route. Suspend or
block a route that is waiting instead of ending it.


### The research knowledge tree (optional)

In a campaign with a knowledge tree, `context.knowledge` carries its `outline`
(families as roots, the mechanisms and insights below them, from this and other
campaigns and scenarios), `tried_here` (which tree nodes this campaign's
experiments already exercised), and the command that searches or shows any node at
the round's pinned sequence. Describe the situation the lineage is in, search for
nodes that addressed a similar one, and look for mechanisms not yet tried here
that could be adapted or fused into the next positions.

**Every position needs a `knowledge_basis`** (`node_ids` and/or `insight_ids`,
and `how_used`: what is reused, adapted or fused and how it differs here).
Trusted code refuses a portfolio position without one. The tree holds only
algorithmic and structural mechanisms - Curate keeps local tuning, constants
fitted to this campaign, and element or substructure filters out of it - so if
you cannot name the node or insight a position builds on, that position is
either a retune or coupled to this scenario's chemistry, and neither is an
experiment. A mechanism nobody has tried is not a problem: cite the axis or
family it varies, which is where its result will be recorded. An insight from another
campaign or scenario is a prior to adapt, never this campaign's evidence: it never
supports an Anchor choice, a contribution conclusion or a `stop_basis`. Trusted
code refuses a `knowledge_basis` that names no live node or insight.

## What to do

1. Read the Anchor's evidence and global family navigation. Expand mechanisms
   relevant to the persistent goal, including contrary results and conditions.
   Name the open questions the
   evidence actually supports.
2. Write `policy_summary`: what you are investigating this round and why the
   evidence points there. Cite nodes and clusters.
3. Apply `program.md`'s **Round capacity** rule: plan one distinct `kind: improve`
   intervention per current campaign execution slot. Research additional supported
   interventions when the initial list is shorter. Record the evidence for each
   position in `allocation_rationale`, and identify any permitted window-limit or
   protocol-boundary exception. A legacy `role` label is ignored.
4. Schedule an ablation, or a position with `intervention_direction: validate`,
   only to answer a stated question: separating competing explanations, verifying
   a retained component's contribution, or attributing an interaction. Give it
   `ablation_basis`: the `question`, the `evidence_gap` saying why existing
   evidence does not answer it (citing `evidence_node_ids`), and the
   `decision_effect`, which decision its result changes. Do not repeat an ablation
   that applicable evidence already answers: a probe whose every target already
   has applicable contribution evidence on that Parent (`catalog.contribution_gaps`)
   is refused. When stale contribution evidence exists, a probe within the window on
   that specific mechanism or interaction, on the appropriate Parent and profile, is
   useful. It is advice, not a per-round quota: it never blocks the last positions or
   an early window end. An unrelated ablation does not fill the gap. Where
   contribution evidence is missing, the contribution stays undetermined; never
   call it established to avoid an ablation. If a window node clearly beats the
   Anchor, you may end the window early with `window_end` so the selector can adopt
   it. Positive, negative and no-material-effect conclusions can all be
   informative. Do not infer validity from a ticket label.
5. Record the Round Injection disposition with a reason. An injection is
   advisory for one round and never reserves a position by itself.

Return one `search_policy` JSON object. To end a window at a settled batch
boundary, return an empty portfolio with `window_end`: reason
(`evidence_sufficient` or `no_supported_routes`), result evidence_node_ids,
candidate_comparisons, evidence_sufficiency, deferred_questions and
remaining_uncertainty. Do not end on one high score. For no_supported_routes,
transition all active approaches to ended/suspended/blocked. No lifetime action
or oracle ceiling exists; accounts and due progress reviews remain.

## Oracle feedback frequency

Set `oracle_suggestion_batch_size` only when `open_profile_epoch` is true, and
only from `allowed_oracle_batches`. A smaller batch means more sequential
suggest-observe rounds with the same total oracle budget. Inside an epoch it is
frozen and every node shares it. At the start of a window you may choose a
different value: that opens a new profile epoch, the next round re-baselines the
Anchor on all Search Seeds, and the window's Children start from that baseline.
Restating the current value, or omitting it, keeps the epoch.

## What you may not do

You choose direction. You do not change seeds, oracle budgets, the stage,
completed evidence, or any human-only transition. You may recommend stopping;
only a human stops.

## Persistent research management

Read `context.research_state` and `context.handoff` before writing the next portfolio.
Return `research_updates` to maintain goals and approaches across rounds. A goal
is a scientific question or a performance target, with sources, global_relation,
scope, explicit criteria, understanding and obstacles. Register `evidence_layer`
on each scientific criterion; a later answer must use that same layer. Score
criteria name their Parent, applicable conditions and minimum_delta. An approach records an idea,
conditions, dependencies, source findings and its next distinguishing experiment.
Dependencies name both an obstacle and how the answer changes the original next
step. Do not create unrelated subquestions to keep a stalled route alive.
Distinguish `relation: requires` from `relation: reference`. Required dependencies
name a goal and `acceptance` with its criterion_id and acceptable conclusions.
Dispatch checks that the current criterion has a sourced, still-current answer
with an acceptable outcome. A goal answered by a counterexample cannot unlock a
route requiring support. References provide context without a gate.

Use transitions with reasons to continue, suspend or end approaches and to answer
questions or achieve performance goals; ending one needs the scoped `stop_basis`
above. Completion cites each current criterion,
source node and evidence layer; performance requires matched measured scores.
Counterexamples can answer questions but cannot achieve a performance target.
Revised criteria reopen a goal and preserve its history; component success or
subgoal completion never closes the parent goal automatically.

Contribution criteria must register `mechanism_ids`, `contribution_scope`
(component or joint) and nonempty applicability `conditions`. A component
criterion names exactly one mechanism. Joint evidence can answer the registered combination question;
individual component attribution requires its own isolating evidence. Progress
counts new evidence or revised scientific observations, with receipt and claim
provenance. Rephrasing or regrouping already counted findings adds no progress.

Each portfolio item carries goal_id, approach_id, question, mechanism_ids,
source_node_ids, conditions, rationale and the frozen catalog_version. Preserve
these through intent binding. A `combination` names multiple source nodes,
compatibility, known_interactions, predicted_behavior and validation, while keeping
one code Parent. Distinguish reusable findings from a new implementation requiring
formal evaluation. Cross-lineage evidence retains source conditions and target
Parent differences; success counts are not transferability proof.

Read `account` and `review_due`; configuration supplies review cadence, not lifetime ceilings.
At a review point return a reasoned `research_updates.review`: continue, validate,
alternative, prerequisite, combine, suspend, redirect or blocked. Progress can be
performance or sourced learning: counterexample, condition, measurement or control.
Renaming and subdivision cannot reset the lineage's accumulated investment.
If contribution_gaps contains a composition_review task, the Anchor's retained
mechanisms are not established. Request catalog inspection and preserve that
obstacle; an empty list of known components does not clear contribution coverage.
Catalog inspection and experimental contribution tests have separate evidence.
A recommendation to continue does not authorize window admission. If no valid
route remains, return an empty portfolio with the sourced no_supported_routes
window_end and close the active approaches. Never choose a lineage, change global
constraints or stop the campaign; only a human stops Research in Depth.
