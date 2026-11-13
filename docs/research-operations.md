# Versioned research operations

Project maintenance can edit code, schemas, prompts, tests and documentation.
Campaign execution retains the operator restrictions in `src/tool/program.md`. The commands
below do not run an evaluator, choose a lineage or advance a campaign. Catalog
operations write only below `runs/RUN_TAG/policy/catalog/`.

## Preview, build and publish

New campaigns call the following operation from bootstrap immediately after
campaign initialization. Retry it directly after an interrupted initial build;
it reuses any complete staged version and never initializes a second campaign.

```bash
python3 -B src/protocol/research_catalog.py --run-tag RUN_TAG initialize
```

```bash
python3 -B src/protocol/research_catalog.py --run-tag SPIRAL2 preview --review runs/SPIRAL2/policy/catalog/semantic-reviews/2026-09-23/review.json
python3 -B src/protocol/research_catalog.py --run-tag SPIRAL2 build --review runs/SPIRAL2/policy/catalog/semantic-reviews/2026-09-23/review.json
python3 -B src/protocol/research_catalog.py --run-tag SPIRAL2 validate VERSION
python3 -B src/protocol/research_catalog.py --run-tag SPIRAL2 publish VERSION
```

Use the version printed by build. Preview reads only. Build writes a complete,
content-addressed release and report; it does not select it. Repeating a build
with unchanged sources/review yields the same version and counts. A source
manifest hashes ledger records, search replicas, published code and extra cited
audits. A concurrent ledger change invalidates a build. CLI mutations share the
campaign lock; program callers already hold it. No historical file is rewritten.

Publication validates the completion marker and current source hashes, and
requires a closed round, terminal tickets, no reserved slots and no pending Anchor decision. If a
campaign resumed, keep the staged version and retry a fresh build at the next safe
boundary. CURRENT changes atomically after validation. Failed build/publication
leaves the previous complete version selected. A release's COMPLETE marker gives
its build time; publication metadata gives switch time. Entries retain original
round/time and interpretation revision separately; rebuilding never makes an old
experiment recent.

```bash
python3 -B src/protocol/research_catalog.py --run-tag SPIRAL2 resolve c-1e7b33da25 --version VERSION
python3 -B src/protocol/research_catalog.py --run-tag SPIRAL2 rollback PREVIOUS_VERSION
```

Rollback also requires a safe boundary and a validated complete release. It
intentionally permits an older evidence cutoff. Existing plans, tickets and
intents keep their original version; rollback cannot retarget their references.
Never delete old releases used by historical tasks. Explicit merge/split mappings
preserve old identities; a cluster may resolve to multiple mechanisms. Name
similarity never creates an identity mapping.

## Incremental Curate and knowledge review

A published catalog enables the new lifecycle. Without one, legacy campaign
behavior remains available. Configuration is `config/research_settings.json`, optionally
overridden by `policy/catalog/settings.json`. Defaults:

| Setting | Default | Meaning |
| --- | ---: | --- |
| stage_boundary_review | true | After the Discovery screen and at the Discovery human gate, check every Anchor's component attribution |
| require_semantic_review | true | Block the next plan until a due semantic review is answered |
| progress_review_interval_actions | 8 | Review after completed actions |
| stagnation_review_actions | 4 | Review when no new supported learning/performance is recorded |
| max_goal_dependency_depth | 4 | Bound prerequisite nesting; cycles are rejected |

The number of goals and approaches is not limited, so Research in Depth can keep
opening routes and combining finished ones. Search Policy sees open goals and active
approaches in full; ended, answered and achieved ones appear as summaries, with their
full records in the cited research revision.

Elapsed rounds alone never call a semantic reviewer. These are
configuration defaults, not inferred scientific thresholds or ablation quotas. Change maintenance configuration at a boundary; it does not change frozen
experimental profiles or authorize campaign budget changes. Admission and a
recommendation to continue are separate. Unknown consumption after failure is
reserved conservatively until evidence accounts for it; exact ticket-seed receipts
are preferred to a node's accumulated usage.

Every future close-round keeps new observations and ingests Curate interpretations
and sourced handoffs into a new catalog. Legacy clusters are not rewritten. A
historical review is Curate's `historical_review` mode and is requested only on
evidence: an unread or changed Anchor composition (in Research in Depth the
Anchor; at the Discovery human gate every Anchor when `stage_boundary_review` is on),
an ambiguous contribution identity, a mechanism whose conflicting experiments new
evidence reopened, an interpretation older than its changed sources, or a manual
request. Each request is bounded (at most 24 nodes); the rest is listed as
`deferred` and requested after it completes, one request at a time, and plan goes
on only when none is due. An object is asked about once per state of its evidence.
A review the catalog refuses (for example a missing or external source) returns to
Curate with the reason. Search Policy's goal progress review is separate.

