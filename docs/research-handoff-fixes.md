# Research handoff fixes and validation

The software defects from the 2026-09-22 readiness audit are fixed. The changes
repair task identity, agent handoffs, artifact selection and interrupted
execution in the existing research process. They do not claim to complete the
remaining scientific review or demonstrate real Research in Depth effectiveness.

The baseline was `45067868b9206cee6c46b193965ca862ca9d80ea` on `agent/root`.
All integration work used temporary campaigns. No real campaign was advanced,
no lineage was selected, and no evaluator or oracle was invoked. Publication
regressions pushed only to temporary local Git repositories.

## Repairs

| Audit boundary | Current behavior |
| --- | --- |
| F01: result identity | Record checks run, ticket, lineage, Parent, target node, profile epoch, bound intent, exact seed panel and resource/oracle profile before ledger writes. Same-result retries are idempotent, including a crash after ledger persistence. |
| F02: plan to apply | Binding returns a fresh immutable apply request with normalized intent and hash. The original plan request is retained. Evaluation requires a bound intent, which cannot change after evidence exists. |
| F03–F04: report paths | Analyze, Molecular and assemble share one response resolver. Canonical brief response paths work directly; staging-only legacy reports remain readable. Conflicting copies fail explicitly. Analyze also receives the complete Molecular report path. |
| F05: active replicas | Post-evaluation focus, digest, citations and comparison use the current ticket's seed panel in staging, including replication of an existing node. |
| F06: slot ownership | Binding, briefing, setup, running, parsing, assembly and record check the current reservation. Terminal tickets and foreign-run reservations, including legacy settings-hash ownership, cannot overwrite a slot. Shared metadata operations are serialized. |
| F07: Blueprint lifecycle | Setup skips worktree/environment creation. Binding cleans legacy worktrees and records a durable transaction. Repeating an interrupted binding completes it; a cleanup marker prevents slot reuse during the interruption. |
| F08: missing summaries | The runner persists a ticket-bound execution receipt. Timeouts and truncated summaries can become failed replicas without invented scores or oracle counts. Unknown consumption retains conservative research accounting. |
| F09: artifact references | Accepted replica metadata records stable archive paths, accepted ticket and result fingerprint, rather than a deleted staging directory. |
| F10: root method | The currently bound method proposal remains complete in the Draft focus. Historical methods remain compact and indexed. |
| F11: optional Search Policy field | Omitted `curate_findings_used` is handled according to its optional schema contract. Provided references are still validated. |
| F12: Molecular evidence | An explicitly empty digest rejects unsupported task/molecule claims. Backfill and live validation accept real citations from trusted full trajectories, including molecules omitted from the digest. |
| F13: role/runbook contract | Prompts now use actual field names, typed artifact entries, plan/apply phases, root comparison limits and frozen evaluation conditions. Claude and Codex projections are synchronized. |
| F14: accepted recovery attempt | Parent evidence resolves each accepted replica's archive reference, including `attempts/TICKET/seed-N`, while preserving the initial failed archive. Legacy replicas without a reference retain their original published lookup. |

Anchor Selector also receives the current round's Curate report while retaining
the frozen catalog version. Round closure exposes pending knowledge review in
its result. Catalog classification review and research-goal progress review keep
their separate responsibilities.

The implementation is concentrated in `scripts/policy_core/handoffs.py`,
`scripts/graph_policy.py`, `scripts/slot_receipts.py`, the slot shell entrypoints,
and the execution, evidence, context, role-validation and research modules.
Replica schema additions are optional for historical compatibility. Historical
ledger files, source references, cluster definitions and verdicts were not migrated
or rewritten.

## Validation

The complete suite passed **328 tests**, with no failures or skips. The new
`tests/test_research_handoffs.py` contributes 23 production-path regressions,
including actual archive finalization with only Git operations substituted,
Blueprint setup, interrupted record/bind transactions, timeout assembly and
cross-run ownership. The existing tests continue to cover persistent goals,
alternative approaches, meaningful prerequisites, combinations, counterexamples,
budget/stagnation review, criteria revisions, and plan/round interruption recovery.

```bash
python3 -B -m unittest discover -s tests -t . -q
python3 -B scripts/sync_codex_agents.py --check
bash -n scripts/slot_setup.sh scripts/slot_run.sh scripts/slot_parse.sh scripts/slot_reconcile.sh
git diff --check
```

The full suite includes the actual SPIRAL2 read-only boundary cases: a score gain
with an intermediate counterexample, improved score after exchange removal,
partial activation with a failed numerical check, incomplete Parent pairing, and
the unfinished residual-correlation removal. These tests preserve original
verdicts and do not invent missing evidence.

Real server verification found:

- 16,055 original files unchanged in size, inode, modification time and change time;
  all 1,500 critical SHA-256 hashes match the publication baseline.
- All 850 catalog source hashes match; 118 of 118 ledger nodes remain indexed.
- A read-only catalog rebuild produces the same `v-24964df668985ce7564d5081`.
- SPIRAL remains sequence 247, round 7, Development. SPIRAL2 remains sequence 477,
  round 13, Development, `awaiting_human_selection`.

Raw validation logs and replay previews are in `/tmp/spiral-research-fixes-*` on
the maintenance host. [The verification record](research-handoff-verification.json)
preserves the counts, integrity results and per-role replay size measurements.
Historical previews demonstrate evidence access and request size; the temporary
campaign tests exercise the changed live handoffs. Neither is a real deep-research
experimental result.

## Remaining scientific work and operation

The catalog has 102 mechanism identities in 62 families. Of those identities,
82 still need semantic review; 102 node interpretations also need review. There
are no reviewed retained-mechanism compositions, including the four current
lineage Anchors. These gaps remain explicit. An empty contribution-gap list is
not proof of complete attribution when composition is unknown.

The original 57 clusters remain preserved and mapped. The old SPIRAL run has no
published catalog and continues to use the legacy planning path. This repair
does not silently migrate it.

Before entering Research in Depth, review the selected Anchor's mechanism
composition and relevant interpretations, then use the normal human lineage
selection gate. Missing paired Parent seeds, unfinished residual-correlation
controls, causal mediation of the exchange endpoint gain and the gradient
reconstruction discrepancy still need the appropriate experimental evidence.
New controls require normal campaign authorization.

Use [research operations](research-operations.md#per-ticket-handoff-and-recovery)
for immutable briefs, canonical reports, Blueprint retry and result recovery.
The existing archive-to-node-branch automatic publication remains enabled;
publication retry does not rerun experiments. (Experiment publication has since been removed.)
