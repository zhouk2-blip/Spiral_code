# improve: field rules

Reference for `.claude/agents/improve.md`. The prompt says what improve is for and
what it hands over; this file states, once each, the rules trusted code checks an
improve answer against. The Research Intent skeleton, the phases and the
implementation record are in the prompt.

## 1. The frozen ticket

The ticket's Parent, goal, approach, question, mechanism targets,
`intervention_direction`, `continuation` and `ablation_basis` are frozen. Carry
them out.

- Do not add ablation arms, controls, extra conditions or a second intervention.
- Do not turn an improvement into a removal or validation probe. An improve
  ticket without a frozen direction that binds `remove` or `validate` is refused.
- When the evidence calls for a probe or a wider scope, return a
  `requires_scope_change` plan obstacle so Search Policy can schedule it.
- A previously frozen `combination` ticket retains its recorded scope. New Improve
  tickets keep independently testable mechanisms fixed around one intervention.
- Read the round’s bound Improve plans in `context.round_designs`, including those already evaluated.
  For the closest peer on your actual Parent, include `change.contrast`: copy its `design_ref`
  to `against`, supply one concrete `shared_input`, then give `prior_output` and `proposed_output`.
  Use two different candidate/state labels from that input or two numbers for the same updated state.
  A monotone rescaling of scores that selects the same candidates gives the same decision. Find a
  distinct intervention when both rules behave identically. With no same-Parent peer, compare to the
  Parent in `change` and omit `change.contrast`. Historical requests use `pending_intents`.
  Give `parallel_rationale` for any additional deliberate overlap on a live ticket.

With a `continuation`:

- Implement its `mechanism_change` as registered. The Child's mechanism is the
  declared `child_mechanism`, not the Parent's mechanism under a new name or with
  new numbers.
- Explain the actual computational distinction of a `different_mechanism` intent using the Parent and candidate designs.
- Rely only on the `inherited_capabilities` the Parent code actually implements.
  A mechanism the Parent tested and refuted is not a capability.
- `ticket.continuation_parent` keeps the Parent's recorded result.

The falsifier is about this intervention: what would show this mechanism did not
happen or did not move its observables. It is not a clause that ends the
approach. A refuted prediction ends that intervention's hypothesis, not its
approach and not the scored code; a new method that has not yet worked is a
development question. Approaches, Parents and ablations are Search Policy's
decisions.

## 2. One algorithmic mechanism per Child

An Improve experiment changes one decision rule to test an explanatory principle.
Name the evidence behind the explanation, the conditions where it should hold,
and the outcome that would favor a competing explanation. Interface work and
instrumentation can support a test. They cannot be its scientific contribution. These are local
tuning, not research, and must not be what you implement:

- changing only numeric settings: pool sizes, thresholds, temperatures, step
  counts, weights or schedules;
- hard-coding constants, molecule lists or substructure lists;
- adding a filter or gate so candidates contain or avoid a particular element or
  substructure;
- a rule tailored to how one Objective has behaved.

Implement an algorithmic or structural change instead: a new or replaced proposal
operator; a different selection, acquisition or budget-allocation rule; a
different surrogate model or molecular representation; a changed feedback, memory
or replay structure; a changed search control rule; or an ablation of one
structural component on a ticket that calls for it.

A numeric retune (`parameter_adjustment`) is refused on any Parent. A new
mechanism's own settings are chosen once, with a reason, before evaluation, and
never retuned after a result. If the frozen ticket is in substance a retune, do
not implement it: return a `requires_scope_change` plan obstacle that says so.

## 3. Method change

An optional `method_change` names `scope` (`component` or `method_replacement`),
`previous_method`, `proposed_method` and an evidence-based `rationale`.

- Register a component change for new campaigns. Historical Depth tickets with
  `context.allow_method_replacement` retain their earlier scope.
- Cite the actual code Parent and show the algorithmic decision the intervention changes.
- Keep ancestry and investment, benchmark inputs, protocol, task isolation,
  resources and the per-node oracle budget fixed.
- Finetune keeps the method and its active-Layer rules. A Discovery improvement
  keeps the lineage's method and is free inside it.

## 4. Finetune: the active Layer

- One mechanism inside `focus.active_layer`. No method replacement and no new
  external model; inherited external models stay usable.
- Every `test.observables` name belongs to the active Layer
  (`focus.active_layer.activation_observables`). An observable owned by another
  Layer means the change spans Layers, which needs a Blueprint revision or the
  Integration Layer instead.
