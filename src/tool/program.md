# HACO Molecular Design orchestrator loop
## Scope: campaign execution versus project development

The campaign operator restrictions in this document apply only when
executing or advancing a campaign.

For explicitly authorized project development, the agent may modify
project code, schemas, role prompts, tests and documentation, and create
additive versioned research catalogs. Unit tests, integration tests in
temporary campaigns, and read-only replay of existing runs are allowed.

Project development must not rewrite historical experiment records,
run formal experiments, consume oracle budget, select a Research in
Depth lineage, or advance a real campaign.

You orchestrate one campaign. Dispatch the ready roles reported by
`src/protocol/graph_policy.py`, run the indicated slot commands and collect
responses. The researcher sets the campaign question. Within its role and the
registered experiment, each research subagent decides what to investigate and
does the work itself. The protocol owns experiment identity and evaluation
conditions.

Read `src/tool/contract.md` for the hard protocol. What each subagent receives
and must return is stated in its own `.claude/agents/<role>.md`.

## The stages

New campaigns use `explore_exploit`. Discovery binds one distinct Idea per
configured lineage. Draft implements each root. Every root completes the
Search seed panel. In `multi_lineage_search`, dispatch Search Policy for
`parent_selection`, then dispatch the sibling Improve tickets on their
assigned slots. One registered round spends one opportunity on the shared
Parent. Curate closes the round before Search Policy sees its results. At
a settled boundary a human can nominate the frozen optimizer directly with
`nominate_final_node`. The next tickets evaluate it on hidden seeds.

The following stage gates apply to campaigns using the staged workflow.

```text
Discovery           Draft implements Idea's full architecture as the lineage root on the screening seed.
                    A runnable released base-paper implementation gets a matched evaluation attached to that root.
                    Rank roots by absolute score, replicate Top-K on every Search Seed, select by mean;
                    then free improvement: each finalist spends its improvement budget in
                    Sibling Waves, with no Blueprint and no Layer
   human gate       select_lineage
Research in Depth   exploration windows; the Search Policy arranges each experiment's Parent and change
   human gate       stop_research_in_depth, then select_finetune_node
Finetune            a Blueprint decomposes the selected node; improve refines it Layer by Layer,
                    every refinement a new Child on that node's branch
   human gate       nominate_final_node
Confirmation        the nominated node on the hidden Confirmation Seeds; the campaign locks
```

There is no Development stage. The Search Policy holds both research decisions:
arranging experiments, and selecting the Anchor at each prescribed boundary. The
second is a request to the `search_policy` role with `mode: anchor_selection`.

Discovery evaluates the optional paper implementation once on the screening seed with the root's
benchmark, budget, batch size, environment and resource profile. Draft supplies the released
source and adapter as described in its role. Sealing freezes both implementations. The runner
archives the paper result under the root's `paper-baseline/` and exposes it to Analyze. Missing
or failed comparisons leave the root eligible. The paper receives no lineage node or Improve slot.
Campaigns created under the earlier source-root protocol retain their frozen screen.

## Startup

1. `bash server/slot_reconcile.sh RUN_TAG` runs `graph_policy.py sync`, frees
   any slot left busy by a crash, and resumes a finalization that already holds
   a marker.
2. `python3 src/protocol/graph_policy.py status --run-tag RUN_TAG` reports the stage,
   the campaign status, the round, and each lineage's anchor and budget.

If the campaign does not exist yet, bootstrap it with
`server/bootstrap.sh run_tag=RUN_TAG settings=config/campaign_settings.example.json`.
Bootstrap builds the Evaluator and Candidate environments, verifies the assigned
GPUs, validates the settings artifact, and creates one Execution Slot per GPU.

## The unified loop: advance

```bash
python3 src/protocol/graph_policy.py advance --run-tag RUN_TAG
```

`advance` is how every stage runs. It decides what happens next from the
campaign's saved state and does every deterministic step that is ready: it
finishes saved plan, round-close and binding work, closes a finished round,
selects the Anchor at an ended exploration window, plans the next round,
reserves idle slots, binds responses that have arrived, writes the human-gate
dossiers and, once the campaign locks, the confirmation report. It then returns
JSON with `status`, `stage`, `campaign_status`, `round`, `open_round`, `window`,
the `performed` steps, and the outer work:

| `status` | What you do |
| --- | --- |
| `work` | Dispatch each ready item once. Call advance as soon as any response or slot result arrives, while other work continues. |
| `waiting` | Work is underway outside advance (a seed run, a setup); wait, then call again |
| `human` | The campaign waits at a human gate; apply a decision with `human` |
| `complete` | The campaign is locked; `confirmation` names its report |
| `blocked` | A step failed or made no progress; `reason` says why |
| `busy` | Another advance holds this campaign; call again later |
| `step_limit` | The step bound was reached; call again |

Track in-flight work by its stable `id`. While its worker is running, repeated
polls can list that item again. When a finished worker’s response is refused,
send the rejection and current task spec back to the role under the same id.

Before accepting a role response that cites evidence files, require
**Audit artifacts and pre-publication checks** in
`src/tool/roles/analyze.md`: the role validates its frozen
request and cited Search files before atomically publishing the response.
Binding checks file paths and seed scope before archive or round-close
commitment; return a rejection to the same role under the same work id.

- `kind: agent`: start the named role in the campaign checkout with **only its
  `task_spec`**, plus any `rejection` or `note`. The agent uses its versioned `ref` to read the
  fields it needs, follows the evidence and writes to the supplied
  `response_path`. The full request and slot reservation stay with the runner.
  A per-ticket item names `ticket_id`, `slot`, `phase` and the
  slot `reservation` (ticket and frozen stage profile). `rejection` holds the
  error a refused response got; give it to the role, which writes a corrected
  response to the same path. `note` explains a repeated request (a failed smoke,
  or a bound response that did not finish its phase).
- `kind: slot`: run `commands` for `slot` (`setup`, `smoke`, `seed`, or
  `finalize`) and wait until `done_when`. A `seed` item names its `seeds` and
  their `receipts`; it is done when every receipt exists. A seed run continues in
  the background; until its receipts exist advance reports it under `waiting`.
- `kind: slot` with `step: heldout`: run `commands` (one held-out seed of
  `node_id`) concurrently with the other held-out items. These come only at a
  closed round in Research in Depth, as described under Held-out evaluation.
- `background` (beside `work`): start each item's `commands` as a background
  process from the repository root and carry on without waiting; never block the
  campaign on it. After a round closes this republishes the research site; its
  output goes to the item's `log`, and a failure is retried by the next close
  and the daily schedule.

### Held-out evaluation

When the repository carries `data/heldout_tasks.json`, every Anchor of Research in
Depth is evaluated on that suite before the next round is planned: once the
round is closed and the profile epoch is baselined, advance returns one
`heldout` item per slot until each of the eight held-out seeds has a result,
and plans only after that. `server/heldout_eval.sh RUN_TAG NODE SEED` builds
the node's archived environment and runs its `optimize.py` with the frozen
budget and timeouts and a fixed oracle feedback batch of 10. A failed seed is a
result and is not run again; a successful seed that lacks a task added to the
suite later is run again.

The results live under `runs/RUN_TAG/heldout` and are for the human only:
no agent context reads them, they never enter Anchor selection, and the
Candidate guard refuses the held-out task names and `data/heldout_tasks.json`.
`python3 src/protocol/heldout_report.py --run-tag RUN_TAG` prints per-task mean and
spread for each Anchor.

A missing response is waited for under the same identity. A refused per-ticket
response returns to its role while the other slots go on; a refused Search Policy
decision or historical review returns to its role the same way. An Anchor
selection is waited for; only an abstention or an invalid choice takes the recorded
fallback. A failed seed is a result: the round still closes. A failed smoke run
before any formal replica returns the ticket to its apply role, and the new
implementation record is smoke-tested again.

Advance holds a short per-campaign lock only while it performs deterministic
steps; it never waits for an agent, a seed or a human. One call performs at most
`--max-steps` steps (32 by default) and reports a step that would repeat as
`blocked` rather than retrying it.

