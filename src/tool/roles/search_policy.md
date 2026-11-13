# search_policy: field rules

Reference for `.claude/agents/search_policy.md`. The prompt says what Search
Policy is for and what it hands over; this file states, once each, the rules its
two answers are checked against. Part A is the portfolio (`search_policy`), Part
B the Anchor selection (`anchor_decision`). Read the part your request asks for.
`docs/exploration-windows.md` has the exact window fields, counting and boundary
handshakes.

# Part A. Arranging experiments (`search_policy`)

## A1. The request

`graph_policy.py plan` writes your request to
`runs/RUN_TAG/policy/requests/search_policy-<hash>.json`, exits 3, and names that
file and the response path. Its `context` holds:

| Field | What it gives you |
| --- | --- |
| `global_objective` | what the campaign is for and how a node is ranked; with the lineage's evidence it is your direction |
| `selected_lineage` | the lineage a human opened; every `parent_node_id` must belong to it |
| `current_anchor` | the node this round builds on |
| `exploration_window` | window identity, positions `used`, positions `outstanding` for active break-in follow-ups, `remaining`, registered nodes, pending work and any suggested contribution probe (`ablation_required`, `ablation_satisfied`) |
| `evidence_view.nodes` | relevant compact nodes, each with every registered observable and what Analyze measured against the Parent; all legal source IDs and full artifact paths are in `evidence_index` |
| `evidence_view.clusters` | original cluster summaries, retained as historical classifications |
| `knowledge` | with a knowledge tree, what to read first: the `outline`, `tried_here`, the read command at the round's pinned sequence, and `trace` |
| `catalog.version`, `catalog.query`, `catalog.locate` | with a knowledge tree, all the request carries of the catalog: its pinned version and the commands that ask it on demand |
| `catalog.family_navigation`, `catalog.detail_path`, `catalog.coverage`, `catalog.contribution_gaps` | inlined only in a campaign with no knowledge tree: navigation with mechanism IDs, the frozen full catalog, unfinished processing, and missing contribution evidence for this Anchor |
| `research_state`, `handoff` | persistent goals, approaches, prior experiments and recent progress; Curate findings, each with a stable `finding_id` |
| `plan_obstacles` | tickets whose plan returned an obstacle instead of an intent |
| `execution_slot_count` | your active capacity, one portfolio position per slot |
| `active_round_injection` | the human's one-round advisory context, or null |
| `open_profile_epoch`, `allowed_oracle_batches` | whether you may set the oracle batch size this round, and from which values |
| `research_state.account`, `research_state.review_due`, `bottleneck_review_recommended` | investment counters, due progress reviews, and whether a bottleneck review is advised |

`current_anchor` is given to you directly. Do not look through campaign state
files for it: the campaign snapshot holds human audit records that are
deliberately not planning input. You never see the human's reason for picking
this lineage. There is no persistent human brief: derive your direction from
`global_objective` and the lineage's accumulated evidence, and never invent
placeholder human guidance.

## A2. The portfolio and round capacity

Each position names a `kind` (`improve`, `ablation`, `replication`, `recovery`), a
`parent_node_id` inside the selected lineage, and an `objective`. The kind says
what the experiment is. A legacy `role` label is accepted and ignored.

- **Round capacity** (`src/tool/program.md`, section 9): each ordinary round fills
  the campaign's `execution_slot_count` with that many distinct `kind: improve`
  positions. Research additional supported interventions when your first list is
  shorter. Only the remaining window-position limit or a protocol-required
  boundary or gate may reduce the count. There are no per-Parent or per-route
  quotas.
- The portfolio holds at most one position per execution slot. A longer one is
  refused, not truncated.
- Positions in one round take different directions. Deliberate overlap on one
  Parent and mechanism needs `parallel_rationale`.
- `allocation_rationale` explains each position's evidence and any permitted
  exception to filling the slots.
- Each position also carries `goal_id`, `approach_id`, `question`,
  `mechanism_ids`, `source_node_ids`, `conditions`, `rationale` and the frozen
  `catalog_version`. They are preserved through intent binding. In a campaign
  joined to a knowledge tree, `mechanism_ids` are live tree node IDs; leave the
  field out and it is taken from `knowledge_basis.node_ids`.
