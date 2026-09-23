# SPIRAL2 full semantic catalog maintenance — 2026-09-23

This report supersedes the classification coverage in the [2026-09-22 snapshot](SPIRAL2-research-build-report.md).
It records actual historical inspection and publication, separate from synthetic
workflow tests. No formal experiment or oracle call was made.

## Published result and provenance

Current version: **`v-4c8a5796028fde8f06b543ab`**. Previous version:
`v-24964df668985ce7564d5081`.

Server catalog:
`/projects/standard/adeshwal/shared/zhou2577/SPIRAL/runs/SPIRAL2/policy/catalog/versions/v-4c8a5796028fde8f06b543ab/catalog.json`.

Human index, complete response, 118 individual source judgments, identity decisions,
handoff decisions and verification report:
`/projects/standard/adeshwal/shared/zhou2577/SPIRAL/runs/SPIRAL2/policy/catalog/semantic-reviews/2026-09-23/`.

The existing catalog_review request/response workflow processed
`catalog_review-568a0efd329a`. LAST and the completed request record both distinguish
workflow completion from full historical processing. An unchanged repeat returns
`already_reviewed`; a no-review rebuild yields the same content-addressed version.
The publication used the existing safe boundary at sequence 477, round 13,
Development / awaiting_human_selection. Original tickets retain their version pins.

## Coverage and active counts

| Measure | Before | After |
| --- | ---: | ---: |
| Active families | 62 | 12 |
| Active specific mechanisms | 102 | 96 |
| Retired family objects retained for lookup | 0 | 57 |
| Merged mechanism objects retained for lookup | 0 | 6 |
| Unprocessed mechanism classifications | 82 | 0 |
| Unprocessed node explanations | 102 | 0 |
| Uninspected current Anchor compositions | 4 | 0 |
| Individually inspected nodes | 16 | 118 |
| Explicit node interpretations / inspected unresolved | not separately recorded | 108 / 10 |
| Distinct nonpreferred alias labels | 116 | 123 |
| All alias-array labels, including preferred names | 116 | 218 |
| Mechanism reference mappings | 409 | 506 |

The count of 218 alias strings includes 95 current preferred labels; those are
not extra mechanisms. All 57 former cluster-derived families are historical;
five existing broad families were retained and seven new functional families
were introduced. Counts reflect source judgments, not a programmed target.

Every active classification was checked, including previously reviewed identities.
Every retained mechanism has a nearest distinction and implementation variants.
The original ledger still has 57 clusters and 18 originally unclassified
observations. Those historical fields remain unchanged; every one of the 118
nodes now has a current catalog entry and explicit processing receipt.

## Identity decisions and boundaries

| Retired identity → active identity | Reason |
| --- | --- |
| `m-266276ed1bf1` → `m-270ec4dd861a` | Both exchange the secondary-amide carbon/nitrogen roles and transfer the carbonyl oxygen, preserving external fragments and formula at an otherwise empty carbonyl replacement choice. Eligibility differs for radical/isotope, imide and bond-stereo contexts; keep those as variant boundaries rather than assuming identical eligible sets. |
| `m-50bccbe8104b` → `m-77c41c9bc036` | The archived diff only promotes the online flow to float64 and makes probe assignment dtype-compatible, plus diagnostics. Exact reconstruction, proposal geometry and acquisition rules remain the same algorithmic principle; register a numerical recovery implementation variant, not a new research direction. |
| `m-8dfec4adec7a` → `m-496abfe104f6` | Both mix original unlabeled rows with one identity-checked alternative SMILES at probability one half, preserve row selection and use original holdout loss. Rooted traversal versus seeded atom permutation is a view-construction variant. Online historical replay with re-evaluated prior likelihood is a different mechanism. |
| `m-b8abee8a6172` → `m-28dc36ed5be7` | Both compute within-core score rank, sort by that rank followed by accepted score, truncate a bounded store, and restore score order. Breeding-survivor capacity 64 versus replay-memory capacity 32, lexical/serial ties and downstream consumers are explicit variants, not evidence of equal performance. |
| `m-d35ef459fd8c` → `m-0a6bb09846c7` | Both replace squared residual tails with 2*delta*abs(r)-delta**2, preserving selected identities, targets and exposure coefficients. Fixed delta=1 and detached starting weighted RMS delta implement the same bounded-influence principle with different adaptation conditions. |
| `m-e6bce5cb59ec` → `m-9002c3d22369` | Both fit scalar observation noise by accepted-archive Gaussian log marginal likelihood, then use the selected covariance in the unchanged posterior. Candidate multiplier grids and tie/numerical diagnostics are variants; they do not define different inferential principles. |

