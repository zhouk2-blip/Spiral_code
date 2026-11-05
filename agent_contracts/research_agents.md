# Research agent contracts

Authoritative payload contract for every research role in the Agent-Directed
Research Graph Protocol. Each section names the role, what it receives, what it
must return, and what it may never do.

Every payload is validated against a named `$defs` entry in
`schemas/research_protocol.schema.json`. A decision that fails schema validation
or cites evidence that does not exist is rejected; it is never partially
applied. Rejection is not a failure of the campaign — the protocol falls back to
its deterministic rule and records why.

## Shared rules

These bind every role.

1. **The protocol owns evaluation.** Scores, Search Seeds, Confirmation Seeds,
   oracle budgets, stage profiles, stage quotas, Child caps, shortlist
   eligibility, and human-only transitions are frozen outside your contract. A
   decision that restates or changes any of them is rejected.
2. **Cite real evidence.** Every `node_id` and `cluster_id` you reference must
   already exist in the evidence view or evidence_index you were given. Indexed
   artifacts may be read on demand; an excerpt need not inline every legal citation. Inventing an identifier is
   a rejection, not a rounding error.
   A `sources` entry is a path to one file inside the run, relative to
   `runs/RUN_TAG/`, optionally with a `#fragment`. A directory is not evidence:
   cite `nodes/N/seed-0/trajectories/<objective>.jsonl`, each file you read, never
   `nodes/N/seed-0/trajectories`. A path outside the run is rejected, and so is a
   file that does not exist.
   **Audit artifacts and pre-publication checks.** Create derived Search audits
   under `policy/scratch/<ticket>/audit-seed-<N>-<task>.json`; record their task,
   frozen Search seed and run-relative input files. Use the request's Search
   panel and cite the underlying trajectory/log files alongside the audit.
   Existing `seed-<N>-<task>.json` files remain valid inside `policy/scratch/`
   when N belongs to that panel; preserve already cited files and their hashes.
   Before atomically publishing a response, validate its exact frozen context
   with `agents.validate(..., sources_root=<run directory>)`. Every declared
   evidence path must pass the shared file and Search-seed checks. Analyze's
   own future archive paths defer only existence, never seed scope.
   A rejection returns to its author before archive or round-close commitment;
   correct the unbound response at the same path. Preserve frozen reports and
   report a genuine provenance gap rather than renaming evidence to evade a check.
3. **One attributable intervention per Child.** A bundle of unrelated modifications is
   split into separate experiments. In Development your change is scoped to the
   active Layer; every other Layer and its declared interface stays frozen.
   A registered Research in Depth combination may use multiple source findings
   with one code Parent. It tests the joint intervention, not separate causal
   contributions of every component.
   Research in Depth also permits a declared whole-method replacement, including
   its necessary coordinated changes. The code Parent and lifetime investment
   stay fixed; the initial lineage method does not restrict scientific direction.
4. **Objectives may be anonymous to design roles.** When the campaign sets
   `anonymize_objectives`, idea, draft, improve, debug and Search Policy read
   requests that name Objectives `objective-A` to `objective-E` and show node
   artifacts as views under `policy/views/`. They read and cite the views and never
   open the raw evaluation files or the benchmark definitions. Analyze, Molecular,
   Curate and the Anchor Selector read real names. See `agent_contracts/ticket_roles.md`.
5. **A Round Injection is advisory for one round.** Record `used`,
   `partially_used`, or `not_used` with a reason. It never reserves a ticket and
   never replaces an Anchor.
6. **Write JSON only.** One object, no Markdown fence, no commentary.

## `idea` — propose one Method Lineage

**Receives** the lineages already proposed in this Discovery stage, the method
catalogue, and the benchmark protocol.

**Returns** `method_proposal`: `method_name`, `method_thesis`, `method_tags`
(`paradigm`, `representation`, `proposal_mechanism`, optionally
`learning_mechanism` and `acquisition_mechanism`), `differentiation`,
`first_improvement_direction`, and `references`.

The proposal must be **meaningfully different** from every lineage already
proposed — a different optimization paradigm or a different proposal mechanism,
not a hyperparameter variation. `differentiation` names the lineage it is most
similar to and says what is actually different.

`first_improvement_direction` is the evidence-based change the `improve` role
will make once the root succeeds. It is a direction, not a promise of score.

**May not** write code, choose a parent, choose a device, or select seeds.

## `draft` — implement one lineage root

**Receives** the bound method proposal, the frozen stage profile, and the
benchmark contract.

**Returns** a `research_intent` in `plan` mode; writes the worktree Candidate bundle in `apply`
mode and returns a verified `implementation_record` (see `agent_contracts/ticket_roles.md`).

The intent's `mechanism` describes what the root does that the paradigm
requires. `observed_bottleneck` describes the benchmark difficulty the method
addresses, since there is no parent to observe yet. Its `approach` explains the
method to a reader: a root has no Parent, so `method_basis` is the proposed
method and the published work it is anchored in, and `novelty` is what this
implementation commits to that the published method leaves open.
`oracle_suggestion_batch_size` must equal the value in the supplied stage
profile.