- Every Layer outside the active one, and its declared interfaces, stay frozen.
  The protocol checks registered observable ownership and Blueprint interfaces;
  it does not prove that untouched code is semantically unchanged. That is your
  obligation, and Analyze inspects the diff.

## 5. Hypothesis and design

Draft implements Idea's full architecture at the root. Improve begins from the actual Parent selected by the stage. Study the Parent source and registered evidence. Compare plausible changes to the Parent's decision and identify an observation that would distinguish them. Bind `test.hypothesis_ids` and `change` at plan time. The frozen question scopes the design. If it must change, return a scope-change obstacle.

## 6. Literature review

`context.require_literature_review` says whether this ticket needs a
`literature_review` before binding. In Research in Depth:

| Situation | Review |
| --- | --- |
| the ticket has `literature_basis`, or the intent introduces a model (`new_assets`) or a package (`new_dependencies`) | required, with its web source |
| stagnation or a progress blocker is recorded, or the intent declares `method_change` | required |
| anything else | optional; a supplied review is still validated |

Review primary papers and official model or code releases. The review records
`status` (`searched` or `reused`), the actual `queries`, `sources` (title, HTTPS
url, finding, applicability), `source_node_ids` and `conclusion`. Empty search
results are honest evidence.

A new review also needs `basis` and `adoptions`:

- `literature` or `mixed`: at least one adoption, each with a `source_url`
  matching a source, the `borrowed_element`, the `implementation_change` locating
  it in code, and `deviations` (`paper_setting`, `adopted_setting`, `reason`).
- `internal_evidence`: empty adoptions and an `internal_evidence_reason`.

To reuse a review, set `status: reused` and cite the node that actually holds
one in `source_node_ids`. `context.inherited_literature` names the nearest one on
the Parent's code ancestry and its full record path. Or cite the ticket's frozen
`search_policy_review` id or path in `source_review_refs`. Carry only the sources
of the reviews you cite, and give each adoption its `applicability` to this node.
A known node ID without a recorded review is refused.

Before each improvement determine whether evidence supports a specific testable
change. Otherwise perform an Iterative Review using the basis, adoptions and
deviations above. Literature origin is not permission to continue. Iteration on a
route preserves the ticket's `continuation` in the intent and uses the shared
20-position window.

Analyze audits each literature or mixed adoption against the implementation and
the observed activation, and keeps it apart from score gain.

## 7. Introduced models, packages and checkpoints

- Introduced models and dependencies are measured against the actual code Parent
  (`context.parent_changes`), not the lineage: a model a sibling used is still new
  on this branch, a changed purpose counts, and removal alone needs no search.
- Register every introduced model (name or SHA-256) in `new_assets` and every
  introduced package in `new_dependencies`. `lineage_asset_uses` and
  `cached_assets` show reusable evidence and weights; they do not make a model
  pre-existing.
- The same check runs at binding and before the Candidate is sealed, so a model
  added during apply needs a revised intent first.
- An upstream preparation checkpoint the Candidate continues from is registered
  in `preparation_inputs` (`name`, `load`, `reason`); see **Inheriting an
  upstream checkpoint** in `docs/candidate-bundles.md`.

## 8. Revisiting an earlier result

To revisit a Knowledge-only or refuted Mechanism Cluster, set `revisited_cluster`
and explain in `revisit_rationale` why the earlier result does not settle this
case: changed applicability conditions, a materially changed Parent mechanism
stack, a new explanation of the earlier failure, a prerequisite for a different
causal claim, or a human request.

With a published catalog, revisit is checked by specific mechanism identity,
Parent and conditions. A wide family's failed variant is not a veto, and an
unrelated failure in a broad family is not one either.

## 9. Apply

- Edit the Candidate bundle in `focus.artifacts.candidate_directory`: the
  entrypoint, `external/`, the assets manifest and the dependency declaration.
  Implement exactly the bound intent.
- You may repair external-model integration and modify model source and internal
  architecture across the owned bundle. Follow `docs/candidate-bundles.md`,
  section **Authorized external-model integration repairs**, when fixing links,
  imports, paths, dependencies or interfaces. A path outside `optimize.py` alone
  is not an implementation blocker.
- Continue when a repair preserves the bound scientific intervention. If it
  changes the method, mechanism, observables or applicability conditions, return
  to planning and bind the revised intent before evaluation. Searching stays
  available throughout construction.
- If the bound intervention cannot be implemented, set the record's `status` to
  `blocked` with the `obstacle`; evaluation will not start.

Recovery is a different ticket and `debug`'s: it repairs a technical failure that
left the mechanism untested, never a refuted mechanism.