Representative source checks:

- `n-0a6bb09846c7` / `n-d35ef459fd8c`: the same quadratic/linear Huber rule;
  fixed one-nat versus detached initial-RMS transition is a variant. Their
  negative endpoint results and different learning trajectories are preserved.
- `n-28dc36ed5be7` / `n-b8abee8a6172`: score-ordered, within-core rank rounds
  fill a bounded store and restore score ordering. Capacity, tie behavior,
  breeding versus replay consumers and downstream failures remain separate.
- `n-496abfe104f6` / `n-8dfec4adec7a`: half-original, identity-checked alternative
  unlabeled strings preserve training rows and original holdout. Rooted/permuted
  serializations are variants; the failed/incomplete experiment is still visible.
- `n-77c41c9bc036` / `n-50bccbe8104b`: the recovered SeqFlow preserves the
  algorithm; double-precision flow and dtype-compatible probes are a recovery
  variant, not a new research principle.

Four old families mixed levels or functions and now resolve to multiple families:
whole mixed-integer optimizer versus predictive representation;
accepted-feedback learning versus replay membership;
whole tabu optimizer versus local inverse-memory rules;
whole RACOS optimizer versus molecular-coordinate correspondence.
No new specific identity was split without evidence. Existing mixed historical
cluster references remain one-to-many where warranted.

The 12 current categories organize complete feedback loops, posterior allocation,
feedback learning, inverse-move memory, exact-score ties, unlabeled priors,
record retention, proposal cadence, structural constraints, identity correspondence,
predictive fitting and molecular transformations under five research questions.
Functional neighbors are not declared identical: online scored-string replay is
separate from unlabeled augmentation; across-suggestion core thinning is separate
from a call-local quota; carbon-anchor halogen redirection is separate from a
source-relative noncarbon-halogen rejection rule.

## Evidence and Anchor inspection

The five interpretation layers remain execution, direct behavior, downstream
behavior, score and contribution. Rechecked existing numeric claims, thresholds
and paired seed panels were retained rather than replaced by general summaries.

- `n-32ac3137615b`: score +0.036896, but parent-beating offspring fall 452 → 449
  and mean parent-relative yield worsens. The downstream prediction retains an
  explicit counterexample; endpoint gain does not identify its mediator.
- `n-c55c3d520a2c`: exchange removal improves the complete paired panel by
  +0.021326. This is negative contribution of the extended menu under this
  historical Parent, not a beneficial validation of the removed mechanism.
- `n-95c3f5710341`: scalar balance and real backward execution coexist with
  435 failed vector reconstruction checks at the registered tolerance.
- `n-fc2c108a5253`: three complete Child seeds do not supply the two missing
  Parent comparisons.
- `n-ae9cc6c2ca09`: independent residuals execute, but the seed-0 timeout leaves
  correlation-removal contribution unresolved.

All four current Anchor code chains were inspected. L01 retains the count-GP
selector/residual/correlation, identity guard, crossover and multistep mutation
and removes C/N exchange. L03 retains historical replay, priority membership,
exposure weighting and individual current/history target ceilings. L07 retains
GP allocation, yield-selected prior, exchange, crossover and multistep mutation.
L16 retains bidirectional tabu matching, repaired identity normalization, overlap
refresh and sign quota and removes exchange. Stable IDs and actual Anchor variants
are explicit in composition_reviews, with source-file hashes and code references.

There are still only 12 interpreted complete conditional contribution controls
(10 positive, one negative, one below the registered material threshold).
Neither 102 executed nonroot interventions nor 77 complete Parent comparisons
are reported as 102 or 77 independently established component contributions.
An older Parent's result remains available but does not settle a changed Anchor's
combination or profile. All 86 complete Child panels and original scores remain.

All 83 historical handoffs were revisited: 23 are partially answered, one answered,
two conditional removal recommendations, one retained lesson and 56 still open.
Ten concrete priority questions were added, giving 93 sourced handoffs in total.
The old smoke identity failure was located and explained by the retained 190-row
prefix in the repaired run. That smoke evidence is execution diagnosis, never a
formal performance result.