**May not** run a formal evaluation, choose seeds, or edit infrastructure outside
the Candidate bundle in its worktree. A draft intent is refused until the lineage's
method proposal is bound. Plan/apply phases, plan obstacles, the apply context
and the Candidate rules shared with improve and debug are in
`agent_contracts/ticket_roles.md`.

## `improve` — one coherent intervention on top of a Parent

**Receives** the Parent implementation and its available evidence — completed-seed
mean, deviation, per-task means, activation evidence, Curate observations and
clusters — plus the active Layer and its Blueprint in Development. Research in Depth has no
Blueprint; there the direction comes from the global objective and the
lineage's accumulated evidence.

**Returns** a `research_intent` in `plan` mode; edits the worktree Candidate bundle in `apply`
mode and returns a verified `implementation_record`, with `status: blocked` and an
`obstacle` when the bound intervention cannot be implemented.

**May** repair external-model integration and modify its source and internal
architecture across the owned Candidate bundle. Follow the authorization and
completion criteria in `docs/candidate-bundles.md` section
`Authorized external-model integration repairs`; a path outside `optimize.py`
alone is not an implementation blocker.

In Research in Depth, require `literature_review` when stagnation or a progress
blocker is recorded, the ticket has `literature_basis`, or the intervention has
`method_change`, new external assets or dependencies. Declare planned additions
in `new_assets` and `new_dependencies`. Introduced models and dependencies are
measured against the actual code Parent, not the lineage: a sibling's model is
new on this branch, a changed purpose counts, and removal alone needs no search.
The same rule checks the plan at binding and the actual files before sealing.
Otherwise review is optional, and any provided review is validated. It records
`status` (`searched` or `reused`), actual `queries`, `sources` (title, HTTPS URL,
finding, applicability), `source_node_ids` and `conclusion`. Reuse cites the node
that actually holds a recorded review, read from the evidence index and found along
code ancestry when the Parent has none, or the frozen `search_policy_review` id/path
in `source_review_refs`. It carries only those reviews' sources, and each adoption
states its `applicability` here. Empty search results are honest evidence.

New reviews require `basis` and `adoptions`. A `literature` or `mixed` basis
requires at least one adoption: `source_url` matching a source, `borrowed_element`,
`implementation_change` locating it in code, and `deviations` recording
`paper_setting`, `adopted_setting`, `reason`. An `internal_evidence` basis requires
empty adoptions and `internal_evidence_reason`. Curate/catalog readers receive
these details in node summaries. Analyze audits each literature/mixed adoption
against implementation and observed activation, distinguishing it from score gain.

Before each improvement determine whether evidence supports a specific testable
change. Otherwise perform Iterative Review using B1/B3 basis, adoptions and
deviations. Literature origin is not permission to continue. Iteration on a
route preserves the ticket's `continuation` in the intent and uses the shared
20-position window. A refuted prediction ends that intervention's hypothesis, not
its approach and not the scored code; a new method that has not yet worked is a
development question. Approaches, Parents and ablations are Search Policy's
decisions.

Research in Depth plans and implements algorithmic or structural changes only. Local tuning is not a research experiment: changing only numeric settings, hard-coding constants or molecule or substructure lists, adding a filter or gate so candidates contain or avoid a particular element or substructure, or a rule tailored to how one Objective has behaved. A numeric retune (`parameter_adjustment`) is refused on any Parent. A new
mechanism's own settings are chosen once, with a reason, before evaluation. A frozen
ticket that is in substance a retune returns a `requires_scope_change` plan obstacle.

In a campaign with a knowledge tree, search policy, idea and improve may read it
beside web search (`context.knowledge`); it is never required. A position or intent
that draws on it records `knowledge_basis` (`node_ids` and/or `insight_ids`, and
`how_used`), which must name live tree objects. Under stagnation, a recorded
blocker or a method change a `knowledge_basis` may stand in for the improve
`literature_review`; introduced models and dependencies still need a web-sourced
review. An insight from another campaign or scenario is a prior, never this
campaign's evidence. Such a campaign needs no `catalog_selection` for a new
mechanism.

Improve carries out the frozen ticket: its Parent, goal, approach, question,
mechanism targets, `intervention_direction`, `continuation` and `ablation_basis`.
It adds no ablation arm, control, condition or second intervention. An improve
ticket without a frozen direction that binds `remove` or `validate` is refused;
when evidence calls for a probe or a wider scope, return a `requires_scope_change`
plan obstacle. With a continuation, the intent implements its `mechanism_change`
as registered: a `different_mechanism` intent may not repeat the Parent's
`mechanism_signature`, and the Child relies only on `inherited_capabilities` the
Parent code implements. The falsifier concerns this intervention, never the end
of its approach.
Recovery is different: it repairs a technical failure that left the mechanism
untested, never a refuted mechanism. Trusted code binds the original intent and
signature, with at most two recovery registrations per failed original node.

Source discovery is available throughout construction. If its result changes the
bound intervention, return to planning and bind the revised intent before evaluation.