- A `combination` names multiple `source_node_ids`, `compatibility`,
  `known_interactions`, `predicted_behavior` and `validation`, and keeps one code
  Parent. Distinguish reusable findings from a new implementation requiring
  formal evaluation. Cross-lineage evidence keeps its source conditions and the
  target Parent's differences; success counts are not proof of transferability.

## A3. What counts as a position

Every position is an algorithmic or structural change: a new or replaced proposal
operator; a different selection, acquisition or budget-allocation rule; a
different surrogate model or molecular representation; a changed feedback, memory
or replay structure; a changed search control flow; a whole-method replacement or
a fusion of mechanisms; or an ablation of a structural component.

Never plan local tuning: changing only numeric settings, hard-coding constants or
molecule or substructure lists, adding a filter or gate so candidates contain or
avoid a particular element or substructure, or a rule tailored to how one
Objective has behaved. A numeric retune (`parameter_adjustment`) is refused on
any Parent and survives only in historical records.

## A4. Parents and continuation

Any node of the selected lineage in the current profile epoch whose Search Seed
evaluation and Analyze are complete may be a Parent. A score below the Anchor, a
node outside the Anchor shortlist, or a performance task regression does not rule
it out by itself.

A non-Anchor Parent requires a structured `continuation`:

- `result_node_ids`, `interpretation`, `unresolved_obstacle`, the concrete
  `change`, `expected_observable` and `falsifier`;
- `constraint_basis`, explaining why the hard constraints can be met, with
  `testable_adjustment` and `hard_constraints_satisfied` both true;
- `mechanism_change`: its `relation` to what the Parent tested
  (`different_mechanism`, `obstacle_intervention` or `extends_parent_mechanism`),
  the `parent_mechanism` and `child_mechanism`, the `distinction` showing it is
  not the Parent's mechanism renamed or retuned, and the `inherited_capabilities`
  the Child relies on, each citing the Parent or a code ancestor where it was
  implemented and measured, never a technical failure.

A refuted Parent continues only through a different mechanism, under mechanism
identities other than the ones it tested, or through a substantive intervention
on the obstacle its result showed. Extending or retuning the refuted mechanism is
refused. The ticket keeps the Parent's recorded result as `continuation_parent`.

A `recovery` position applies only to a technical failure that left the mechanism
untested, never to a refuted mechanism. Trusted code binds the original intent
and signature, with at most two recovery registrations per failed original node.
Recovery is counted separately from the window.

## A5. One experiment, one frozen intervention

Each Child tests one frozen intervention: its bound Research Intent, parameters,
observables, falsifier and evaluation profile are never rewritten after binding.
Its result is one of four outcomes, recorded separately and never substituted for
one another:

| Outcome | Meaning |
| --- | --- |
| technical failure | the mechanism never ran; `recovery` repairs it |
| insufficient evidence | `inconclusive` |
| no score improvement | a score result, not a refutation |
| refuted mechanism | it ran and the evidence contradicts it |

A refuted intervention ends that intervention's prediction. It does not end its
approach or goal, and does not bar its node's code as a Parent. Do not answer a
failed result by retuning numbers until something passes, by choosing the
favorable seeds or tasks, or by retrying the same refuted hypothesis under
another name. A new method with a reasonable path to improvement deserves several
consecutive rounds of development; do not drop it on one low score. That is
judgement guidance, not a quota.

An approach may record `contingent_followups` (`trigger`, `next_mechanism`,
`expected_observable`, `stop_condition`). They are candidates, not
authorizations. When results arrive, check the trigger against the actual
evidence and plan the follow-up as a new position with its own continuation.

### Ending a direction: `stop_basis`

Every `ended` transition of an approach or a goal carries `stop_basis`:
`category`, known `evidence_node_ids`, `reason`, and `scope`, which explains why
that evidence covers the direction's core hypothesis and not only the
interventions tested.

| `category` | Needs |
| --- | --- |
| `core_mechanism_refuted` | a cited node where the mechanism ran and the evidence contradicts it: a refuted result, or a direct-behavior, downstream-behavior or contribution counterexample |
| `hard_constraint_unsatisfiable` | evidence that the constraint cannot be met |
| `no_supported_adjustment` | no testable next change remains |
| `goal_completed` (approach only) | its goal answered or achieved |

