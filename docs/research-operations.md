# Versioned research operations

Project maintenance can edit code, schemas, prompts, tests and documentation.
Campaign execution retains the operator restrictions in `program.md`. The commands
below do not run an evaluator, choose a lineage or advance a campaign. Catalog
operations write only below `runs/RUN_TAG/policy/catalog/`.

## Preview, build and publish

```bash
python3 -B scripts/research_catalog.py --run-tag SPIRAL2 preview --review catalog_reviews/SPIRAL2.review.json
python3 -B scripts/research_catalog.py --run-tag SPIRAL2 build --review catalog_reviews/SPIRAL2.review.json
python3 -B scripts/research_catalog.py --run-tag SPIRAL2 validate VERSION
python3 -B scripts/research_catalog.py --run-tag SPIRAL2 publish VERSION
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
python3 -B scripts/research_catalog.py --run-tag SPIRAL2 resolve c-1e7b33da25 --version VERSION
python3 -B scripts/research_catalog.py --run-tag SPIRAL2 rollback PREVIOUS_VERSION
```

Rollback also requires a safe boundary and a validated complete release. It
intentionally permits an older evidence cutoff. Existing plans, tickets and
intents keep their original version; rollback cannot retarget their references.
Never delete old releases used by historical tasks. Explicit merge/split mappings
preserve old identities; a cluster may resolve to multiple mechanisms. Name
similarity never creates an identity mapping.

## Incremental Curate and knowledge review

A published catalog enables the new lifecycle. Without one, legacy campaign
behavior remains available. Configuration is `research_settings.json`, optionally
overridden by `policy/catalog/settings.json`. Defaults:

| Setting | Default | Meaning |
| --- | ---: | --- |
| catalog_review_interval_rounds | 3 | Review accumulated classification and evidence |
| stage_boundary_review | true | Review after Discovery and at the Development human gate |
| require_semantic_review | true | Block the next plan until a due semantic review is answered |
| research_action_limit | 96 | Selected-lineage lifetime action admission ceiling |
| research_oracle_limit | 432000 | Selected-lineage spent plus reserved oracle ceiling |
| progress_review_interval_actions | 8 | Review after completed actions |
| stagnation_review_actions | 4 | Review when no new supported learning/performance is recorded |
| max_goal_dependency_depth | 4 | Bound prerequisite nesting; cycles are rejected |
| max_goals / max_approaches | 16 / 64 | Bound proliferation; existing investment is retained |

These are configuration defaults, not inferred scientific thresholds or ablation
quotas. Change maintenance configuration at a boundary; it does not change frozen
experimental profiles or authorize campaign budget changes. Admission and a
recommendation to continue are separate. Unknown consumption after failure is
reserved conservatively until evidence accounts for it; exact ticket-seed receipts
are preferred to a node's accumulated usage.

Every future close-round keeps new observations and ingests Curate interpretations
and sourced handoffs into a new catalog. Legacy clusters are not rewritten. Full
review uses `catalog_review`; Search Policy's goal progress review is separate.
Historical Curate advice is preserved with its original response path, hash and
round as `historical_pending_review`. It is not presumed to remain unanswered.
Review can link related questions or update a handoff's status while previous
catalog releases retain the original advice. Exact historical names are lookup
aliases and can resolve to multiple mechanisms; they never establish equivalence.

```bash
python3 -B scripts/research_catalog.py --run-tag SPIRAL2 review
```

This writes a request under `catalog/reviews/requests/` and exits 2 while its
response is absent. Give that request to the catalog_review role, write its JSON
to the named response path, and repeat the command. No experiment slot is held.
Unanswered requests keep the same identity. Superseded source versions are kept
in review history and re-requested against the current version. Repeating a
completed manual review without a catalog change returns already_reviewed.
Interrupted publication or round ingestion can be retried. Set
require_semantic_review=false only if planning should proceed on the last complete
catalog while an unanswered review remains pending; it never publishes an absent
response. This task did not issue a live review request or advance SPIRAL2.

Review saves its publication version before changing CURRENT. If interrupted
after publication, retrying completes the same review without issuing a new
semantic request. Per-report ingestion receipts prevent a repeated close from
reapplying old Curate interpretations over a later semantic review.

## Context preview and recovery

```bash
python3 -B scripts/research_catalog.py --run-tag SPIRAL2 context-preview --request runs/SPIRAL2/policy/requests/REQUEST.json
python3 -B scripts/research_catalog.py --run-tag SPIRAL2 context-preview --role search_policy
python3 -B scripts/sync_codex_agents.py --check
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

Round-close transactions live in `catalog/round_transactions/`. Retry the normal
`close-round` command after an interrupted closure, or let the next normal `plan`
finish its outstanding accounting and catalog work before new tickets are admitted.
The same transaction cannot apply another Anchor decision or increment the round
again. Keep its journal and `catalog/ingestions/` receipts when moving a run.
An unclosed round cannot switch catalog versions merely because its evaluators
finished; Curate and Anchor Selector retain the round's pin.

For contribution criteria, register `mechanism_ids` and `contribution_scope`
(`component` or `joint`). The joint result cannot complete an individual component
criterion. Reusing or regrouping the same sources is not new learning progress;
new receipts or revised scientific observations remain eligible for assessment.

Authoritative prompts are `.claude/agents/*.md`. Run sync_codex_agents.py after
editing them; it projects the role files and integrity guard, not hooks.json.
Inactive Layer preservation is a prompt/Analyze obligation beyond the program's
checks of observable ownership, interfaces and wave budget; no semantic equivalence
proof of arbitrary code is claimed.

## Before a human opens Research in Depth

Read the build report and unresolved catalog questions. Review the selected
Anchor's retained mechanism composition before treating contribution gaps as
complete; unknown composition is explicitly not proof of settled contribution.
The human still selects a lineage and may supply a brief and must-preserve rules.
The subsequent normal plan asks Search Policy to form persistent goals and routes,
select the allowed oracle batch, then creates the mandatory profile baseline.
No result from Development bypasses that baseline. New formal experiments require
normal campaign authorization; none were run by this maintenance task.

Missing Parent seeds, the incomplete residual-correlation comparison, causal
mediation of the C/N-exchange endpoint gain and the gradient reconstruction
discrepancy remain scientific questions. Catalog review can improve interpretation;
it cannot supply unperformed controls or make incompatible profiles comparable.