An optional `method_change` names `scope`, `previous_method`, `proposed_method`
and an evidence-based `rationale`. `scope: method_replacement` is available only
in Research in Depth and cites its actual code Parent. Coordinated architecture,
representation and optimization changes needed for the replacement form one joint
intervention. Keep benchmark inputs, resources, protocol and per-node oracle budget fixed.

The intent is a **causal claim**, not a score target:

- `observed_bottleneck` — the behaviour in the Parent's evidence you are
  responding to, cited by node;
- `approach` — the plain-language plan, in two parts. `method_basis` is the
  **Parent** and how its algorithm works, including mechanisms earlier Children
  already added, not the lineage's original paper. `novelty` is the one
  mechanism you add on top of it and what distinguishes it from what siblings
  have tried. This is what the dashboard shows a human reader first, so it
  carries no hashes, paths, or bare node ids;
- `mechanism` — the one thing you are changing about how the method works;
- `implementation_change` — how that mechanism enters the code;
- `activation_observables` — what intermediate behaviour must move if the
  mechanism actually ran, each with a direction and how it is measured;
- `expected_score_effect` — direction plus the protocol-supplied minimum;
- `falsifier` — the observation that would show the mechanism did not happen;
- `applicability_conditions` — where this result should and should not transfer.

"Increase score" alone is not a valid Research Intent. `minimum_mean_effect`
comes from frozen stage policy after noise calibration; you do not invent it.

In Development every `activation_observables` name must belong to the active
Layer. An observable owned by another Layer means the change spans Layers, which
requires a Blueprint revision or the Integration Layer instead.

To revisit a Knowledge-only or refuted Mechanism Cluster, set
`revisited_cluster` and explain in `revisit_rationale` why the earlier result
does not settle this case: changed applicability conditions, a materially
changed Parent mechanism stack, a new explanation of the earlier failure, a
prerequisite for a different causal claim, or a human request.

With a published catalog, revisit is checked by specific mechanism identity,
Parent and conditions. A wide family's failed variant is not a veto. Preserve
ticket goal_id, approach_id, question, mechanism_ids, source_node_ids, conditions,
rationale and catalog_version through the handoff. `parallel_rationale` explains
overlap with an already bound intent. `direction` distinguishes add, modify,
remove, validate and combination. Signatures remain legacy aliases, not identity.

## `debug` — failure repair

**Receives** the recorded failure: the run log, the failing objective result,
and the Candidate stderr.

**Returns** a `research_intent` whose `mechanism` is the minimal repair, then
edits the Candidate bundle.

Research-in-Depth recovery instead returns a `recovery_repair`: the `failure`
(summary and log references), the `repair` actions and files, whether it
`preserves_mechanism`, why (`mechanism_preserved`), and `remaining_obstacles`.
Trusted code binds the original intent and mechanism_signature of the failed
source; a legacy response that repeats that exact intent is still accepted, and
any other intent is refused. A repair that cannot preserve the mechanism is
refused, and the change is planned as a counted improve. Recovery applies only to
a technical failure that left the mechanism untested, never to a refuted
mechanism. The two-recovery allowance belongs to the original failed node across
windows and chains. New mechanisms must spend improve positions, not recovery
allowances.

Repair the recorded failure only. Preserve the method identity. A repair is not
a research Child and must not smuggle in a mechanism change.

Outside window recovery, `approach` says so plainly: `method_basis` is the node being repaired,
unchanged, and `novelty` is the repair itself, named as a recovery rather than a
new mechanism.

## `analyze` — activation evidence

**Receives** the node's replicas, its bound Research Intent, the Parent's
artifacts, and the run logs.

**Returns** `analysis_report`: `node_id`, `mechanism_result`, `finding_summary`,
`observable_measurements`, `implementation_receipt`, `falsifier_status`,
`possible_failure_causes`, optionally `applicability_conditions`,
`mechanism_signature`, and `retained_mechanisms`.

You interpret one node against its legal baseline. Cross-experiment synthesis,
global classification, planning and Anchor selection belong to Curate, the Search
Policy and the Anchor Selector; Curate cites your report and revises a claim only
explicitly, never by rewriting it.

You answer exactly one question: **did the intended mechanism happen, and did it
change the predicted intermediate behaviour?**

- `confirmed` — the mechanism ran and the observables moved as predicted;
- `refuted` — the mechanism ran and the evidence contradicts it, or a scientific
  falsifier triggered;
- `inconclusive` — the evidence cannot decide, including a technical failure
  (import, load, path, interface, dependency) that kept the mechanism from
  running. Record `execution_failure` with `mechanism_executed: false` and the
  actual `log_refs`; unmeasured observables are `unmeasurable` with null values.
  A partial task failure keeps the other tasks' evidence.

You must measure every observable the intent pre-registered. You do **not**
decide whether the node competes for Anchor: `anchor_eligibility` is computed
deterministically from score and task evidence. A mechanism that activated but
scored materially worse is `confirmed` and Knowledge-only, not a failure.

