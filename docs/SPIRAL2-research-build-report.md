# SPIRAL2 research evidence and continuous research acceptance report

Historical snapshot. See the [2026-09-23 full semantic maintenance report](SPIRAL2-catalog-review-2026-09-23.md)
for the current catalog version, complete processing coverage and remaining scientific questions.

Research-maintenance snapshot: 2026-09-22. The implementation was initially
prepared against `0d091a16070d19c45d5b7e1a22d3077df046531e` and subsequently
published on `agent/root`. GitHub archive publishing is documented separately in
[experiment publication](experiment-publication.md).

The resumed session found an implementation and complete catalog already present.
It added coverage for interrupted review publication, round closure, pinned
catalog versions, learning deduplication and combination attribution. The resumed
research regression passed **289 tests, with no failures or skips**. This is the
research-maintenance count; publication tests were added afterward.

The active catalog remains `v-24964df668985ce7564d5081`. Rebuilding from identical
sources and the same review produces that version. SPIRAL2 remains at sequence
**477**, round **13**, `stage=development`,
`campaign_status=awaiting_human_selection`, with **0** unfinished tickets.
No lineage was selected and Research in Depth was not entered. The original state
update timestamp remains `2026-09-21T04:41:52.022751+00:00`.

Catalog versions, validation reports and context previews are server artifacts
under `runs/SPIRAL2/policy/catalog/`; these paths are not part of the framework
branch. The [semantic review](https://github.com/zhouk2-blip/SPIRAL_expeiment/blob/experiments/runs/SPIRAL2/research-catalog/review.json)
is published with the experiments. Its server working copy is
`catalog_reviews/SPIRAL2.review.json`.

## Coverage and counting rules

| Measure | Recorded value and interpretation |
| --- | --- |
| Algorithm Nodes / observations | 118 / 118, all searchable, including 16 roots and 9 buggy nodes |
| Original clusters / unclassified observations | 57 / 18; original records were not reclassified in place |
| Candidates at observation time / latest node candidates | 23 / 30; later replicas can change node status |
| Actual Anchor changes | 11, plus 4 initial Discovery Anchor assignments |
| Complete three-seed Child panels / complete Parent pairing | 86 / 77; pairing requires successful, compatible seeds |
| Mechanism entries / families | 102 / 62, including 57 families retaining historical grouping meanings |
| Reviewed identities | Explicit assignments for 45 nodes; 20 mechanism identities reviewed, 82 pending |
| Layered node interpretations | 16 reviewed, 102 awaiting semantic review; pending review does not mean nonexecution |
| Intervention directions | 16 root, 18 add, 71 modify, 13 remove; direction alone proves neither execution nor contribution |
| Actual removal interventions | 13: 12 complete paired panels and 1 incomplete panel; only 12 original node roles say ablation |
| Interpreted conditional contributions | 10 positive, 1 negative, 1 below the registered material-effect threshold; remaining cases unresolved |
| Original falsifier / verdict | 38 triggered falsifiers, including 37 legacy confirmed verdicts and 10 candidates; all original values retained |
| Historical handoffs | 77 questions, 2 removable-mechanism recommendations and 4 sourced boundary-case handoffs: 83 total |

These counts describe the audited snapshot and are not program constants.
`executed_interventions=16` counts reviewed execution-layer support; it does not
imply that other experiments did not execute. Families, specific mechanisms and
historical clusters are different objects, and reducing cluster count is not an
acceptance criterion.

Entries preserve code Parent, archived source, evaluation conditions, aliases,
mappings, evidence cutoff and gaps. One old cluster may resolve to several
mechanisms. The same natural-language name may resolve to multiple identities;
name similarity does not merge them. Original signatures, rounds and record times
remain intact. A catalog publication does not make an old experiment recent.

The 306 recorded replicas share the reconstructible settings: batch 10, oracle
budget 300 per task, 5 tasks, task/node/prepare timeouts of 3600/22500/3600 seconds,
and the same dependency lock. Conditions are still stored and compared per
replica. A null Development profile epoch is not treated as an error.

## Five boundary cases

The linked nodes contain their original source, reports and evaluator artifacts.

| Source node | Recorded observation | Revised interpretation |
| --- | --- | --- |
| [n-32ac3137615b](https://github.com/zhouk2-blip/SPIRAL_expeiment/tree/experiments/runs/SPIRAL2/nodes/n-32ac3137615b) | Paired score +0.036896; 20 exchange descendants evaluated, but descendants beating the Parent changed from 452 to 449 out of 2850, and mean child-minus-best-parent changed from -0.089170 to -0.103903 | Execution and direct behavior have support; the predicted downstream benefit has a counterexample. Higher score does not identify that intermediate path as the cause. |
| [n-c55c3d520a2c](https://github.com/zhouk2-blip/SPIRAL_expeiment/tree/experiments/runs/SPIRAL2/nodes/n-c55c3d520a2c) | Zero exchanges after removal across 904 menus with exchange opportunities; paired score +0.021326, with all three seed macros rising | Removal executed. This is evidence against beneficial contribution of the removed component in this Parent/composition, not positive validation of that component. Some task/seed losses remain. |
| [n-95c3f5710341](https://github.com/zhouk2-blip/SPIRAL_expeiment/tree/experiments/runs/SPIRAL2/nodes/n-95c3f5710341) | Scalar group imbalance changed from about 0.7012 to at most 4.59e-8; 435 vector reconstruction checks failed; 450 actual backward checks agreed | Direct behavior is mixed. The failed numerical check remains visible without mechanically overwriting the legacy confirmed verdict. The additional audit is `policy/responses/r0011-09-improve-L03-analyze.audit.json` on the server. |
| [n-fc2c108a5253](https://github.com/zhouk2-blip/SPIRAL_expeiment/tree/experiments/runs/SPIRAL2/nodes/n-fc2c108a5253) | Child seeds 0/1/2 are complete; Parent n-4fa9546e559e has only seed 0 | A single paired difference can be reported. This is not a complete three-seed Parent control or a completed contribution test. |
| [n-ae9cc6c2ca09](https://github.com/zhouk2-blip/SPIRAL_expeiment/tree/experiments/runs/SPIRAL2/nodes/n-ae9cc6c2ca09) | Residual-correlation removal executed in 426 batches; seed-0 deco_hop timed out at 210/300; only seeds 1/2 completed | Execution is separate from a complete contribution comparison. The incomplete result remains unresolved rather than becoming a counterexample by default. |

Semantic review used original intent, analysis, final archived code and necessary
audits. C/N exchange across L01/L07/L16 shares a specific operating principle,
while conditions and implementation variants remain distinct. A removal benefit
in L01 does not substitute for an L16 result. Mixed posterior, inverse and replay
clusters map to their specific mechanisms; name or signature uniqueness did not
automatically delete any mechanism.

The review retains explicit reasons, mappings and source hashes. The catalog
manifest covers 850 source files. COMPLETE records build time; CURRENT and
publication records capture switching time. Complete Parent pairing, supported
contribution and applicability to the current Anchor are separate judgments.

## Role context previews

Sizes are decimal KB for complete UTF-8 request/preview files. Previews replay
historical tasks using the current snapshot and a pinned catalog while preserving
the original stage profile. They do not replace the historical requests.

| Role | Original KB | Preview KB | Direct evidence supplied |
| --- | ---: | ---: | --- |
| Idea | 1005.5 | 342.3 | Bound-method differences, root summaries, failure conditions and method index |
| Draft | 1488.2 | 145.4 | Bound method, implementation requirements, original profile and relevant failures |
| Improve | 30527.9 | 292.3 | Parent intent, target mechanism, support/counterexamples, conditions and ticket rationale |
| Debug | 4811.2 | 83.3 | Failure summary, original intent, archived logs and behavior to preserve |
| Blueprint | 4983.6 | 79.0 | Structure, Layer, child cap, wave size, used and remaining planning budget |
| Analyze | 351.6 | 274.6 | Registered claims, both sides, paired differences, baseline type and evidence layers |
| Molecular | 353.7 | 298.2 | Current/Parent molecular summaries and authorized trajectory paths |
| Curate | 32124.6 | 521.7 | New intent/evidence, related history, classification boundaries and handoffs |
| Anchor Selector | 362.9 | 153.9 | Candidate comparisons, conditions, attribution limits and research scope |
| Search Policy | No historical request | 21.0 | Code-derived preview only: no selected lineage or saved goals; explicit evidence gaps |

The nine roles with historical requests have zero missing preview artifact paths.
Expired slot paths resolve to finalized archive copies when recoverable. No real
Research in Depth request exists. Temporary campaign traces are explicitly marked
as synthetic and demonstrate that goals, approaches, progress and condition gaps
reach later requests.

Server reports `catalog/context_previews/REPORT.json` and `RESUME_REPORT.json`
record sizes and field composition. Most savings come from eliminating duplicate
node/observation/Parent/Anchor/Blueprint history and repeated long audit text within
records. Parent intent, the current registered intent, key comparisons and direct
counterexamples remain inline. Full reports, logs and trajectories are available
through the authorized evidence index. Unrelated history enlarges the index
without copying its complete audits into every request.

Bound pending intents are visible to parallel planning. Siblings mean nodes with
the same Parent; lineage history has a separate field. Tickets pass their goal,
approach, question, mechanism, sources, conditions, rationale and catalog version
into the intent. Blueprint planning budgets are explicit. Preserving inactive
Layer semantics still requires the role contract and Analyze review; interface,
observable ownership and wave-budget checks do not prove arbitrary code equivalent.

## Historical handoff and temporary continuous research

The chain `round-0013` -> `r0013-06-improve-L01` -> `n-c55c3d520a2c` -> Analyze ->
Curate is traceable. The ticket kind is improve, while its registered intent and
implementation remove exchange and the node role is ablation. The intent separates
correct removal from the contribution prediction that removal should reduce score.
Its observation's original round is 12; the catalog preserves that historical
request convention.

Curate recommended a removable mechanism with a condition limited to L01's
count-posterior composition, without extrapolation to the earlier binary posterior
or L07. The handoff now includes a source path, hash and `historical_pending_review`
status. The presence of the old recommendation does not establish that it remains
unresolved today. No next real deep-research plan was invented at the human gate.

In a temporary campaign, `g-main` persists across rounds. After the baseline and
an experimental round, a counterexample enters Curate; Search Policy ends `a-one`,
adopts `a-alternative`, and binds a two-source combination plan to a new Algorithm
Node. That node still has one code Parent and `g-main` remains open. Five synthetic
actions complete, reserved budget returns to zero, and one learning event is
recorded, with no oracle calls.

Server traces `catalog/validation/temporary-research-trace.json` and
`resume-temporary-research-trace.json` are marked `synthetic_fixture_only`. Tests
also cover meaningful prerequisites, cycles, non-cascading subgoal completion,
criteria revision, question versus performance goals, budget/stagnation review,
renaming without resetting investment, parallel conflicts, and interruptions after
profile opening and before plan commit.

## Validation and source integrity

Core modules are [catalog](../scripts/policy_core/catalog.py),
[research](../scripts/policy_core/research.py),
[contexts](../scripts/policy_core/contexts.py),
[reviews](../scripts/policy_core/reviews.py), and the
[maintenance CLI](../scripts/research_catalog.py). Planning, binding and closure
integrate through [graph_policy](../scripts/graph_policy.py) and
[campaign](../scripts/policy_core/campaign.py). The
[schema](../schemas/research_protocol.schema.json),
[role contracts](../agent_contracts/research_agents.md), and Claude/Codex role
projections are synchronized. The catalog_review role reviews classification and
interpretation.

- Initial validation passed 278 tests, followed by 99 focused checks; the sets
  overlap and cover 279 test methods. The resumed full suite passed 289 tests.
- The previously unfinished legacy-isolation filename scan now examines Git
  tracked and unignored source files, avoiding archives, environments and recycled
  worktrees. It is included in the resumed passing suite.
- Role projection checks and `git diff --check` passed. Catalog changes do not
  replace human selection, Anchor decisions, Confirmation isolation or seed panels.
- Idempotence, rollback, old references after splits/merges, pinned tickets and
  retaining the previous complete catalog after publication failure were verified.
- The initial integrity report checked metadata for 12,434 original files totaling
  56,917,420,690 bytes, plus SHA-256 for 10,259 files and a final check of 414 key
  source/state files. No changes or run files outside the new catalog were found.
- Resumed validation again checked metadata for all 12,434 original files and
  SHA-256 for 8,338 text/JSON/code files no larger than 2 MB. The samples differ;
  neither report claims to have rehashed every byte of the full 56.9 GB.

Original artifacts, scores, Anchor history and campaign state retain the same
protection boundary. Full server reports are under `catalog/validation/`, including
`integrity.json`, `resume-before.json`, `resume-integrity.json`,
`resume-regression.json` and `resume-catalog.json`.

## Completion status and the human gate

**Implemented and tested:** catalog build/validate/publish/rollback, incremental
Curate, configurable review every three rounds and at stage boundaries, per-round
catalog pins, persistent goals/approaches, budget admission, combinations and
pivots, recovery, role context and source retrieval. Reviews use the existing
request/response recovery mechanism without holding an experiment slot.

**Historical interpretation still pending:** 102 nodes need full layered semantic
review and 82 mechanism identities remain pending. This is not one uniform
missing-evidence category. Existing intent, analysis and source may resolve some
questions; genuinely insufficient records stay unresolved. The current Anchor's
retained composition also requires review. An empty contribution-gap list is not
proof that every contribution is established. The 77 historical questions need
checking against later results before becoming persistent goals.

**Requires additional experiments:** missing Parent seed controls, the incomplete
residual-correlation panel, mediation of the exchange score gain by its predicted
intermediate behavior, and contributions/interactions under other Parents or
compositions. The scalar/vector discrepancy first needs a measurement-definition
review. Catalog edits cannot establish these scientific conclusions. This
maintenance task neither reran nor prematurely stopped a seed evaluation.

Before entering Research in Depth, a human reviews the catalog and necessary
identity/composition questions, selects a lineage, and optionally supplies scope
and must-preserve constraints. Only the subsequent normal plan asks Search Policy
to define goals and routes, choose an allowed batch, and create the formal profile
baseline. No such selection or plan was performed here.

See [operations](research-operations.md) for preview, build, review, publication,
rollback and recovery, and [design](research-design.md) for the object and evidence
boundaries.