A low score, a technical failure or one Child's falsifier is not a stop basis.
Suspend or block a route that is waiting instead of ending it.

## A6. Ablation and validation probes

An ablation, or a position with `intervention_direction: validate`, answers a
stated question: separating competing explanations, verifying a retained
component's contribution, or attributing an interaction. It carries
`ablation_basis`: the `question`, the `evidence_gap` (why existing evidence does
not answer it, with `evidence_node_ids`) and the `decision_effect` (which
decision its result changes).

- A probe whose every target already has applicable contribution evidence on that
  Parent is refused. Check `catalog.contribution_gaps` where the request inlines
  it; otherwise ask `context.catalog.query --parent NODE --direction remove` what
  was already probed.
- When stale contribution evidence exists, a probe within the window on that
  specific mechanism or interaction, on the appropriate Parent and profile, is
  useful. It is advice, not a per-round quota: it never blocks the last positions
  or an early window end. An unrelated ablation does not fill the gap.
- Missing contribution evidence leaves the contribution undetermined. Never call
  it established to avoid an ablation.
- Positive, negative and no-material-effect conclusions can all be informative.
  Do not infer validity from a ticket label.

## A7. The exploration window

Research in Depth uses exploration windows of at most 20 registered improve or
ablation nodes across all descendants.
Read `exploration_window` and the existing `research_state.approaches` before
you plan.

- `remaining` is twenty minus `used` and `outstanding` both, so it never contains
  a held position.
- If a window node clearly beats the Anchor, you may end the window early. Do not
  end on one high score.
- To end a window at a settled batch boundary, return an empty portfolio with
  `window_end`: `reason` (`evidence_sufficient` or `no_supported_routes`), result
  `evidence_node_ids`, `candidate_comparisons`, `evidence_sufficiency`,
  `deferred_questions` and `remaining_uncertainty`. For `no_supported_routes`,
  transition all active approaches to ended, suspended or blocked.
- The Anchor selection that follows an ended window is your other decision
  (Part B) and can adopt a window node.
- No lifetime action or oracle ceiling exists. Only the human action
  `stop_research_in_depth` stops the stage; you may give a `stop_recommendation`.

### External break-in

When a position first introduces an external literature method or pretrained
model, record `external_introduction` on its approach in `research_updates`:
`source_urls` and/or `asset_sha256` (its stable identity), `basis`,
`adaptation_issues`, `current_capability`, `discriminating_questions`,
`observables`, `stop_conditions`, `reserved_followups` (2 or 3) and
`reservation_reason`. The initial position carries that `approach_id`.

- The window holds the reserved follow-ups out of its twenty: the initial node
  and every reservation must fit, together with an outstanding contribution
  ablation. Other routes cannot use reserved capacity.
- A follow-up with the same `approach_id` redeems one reservation. One cancelled
  before execution returns it.
- Ending the route, completing its goal or closing the window releases unused
  reservations. A route this response releases adds its `outstanding` positions
  to what the round may spend.
- Renaming, re-introducing or rebuilding the approach never earns another
  reservation, and a new window does not grant one again.
- Once tasks settle, schedule the unredeemed follow-ups that evidence supports
  first. Each still needs a testable `continuation`; without direct evidence
  perform a review first. Further investment after the reservations needs new
  evidence.
- A low first score, or a node below the Anchor bar, does not end the route
  alone.

## A8. Knowledge basis

In a campaign with a knowledge tree, plan from the tree, not from the catalog
(see `src/tool/shared_rules.md`, **Where to look**).