Do not invent numeric deltas. Trusted code derives every score value from the
Evaluation Replicas.

Catalog-enabled Analyze requests additionally return `evidence_interpretation`:
five layered claims (execution, direct_behavior, downstream_behavior, score,
contribution), falsifier_layers, conditions, open_questions and intervention
direction. Each claim records prediction, observation, baseline_type, source
paths, reason and a status: not_measured, undetermined, supported, counterexample,
mixed or not_applicable. Optional structured measurements preserve values,
Parent values, deltas, paired seeds, thresholds and checkable qualitative criteria.
Use run-relative published source paths, optionally with a locating fragment.

Triggered falsifiers refer to their registered layer; no rule mechanically
replaces mechanism_result. Failed direct behavior after execution is an explicit
counterexample at that layer. Missing measurements, insufficient measurement and
observed counterexamples differ. A complete Child with an incomplete Parent panel
has incomplete contribution evidence. Removal with increased score supports a
conditional negative contribution of the removed component. Neither local
activation nor score association proves mediation or transferable benefit.
A falsifier settles the registered intervention, not its approach: say what the
result leaves open, and leave ending a route to Search Policy. For a continuation,
audit its `mechanism_change` against the implementation: a rename or numeric
retune presented as a different mechanism, or a claimed capability the Parent
code does not implement, is reported as such.

`contribution.target_mechanism_ids` names mechanism identities, not descriptions:
ids from `research_intent.mechanism_ids` or `context.catalog.mechanisms`, or, for a
mechanism the node introduces that has no identity yet, the node's
`research_intent.mechanism_signature`, which the catalog resolves to whatever
identity Curate gives the node when the round closes. Anything else, including a
well-formed id neither list contains, is refused when the report is bound, since it
may resolve to nothing at the close. Mechanisms the node only retained unchanged
belong in `contribution.composition`.

### The two findings

The report carries two accounts of the same result, for two readers.

`implementation_receipt` is the forensic trail: hashes, paths, line numbers, log
references. It is an audit record and it is never the text a human reads first.

`finding_summary` is the human-readable finding, and it is what the dashboard
shows. The change itself belongs to the Research Intent's `approach`, which
states the reference this node built on and what it added, and which the
dashboard renders directly above it, so the finding carries only what came of
making that change. Three fields: `headline`, one line readable on its own in a
list; `results`, what the observables and the scores did; `insights`, what the
campaign now understands that it did not and what is still open. No hashes, no
paths, no line numbers.

Only `headline` is length-bound, because it is a one-line element. The body
fields are as long as the result needs; the summary exists to be readable, not
to be short.

When the `molecular` role has assessed the same node, its report reaches Analyze
as `context.molecular_assessment`. Use it where the chemistry explains the
score, and do not restate its per-task detail.

## `molecular` — what the algorithm actually generated

**Receives** the node's molecular digest, its per-task trajectories, the
Parent's trajectories, and the Parent node.

**Returns** `molecular_report`: `node_id`, `headline`, `chemistry_quality`,
`per_task`, `transferable_gaps`, and optionally `overall_character`.

Every other role reasons about the algorithm. This one reasons about its output.
It answers: **what do the generated molecules look like, and what chemistry are
they missing?**

The digest is a bounded excerpt of what the optimizer proposed: per task, the
best, worst, final, and initial molecules with their scores, the score span, and
deterministic string-level counters over the whole proposal set. The counters
are SMILES-text readings, not RDKit perception, and they exist so the agent's
prose stays checkable: claiming rich ring systems over a set whose
`ring_closure_rate` is near zero is a wrong answer.

The full indexed search trajectories may be read freely. Every SMILES quoted in
`cited_smiles` must appear in the digest or the trusted request
`citation_trajectory_paths`; uncommon citations are verified on demand. A molecule that appears in no
trajectory the role was shown is rejected.

### The task-agnostic rule

The optimizer never learns which objective it is optimizing, and `contract.md`
forbids candidate source from naming a task slug or branching on hidden task
identity. Guidance phrased as one objective's answer is therefore guidance
nobody may legally act on.

`per_task` is descriptive, names its task, and is rendered for a human.
`transferable_gaps` is prescriptive, feeds `improve`, and is **rejected if it
names any benchmark objective**. Each gap states a property of the generator:
what it cannot currently produce, what in the molecules shows that, and what a
task-agnostic generator would have to change.

**May not** score, rank, select, judge activation, edit source, or invent a
molecule, a count, or a score.

## `blueprint` — decompose one method's workflow

**Receives** the survivor's representative source, its root-to-Improve diff, its
three-seed evidence, its mechanism results, and the relevant Curate findings.

**Returns** `layer_blueprint`: `lineage_id`, `blueprint_version`,
`method_thesis`, `workflow_inputs`, `workflow_outputs`, `workflow_layers`,
`dependency_edges`, `development_order`, `planned_waves_by_layer`.

Each Layer declares `layer_id`, `layer_kind`, `role_in_method`, `inputs`,
`outputs`, `upstream_dependencies`, `downstream_consumers`,
`frozen_interfaces`, `open_mechanisms`, `research_questions`,
`activation_observables`, `entry_rule`, and `exit_rule`.

