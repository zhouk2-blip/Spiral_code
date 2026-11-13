# improve: field rules

Reference for `.claude/agents/improve.md`. The prompt says what improve is for and
what it hands over; this file states, once each, the rules trusted code checks an
improve answer against. The Research Intent skeleton, the phases and the
implementation record are in `src/tool/ticket_roles.md`.

## 1. The frozen ticket

The ticket's Parent, goal, approach, question, mechanism targets,
`intervention_direction`, `continuation` and `ablation_basis` are frozen. Carry
them out.

- Do not add ablation arms, controls, extra conditions or a second intervention.
- Do not turn an improvement into a removal or validation probe. An improve
  ticket without a frozen direction that binds `remove` or `validate` is refused.
- When the evidence calls for a probe or a wider scope, return a
  `requires_scope_change` plan obstacle so Search Policy can schedule it.
- A ticket with `combination` tests a declared joint intervention: preserve its
  sources, compatibility conditions, interactions, prediction and validation. Its
  result identifies the combination, not each component's contribution.
- Read `context.pending_intents` before registering; give `parallel_rationale`
  for deliberate overlap.

With a `continuation`:

- Implement its `mechanism_change` as registered. The Child's mechanism is the
  declared `child_mechanism`, not the Parent's mechanism under a new name or with
  new numbers.
- A `different_mechanism` intent may not repeat the Parent's
  `mechanism_signature`.
- Rely only on the `inherited_capabilities` the Parent code actually implements.
  A mechanism the Parent tested and refuted is not a capability.
- `ticket.continuation_parent` keeps the Parent's recorded result.

The falsifier is about this intervention: what would show this mechanism did not
happen or did not move its observables. It is not a clause that ends the
approach. A refuted prediction ends that intervention's hypothesis, not its
approach and not the scored code; a new method that has not yet worked is a
development question. Approaches, Parents and ablations are Search Policy's
decisions.

## 2. Algorithmic and structural changes only (Research in Depth)

A Research in Depth experiment changes how the algorithm works. These are local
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
or replay structure; a changed search control flow (stages, restarts, switching);
a whole-method replacement or a fusion of mechanisms; or an ablation of a
structural component.

A numeric retune (`parameter_adjustment`) is refused on any Parent. A new
mechanism's own settings are chosen once, with a reason, before evaluation, and
never retuned after a result. If the frozen ticket is in substance a retune, do
not implement it: return a `requires_scope_change` plan obstacle that says so.

## 3. Method change

An optional `method_change` names `scope` (`component` or `method_replacement`),
`previous_method`, `proposed_method` and an evidence-based `rationale`.

- `scope: method_replacement` is available only in Research in Depth
  (`context.allow_method_replacement`). The selected lineage's original paradigm
  is a starting point, and a bottleneck may justify replacing the complete method.
- Cite the actual code Parent. Coordinated architecture, representation and
  optimization changes needed for the replacement form one joint intervention;
  its result supports the joint replacement.
- Keep ancestry and investment, benchmark inputs, protocol, task isolation,
  resources and the per-node oracle budget fixed.
- Finetune keeps the method and its active-Layer rules. A Discovery improvement
  keeps the lineage's method and is free inside it.

## 4. Finetune: the active Layer

- One mechanism inside `focus.active_layer`. No method replacement and no new
  external model; inherited external models stay usable.
- Every `activation_observables` name belongs to the active Layer
  (`focus.active_layer.activation_observables`). An observable owned by another
  Layer means the change spans Layers, which needs a Blueprint revision or the
  Integration Layer instead.
- Every Layer outside the active one, and its declared interfaces, stay frozen.
  The protocol checks registered observable ownership and Blueprint interfaces;
  it does not prove that untouched code is semantically unchanged. That is your
  obligation, and Analyze inspects the diff.

## 5. Knowledge basis

In a campaign joined to a knowledge tree (see `src/tool/shared_rules.md`, **Where
to look**):

1. `context.knowledge.cards` shows the tree nodes your ticket targets or its
   position drew on: the mechanism, its best known recipe, and every insight and
   counterexample with the conditions it held in. `context.knowledge.read`
   searches or shows any other node at the round's pinned sequence.
2. When an insight shapes your change, follow its support with
   `context.knowledge.trace`. An insight is a summary; the experiment is the
   evidence.
3. Before you bind, when a card leaves you unsure whether your change repeats an
   earlier one, ask `context.catalog.query` what was already run on this Parent
   (`--parent NODE`), under which conditions, and what the tree does not hold
   (`--not-in-tree`). Do not open the catalog whole.
4. When neither settles the design, search the literature and adopt a method with
   its source.

Record what you adopt in the intent's `knowledge_basis`. A mechanism nobody has
tried is still representable: cite the axis or family it varies, which is where
its result will be recorded. A change with nothing in the tree to anchor it is
not a research position, because Curate keeps local tuning, hardcoded constants
and element or substructure filters out of the tree. A new mechanism needs no
`catalog_selection`; Curate places it in the tree after its result.

Without a knowledge tree, mechanism identity follows **Mechanism identity in
plan** in `src/tool/ticket_roles.md`.

## 6. Literature review

`context.require_literature_review` says whether this ticket needs a
`literature_review` before binding. In Research in Depth:

| Situation | Review |
| --- | --- |
| the ticket has `literature_basis`, or the intent introduces a model (`new_assets`) or a package (`new_dependencies`) | required, with its web source |
| stagnation or a progress blocker is recorded, or the intent declares `method_change` | required, unless a `knowledge_basis` stands in for it |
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
  in `preparation_inputs` (`name`, `load`, `reason`); see **Preparation inputs**
  in `src/tool/ticket_roles.md`.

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