An interpretation is older than its sources when an input it read changed. Each
entry records `interpretation_inputs`, one digest per input of its evidence
revision (node record, search replicas, code, Parent record and replicas, and the
Candidate and Parent bundles). An input that a later formula adds and the record
lacks is taken as read at first sight: a formula change is not new evidence, while
a changed digest of a recorded input is. An entry recorded before these records
counts as read when its interpretation revision matches the current inputs, or the
inputs a revision covered before Candidate bundles (2026-10-02); otherwise it stays
stale until reviewed.
Historical Curate advice is preserved with its original response path, hash and
round as `historical_pending_review`. It is not presumed to remain unanswered.
Review can link related questions or update a handoff's status while previous
catalog releases retain the original advice. Exact historical names are lookup
aliases and can resolve to multiple mechanisms; they never establish equivalence.

```bash
python3 -B src/protocol/research_catalog.py --run-tag SPIRAL2 review
```

This writes a request under `catalog/reviews/requests/` and exits 2 while its
response is absent. Give that request to curate (historical_review mode), write
its JSON
to the named response path, and repeat the command. No experiment slot is held.
Unanswered requests keep the same identity. Superseded source versions are kept
in review history and re-requested against the current version. Repeating a
completed manual review without a catalog change returns already_reviewed only
after full processing coverage is recorded. A partial response completes that
workflow but leaves explicit carryover; another manual review gets a fresh
request for the remaining work.
Interrupted publication or round ingestion can be retried. Set
require_semantic_review=false only if planning should proceed on the last complete
catalog while an unanswered review remains pending; it never publishes an absent
response. Catalog review itself never advances a campaign.

Review saves its publication version before changing CURRENT. If interrupted
after publication, retrying completes the same review without issuing a new
semantic request. Per-report ingestion receipts prevent a repeated close from
reapplying old Curate interpretations over a later semantic review.

## Querying the catalog on demand

The catalog is the campaign's background experiment index. In a campaign joined
to a knowledge tree no request carries a slice of it: research roles read the tree
first, follow an insight's support to its experiment, and ask the catalog only for
the full history, for experiments the tree does not hold, or to judge a repeated
attempt. Two read-only commands serve that; neither takes the campaign lock or
writes below `catalog/`.

```bash
python3 -B src/protocol/research_catalog.py --run-tag RUN_TAG query --parent NODE --text "batch selection"
python3 -B src/protocol/research_catalog.py --run-tag RUN_TAG query --not-in-tree --rounds 40-60
python3 -B src/protocol/research_catalog.py --run-tag RUN_TAG locate NODE_ID
```