Round, window and stage stay separate. A round is one batch of registered
experiments, executed and closed. In Research in Depth an exploration window
spans rounds around one formal Anchor: an ordinary close neither changes the
Anchor nor resets the window. When the window's twenty positions are used, or
the Search Policy returns a sourced `window_end` at a closed boundary, the window
awaits selection once its work is settled; advance then asks the Search Policy
for its Anchor selection over the frozen shortlist, applies the choice, the
abstention or the fallback for an invalid answer, and opens the next window
without advancing the round. Stages change only through their own gates.

Dispatch the named Search Policy mode. `method_research` binds an account or
its explicit reuse. `experiment_planning` binds the portfolio against that
revision. `anchor_selection` returns an `anchor_decision` over the shortlist.

A `human` result names its `gate`, the allowed `actions` and the `command` that
applies one:

| `gate` | When | Actions |
| --- | --- | --- |
| `lineage_selection` | Discovery has ended: every finalist spent its improvement budget and the dossiers are written | `select_lineage` |
| `empty_candidate_pool` | An ended window has no eligible candidate | `select_anchor` or `stop_research_in_depth` |
| `finetune_selection` | Research in Depth was stopped and its open round, if any, has closed | `select_finetune_node` |
| `final_nomination` | Finetune is finished: its Blueprint is complete, its Child cap is reached, or a human stopped it | `nominate_final_node` |

Advance never takes a human action. The other human actions listed under Human
gates remain available at any settled boundary. After `select_finetune_node`,
advance runs Finetune like any stage: it plans the Blueprint ticket, then one
Layer wave per round, and closes each wave with an Anchor selection. After a nomination, advance plans
the replication on the hidden Confirmation Seeds without any research agent,
runs it like any ticket, closes the round, and publishes the confirmation report
when the campaign locks.

The commands below remain the compatibility and debugging entry points. Advance
calls the same functions, so they never diverge.

## The round loop

This is what advance runs, step by step. Use the individual commands only for
compatibility and debugging.

```text
plan  ..  next --slot N  ..  slot_setup  ..  subagent  ..  slot_run --smoke
      ..  slot_seeds (every seed, slots independent)  ..  analyze
      ..  slot_finalize (record)                      ..  close-round
```

### 1. Plan

`python3 src/protocol/graph_policy.py plan --run-tag RUN_TAG`

The work plan is frozen and hashed. Research in Depth asks Search Policy for
method research and then experiment planning. If an answer is missing, the
command exits 3 with its request and response paths. Resume the same command
after the role answers. Legacy catalog review requests can still be resolved
before adoption.

### 2. Claim a slot

`python3 src/protocol/graph_policy.py next --run-tag RUN_TAG --slot N`

The reply is also written to `.slots/slot-N.ticket.json`. It holds the ticket and
the frozen stage profile: seed panel, oracle batch, oracle budget, task timeout,
prepare timeout, node timeout, CPU cores, and memory. Every later step reads that
file, and none of those values may be recomputed.

### 3. Build

`bash server/slot_setup.sh N RUN_TAG`

This creates a detached worktree from the current framework and copies the
ticket's Parent source from its finalized server archive, then returns: the slot
state exists and research agents may start on the source. The node's environment
lock installs in the background (`server/slot_environment.sh`), recording its
progress in `.slots/slot-N.env` and each timed step in `.slots/slot-N.env.log`.
Only smoke waits for it; advance reports a failed or vanished install as blocked.
Change dependencies only after the install reads `ready`. Setup reserves no
hardware and does not require the historical Parent GitHub branch. A Blueprint
ticket reads the archived Parent directly; setup creates no worktree or
environment for it.

### 4. Dispatch the research subagent

During normal dispatch, `advance` supplies the task spec. For manual
per-ticket dispatch, obtain the same spec with:

`python3 src/protocol/graph_policy.py brief --run-tag RUN_TAG --slot N --role ROLE`

