# Handoffs and commit boundaries

This is the reference for the shared handoff service and for the commit
boundaries of every campaign command. Later work, including a unified
`advance` entry, consumes these entry points instead of re-implementing them.
It describes current behavior. It does not change a research rule.

## The shared handoff service

Three agent responses become campaign state through one service,
`graph_policy.bind_handoff(paths, name, ticket_id, response_path)`. The
`bind-idea`, `bind-intent` and `bind-blueprint` commands are thin wrappers.

| `name` | role | ticket kind | snapshot change | next request | journal |
| --- | --- | --- | --- | --- | --- |
| `method_proposal` | `idea` | `draft` | `lineages[L].method_proposal` | draft `plan` brief | `policy/idea_bindings/T.json` |
| `research_intent` | `draft`/`improve`/`debug` | `draft`, `improve`, `ablation`, `recovery` | `tickets[T].research_intent`, status `running` | role `apply` brief | `policy/intent_bindings/T.json` |
| `layer_blueprint` | `blueprint` | `blueprint` | Blueprint version, Layer state; ticket `completed`, slot released | none (the next `plan`) | `policy/blueprint_bindings/T.json` |
| `implementation_record` | intent role `apply` | an intent ticket with a bound intent | `tickets[T].implementation_record` (status, record hash, file digest); verified envelope at `runs/staging/implementation.json`, archived with the node | none (evaluation may start once `implemented` matches the files) | `policy/implementation_bindings/T.json` |
| `plan_obstacle` | `improve`/`debug` plan in Research in Depth | `improve`, `ablation`, `recovery` before an intent is bound | ticket `cancelled` with its obstacle, slot released, window position refunded | none (the next `plan` must dispose of it) | `policy/obstacle_bindings/T.json` |

Every binding follows the same steps:

1. **Request identity.** `handoffs.ticket_role`, `handoffs.request_phase`,
   `handoffs.response_path` and `handoffs.request_path` name the role, its
   `plan`/`apply`/`assess` phase, the canonical response path
   `policy/responses/T-ROLE.json`, and the immutable, content-addressed request
   `policy/requests/T-ROLE-PHASE-REVISION.json`.
2. **Frozen response.** `handoffs.read_response` reads one JSON object and
   fingerprints exactly what was submitted.
3. **Handoff-specific validation.** Each handoff class keeps its own scientific
   and scope checks. None of them shares a conditional function with another.
   - `MethodProposalHandoff` checks the active draft ticket, the `idea` contract
     and that the lineage holds no different proposal.
   - `IntentHandoff` checks the active reservation (run, ticket, slot, Parent,
     seeds, profile), the role contract with the current pending intents, catalog
     identities and frozen goal/approach/mechanism/combination/direction fields,
     and the evaluation freeze.
   - `BlueprintHandoff` checks the lineage, version advance, Layer continuity
     and the wave boundary.
4. **Persistence.** The response is journaled, then committed to the snapshot.
5. **Next request.** Follow-up work runs after the commit: the slot reservation
   mirror and the next brief for an idea or an intent, and the cleanup marker
   for a Blueprint.

All checks run under the campaign lock at the point where the binding is
written, not only in the normal calling order. `bind-intent` routes a response
with an `obstacle` field to `plan_obstacle`. `graph_policy.py advance` writes the
request a reserved ticket awaits (idea, then plan/apply; blueprint; molecular and
analyze after evaluation; none before evaluation for replication or baseline) and
binds the response found at its `response_path` through the same commands.

### Three durable states

| state | meaning | how it is known |
| --- | --- | --- |
| `accepted` | the response passed validation and is journaled; the snapshot does not carry it | journal record, `committed()` false |
| `committed` | the snapshot carries the binding; follow-up work is still owed | `committed()` true, no journaled `outcome`, or a Blueprint marker remains |
| `complete` | the follow-up work is done | journaled `outcome` |

The snapshot is the only authority on what is committed. A journal holds the
frozen response, the normalized payload, a revision number, the superseded
history and the outcome. It is not a second copy of campaign state.
`graph_policy.pending_bindings` lists the current tickets whose binding is
`accepted` or `committed`. `status` reports them as `pending_bindings`.

### Retry, revision and freeze

- Repeating a bind with the same response replays the journaled outcome with
  `already_bound: true`, or finishes the step an interruption left: first the
  commit, then the follow-up work. Nothing is committed, counted or written
  twice.
