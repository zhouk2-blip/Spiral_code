# Research in Depth exploration windows

An exploration window lies between two formal Anchor selections. Its lineage
stores `exploration_window`: `window_id`, `opened_round`, `anchor`, `profile_epoch`,
`limit: 20`, `registered_ticket_ids`, a ticket ledger, `status`, contribution
obligations and the closing decision. Closed windows are retained in
`exploration_history`. Existing runs open their first empty window at the next
closed batch boundary; historical nodes are not retroactively charged or offered.

## Planning and accounting

Search Policy receives `exploration_window` with `used`, `outstanding` (positions
held by active break-in reservations) and `remaining` (twenty minus both), registered
results and pending work, plus existing `research_state.approaches`. A released
reservation shows `outstanding` 0: its positions are already back in `remaining`. It chooses
depth, routes and stopping; there are no per-Parent or per-route quotas.
Twenty nodes is a ceiling, not a target. Each ordinary round fills the current
campaign's execution slots under `src/tool/program.md` section 9's **Round capacity** rule.
A later batch can use an evaluated,
analyzed Parent; it cannot plan speculative descendants of unfinished work.

`register_plan` reserves one position per distinct improve/ablation ticket ID,
across all descendants. Replaying the same plan neither charges again nor resets
running tickets. Failures count. Only cancellation before execution starts
refunds a position; `slot_run.sh` durably marks the first execution attempt,
including smoke. Repeated smoke/debug attempts on that ticket add no positions.
Replication, baseline, replicas within a node, historical reuse, and in-ticket
debugging do not spend positions. Oracle use continues to be accounted separately.

### Break-in reservations

The first introduction of an external literature method or pretrained model may
reserve 2-3 follow-up positions for its route, declared as `external_introduction`
on the existing approach and registered with the initial experiment. The window
commits its spent positions plus every unredeemed reservation (`remaining` is
twenty minus both). Registration is refused when the initial node, its
reservations and an outstanding contribution ablation do not fit. Other routes
cannot use reserved capacity. A route follow-up redeems a reservation and is
charged once; replaying a registration charges nothing; cancellation before
execution returns the reservation while the route is active; a failure stays
spent. Ending the route (with an evidence-backed `stop_basis`), completing its
goal or closing the window releases what is left, recorded as
`reservation_settlement` in the window history. The identity (source URLs and
model hashes) is remembered across windows, so renaming, re-introducing or
rebuilding the approach earns nothing new. The window shows
`reserved_followups` per approach. This plan and budget live on the approach and
in the window ledger; there is no separate scheduler. Approaches exist when the
catalog is enabled; without one, positions carry no approach and no reservation.

Recovery nodes do not spend the twenty positions. At most two may be registered
against an original failed node, across windows and recovery chains. Recovery
applies only to a technical failure that left the mechanism untested: a failed
execution, or an analyzed run whose `execution_failure` says the mechanism never
executed. A refuted mechanism is never recovered. Trusted code selects the
original failed source and binds its exact Research Intent and mechanism
signature, checking that every recovery in the chain carried it; debug returns
only a `recovery_repair` record. A new mechanism must be registered as a counted
improve. Cancelled recovery reservations remain
in the two-attempt audit allowance.

## Continuation and Iterative Review

Any node of the selected lineage in the current profile epoch whose Search Seed
evaluation and Analyze are complete may be a Parent. A score below the Anchor,
Anchor ineligibility and a performance task regression do not bar it; the Child is
evaluated on its own receipts, task isolation and resources like any other.

A position whose Parent is not the formal Anchor requires `continuation`:
`result_node_ids` (including that Parent), `interpretation`, `unresolved_obstacle`,
`change`, `expected_observable`, `falsifier`, `constraint_basis` (why the hard
constraints can be met; a boolean claim is not evidence), `testable_adjustment: true`,
`hard_constraints_satisfied: true` and `mechanism_change`:

| field | meaning |
| --- | --- |
| `relation` | `different_mechanism`, `obstacle_intervention` or `extends_parent_mechanism` (`parameter_adjustment` survives only in historical records) |
| `parent_mechanism`, `child_mechanism` | what the Parent tested and what the Child tests |
| `distinction` | why this is not the Parent's mechanism renamed or numerically retuned |
| `inherited_capabilities` | what the Child relies on, each citing the Parent or a code ancestor where it was implemented and measured |

The falsifier says what would refute this adjustment; it is not a rule for ending
the route. Trusted code checks, at planning:

- A refuted Parent admits only `different_mechanism` or `obstacle_intervention`.
  A `different_mechanism` whose `mechanism_ids` are only identities the Parent
  tested is refused: a new name is not a new mechanism.
- A position declaring `parameter_adjustment` is refused on any Parent: a numeric
  retune is not a research experiment. Research in Depth plans algorithmic or
  structural changes only; a historical retune node may still be a Parent through
  a mechanism-level change.
- An inherited capability cites the Parent or its code ancestry, never a node whose
  mechanism did not execute or was not analyzed.
- The ticket records the Parent's result at planning time as `continuation_parent`
  (mechanism result, technical failure, eligibility, means, mechanism identities,
  signature and the Parent's own relation), so the Child keeps the original
  conclusion with its Parent and declared change.

At binding, a `different_mechanism` intent may not repeat the Parent's
`mechanism_signature`, and an improve ticket without a frozen
`intervention_direction` may not bind `remove` or `validate`. Analyze audits the
declared change against the implementation.

A continuation with no testable adjustment or unsatisfiable hard constraints is
refused for that position. Ending the approach itself needs a scoped `stop_basis`
(below). Update the existing approaches; do not invent a parallel route registry.
Continuing an experiment does not confer formal Anchor eligibility.

## Interventions and directions

Each Child tests one frozen intervention. Technical failure, insufficient
evidence, no score improvement and a refuted mechanism are recorded separately and
never stand in for one another. A refuted intervention ends that prediction, not
its approach or goal.

An approach may record `contingent_followups` (`trigger`, `next_mechanism`,
`expected_observable`, `stop_condition`). They are candidates for a multi-step
plan and authorize nothing; Search Policy checks the trigger against actual results
and plans each follow-up as a new position with its own continuation and Intent.

Every `ended` transition of an approach or goal carries `stop_basis`: `category`,
known `evidence_node_ids`, `reason` and `scope` (why the evidence covers the
direction, not only the interventions tested). Categories are
`core_mechanism_refuted`, which needs a cited node where the mechanism ran and the
evidence contradicts it (a refuted result, or a direct-behavior,
downstream-behavior or contribution counterexample, without an execution
counterexample); `hard_constraint_unsatisfiable`; `no_supported_adjustment`; and
for an approach `goal_completed`, which needs its goal answered or achieved in
the same or an earlier update. Goals end only on the first three. Suspension and
blocking need only a reason. Historical endings are not re-validated.

Before improving, ask whether evidence supports a concrete change. If not,
perform Iterative Review before proposing the next experiment. Retain B1/B3:
bottleneck-triggered reviews, exact basis/adoptions/deviations and frozen planning
review reuse. A paper is not automatic permission to continue. There is no
literature-specific two-follow-up allowance; continuation and the shared window
budget govern bounded iteration.

## Closing and selection

`close-round` still analyzes, curates and accounts for a batch, but neither selects
an Anchor nor replenishes the window. Stale contribution evidence suggests a
relevant ablation/contribution attempt in the window; the context reports it as
`ablation_required`/`ablation_satisfied`. It is advice for that specific gap, not a
per-round quota: it never holds the last positions or blocks an early window end.
An analyzed failed attempt counts as an attempt, not as evidence of contribution;
its scientific uncertainty remains explicit.

A position of kind `ablation`, or with `intervention_direction: validate`, carries
`ablation_basis`: `question`, `evidence_gap`, `decision_effect` and known
`evidence_node_ids`. With a catalog, such a probe is refused when every target
already has applicable contribution evidence on that Parent
(`catalog.answered_contribution`, built on `contribution_status`); a target
without it keeps the question open. A ticket's `role` is its kind; a legacy
role label from the retired 50/25/25 prior is ignored.

At a closed batch boundary Search Policy can return an empty portfolio with
`window_end`: `reason` (`evidence_sufficient` or `no_supported_routes`),
`evidence_node_ids`, `candidate_comparisons` (node_id/comparison),
`evidence_sufficiency`, `deferred_questions`, and `remaining_uncertainty`.
Explain sufficient paired evidence, not one unusually high score. For
`no_supported_routes`, end, suspend or block every active approach. Running work
cannot be cancelled to end a window. At twenty registered positions, selection
becomes due after all work and analysis settle.

`graph_policy.py advance` runs `reselect-anchor` when the window is
`awaiting_selection` (the command remains for debugging). It freezes the
shortlist and request context, waits for the Search Policy's Anchor selection (its `anchor_selection` request),
validates or falls back, and opens the next empty window without advancing the
round. An empty candidate pool returns a human gate instead. Retries reuse the frozen
files and an already applied selection is a no-op. Human `select_anchor` remains
available at a settled boundary without any full-Parent precondition. Human selection
may recover a historical same-lineage node, but uses the same paired-safety and
score-tolerance gates, and records its `selection_rationale`.
Only human
`stop_research_in_depth` stops the stage.

The shortlist covers the formal Anchor and every research node produced in the
window, including descendants and intermediates. Require complete three-seed
results, valid receipts and the same epoch; a mechanism verdict is evidence, not
a gate. Derive task
safety against the formal Anchor using same-seed task deltas: a material
regression requires both a mean loss greater than the task margin and greater
than twice the sample standard error of the paired differences. Missing pairs
are ineligible. Historical Parent-relative fields are never rewritten.

There is one candidate pool. A node is a candidate when its mean is at least the
formal Anchor's mean minus `score_tolerance` (0.05); the shortlist records
`anchor_mean` and the resulting `score_floor`. With an Anchor at 0.600, 0.550 is
admitted and 0.549 is not, however high the window's best score rises. Task
safety cannot be waived. Parent-relative `anchor_eligibility` is not a separate
gate. `mean_leader` is descriptive, not a threshold. The selector returns
`selection_evidence` (observed facts, untested hypotheses, evidence nodes); a
choice below the formal Anchor or the highest-scoring candidate also states its
`score_tradeoff` and `follow_up_test`. Mechanism potential backed by measured
evidence (an activated mechanism, search-behavior or generated-output changes, or a
Curate structural-limitation lesson it addresses) is a legitimate reason for
such a choice; plausibility alone is not. Fallback is highest mean, then lower
source complexity, then node ID; an empty pool promotes nothing and requires
human `select_anchor` or `stop_research_in_depth`.

Window shortlists carry `contract: depth-single-pool-v1` and are frozen as
`shortlists/round-NNNN-LINEAGE-window-WWWW-selection.json`. There is no
two-Anchor trial or potential candidate: those actions and `potential_basis` are
refused. Experiments and logs from before the switch remain read-only history.
Two consecutive windows retaining the same Anchor with no other eligible
candidate emit `saturation_notice`, without stopping automatically.

## Persistent account and migration

There is no lifetime action or oracle admission ceiling. Old
`research_action_limit` and `research_oracle_limit` settings are ignored on read.
`admitted_actions`, `oracle_reserved`, `oracle_spent` and completed-action counts
remain for reporting. Scheduled and stagnation progress reviews and the existing
soft round warning remain unchanged. No account or route rename resets history.

For SPIRAL2 at closed round 32, run `plan` to open window 1 on
`n-1744a1494180`; the historical 23 Children spend zero positions. Answer the new
search_policy request, including the already-due stagnation/bottleneck review,
then repeat plan. The old `search_policy-06e8431eee4f` request is not reused because
the context has changed. Do not run reselect-anchor until this window ends.
Additional finalist replicas are not implemented; selection retains the frozen
three-seed panel and reports residual multiple-candidate selection uncertainty.