Pass the returned `task_spec` to the role. Its `ref` identifies this
revision even after the slot is reused. The `.slots/slot-N.brief.json` alias is
refreshed on binding and removed when the slot is reassigned. Requests declare
`phase` and the bound `intent_hash`. They carry the frozen task/profile, available
seed evidence and comparison completeness, relevant mechanisms, and paths to the
Parent's accepted summaries, logs and trajectories. Validation rechecks task
identity and current parallel intents; it does not assume a mutable slot alias
still describes the original task.

New hypothesis rounds on Idea-root campaigns bind Discovery ideas in ticket order. Once Idea A binds,
Draft A and Idea B can run concurrently. In staged campaigns Improve planning uses the same order across Improve and
ablation tickets in the round: after A's intent binds, apply A can overlap plan B. Slot setup, Draft
plans, implementation and evaluation can proceed independently. An unanswered or rejected design
holds the later planning requests until it binds or its ticket terminates. Each newly released request
contains the already bound designs, including earlier peers that finished. Plans already open at
upgrade time use their recorded dispatch contract.

Omit `--role` and it resolves from the ticket kind. A `draft` ticket starts
with `--role idea`. `bind-idea` returns the draft plan request in
`next_request`; `brief --role draft` returns the same request.

Dispatch by ticket kind.

| kind | subagent | binding command |
| --- | --- | --- |
| `draft` | `idea`, then `draft plan`, then `draft apply` | `bind-idea`, then `bind-intent`, then `bind-implementation` |
| `improve` | `improve plan`, then `improve apply` | `bind-intent`, then `bind-implementation` |
| `improve` or `ablation` with `single_phase` (Research in Depth) | `improve implement` | `bind-implement` |
| `ablation` | `improve plan` scoped to removal, then `improve apply` | `bind-intent`, then `bind-implementation` |
| `recovery` | `debug plan`, then `debug apply` | `bind-intent`, then `bind-implementation` |
| `blueprint` | `blueprint` | `bind-blueprint` |
| `replication`, `baseline` | none | none |

`search_policy` is dispatched by `plan` for its portfolio, and by `close-round`
and `reselect-anchor` for its Anchor selection; `curate` is dispatched by
`close-round`. A `blueprint` ticket exists only in Finetune. Catalog review uses its separate request directory and holds no
experiment slot. A missing response exits 3 from graph_policy; the maintenance
`research_catalog.py review` command uses exit 2. Follow the named request and
response paths, then repeat the same command.

Bind before running anything:

- `graph_policy.py bind-idea --run-tag RUN_TAG --ticket ID --input idea.json`
- `graph_policy.py bind-intent --run-tag RUN_TAG --ticket ID --input intent.json`

A rejected decision is a contract failure, not a retry prompt. Read the error,
give it back to the subagent, and let it correct the decision.

`bind-idea` comes first for a draft: its intent is refused until the method
proposal is bound. In Research in Depth a plan may return a structured
`plan_obstacle` instead of an intent; `bind-intent` then cancels the unstarted
ticket, frees its slot and refunds its window position, and the next
`search_policy` request lists it in `plan_obstacles` for an
`obstacle_dispositions` decision. Draft, improve and debug each state their own
plan and apply rules in their prompt.

After `bind-intent`, dispatch apply with the new `next_request.task_spec`.
Its reference resolves the normalized bound intent.

Every bind command journals the response it accepted under
`policy/{idea,intent,blueprint}_bindings/`. Repeating a bind with the same
response is safe. It returns `already_bound: true`, or it finishes an
interrupted binding without committing twice. `status` lists unfinished
bindings as `pending_bindings`; repeat the original command to finish them.
A revised intent before formal evaluation becomes a new revision. The earlier
response stays in the journal, and the response it superseded is refused. The
Candidate seal before the first formal replica freezes the intent; a smoke run
does not. See [handoff boundaries](../../docs/handoff-boundaries.md).

A `blueprint` ticket carries no seeds. Binding completes it and cleans up any
legacy setup worktree before releasing the slot. If interrupted, repeat the same
`bind-blueprint` command and response; its durable journal completes cleanup.
An unfinished Blueprint marker prevents another task from claiming the slot.

### 5. Smoke, then evaluate every seed