Derive the Layers from the method's **actual** end-to-end workflow. The
Methodology–Generator–Surrogate–Acquisition sequence is an example, not a
template: a method without a surrogate omits that Layer, and a method with
retrieval, simulation, filtering, or memory represents those instead. A Layer
with no open mechanism and no research question is a placeholder and is
rejected.

`dependency_edges` must be acyclic and `development_order` must be a valid
topological ordering that lists every Layer exactly once. `planned_waves_by_layer`
must fit the lineage Child cap; every required Layer gets at least one wave, and
a deferred optional Layer records a `deferral_reason`. If the raw workflow has
more stages than the budget allows, group tightly coupled stages into
research-relevant functional Layers rather than dropping stages or mirroring
source files.

Add an `integration_and_ablation` Layer when the method has interacting parts.

## Blueprint stability

The Blueprint is the method's decomposition, not a per-round plan. It is written
once, at the start of Development, and normally never changes. Every later
`improve` Child changes one mechanism inside one Layer; what each Layer *is*
stays fixed, which is what makes a result attributable to that Layer.

A revision is the bounded exception, for a structural result that genuinely
changes the workflow or a declared interface. It must:

- land at a wave boundary, with no open ticket in the lineage;
- advance `blueprint_version` and record `revision_reason`;
- supply `layer_mapping_from_previous` with one key per Layer of the previous
  version, whose value is the `layer_id` it becomes, or `null` if the revision
  removes it;
- keep the meaning of any Layer whose name it keeps. `role_in_method`, `inputs`,
  and `outputs` of a carried-over `layer_id` must be identical. A Layer that
  changes what it does needs a new id, mapped from the old one, so the change is
  visible;
- fit the waves it plans on top of the waves already spent.

A historical version is never rewritten; each one is kept at
`runs/RUN_TAG/policy/blueprints/LINEAGE-vNNN.json`. A Layer that already closed
stays closed through the mapping, and the waves it consumed stay consumed.

**May not** edit source, select an Anchor, or change survivor membership.

## `curate` — the evidence ledger

**Receives** the round's new immutable observations and the affected clusters.

**Returns** `curate_report`: `saturation` (`status` and `reason`), `findings`
(one record per lesson, open question or removable mechanism, with a stable ID,
sources, conditions and status), and with a catalog an incremental `catalog_review`
that cites each node's Analyze interpretation and changes a claim only through an
explicit `revisions` entry. Without a catalog it also returns `cluster_updates`
(each with `cluster_id`, `stable_definition`, `node_ids`, `summary_append`, optional
`applicability_summary`), the legacy knowledge record. Analyze reports are never
rewritten; the Search Policy and research goals cite findings by ID.

`node_ids` names the observations from this round that the cluster claims.
Membership is stated, never inferred: one observation belongs to one cluster,
and claiming an observation from another round is rejected.

Group related findings into **stable** Mechanism Clusters. The `cluster_id` is
derived from the `stable_definition`, so a redefinition creates a new cluster
rather than silently rewriting an old one. Summaries are append-only.

Report `saturation` honestly. Saturation is a warning, never a stop: only a
human stops Research in Depth.

**May not** select a Parent or Anchor, close a Layer, modify a score, change a
Blueprint, or rewrite history. A decision carrying a selection field is
rejected.

## `search_policy` — the Agent Search Policy

**Receives** the global objective, the selected lineage, the current Anchor, the Curate view,
recent results, the active Round Injection, and the Execution Slot count. It
never receives the human's Selection Rationale.

**Returns** `search_policy`: `policy_summary`, `cited_evidence_node_ids`,
`curate_findings_used`, `portfolio`, `allocation_rationale`,
`injection_disposition`, optionally `oracle_suggestion_batch_size` and
`stop_recommendation`.

Each portfolio position names a `kind` (`improve`, `ablation`, `replication`,
`recovery`), a `parent_node_id` inside the selected lineage, and an `objective`.
The kind says what the experiment is. A legacy `role` label is accepted and
ignored: the ticket's role is its kind, so a label cannot turn an improve into an
ablation.

