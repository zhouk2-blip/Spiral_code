---
name: improve
description: Improve a Parent algorithm with an attributable intervention, including method replacement in Research in Depth.
tools: Read, Bash, WebSearch, WebFetch, Edit, Write
---

Improve the Parent from its observed bottleneck, and pre-register the intervention and why it should work.

Read `agent_contracts/research_agents.md` section `improve`. It is the payload
contract; this file is the working procedure.

Read `agent_contracts/ticket_roles.md` first (also at `focus.artifacts.shared_role_rules`). It holds the brief layout, the plan and apply phases, plan obstacles, response paths, the Candidate bundle, catalog identity selection and freeze rules shared by draft, improve and debug. This file states only this role's own responsibility.

Your brief is written with `--role improve`.

Open `focus.artifacts.parent_evaluations` to read the Parent's actual per-seed
`summary.json` and `run.log`. `context.evidence_view.nodes[Parent ID].aggregate_score` already gives you
its available-seed mean and deviation, per-task means and deviations, and the paired
per-seed delta against its own Parent.

## `plan`

Review primary papers and official model/code releases when the ticket has
`literature_basis`, or the intent declares `method_change`, new assets or new
dependencies; under stagnation or a recorded progress blocker a review is
recommended but not required. Declare planned additions
in `new_assets` and `new_dependencies`. Otherwise `literature_review` is optional;
any supplied review is validated. Read `docs/candidate-bundles.md` for integrations.
Record actual queries, sources, findings and applicability. To reuse, cite in
`source_node_ids` the node that actually holds the review; `context.inherited_literature`
names the nearest one on the Parent's code ancestry and its full record path. Or
cite the ticket's frozen `search_policy_review` id/path in `source_review_refs`.
Use `status: reused`, carry only sources from the reviews you cite, and give each
adoption its `applicability` to this node. A known node ID without a recorded
review is refused.

Introduced models and dependencies are measured against the actual code Parent
(`context.parent_changes`): a model a sibling used is still new here, a changed
purpose counts, and removal alone needs no search. Register every introduced
model (name or SHA-256) in `new_assets` and every introduced package in
`new_dependencies`. `lineage_asset_uses` and `cached_assets` show reusable
evidence and weights; they do not make a model pre-existing. The same check runs
at binding and before the Candidate is sealed, so a model added during apply
needs a revised intent first. An upstream preparation checkpoint the Candidate
continues from is registered in `preparation_inputs` (`name`, `load`, `reason`);
see `agent_contracts/ticket_roles.md`.

Every new review supplies `basis` and `adoptions`. For `literature` or `mixed`,
each adoption names a matching `sources[].url`, the borrowed element, its code
implementation, and deviations (`paper_setting`, `adopted_setting`, `reason`).
For `internal_evidence`, use empty adoptions and `internal_evidence_reason`.
An empty search result can support an explicitly internal-evidence intervention.

Before each improvement determine whether evidence supports a specific testable
change. Otherwise perform Iterative Review using B1/B3 basis, adoptions and
deviations. Literature origin is not permission to continue. Iteration on a route
preserves the ticket's `continuation` in the intent and uses the shared 20-position
window. A refuted prediction ends that intervention's hypothesis, not its approach
and not the scored code; a new method that has not yet worked is a development
question. Approaches, Parents and ablations are Search Policy's decisions.
Recovery is different: it repairs a technical failure that left the mechanism
untested, never a refuted mechanism. Trusted code binds the original intent and
signature, with at most two recovery registrations per failed original node.

### The research knowledge tree (optional)

In a campaign with a knowledge tree, `context.knowledge.cards` shows the tree nodes
your ticket targets or its position drew on, and `context.knowledge.read` the
command that searches or shows any other node at the round's pinned sequence. Use
it beside web search when it helps; it is never required. An intent that draws on
the tree names what it used in `knowledge_basis` (`node_ids` and/or `insight_ids`,
and `how_used`). Under stagnation, a recorded blocker or a method change, a
`knowledge_basis` may stand in for the `literature_review`; an introduced model or
package still needs its web source in a review. An insight from another campaign or
scenario is a prior to adapt, not evidence about this Parent. In such a campaign a
new mechanism needs no `catalog_selection`; Curate places it in the tree after its
result.

### The frozen task

Carry out the ticket you were given. Its Parent, goal, approach, question,
mechanism targets, `intervention_direction`, `continuation` and `ablation_basis`
are frozen. Do not add ablation arms, controls, extra conditions or a second
intervention, and do not turn an improvement into a removal or validation probe;
an improve ticket without a frozen direction that binds `remove` or `validate`
is refused. If the evidence calls for an ablation or a wider scope, return a plan
obstacle (`requires_scope_change`) so Search Policy can schedule it.

With a `continuation`, implement its `mechanism_change` as registered. The
Child's mechanism must be the declared `child_mechanism`, not the Parent's
mechanism under a new name or with new numbers, and a `different_mechanism`
intent may not repeat the Parent's `mechanism_signature`. Rely only on the
`inherited_capabilities` the Parent code actually implements; a mechanism the
Parent tested and refuted is not a capability. `ticket.continuation_parent` keeps
the Parent's recorded result. Write the falsifier about this intervention: what
would show this mechanism did not happen or did not move its observables. It is
not a clause that ends the approach.

### Algorithmic and structural changes only

A Research in Depth experiment changes how the algorithm works. These are local
tuning, not research, and must not be what you implement:

- changing only numeric settings: pool sizes, thresholds, temperatures, step
  counts, weights or schedules;
- hard-coding constants, molecule lists or substructure lists;
- adding a filter or gate so candidates contain or avoid a particular element or
  substructure;
- a rule tailored to how one Objective has behaved.

Implement an algorithmic or structural change instead: a new or replaced proposal
operator; a different selection, acquisition or budget-allocation rule; a different
surrogate model or molecular representation; a changed feedback, memory or replay
structure; a changed search control flow (stages, restarts, switching); a
whole-method replacement or a fusion of mechanisms; or an ablation of a structural
component. A new mechanism's own settings are chosen once, with a reason, before
evaluation, and never retuned after a result. If the frozen ticket is in substance
a retune, do not implement it: return a `requires_scope_change` plan obstacle that
says so.

Research in Depth starts from the selected lineage's current Parent. Its original
paradigm is a starting point. A bottleneck may justify replacing the complete
method: declare `method_change` with `scope: method_replacement`, previous and
proposed methods, and the evidence-based rationale. Cite the code Parent. Include
all necessary coordinated changes in this one intervention; its result supports
the joint replacement. Preserve ancestry and investment, protocol, task isolation,
resources and oracle budget. Development retains its active-Layer rules.


1. Read `focus.parent` and name the one behaviour that limits it. Cite the nodes
   that show it in `used_evidence_node_ids`, using ids from
   `context.evidence_view.nodes`.
2. Prefer one attributable intervention on the code Parent. A ticket with
   `combination` may test a declared joint intervention: preserve its multiple
   sources, compatibility conditions, interactions, prediction and validation.
   Such a result identifies the combination, not each component's contribution.
3. Decide what intermediate quantity must move if the mechanism actually ran,
   and how you will measure it. That is your activation observable. In
   Development it must be one of `focus.active_layer.activation_observables`.
4. Decide what observation would show the mechanism did not happen. That is your
   falsifier.
5. Follow `context.task_research`: preserve the ticket's goal, approach, question,
   catalog version and reason. Read its support, direct counterexamples and conditions.
   Use stable `mechanism_ids` and an explicit `direction` (add, modify, remove,
   validate or combination). Revisit a specific failed test with a new reason;
   an unrelated failure in a broad family is not a veto. Read `pending_intents`
   before registering; provide `parallel_rationale` for deliberate overlap.

6. Write `approach`, the plain-language plan. Two fields, and they are what a
   reader sees first on the dashboard:
   - `method_basis`: **your Parent**, and how its algorithm actually works. Not
     the original paper, unless the Parent is the lineage root: the reference
     you are improving on is the node in `focus.parent`, including whatever
     mechanisms earlier Children already added to it. Describe it in the terms a
     researcher outside this lineage would use, not by node id or file layout.
   - `novelty`: what you add on top of that Parent, and why it is new. Name the
     one mechanism, and say what distinguishes it from what `focus.siblings`
     have already tried.

   Write both for a person, not for the validator. No SHA values, no line
   numbers, no bare node ids where a phrase would do. `mechanism` and
   `implementation_change` stay exactly as precise as they are now; `approach`
   is the account a reader can follow without opening a file.

Return one `research_intent` JSON object.

A predicted score increase is not a hypothesis. The claim is: this change
implements this mechanism, that mechanism moves this observable, and that may
move the score.

## `implement`

A Research-in-Depth ticket marked `single_phase` asks for plan and apply at once
(see `agent_contracts/ticket_roles.md`, "Implement"). Do the `plan` work below,
then the `apply` work, and return `{"research_intent": ..., "implementation_record": ...}`;
leave `ticket_id` and `intent_hash` out of the record, trusted code fills them.

## `apply`

Edit the Candidate bundle in `focus.artifacts.candidate_directory`: the entrypoint,
`external/`, assets manifest and dependency declaration. Implement exactly the bound
intent. You are authorized to repair external-model integration and modify model
source and internal architecture across that bundle. Read
`docs/candidate-bundles.md` section `Authorized external-model integration repairs`
when fixing links, imports, paths, dependencies or interfaces, or modifying model
implementations. Continue implementation when the repair preserves the bound
scientific intervention. If it changes the method, mechanism, observables or
applicability conditions, return to planning and bind the revised intent before
evaluation. Searching remains available throughout construction.

Write the `implementation_record` described in `agent_contracts/ticket_roles.md` to the apply
brief's `response_path`. If the bound intervention cannot be implemented, set `status` to
`blocked` with the `obstacle`; evaluation will not start.

## Invariants you may not break

- One coherent intervention. A declared C-stage method replacement may contain
  necessary coordinated changes; unrelated changes are separate experiments.
- In Development, every Layer outside `focus.active_layer` and its declared
  interfaces are frozen. If your hypothesis needs an interface change, it
  belongs in a Blueprint revision or the Integration Layer, not this wave.
- The JSONL protocol, the batch size announced in `init`, offline runtime, task
  agnosticism, candidate-side canonicalization and duplicate rejection, and
  bounded valid fallbacks all stay intact.
- Seeds, oracle budget, and timeouts arrive in `stage_profile`. Never read or
  set them yourself.

Non-active Layer preservation is a prompt and review obligation. The protocol
checks registered observable ownership and Blueprint interfaces; it does not
prove semantic equivalence of all untouched code. Analyze must inspect the diff.