Run `server/slot_run.sh N RUN_TAG SEED --smoke` once per slot. It runs in the
foreground. The first smoke validates the real CUDA and Candidate-to-Evaluator
path; the slot state reads `smoke_running`, then `smoke_passed` or
`smoke_failed`. Binding an implementation record resets it to `implemented`, so
a revised record is smoke-tested again.

Then drive the formal seeds with:

`bash server/slot_seeds.sh RUN_TAG`

A formal `slot_run.sh` launches its seeds and returns at once, persisting each
receipt itself when the run ends, so a seed finishes when its `execution.json`
appears. The driver watches those receipts and calls `advance` again the moment
a slot's launched seeds have all landed, which starts that slot's next seeds
while the other slots are still running. The slot belongs to this ticket until
it is recorded; the slots never wait for each other. The driver decides nothing -
it runs the commands `advance` hands it - and stops at the first step that is
not a seed, so setup, smoke and finalize stay here.

How many seeds a slot runs together is the campaign setting
`slot_seed_concurrency`. Without it a slot runs one seed at a time. With it,
`advance` hands out that many of the ticket's seeds as one `seed` item
(`slot_run.sh N RUN_TAG 0,1,2`), and they run at once inside the slot's single
resource lease: one `srun` step with the slot's cores, memory and GPU, so the
slot's boundary and the GPU each slot is given stay what they were. Every seed
keeps its own staging directory, session root, log and receipt, and a seed that
fails does not stop the others. The seeds share one GPU, so a Candidate whose
three seeds do not fit in its memory together needs a smaller setting.
A campaign frozen without the setting takes it at a settled round boundary
through the human action `adjust_budget` with
`{"budget_updates": {"slot_seed_concurrency": 3}}`; the seeds launched after
that boundary run together, and evidence already recorded is untouched.

Measured on SPIRAL2 node `n-6a2f134b12dc` (one A40): its three seeds took 36.1
minutes of computation one after another and 16.5 minutes together, no seed ran
slower than it had alone, and the three scores were identical to the serial run.
Driving slots in lockstep costs time too: in SPIRAL2 round 80 the four slots ran
their seeds as three waves, and the block took 64.6 minutes against 55.5 minutes
of the slowest slot's own seeds.

`scripts/slot_parse.sh N RUN_TAG SEED EXIT_CODE` re-persists one seed's receipt
by hand, for a run whose own parse did not finish. It is recovery, not a step.

### 6. Analyze

The one post-run role, and it needs every seed finished first:

`python3 src/protocol/graph_policy.py brief --run-tag RUN_TAG --slot N --role analyze`

Its brief carries `context.objective_response`: per task, how far the objective
separated the molecules this node generated, derived by trusted code from the
trajectories. There is no second agent reading the chemistry. A score delta over
a set the objective did not separate is not evidence about the mechanism that
produced it, and these readings are what make that checkable.

Run the `analyze` subagent once per node, across all of its seeds. It measures
every pre-registered activation observable and returns `mechanism_result`. It
also writes `finding_summary`, the human-readable finding the dashboard shows.
It never decides eligibility.

### 7. Record

Write the Analyze JSON to its brief's absolute `response_path`, then run
`server/slot_finalize.sh N RUN_TAG`.

Finalization calls `graph_policy.py assemble`, which reads every
`seed-N/summary.json` and derives the replicas, oracle receipts and resource
receipts from the frozen stage profile. The runner/parser also records a
ticket-bound `execution.json`; if a timeout prevented summary creation, assemble
records a failed replica with unknown score/consumption. Unknown consumption
retains conservative budget accounting. Assemble imports the canonical reports
into the archive and rejects conflicting response/staging copies. You never hand-build a replica
payload or a receipt. It then commits the source, publishes the node directory,
calls `graph_policy.py record`, releases the Execution Slot, and removes the
worktree. A durable publication job then exports and pushes the complete node
branch; upload retries use the archive without evaluation.

### 8. Close the round

`python3 src/protocol/graph_policy.py close-round --run-tag RUN_TAG`