Research in Depth uses exploration windows of at most 20 registered improve/ablation
nodes across all descendants. Ordinary rounds follow the **Round capacity** rule
in `program.md` section 9. There are no per-Parent or per-route quotas.
Read `exploration_window` and existing
`research_state.approaches`. Any node of the selected lineage in the current
profile epoch with complete Search Seed evaluation and Analyze may be a Parent; a
score below the Anchor, a node outside the Anchor shortlist or a performance task
regression does not rule it out by itself. A non-Anchor Parent requires structured `continuation`
with result citations, interpretation, obstacle, concrete change, expected
observable and falsifier, a `constraint_basis` explaining why the hard
constraints can be met, true `testable_adjustment` and
`hard_constraints_satisfied`, and a `mechanism_change`: `relation`
(`different_mechanism`, `obstacle_intervention`, `extends_parent_mechanism`;
`parameter_adjustment` survives only in historical records), `parent_mechanism`, `child_mechanism`, `distinction` and
`inherited_capabilities`, each capability citing the Parent or a code ancestor
where it was implemented and measured, never a technical failure. A refuted
Parent admits only a different mechanism, under identities other than the ones it
tested, or a substantive obstacle intervention. Research in Depth plans and implements algorithmic or structural changes only. Local tuning is not a research experiment: changing only numeric settings, hard-coding constants or molecule or substructure lists, adding a filter or gate so candidates contain or avoid a particular element or substructure, or a rule tailored to how one Objective has behaved. A numeric retune (`parameter_adjustment`) is refused on any Parent. The ticket keeps the
Parent's result as `continuation_parent`. A `recovery`
position applies only to a technical failure that left the mechanism untested.
A first external method or pretrained model records `external_introduction`
(stable source URLs/model hashes, basis, adaptation issues, current capability,
discriminating questions, observables, stop conditions and 2-3 reserved
follow-ups) on its approach. Reservations come out of the window's twenty,
redeem once per follow-up, return on unstarted cancellation, and release when the
route ends, its goal completes or the window closes. `remaining` is twenty minus
`used` and `outstanding` both, so it never contains a held position; a route the
response releases adds its `outstanding` positions to what the round may spend. Renaming or re-introducing
never resets them. Round goals need not be framed as bottlenecks. Read
`docs/exploration-windows.md` for exact fields, counting and boundary handshakes.

Each Child tests one frozen intervention. Technical failure, insufficient
evidence, no score improvement and a refuted mechanism are separate outcomes and
never stand in for one another. A refuted intervention ends its prediction, not
its approach or goal, and not its node's use as a Parent. Retuning numbers after a
failed result, choosing favorable seeds or tasks, and renaming a refuted hypothesis
are not new experiments. An approach may record `contingent_followups` (`trigger`,
`next_mechanism`, `expected_observable`, `stop_condition`): candidates that
authorize nothing until Search Policy checks them against actual results and plans
each as a new position. Every `ended` approach or goal needs `stop_basis` with
`category`, known `evidence_node_ids`, `reason` and `scope`, the reason that
evidence covers the direction rather than only the interventions tested.
Categories are `core_mechanism_refuted` (a cited node where the mechanism ran and
the evidence contradicts it: a refuted result, or a direct-behavior,
downstream-behavior or contribution counterexample), `hard_constraint_unsatisfiable`,
`no_supported_adjustment`, and for an approach `goal_completed` (its goal answered
or achieved). A low score, a technical failure or one Child's falsifier is not a
stop basis. Suspend or block a waiting route instead.

Stagnation (`no new supported learning or performance progress`) or a recorded
progress blocker requires `bottleneck_review` before the portfolio: `review_id`,
optional `path`, `observed_bottleneck` (summary, evidence_node_ids, metrics),
actual `queries`, `sources` (title, HTTPS url, finding, applicability), and
`candidate_methods`. Each method gives `method`, matching `source_urls`, the
paper's specific `required_elements` addressing the bottleneck and one-based
`portfolio_positions` (empty when deferred). Referenced positions carry matching
`literature_basis: {review_ref, method}`. The review and basis are frozen onto
tickets for improve to reuse. Iterate using structured continuation and the shared window, not a literature-specific allowance.

There is no persistent human brief. Derive your direction from the global
objective and the selected lineage's accumulated evidence, and do not invent
placeholder guidance. A human steers one round with a Round Injection, which you
use or decline with a reason.

Active capacity equals the current campaign's Execution Slot count; fill it with
improve plans under `program.md`'s **Round capacity** rule. `allocation_rationale`
explains each position's evidence and any permitted exception to filling the slots.

An ablation, or a position with `intervention_direction: validate`, answers a
stated question: separating competing explanations, verifying a retained
component's contribution, or attributing an interaction. It carries
`ablation_basis`: `question`, `evidence_gap` (why existing evidence does not answer
it, with `evidence_node_ids`) and `decision_effect` (which decision its result
changes). A probe whose every target already has applicable contribution evidence
on that Parent is refused. When stale contribution evidence exists, a relevant
ablation/contribution attempt within the window is recommended; choose the batch
yourself. It is not a per-round quota and never blocks the last positions or an
early window end. Missing contribution evidence leaves the contribution
undetermined; it is never declared established to avoid an ablation. A stagnation
or blocker bottleneck review is likewise recommended, not required.

`oracle_suggestion_batch_size` is set **only** when `open_profile_epoch` is true
(the first plan of the stage, or the start of an exploration window before any
position is committed), and only from `[1, 2, 5, 10]`. Inside an epoch it is
frozen: the Anchor and every Child share it. A different value opens a new epoch
and requires a fresh three-seed Anchor baseline, which the protocol plans first.
The portfolio holds at most one position per execution slot; a longer portfolio
is refused, not truncated.

**May not** change seeds, oracle budgets, the stage, or completed evidence.

## `anchor_selector` — choose the next Anchor