`query` returns compact rows from one catalog version (`--version`, default the
published one). `locate` reads the experiment's ledger record and lists its
Research Intent, source, per-seed summaries, logs and trajectories, Analyze report
and Curate decision; it needs no catalog. See
[the knowledge tree](knowledge-tree.md#the-tree-first-the-catalog-on-demand) for
the filters, the row fields and the labelled view.

## Context preview and recovery

```bash
python3 -B src/protocol/research_catalog.py --run-tag SPIRAL2 context-preview --request runs/SPIRAL2/policy/requests/REQUEST.json
python3 -B src/protocol/research_catalog.py --run-tag SPIRAL2 context-preview --role search_policy
python3 -B src/tool/sync_agents.py --check
```

Previews and before/after composition reports go in catalog/context_previews.
Published output replaces expired slot paths when recoverable. Gaps remain explicit.
The search_policy preview is code-derived, with no selected lineage and no saved
research state; it is not a historical request. Normal plan requests after human
selection supply persistent goals, approaches, attempts, investment and review_due.
Only selected evidence is inline; the index defines legal search-history citations.

Research revisions live in policy/research/LINEAGE/versions, with an atomic CURRENT
pointer. Plan transactions preserve reserved investment across interrupted commits.
Profile opening preserves the policy's goal update before its campaign event, so
recovery admits the mandatory baseline once even if ticket creation was interrupted.
Do not delete or reset these records to retry an approach. Goal criteria revisions
reopen the goal and preserve previous criteria. A different question or approach
does not reset the lineage account. A completed subgoal never completes its parent.

Plan and round-close transactions are run control, written to
`policy/transactions/plans/` and `policy/transactions/rounds/` whether or not a
catalog is enabled. Runs from before this separation keep theirs in
`catalog/plan_transactions/` and `catalog/round_transactions/`. Those are read
in place and never rewritten; finishing one writes its completed copy to the
new directory. Retry the normal `close-round` command after an interrupted
closure, or let the next normal `plan` finish its outstanding report,
accounting and catalog work before new tickets are admitted. The same
transaction cannot apply another Anchor decision or increment the round again,
and a closed round is never closed twice. `status` lists unfinished plan,
round-close and node-finalization work as `pending_transactions`. Keep both
transaction directories and the `catalog/ingestions/` receipts when moving a run.
An unclosed round cannot switch catalog versions merely because its evaluators
finished; Curate and the Search Policy's Anchor selection retain the round's pin.

Research evidence must cite `research/LINEAGE/versions/HASH.json`, not the mutable
`CURRENT.json` pointer. New role contexts expose the immutable revision at
`research_state.history_path` (null before a revision exists). Curate rejects
mutable research pointer hashes before a new close transaction is saved.

For a legacy Research-in-Depth transaction already stuck on this exact pointer
mistake, use the bounded recovery handshake:

```bash
python3 -B src/protocol/graph_policy.py repair-close-review --run-tag SPIRAL2 --round 36 --reason 'Replace a mutable navigation pin with its already pinned immutable revision.'
```

The command requires an unfinished, committed Research-in-Depth close and proves
that the old pointer identifies an unchanged immutable revision already pinned
by the original report. Every other pinned source must still match. It exits 3
with a new immutable Curate request/response pair under
`catalog/round_recoveries/`; the Curate agent reads the evidence and returns the
full report with only the proven mutable-pointer hash entries removed. Changes
to scientific conclusions, other hashes, budgets or selection fields are rejected.
Freeze and validate this new response, then repeat the same recovery command.

Recovery saves an additive, hash-bound `accepted.json` receipt without replacing
the original transaction, request, response or round report. It does not close a
round, publish a catalog or charge an experiment. Repeat normal `close-round`
after acceptance; it ingests the corrected report, links the recovery receipt in
its result and completes the original transaction exactly once. Repeated recovery
and close calls are idempotent. Changed scientific evidence or a missing immutable
counterpart is not repairable through this command; those cases require a new
evidence review rather than weakening source validation.

For contribution criteria, register `mechanism_ids`, `contribution_scope`
(`component` or `joint`) and nonempty applicability `conditions`. A component
criterion identifies exactly one mechanism. The joint result cannot complete an individual component
criterion. Reusing or regrouping the same sources is not new learning progress;
new receipts or revised scientific observations remain eligible for assessment.

Required prerequisite edges use `relation: requires` and `acceptance` with a
goal criterion_id and accepted conclusions. A merely answered goal does not
unlock a route: its current assessment must have the required outcome and still
match the evidence revision. Use `relation: reference` for nonblocking context.

## Identity admission, processing coverage and Anchor composition

The same catalog stores research questions, active functional families, specific
mechanisms, variants and evidence. `retirements` preserve replaced identities as
historical mappings; statistics count active and retired objects separately.
Merges are explicit sourced judgments, never a similarity-score operation.

New bound identities require `catalog_selection`; new semantic-review identities
require `identity_decisions`. Both cite the fixed catalog version and nearest
mechanism/family entries, choose reuse/variant/new_mechanism/new_family, and give
a substantive reason and distinction. New families also explain why existing
boundaries cannot contain the proposed classification.

`review_coverage` separates unfinished reading (`unread`, `needs_recheck`) from
inspected but insufficient evidence (`inspected_unresolved`) and a sourced current
explanation (`interpreted`). The latter does not mean a mechanism works. Each
gap specifies missing material, semantic follow-up or a new experiment and the
next action. `review_sessions` retain requested, processed and unprocessed scope;
`workflow_completed` and `full_history_processed` have different meanings.
New results reopen affected mechanism and family syntheses. Old experiment dates
and original verdicts remain unchanged.

Anchor composition reviews record live/modified/removed components and variant
IDs, sources and unknowns. `code_hash` is the recorded implementation identity
(including its lock); `source_sha256` identifies the actual archived source bytes.
An unknown or changed composition yields an explicit catalog-review task in
Search Policy. Even a complete composition does not establish contribution:
the controlled result must match the Parent, combination, profile and conditions.

Search Policy receives compact global family navigation and expands only the
current goal's relevant mechanisms, contrary findings and gaps. Complete source,
long reports and all variants stay at explicit indexed paths. Curate handles new
evidence each round and revises classification and synthesis in a scoped
historical review when evidence calls for one; Search Policy maintains goals and
routes.

Authoritative prompts are `.claude/agents/*.md`. Each is one page (role and
handoff, read first, input, do, output, never) and names the rules it needs:
`src/tool/shared_rules.md`, `src/tool/ticket_roles.md` and the role's field rules
in `src/tool/roles/`. Run sync_agents.py after editing a prompt; it projects the
role files and integrity guard into `.codex`, not hooks.json.
Inactive Layer preservation is a prompt/Analyze obligation beyond the program's
checks of observable ownership, interfaces and wave budget; no semantic equivalence
proof of arbitrary code is claimed.

## Per-ticket handoff and recovery

`recovery_attempts` remains a cumulative audit count of recorded failed attempts,
including failures before a recovery ticket. It no longer controls lineage
viability, replacement, stage completion or campaign termination. New campaign
settings omit `recovery_attempt_limit`; old settings may keep it, but its value
is ignored. Explicit legacy values remain in frozen settings so their hashes and
historical references are preserved. No configuration migration is required.
Existing terminal decisions and experimental records are not rewritten or
automatically reopened by this change.

Normal repair and retry scheduling remains in place. Each execution still has
its frozen prepare, task and node timeouts. Failed Children still consume the
normal Child allowance, and research budget admission and human gates still
apply independently of the diagnostic counter.

`brief` returns an immutable request path, a `phase` and an `intent_hash`.
Give that path to the role. After `bind-intent`, use the returned apply brief;
the earlier plan request remains unchanged. The runner checks the run, ticket,
seed and intent before evaluation. A changed intent cannot be registered after
the Candidate seal or other evaluation evidence exists. The shared slot alias
is only a convenience pointer.

`bind-idea`, `bind-intent` and `bind-blueprint` share one binding service with
a per-ticket journal in `policy/idea_bindings/`, `policy/intent_bindings/` or
`policy/blueprint_bindings/`. Repeat a bind with the same response after any
interruption. The service distinguishes an accepted response, a committed
snapshot and finished follow-up work, and `status` reports unfinished
bindings. Keep these journals when moving a run. They hold the frozen
responses, including superseded intent revisions. See
[handoff boundaries](handoff-boundaries.md).

Analyze writes to the absolute `response_path` in its brief.
Assemble reads this canonical response and archives it. Legacy staging
reports remain accepted, but conflicting response/staging copies are rejected.
Do not retry by changing report copies or fabricating a completed result.

`slot_run.sh` saves a ticket-bound `execution.json` after the process exits.
The parser accepts timeouts with no summary, including truncated JSON, as failed
replicas. Unknown scores stay null; unknown oracle consumption does not refund
the reserved research budget. The exit receipt records a process fact, not a
mechanism verdict. For manually supervised execution,
`.evaluator-venv/bin/python -B server/slot_receipts.py parse --slot N --run-tag RUN_TAG --seed SEED --exit-code CODE`
records the actual observed exit code. Never invent that code
to mark an unexecuted seed complete.

Retry `slot_finalize.sh N RUN_TAG` after interrupted finalization. The accepted
replica records its run-relative `artifact_ref`; same-seed recovery can point to
`nodes/NODE/attempts/TICKET/seed-N` while preserving the first archive. Recording
the identical result again does not count another attempt. Keep both the archive
and `policy/recordings/` receipts when moving a run. Finalization pushes nothing:
archives stay on the server.

A Blueprint needs no Candidate worktree or environment. If its binding is
interrupted, repeat the original `bind-blueprint --run-tag RUN_TAG --ticket
TICKET --input RESPONSE.json` command with the same response. Its journal in
`policy/blueprint_bindings/` and `.slots/slot-N.blueprint.json` guard cleanup and
keep the slot unavailable until completion. The retry preserves other tasks;
do not delete the marker to make the slot appear free. Normal `next` refuses a
foreign run's slot, unfinished finalization, or incomplete Blueprint cleanup.

## Before a human opens Research in Depth

Read the build report and unresolved catalog questions. Review the selected
Anchor's retained mechanism composition before treating contribution gaps as
complete; unknown composition is explicitly not proof of settled contribution.
The human still selects a lineage and may steer single rounds with Round Injections.
The subsequent normal plan asks Search Policy to form persistent goals and routes,
select the allowed oracle batch, then creates the mandatory profile baseline.
No result from Discovery bypasses that baseline. New formal experiments require
normal campaign authorization; none were run by this maintenance task.

Missing Parent seeds, the incomplete residual-correlation comparison, causal
mediation of the C/N-exchange endpoint gain and the gradient reconstruction
discrepancy remain scientific questions. Catalog review can improve interpretation;
it cannot supply unperformed controls or make incompatible profiles comparable.

Research in Depth has no lifetime action/oracle ceiling. Legacy keys are ignored.
See [exploration windows](exploration-windows.md) for the 20-node window and formal selection.