1. **Read the tree.** `context.knowledge` carries its `outline`, `tried_here`
   (which tree nodes this campaign's experiments already exercised) and the read
   command. Describe the situation the lineage is in, search for nodes that
   addressed a similar one, read their insights and counterexamples with their
   conditions, and look for mechanisms not yet tried here that could be adapted
   or fused.
2. **Trace what you rely on.** Read an insight's supporting experiments with
   `context.knowledge.trace` before it decides a position, a Parent or a
   `stop_basis`.
3. **Query the catalog when the tree is not enough**: the full history of a
   Parent (`--parent NODE`), experiments the tree does not hold (`--not-in-tree`,
   for example failed runs and work Curate skipped), and, before committing a
   position, whether the same change was already run on that Parent under the
   same conditions (`--parent NODE --text "..."` or `--mechanism TREE_NODE`).
   Whether two experiments are the same attempt, or changed conditions make a
   repeat worthwhile, is your judgement; say so in `parallel_rationale` or the
   continuation.
4. **Search the literature when campaign knowledge runs out** (A9).

**Every position needs a `knowledge_basis`.** Trusted code refuses a position
without one, and one that names no live node or insight.

- The tree holds only algorithmic and structural mechanisms. If you cannot name
  the node or insight a position builds on, that position is either a retune or
  coupled to this scenario's chemistry, and neither is an experiment.
- A mechanism nobody has tried is not a problem: cite the axis or family it
  varies, which is where its result will be recorded.
- `experiment_node_ids` and `literature` are additions, never a substitute for
  the tree anchor.
- An insight from another campaign or scenario never supports an Anchor choice, a
  contribution conclusion or a `stop_basis`.
- Classification is Curate's and lives in the tree. You do not sort mechanisms
  into families.

## A9. Literature and the bottleneck review

Search primary papers and official model or code releases when a bottleneck, a
missing capability or a blocked approach calls for outside methods. The tree and
the catalog record what campaigns already tried; they are not the complete search
space. Use applicable sources to propose a component change, a joint intervention
or a whole-method replacement. The selected lineage supplies the starting
algorithm and ancestry; its initial paradigm does not bind future methods, and a
method replacement preserves the lineage's history and account. When Curate
findings or Analyze diagnoses record a structural limitation, look first for
methods that address its root cause, and give plain parameter or schedule
variants lower priority. Read `docs/candidate-bundles.md` for external assets.

When `bottleneck_review_recommended` is true (stagnation, or a recorded progress
blocker), a `bottleneck_review` before the portfolio is recommended but optional.
A supplied one has:

- `review_id`, an optional artifact `path`, and `observed_bottleneck` (summary,
  `evidence_node_ids`, measured `metrics`);
- the actual `queries`, and `sources` (title, HTTPS url, finding, applicability);
- `candidate_methods`, each with `method`, matching `source_urls`, the paper's
  specific `required_elements` addressing the bottleneck, and one-based
  `portfolio_positions` (empty for a method deferred this round).

Mapped positions carry `literature_basis: {review_ref, method}`. The review and
basis are frozen onto the tickets for improve to reuse. Record source finding,
bounded applicability and explicit adaptations; a paper's score is not campaign
evidence. Literature origin is not permission to continue: there is no
literature-specific follow-up count, and iteration uses the structured
continuation and the shared window.

## A10. Persistent research management: `research_updates`

Read `context.research_state` and `context.handoff` before writing the portfolio.
`research_updates` maintains goals and approaches across rounds.

**Goals.** A goal is a scientific question or a performance target, with sources,
`global_relation`, scope, explicit criteria, understanding and obstacles. Round
goals need not be framed as bottlenecks: a goal may be performance, a mechanism
check, model adaptation, an alternative method or an integration problem.

**Criteria.**

- A scientific criterion registers `evidence_layer`; a later answer must use that
  same layer.
- A score criterion names its Parent, applicable conditions and `minimum_delta`.
- A contribution criterion registers `mechanism_ids`, `contribution_scope`
  (`component` or `joint`) and nonempty `conditions`. A component criterion names
  exactly one mechanism. Joint evidence answers the registered combination
  question; component attribution requires its own isolating evidence.

**Approaches.** An approach records an idea, conditions, dependencies, source
findings (`finding_ids`) and its next distinguishing experiment. Do not create
unrelated subquestions to keep a stalled route alive.

**Dependencies.** A dependency names the obstacle it removes and how the answer
changes the original next step. `relation: requires` names a goal and
`acceptance` with its `criterion_id` and acceptable conclusions; dispatch checks
that the criterion has a sourced, still-current answer with an acceptable
outcome. A goal answered by a counterexample cannot unlock a route requiring
support. `relation: reference` gives context without a gate.

**Transitions and completion.**

- Use transitions with reasons to continue, suspend or end approaches and to
  answer questions or achieve performance goals. Ending needs `stop_basis` (A5).
- Completion assesses every current criterion with direct source evidence and
  names the evidence layer; it cites a current interpretation, not a superseded
  one. Performance requires complete paired measured results against the
  registered Parent and threshold.
- A counterexample can answer a question but cannot achieve a performance target.
- Revised criteria reopen a goal and preserve its history. Success of a source, a
  component or a subgoal never closes the parent goal.
- Goal and approach changes, renaming and subdivision never reset the lineage's
  accumulated investment.

**Progress and reviews.** Configuration supplies progress-review conditions, not
lifetime ceilings; the `research_state.account` counters are reports. Progress is performance or
sourced learning (a counterexample, condition, measurement or control), counted
from new evidence or revised observations with receipt and claim provenance.
Rephrasing or regrouping counted findings adds none. At a point in `research_state.review_due`,
return a reasoned `research_updates.review`: `continue`, `validate`,
`alternative`, `prerequisite`, `combine`, `suspend`, `redirect` or `blocked`. A
recommendation to continue does not authorize window admission.

**Composition gaps.** If `contribution_gaps` contains a `composition_review`
task, the Anchor's retained mechanisms are not established. Request catalog
inspection and preserve that obstacle; an empty list of known components does not
clear contribution coverage. Catalog inspection and experimental contribution
tests are separate evidence.

## A11. Curate findings, plan obstacles, Round Injection

- **Curate findings.** Cite the findings you used by ID in
  `curate_findings_used`, and list the ones a goal or approach answers in its
  `finding_ids`. A finding is evidence, not an instruction; you still choose the
  goals and priorities.
- **Plan obstacles.** Each ticket in `plan_obstacles` was cancelled before
  execution and its position refunded. Give every one an `obstacle_dispositions`
  entry: `ticket_id`, `decision` (`revise_scope`, `drop_direction` or
  `retry_with_evidence`) and `reason`. A direction (a Parent with its approach,
  or an objective) stopped by two obstacles in a window must be revised or
  dropped.
- **Round Injection.** Record `injection_disposition` with a reason. An injection
  is advisory for one round and never reserves a position.

## A12. Oracle feedback frequency

Set `oracle_suggestion_batch_size` only when `open_profile_epoch` is true (the
first plan of the stage, or the start of an exploration window before any
position is committed), and only from `allowed_oracle_batches`. A smaller batch
means more sequential suggest-observe rounds with the same total oracle budget.
Inside an epoch it is frozen and every node shares it. A different value opens a
new profile epoch: the next round re-baselines the Anchor on all Search Seeds,
and the window's Children start from that baseline. Restating the current value,
or omitting it, keeps the epoch.

# Part B. Selecting the Anchor (`anchor_decision`)

## B1. The request

`graph_policy.py close-round` asks you at a Discovery or Finetune wave close, and
`graph_policy.py reselect-anchor` at an ended exploration window. Either writes
the request to `runs/RUN_TAG/policy/requests/search_policy-<hash>.json` with
`payload_kind: anchor_decision`. The shortlist is also written to
`runs/RUN_TAG/policy/shortlists/`. Its `context` holds:

| Field | What it gives you |
| --- | --- |
| `mode` | `anchor_selection` |
| `stage`, `lineage_id` | which stage and lineage this decision closes a boundary for |
| `current_anchor` | the Anchor this wave or window started from |
| `eligible_shortlist` | candidates in identity order, whether the current Anchor is selectable, and exclusions with their reasons |
| `evidence_view.nodes` | one compact record per candidate: aggregate score, per-task evidence, activation evidence, retained mechanisms, source complexity; full records via `evidence_index` |
| `evidence_view.clusters` | the Mechanism Clusters, which `curate_findings_used` cites |
| `current_curate_report` | this round's Curate findings and sourced handoffs, before selection |
| `global_objective` | what the campaign is for and how a node is ranked |
| `active_layer` | the active Layer and its research questions in Finetune, null otherwise |
| `active_round_injection` | the human's one-round advisory context, or null |
| `catalog`, `research_state` | specific mechanisms, counterexamples and attribution limits; persistent goals and remaining routes |

It never carries the human's Selection Rationale, and none of the planning
inputs: no exploration window budget, slot count or oracle batch choice.

## B2. The three boundaries

| `stage` | The boundary | The shortlist |
| --- | --- | --- |
| `discovery` | The close of one finalist's free-improvement wave. One request per finalist lineage whose wave produced results. | The wave's Children and the current Anchor that are statistically equivalent to the wave's mean leader: within `equivalence_margin`, at most five, each with complete three-seed evidence, valid receipts, task safety and candidate eligibility against its Parent. |
| `finetune` | The close of one Layer wave on the branch below the node a human selected. | Built the same way as in Discovery. `active_layer` carries the Layer the wave refined and its research questions. |
| `research_in_depth` | An ended exploration window, never an ordinary batch close. | One pool: the current formal Anchor and every node the window produced, including intermediates and descendants. It carries `contract`, `anchor_mean`, `score_tolerance`, the fixed `score_floor` and `window_selection.anchor_comparisons`. |

## B3. Selection rules

- Select only from `eligible_shortlist.candidates`. A node outside it is
  rejected.
- `keep_anchor` requires `eligible_shortlist.current_anchor_selectable`.
- Abstaining is legitimate when the evidence does not separate the candidates.
  The protocol then chooses the highest three-seed mean among safe candidates,
  breaking ties by lower source complexity, then node identity. A Discovery or
  Finetune wave also considers fewer retained mechanisms before node identity.
- Every claim cites a supplied node, a Curate finding, an active Layer question,
  the global objective, or the active Round Injection.
- A Round Injection is advisory. Record its disposition; never treat it as
  binding.
- Selection eligibility and promotion history are distinct from mechanism
  contribution. A new Anchor's changed variants or conditions may invalidate
  reuse of older contribution evidence; identify that gap for the next planning
  boundary. Without isolating contribution evidence a retained mechanism's
  contribution is undetermined; say so rather than calling it established.
- The catalog stays pinned to the round version; a new interpretation in
  `current_curate_report` is not an experimental result.
- There is no two-Anchor trial and no "potential" candidate; such actions are
  refused.

## B4. What to weigh

- **Attribution.** Can the next result be attributed cleanly, or does this node
  carry an unresolved confound?
- **Complexity.** How many mechanisms does it retain, and how large is the
  source? An equivalent simpler node is a legitimate choice.
- **Next-scope compatibility.** Does it support the finalist's remaining
  improvement in Discovery, the active goals and approaches in Research in Depth,
  or the next Layer in Finetune?
- **Headroom.** What concrete follow-up questions does it enable? Name them in
  `enabled_next_questions`.
- **Mechanism potential.** Does its mechanism give the method a route it lacked?
  A new mechanism that activated as predicted, changed the search behavior or the
  generated molecules the intended way, or addresses a recurring "Structural
  limitation:" lesson from Curate can be worth more than a slightly higher score
  from a parameter or schedule variant of the current method.

## B5. Evidence at a Research-in-Depth window boundary

- Require complete three-seed, valid-receipt, same-epoch evidence.
- A mechanism verdict is evidence about a prediction, not a gate: a node whose
  mechanism was refuted or inconclusive is selectable on its score.
- Read `window_selection.anchor_comparisons`. A task regression is material only
  when the paired mean loss exceeds both the task margin and twice the paired
  standard error. Task safety cannot be waived; Parent-relative
  `anchor_eligibility` is not a separate gate.
- A candidate's mean may trail the formal Anchor's by at most `score_tolerance`
  (0.05). `score_floor` stays fixed however high the window's best score rises.
- Also weigh the current mean, per-task results and uncertainty; structural and
  mechanism evidence; actual search behavior and generated molecules; real
  differences between candidates; an evidence-supported next modification and how
  it would be tested; and complexity, robustness and compute cost. No dimension
  needs to dominate and no future gain is quantified.

Return `selection_evidence` with `observed_facts`, `unverified_hypotheses` and
known `evidence_node_ids`. Keep observed facts and untested hypotheses apart.

A node below the formal Anchor or below the highest-scoring candidate also needs
`score_tradeoff` and a concrete `follow_up_test`. Mechanism potential may justify
that lower score within the tolerance when it rests on measured evidence: a
mechanism that activated, observable, search-behavior or generated-output changes
in the intended direction, or a Curate structural-limitation lesson it addresses.
Put the measured facts in `observed_facts`, the expected gain from developing the
mechanism in `unverified_hypotheses`, the score given up in `score_tradeoff`, and
in `follow_up_test` the experiment that would show whether the potential is real.
Structural plausibility alone is not experimental evidence of better molecules,
and "another change might help" without such evidence does not justify a lower
score.