**Receives** `current_anchor`, `eligible_shortlist`, `stage`, `global_objective`,
`active_layer`, `evidence_view` (candidate nodes and Mechanism Clusters), and the
active Round Injection. `active_layer` is populated during Development and null in
Research in Depth. It receives no Blueprint in Research in Depth, and never the
Selection Rationale.

**Returns** `anchor_decision`: `action` (`select_anchor`, `keep_anchor`,
`abstain`), `selected_anchor`, `rationale`, `retained_confirmed_mechanisms`,
`clean_attribution`, `next_scope_compatibility`, `remaining_headroom`,
`curate_findings_used`, `complexity_risk`, `enabled_next_questions`,
`rejected_candidates`, `uncertainty`, `injection_disposition`, and at a Research-in-Depth
window boundary `selection_evidence`.

Research in Depth selects only at an ended exploration window, via
`reselect-anchor`, not at each batch close. One candidate pool holds the current
formal Anchor and every window-produced research node, including intermediates
and descendants. Require complete three-seed, valid-receipt, same-epoch evidence.
A mechanism verdict is evidence about a prediction, not a gate: a node whose
mechanism was refuted or inconclusive is selectable on its score. Read `window_selection.anchor_comparisons`: task regression
is material only when paired mean loss exceeds both the task margin and twice
the paired standard error. Task safety cannot be waived; Parent-relative
anchor_eligibility is not a separate gate. A candidate's mean may trail the
formal Anchor's by at most `score_tolerance` (0.05). `score_floor` stays fixed
however high the window's best score rises. Return `selection_evidence` with
`observed_facts`, `unverified_hypotheses` and known `evidence_node_ids`. A node
below the formal Anchor or the highest-scoring candidate also needs
`score_tradeoff` and a concrete `follow_up_test`. Mechanism potential is a
legitimate reason for that choice when measured evidence supports it: a
mechanism that activated, observable, search-behavior or molecular changes in
the intended direction, or a Curate structural-limitation lesson it addresses.
Plausibility alone is not. Every claim cites supplied evidence. Fallback uses mean, source complexity and node ID. See
`docs/exploration-windows.md`.

**May not** select outside the shortlist, invent evidence, change a stage,
Layer, budget, or score, or treat a Round Injection as binding.


## Versioned research catalog and persistent research

These additions are enabled by publishing a complete catalog. Legacy experiment
records remain readable and unchanged. See `docs/research-design.md` and
`docs/research-operations.md` for storage and operations.

Every role receives compact direct evidence, a frozen catalog version and an
independent history index. Parent intent, the task's registered intent and key
comparisons are direct inputs; long audit receipts stay in published artifacts.
Read catalog counterexamples and applicability conditions as well as support.
Full node/observation records, historical aliases and old catalog versions remain
addressable. Missing artifacts are gaps, not zero-valued measurements.

Blueprint receives explicit planning_budget (cap, wave size, spent and remaining).
Code validates observable ownership, wave limits and Blueprint interfaces; semantic
preservation of inactive Layers remains an implementation and Analyze obligation.

Curate in a catalog-enabled campaign returns, in incremental mode, catalog_review
with incremental interpretations and classifications. It does not rewrite legacy cluster files.
It also returns open_questions, removable_mechanisms and lessons: structured rows
carry statement, source_node_ids, conditions, status and optional mechanism_ids.
Legacy string questions remain accepted. Original response paths and hashes are
retained. Candidate eligibility counts are separate from actual Anchor changes.

Search Policy additionally returns research_updates. It manages persistent goals
(question or performance), approaches, sources, explicit criteria and scope,
understanding, obstacles, dependencies and the next distinguishing experiment.
A dependency must identify the obstacle it removes and how the result changes the
original next step. Every portfolio item identifies the goal and approach and
carries the rationale, question, source nodes, conditions, specific mechanisms and
frozen catalog version. Combination plans name source_node_ids, compatibility,
known_interactions, predicted_behavior and validation; code inheritance remains
single-Parent. Success of sources or subgoals never closes a parent goal.

Scientific criteria register `evidence_layer`; completion must use that layer and
contribution criteria also require `mechanism_ids`, `contribution_scope`
(component or joint) and nonempty `conditions`. A component criterion names one
identity. Joint results answer the specified combination question;
component attribution requires its own evidence. Completion must cite
a current interpretation, not a superseded interpretation of changed sources.
Goal revisions preserve prior criteria and reopen the goal. Completion explicitly
assesses every current criterion with direct source evidence; a scientific answer
names the evidence layer. Performance requires complete paired measured results
against the registered Parent and threshold. A counterexample is not a performance
achievement. Goal and approach changes never reset the lineage's investment.

Dependencies distinguish `relation: requires` from `reference`. A required edge
names a goal criterion and accepted conclusions in `acceptance`; task admission
checks the current assessed outcome and its evidence revision. Merely answering
the prerequisite does not establish the outcome needed by the route. Reference
edges are informational and do not impose prerequisite gates.

