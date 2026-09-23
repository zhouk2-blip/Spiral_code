# Research readiness recheck

This is the **pre-fix audit**. Its reproducible software defects are addressed in
[Research handoff fixes and validation](research-handoff-fixes.md), which records
the current implementation and regression results. The historical scientific
review gaps below remain open; software repairs do not resolve them.

Rechecked on 2026-09-22 against framework commit
`45067868b9206cee6c46b193965ca862ca9d80ea` and the actual server runs.
This was an audit: no runtime fixes, formal evaluations, oracle calls, lineage
selection, campaign transitions or catalog pointer changes were performed.

## Conclusion

The context architecture, versioned catalog and persistent research model are
implemented and materially better than the previous design. The research flow
is not yet fully ready for unattended continuation: reproducible handoff defects
remain, most historical semantic interpretations are pending, and there has been
no actual Research in Depth campaign request.

Passing unit tests and complete catalog coverage are separate from reliable
agent handoffs and complete scientific interpretation.

## Verified improvements

- Contexts separate direct task evidence, relevant summaries and an authorized
  history index. They include pending bound intents, source references, catalog
  versions and research associations. Saved historical replay measurements show
  Improve decreasing from 30,527,887 to 292,289 bytes and Curate decreasing from
  32,124,612 to 521,708 bytes. These are request previews, not measurements of
  live Research in Depth behavior.
- Research state persists goals, approaches, experiments, expenditure and
  revisions. Temporary-campaign tests cover alternatives, prerequisites,
  combinations, counterexample-driven route changes, admission limits,
  stagnation review and interrupted plan/round recovery. Criteria revisions do
  not count as completion of the original goal, and component/subgoal success
  does not automatically complete a combination or parent goal.
- Catalog lifecycle tests cover incremental Curate, periodic and stage-boundary
  review, stable references across reclassification, round pins, safe
  publication, rollback and recovery. Original scientific verdicts are retained.
- Claude/Codex role projections are synchronized. This checks that the two
  projections agree; it does not establish that every prompt matches runtime
  inputs.

## Actual run and catalog status

| Item | Current state |
| --- | --- |
| SPIRAL | Sequence 247, round 7, Development; no published research catalog |
| SPIRAL2 | Sequence 477, round 13, Development, awaiting human selection |
| SPIRAL2 catalog | `v-24964df668985ce7564d5081` |
| Node coverage | 118 of 118 ledger nodes |
| Original clusters | 57, preserved in the historical ledger |
| Specific mechanisms / families | 102 / 62 |
| Reviewed mechanism identities | 20; 82 still need review |
| Reviewed layered node interpretations | 16; 102 still need review |
| Reviewed retained mechanism compositions | 0, including all four current lineage Anchors |
| Historical handoffs | 83 sourced records |
| Actual persistent deep-research states / requests | None in either run |

Catalog structure validation passed. All 850 source-manifest hashes match current
files, every ledger node is indexed, and a read-only rebuild produced the same
version. Structural coverage does not imply semantic review is complete.
An empty contribution-gap list cannot establish complete attribution while
Anchor composition remains unknown.

Managed planning is enabled only when research settings permit it and a
published catalog exists. The old SPIRAL run currently uses the legacy path;
the existence of the new code alone does not migrate every run.

The real SPIRAL2 replay passes the score/intermediate-behavior counterexample,
exchange-removal direction, failed registered numerical check, insufficient
Parent pairing and unfinished residual-correlation comparison cases. Catalog
review cannot supply missing controls or complete an unfinished experiment.

## Reproduced handoff defects

The existing handoff audit was checked against current code and its 17 temporary
probes were rerun. Their `verified` labels mean the described behavior was
reproduced, including defects; they are not passing health checks.

| Boundary | Current behavior and consequence |
| --- | --- |
| Result identity | Recording ticket B can accept ticket A's result and intent, completing B while the node belongs to A's lineage. |
| Plan to apply | `bind-intent` updates the reservation but leaves the earlier brief unchanged; apply lacks the normalized bound intent unless a new brief is explicitly generated. |
| Analyze output | The advertised response path is not read by assemble, which expects staging `analysis.json`; a correct response-only handoff can fail recording. |
| Molecular output | Analyze and assemble can consume different response/staging copies of the same report. |
| Active replication | Focus can list historical seed 0 while the current ticket and digest concern seeds 1 and 2. |
| Accepted retry evidence | After a same-seed recovery, ledger status can be successful while the Parent material resolver still returns the initial failed summary instead of the accepted attempt. |
| Slot identity | A late bind for a completed ticket can overwrite a reused slot reservation; a foreign-run brief can also be accepted. |
| Blueprint completion | Logical completion leaves a setup worktree occupied, blocking the next setup. |
| Failure without summary | A parsed timeout with logs and partial trajectories cannot be assembled into the normal record/recovery path. |
| Persistent artifact references | Replica metadata can retain a staging path removed after finalization, although the archive copy survives. |
| Core method truncation | A long bound root method is shortened without an explicit locator for its full proposal; a trailing requirement disappears from the brief. |
| Search Policy validation | An optional omitted `curate_findings_used` field passes schema validation but causes a `KeyError` when clusters exist. |
| Molecular citations | Backfill omits trusted trajectory paths from validation, while an empty digest can allow unsupported molecule citations. |

Role/runbook wording also has remaining field, phase and baseline-type
mismatches. The current round's Curate handoffs are published after Anchor
selection; the probes do not show them in that same round's selector request.

The replication archive extension and finalization recovery after worktree
cleanup are working in the current implementation; the probes explicitly
distinguish those fixed paths from the remaining material-selection defects.

## Validation evidence and next gate

The targeted suite passed **95 tests**, with no failures or skips:

```bash
python3 -B -m unittest tests.test_research_catalog \
  tests.test_research_process tests.test_research_reviews \
  tests.test_research_campaign_integration tests.test_spiral2_replay \
  tests.test_agent_contracts -q
python3 -B scripts/sync_codex_agents.py --check
```

New audit outputs are stored locally at:

- `/tmp/spiral-research-recheck-tests.log`
- `/tmp/spiral-research-recheck-probes.log`
- `/tmp/spiral-research-recheck-verification.json`
- `/tmp/spiral-handoff-probes-j_tsadcq/`

Before relying on unattended research, repair result/slot identity checks,
refresh the bound-intent handoff, unify report paths, and select the correct
active or accepted replica artifacts. Add regression tests through those
production handoffs. Then review the relevant Anchor compositions and pending
mechanism interpretations before treating attribution coverage as complete.
Actual deep-research effectiveness still requires the normal human lineage gate
and subsequent authorized experimental evidence. The audit did not perform
those actions or fix the defects listed above.