- A binding created before journals existed is recognized from the snapshot.
  Its identical retry is replayed without a new commit, and a journal is
  created for it.
- A different Research Intent before formal evaluation is a new revision. The
  previous record moves into `history` with its original response, and its
  apply request stays on disk. A superseded response is refused.
- A method proposal cannot be replaced. A Blueprint ticket accepts only the
  response it first journaled.
- Formal evaluation freezes the intent once the Candidate seal
  `runs/staging/candidate-seal.json` exists, or any seed summary or execution
  receipt exists. A smoke run neither seals nor freezes.
- The original Blueprint receipt layout (`input_hash`, `ticket_hash`,
  `blueprint`, `previous`, `outcome`) remains readable and resumable.

## Commit boundaries of the campaign commands

Each row shows where a command commits, what it freezes, and what work may
remain after the commit. "Retry" names the idempotency key.

| command | frozen identity | commit (event) | written before commit | owed after commit | retry |
| --- | --- | --- | --- | --- | --- |
| `plan` | `policy/plans/round-NNNN.json` and `plan_hash`; Search Policy request `requests/search_policy-H.json` | `round_planned`; also `profile_epoch_opened`, `exploration_window_updated`, `exploration_window_ended` | plan file; `transactions/plans/round-NNNN.json`; with a catalog, the research state | none | non-terminal tickets return the registered plan; a saved transaction is registered as saved when `base_sequence` matches |
| `next --slot N` | `.slots/slot-N.ticket.json` (ticket and stage profile) | `ticket_reserved` | reservation file and slot pool claim; brief alias removed | none | the slot's existing reservation is returned |
| `brief` | immutable request `requests/T-ROLE-PHASE-REV.json`; response `responses/T-ROLE.json` | none | request, slot alias, `requests/T-ROLE.json` alias | none | same content gives the same request path |
| `bind-idea`, `bind-intent`, `bind-blueprint` | binding journal | `method_proposed`, `intent_bound`, `blueprint_bound` | journal; for a Blueprint, its slot marker, cleanup, stored Blueprint and slot release | next brief and reservation mirror; Blueprint marker removal | same response replays (above) |
| `execution-started` | ticket flag | `ticket_execution_started` | none | none | the flag is set once |
| `assemble` | `runs/staging/result.json` | none | result and archived report copies | none | rebuilt from the same staging |
| `slot_finalize.sh` → `record` | `.slots/slot-N.finalized.json` phases `prepared` → `artifact_published`; `policy/recordings/T.json` | `ticket_recorded` | archive, ledger node, replicas, observation | publication queue entry, worktree removal, slot files, marker removal | the marker resumes its phase; the same result hash replays the recording |
| `close-round` | Curate and selector requests `requests/ROLE-H.json`; shortlists `shortlists/round-NNNN-L.json` | `round_evidence_closed`, `round_closed` | `transactions/rounds/round-NNNN.json`; without a catalog, the Curate cluster update | round report; with a catalog, research absorption, catalog ingestion/review and close recovery; transaction `result`; site publication after the lock | a pending selection resumes from the committed shortlist; a saved transaction is committed when its sequence matches; a closed round returns its saved result or `already_closed` |
| `reselect-anchor` | `shortlists/round-NNNN-L-window-WWWW-selection.json`; `reselection_contexts/` | `anchor_reselected` | shortlist and frozen selector context | none | an applied boundary reselection for the round returns `already_applied` |
| `human` | `human_actions.jsonl` | `human_ACTION` | none | none | none; each action is applied once by the operator |

Two consequences matter for later work:

- Plan and round-close transactions are run control. `transactions.py` writes
  them under `policy/transactions/` with or without a catalog, and reads records
  from before the separation in place in `catalog/plan_transactions/` and
  `catalog/round_transactions/`. Catalog ingestion and review receipts, and the
  bounded source-pin repair in `catalog/round_recoveries/`, remain knowledge
  work. `graph_policy.pending_transactions` reports unfinished plan, round-close
  and finalization work: `accepted` when saved but not committed, `committed`
  when follow-up work is owed.
- Agent requests issued by `plan` and `close-round` are keyed by the content
  hash of their context through `agents.FileAdapter`. Per-ticket roles use
  `brief`. Both keep their request on disk and read the response from its
  stated path.