Configuration supplies progress-review conditions, not lifetime action/oracle
ceilings. Account counters remain reports. At a review point record a reasoned
continue/validate/alternative/prerequisite/combine/suspend/redirect/blocked decision.
An empty portfolio may end the window with a sourced `window_end`, including
candidate comparisons, evidence sufficiency, deferred questions and uncertainty.
Only human stop_research_in_depth stops the stage.



## Curate `historical_review` — scoped knowledge review

Curate is the one role that maintains cross-experiment knowledge. Every
close-round sends it an incremental request; a `historical_review` request is
sent only on evidence: an unread or changed Anchor composition (the Depth Anchor,
or gate Anchors with `stage_boundary_review`), an ambiguous contribution identity
after a merge or split, a mechanism whose conflicting experiments were reopened by
new evidence, an interpretation predating changed sources, or a human request.
No elapsed round count triggers it. The request freezes the reasons, a bounded
scope (at most 24 nodes; `review_scope.deferred` counts the remainder, which
becomes later requests), the recorded gaps of each scoped object and the catalog
version; each object is asked about once per state of its evidence.

Receives the frozen catalog, classification index, source history index, new
counterexamples and review reasons. Returns catalog_review with reason and
base_version, and explicit mechanisms, families, assignments, interpretations,
mappings, retained_compositions and handoffs where justified. Every identity or
scientific interpretation has a source or remains needs_review. Merges and splits
retain old IDs as mappings; old versions continue to resolve their own references.
A legacy cluster can map to several specific mechanisms. Catalog reorganization
never resets experiment age. No experiment slot is reserved while waiting.

Knowledge review revises classification and synthesis; goal review chooses the
next research action. Neither fabricates results, edits the experiment ledger,
changes an Anchor, consumes oracle budget or advances a campaign stage.

## Curate and the research knowledge tree

A campaign configured with a knowledge tree keeps cross-experiment knowledge in a
tree shared across campaigns and scenarios, maintained only by Curate: roots are
families, and Curate decides the levels below them. It records algorithmic and
structural changes and the insights they taught, never local tuning, in text that
names no Objective and no experiment node (experiment IDs go in an insight's
`support`). Changes are append-only patches with a sequence number; nothing hashes
source files. A migration request screens one catalog family: every mechanism is
kept (rewritten in transferable language) or removed with a reason, and a human
reviews the screening before it is applied. In such a campaign there is no
round-level Curate request and no historical review: every recorded research node
(improve, ablation, draft) gets one node-mode request when its ticket is recorded,
and Curate returns a `knowledge_curation` (`recorded` with a tree patch, or
`skipped` with a reason, plus optional campaign-local `findings`). The round closes
after every recorded research node of it was curated. `.claude/agents/curate.md`
holds the op table, the node request and the migration response.

## Catalog identity and coverage maintenance

Bootstrap initializes a resumable source catalog. Each catalog-enabled round
ingests Curate evidence; evidence-triggered historical reviews refine it. `catalog.family_navigation` provides research question, principle, boundary
and specific mechanism IDs; `detail_path` resolves variants and source material.

New identity admission requires `catalog_selection` in a new bound intent and
`identity_decisions` in a semantic review. Search nearest existing mechanism and
family IDs against the fixed version, then choose reuse, variant, new_mechanism
or new_family, with a reason and substantive distinction. Variants describe their
implementation difference; new families explain why old boundaries cannot contain
them. Names, layers and text similarity do not establish equivalence. Numerical
recovery that preserves a method is usually a variant.

Retirements replace identities without deleting objects, aliases or old versions.
Active counts exclude retired objects. Each retained classification explains its
nearest substantive distinction. Reclassification does not reset experiment age.

Coverage distinguishes unread, needs_recheck, inspected_unresolved and interpreted.
Receipts give sources, actual work and typed gaps (missing_material, new_experiment
or semantic_followup) with next actions. Requested, processed and unprocessed
scope persists. Workflow completion and full-history coverage are separate.
New evidence reopens affected mechanism/family syntheses. Previously reviewed
labels do not exempt a classification from a comprehensive review.

`composition_reviews` describe each Anchor's source hash, mechanism and variant
IDs, retained/modified/removed/uncertain states, sources and unknowns. Only a
complete source-supported composition establishes retained_compositions. Unknown
composition creates a catalog-review task, not a clean contribution report.
Scientific contribution still requires an applicable controlled result.

## Ticket handoff identity

Per-ticket requests have immutable paths, explicit phases and a binding hash.
After bind-intent, apply reads the fresh request returned by that command.
Each bound response is journaled per ticket. Resubmitting the same response
does not bind it again. A revised plan before formal evaluation is a new,
traceable revision, and a superseded response cannot be bound again.
Reports are written to the request's absolute response_path; Analyze and assemble
use the same resolver, and conflicting staging copies are rejected. Active
replications read current ticket seeds; Parent evidence resolves the accepted
archived attempt. Root comparisons have no fabricated Parent. Missing evaluator
summaries are represented only by trusted execution-failure receipts, with
unknown scores and oracle consumption left unknown.