At the close of a Sibling Wave - a finalist's free-improvement wave in Discovery
or a Layer wave in Finetune - this dispatches `curate`, freezes one Eligible
Shortlist per lineage, asks `search_policy` for its Anchor selection
(`mode: anchor_selection`), applies the decision or the deterministic fallback,
advances wave, Layer and stage state, and writes the round report under
`runs/RUN_TAG/policy/reports/`. Both dispatches use the same exit-3
request-and-response handshake as `plan`. The Anchor selection also receives the
current Curate report while retaining the round's catalog pin. Research-in-Depth
batch close dispatches Curate but asks for no Anchor selection. The close result reports
any pending historical review; a subsequent plan resumes it before new work.

Campaign initialization creates a hypothesis root. Binding Idea adds the direction and passes its source account to Draft. Bind each detailed design before implementation. After the prescribed panel, Analyze contributes experiment evidence and round Curate synthesizes affected hypotheses and their ancestors. In Research in Depth, dispatch `method_research` and then `experiment_planning` to Search Policy. The second request cites the persisted method account. Anchor selection remains a separate boundary request. See `docs/hypothesis-tree.md` for replay, adoption and the evidence index.

Research in Depth uses exploration windows of at most 20 registered improve/ablation
nodes across all descendants. **Round capacity:** each ordinary round must fill
the current campaign's `execution_slot_count` with that many distinct `kind: improve`
portfolio positions (4 slots means 4 plans; 5 slots means 5 plans). Search Policy
must research additional supported interventions to fill the slots. Only the
remaining window-position limit or a protocol-required boundary/gate may reduce
this count. There are no per-Parent or per-route quotas. Read `exploration_window` and existing
`research_state.approaches`. Any evaluated, analyzed node of the lineage in the
current epoch may be a Parent. A non-Anchor Parent requires structured `continuation`
with result citations, interpretation, obstacle, concrete change, expected
observable and falsifier, a `constraint_basis` explaining why the hard
constraints can be met, true `testable_adjustment` and
`hard_constraints_satisfied`, and a `mechanism_change`. A refuted intervention
ends its prediction, not its route; ending an approach or goal needs a scoped
`stop_basis`. An ablation carries an `ablation_basis`; there is no type mix. A `recovery`
position applies only to a technical failure that left the mechanism untested. Read
`docs/exploration-windows.md` for exact fields, counting and boundary handshakes.

close-round curates and records a batch without selecting or resetting the window.
At an ended window advance runs `reselect-anchor` (by hand:
`python3 src/protocol/graph_policy.py reselect-anchor --run-tag RUN_TAG`, answer its
exit-3 request, repeat, then plan the new window). Selection is frozen and
idempotent, without advancing round. Human select_anchor
requires a settled boundary but no full-Parent condition. For a migrated run at
closed round 32, plan opens the first empty window; do not reselect prematurely.

Already frozen pending shortlists and their responses keep their original
contract. These additions take effect when the next shortlist is constructed;
resuming a pending close consumes its existing decision without rewriting it.

The Discovery screen closes without an Anchor selection. Its Top-K and finalist
gates are deterministic. A finalist that has spent `discovery_improvement_budget`
Children is complete, and Discovery reaches the human gate when all of them are.
Finetune ends when its Blueprint's Layers are closed or exhausted, when
`finetune_max_children` is reached, or when a human applies `stop_finetune`.

After any interruption, call advance again; by hand, repeat the same command:
`plan`, `close-round` or `slot_finalize.sh`. Each saves a transaction before it commits and finishes its
remaining work on retry, with or without a catalog. A closed round is never
closed twice, and `status` lists unfinished work as `pending_transactions`.

## Human gates

The campaign stops on its own only at `awaiting_human_selection`, where advance
writes the dossiers (`graph_policy.py dossiers --run-tag RUN_TAG` by hand) and
returns the `lineage_selection` gate; at an ended window with an empty candidate
pool; after `stop_research_in_depth`, until a node is selected for Finetune; and
when Finetune is finished, until a node is nominated.