## Remaining work: science versus processing

There is **no unread maintenance backlog** in this review. Ten inspected nodes
remain explicitly unresolved at execution/measurement scope; their missing panel
or numerical issue is named. All 118 can still have scientific questions beyond
what their present evidence answers. Open work includes completing the authorized
correlation-removal comparison, obtaining missing Parent controls, fixing and
checking gradient reconstruction, isolating the C/N exchange gain's downstream
path, testing jointly feasible replay targets and testing contribution transfer
on changed Anchor combinations. These require new measurements or experiments;
this maintenance task did not perform or authorize them.

The old `runs/SPIRAL` campaign has no catalog and is not at a safe boundary. It was
read only for archive integrity; no catalog switch or campaign migration was
performed there. The historical 82/102/four-Anchor backlog belongs to SPIRAL2 and
is the complete scope processed here.

## Actual maintenance call chain

- Bootstrap invokes catalog initialization after campaign initialization; retries
  reuse a complete version. Legacy campaigns can initialize at their next safe
  boundary with the maintenance CLI.
- `close-round` feeds incremental Curate interpretations, identity/variant choices,
  conditions and handoffs into the catalog. New evidence reopens affected older
  classifications. New identities need a search decision at bind-intent and the
  Curate/review ingestion boundaries.
- `catalog_review` handles periodic reviews (default every three rounds), full
  Discovery/Development boundary reviews and manual requests. Scope, processed
  and unfinished entries persist independently of response completion. It holds
  no experiment slot and resumes unanswered/interrupted requests.
- Search Policy receives global family navigation, goal-relevant sources,
  contrary findings, applicability gaps and persistent goals/routes. Required
  prerequisites check the specified current outcome and evidence revision.
  Reference edges do not gate tasks. Contribution completion names its mechanism,
  component/joint scope and conditions; unrelated evidence cannot complete it.
- Progress review defaults to eight completed actions or four without new
  supported learning. Lifetime investment is retained. Alias regrouping alone
  does not count as new learning; a split invalidates ambiguous contribution
  prerequisites. Unknown composition creates a review task.

Configuration and commands are in [research operations](research-operations.md).
Global objectives, human constraints, lineage selection and stopping authority
remain unchanged. The next real Research in Depth request still awaits the human
lineage selection and its mandatory profile baseline.

## Verification and request previews

The full suite passed **345 tests**. Tests exercise initialization recovery,
identity admission, variants, merges/splits, old references, partial review
carryover, source changes, new evidence in goal context, contribution scope,
required outcomes, alias-only stagnation, composition uncertainty, interrupted
publication, pinned tasks and end-to-end multi-round research. Synthetic fixtures
are not claimed as experiments or proofs of semantic equivalence.

Read-only production verification checked all 118 scores/verdicts/original rounds,
all old mechanism/cluster/family mappings, repeated builds, source hashes and
four compositions. All 16,055 original files retain metadata; 1,500 critical
content SHA-256 values match the preexisting archive baseline. The catalog source
manifest now records 976 inputs. Campaign state and Anchor history did not change.

Largest archived requests for each role were replayed; files are decimal KB.
The nine real historical previews have no missing artifact paths.

| Role | Original KB | Preview KB |
| --- | ---: | ---: |
| idea | 1005.5 | 409.9 |
| draft | 1491.0 | 325.3 |
| improve | 30527.9 | 364.2 |
| debug | 4811.2 | 129.4 |
| blueprint | 4989.4 | 142.4 |
| analyze | 770.1 | 354.6 |
| molecular | 768.8 | 374.7 |
| curate | 32124.6 | 569.1 |
| anchor_selector | 643.4 | 328.1 |

Four Search Policy shape previews are 270–297 KB and use the actual four Anchor
histories. They are explicitly hypothetical: no real deep-research request,
selected lineage or persistent goal was fabricated. Real goal persistence,
prerequisite checks, combinations and routing changes are tested in temporary
campaigns. Long code and reports remain available through versioned paths.

Preview data and field-size breakdowns:
`/projects/standard/adeshwal/shared/zhou2577/SPIRAL/runs/SPIRAL2/policy/catalog/context_previews/semantic-2026-09-23/sizes.json`.

The framework branch contains code, schema, synchronized Claude/Codex prompts,
tests and this report. Raw runs and versioned catalog artifacts remain server
artifacts, preserving the framework-only `agent/root` tree.