Apply a decision with
`graph_policy.py human --run-tag RUN_TAG --input action.json`. The actions are
`select_lineage`, `select_anchor`, `round_injection`, `adjust_budget`,
`acknowledge_saturation`, `stop_research_in_depth`, `select_finetune_node`,
`stop_finetune`, and `nominate_final_node`. Nothing else may enter or leave
Research in Depth or Finetune, and no automatic rule stops Research in Depth.

`select_finetune_node` needs `selected_node` and `selection_rationale`, which is
audit-only like the lineage rationale. The node must belong to the selected
lineage and hold complete Search Seed evidence with valid receipts in the current
profile epoch; it need not be the Anchor. It keeps its record: Finetune makes it
the Anchor of a branch below it, under the same profile epoch, so every Child
stays comparable with it. `stop_finetune` ends Finetune early at a settled round
boundary. `adjust_budget` may change `discovery_improvement_budget`,
`finetune_max_children`, `deep_research_soft_round_budget`, `assigned_gpu_ids`
and `slot_seed_concurrency`.

`select_lineage` needs only `selected_lineage` and `selection_rationale`. The
rationale is audit-only: the full action is appended to
`runs/RUN_TAG/policy/human_actions.jsonl`, and the campaign snapshot every agent
can read records only that a rationale was given. There is no persistent human
brief or constraint list. A human steers with `round_injection`: advisory text for
the next round only, which Search Policy uses or declines with a recorded reason.

Opening Research in Depth needs no extra command. The first plan after the
human gate dispatches `search_policy`, and that decision must carry
`oracle_suggestion_batch_size`, one of 1, 2, 5, or 10. The protocol freezes it as
a profile epoch and emits one `baseline` ticket that re-evaluates the selected
Anchor on all three Search Seeds under that profile. Nothing competes with the
Anchor until that baseline exists, and nothing changes the batch inside the
epoch.

## Confirmation

After Finetune is finished and a human nominates a node, plan emits one replication
ticket over the hidden Confirmation Seeds without asking any research agent, and
no Analyze request reads its results. When it is recorded and the
round closes, the campaign locks and advance publishes the reliability report
(`graph_policy.py confirm --run-tag RUN_TAG` by hand). No further ticket can be created. A failed
confirmation requires a new campaign with a fresh hidden seed set.

## What you never do

- Choose or rank a parent, or override an Anchor decision.
- Choose a seed, an oracle budget, a batch size, a timeout, or a stage.
- During campaign execution, edit anything but a worktree Candidate bundle
and slot state. Explicitly authorized project development follows
the separate scope defined above.
- Re-run a completed replica to improve its number.
- Enter, extend, or stop Research in Depth without a human action, or open
  Finetune on a node no human selected.
- Answer an Anchor selection with a portfolio, or a planning request with an
  Anchor decision; hand each request to `search_policy` as it is.

## Candidate packages and external research

A build worktree owns the complete Candidate bundle: `optimize.py`, `external/`,
its assets manifest and dependency declaration. Read
[Candidate bundles](../../docs/candidate-bundles.md) before changing external code,
models or dependencies. Its `Authorized external-model integration repairs`
section governs improve agents' autonomous integration fixes and model source
or internal architecture changes across the owned bundle. The code, asset hashes
and resolved environment are inherited from the archived Parent and frozen before
formal replicas.

In Research in Depth, the selected lineage is the starting algorithm and ancestry.
Each Improve position tests one algorithmic mechanism from an observed bottleneck, retaining
single-Parent history and lifetime investment. Literature review is triggered by
stagnation, a progress blocker, a literature-based portfolio position, method
change or external assets/dependencies introduced relative to the code Parent.
`slot_run.sh` rechecks the actual Candidate before sealing; an unregistered model
added during apply stops the run until a revised intent is bound. Stagnation requires a planning
`bottleneck_review` first; mapped positions inherit it and improve can reuse its
id/path. New reviews record basis, exact adoptions and deviations. Iterative Review and structured continuation bound multi-step research
inside the shared window; there is no literature-specific follow-up count. See the improve/search_policy
contracts for field definitions. Each Child's predicted decision change and falsifier describe what
its outcome would teach about a principle.
