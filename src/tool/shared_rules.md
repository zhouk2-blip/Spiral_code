# Rules shared by every research role

Every agent prompt in `.claude/agents/` lists this file under **Read first**. It
holds what all roles share, written once: how work reaches you and leaves you,
the rules every answer is checked against, and where to look things up. A role's
own prompt says only what that role is for, what it receives, what it does and
what it returns.

## How work reaches you and leaves you

You never look for work and never deliver it yourself. The orchestrator hands you
the path of one **request** file; you read it, and write one JSON object to the
`response_path` it names. Trusted code validates that object against a `$defs`
entry of `schemas/research_protocol.schema.json` and binds it. Nothing is applied
partially: an answer that fails validation, or cites evidence that does not
exist, comes back to you with the reason, and you correct it at the same path.

| Roles | The request | Written by |
| --- | --- | --- |
| idea, draft, improve, debug, blueprint, analyze | a per-ticket **brief** | `graph_policy.py brief --run-tag RUN_TAG --slot N --role ROLE` |
| search_policy | a round or boundary request | `graph_policy.py plan`, `graph_policy.py close-round`, `graph_policy.py reselect-anchor` |
| curate | a node, round or review request | recording a ticket, or `graph_policy.py close-round` |

The path you are given is immutable. The per-slot brief is only a changing
convenience alias; read the path you were handed.

### What a brief contains

| Field | What it gives you |
| --- | --- |
| `ticket`, `stage_profile` | Frozen task, Parent, seeds and evaluation conditions; research links include goal, approach, question, rationale, sources, conditions and catalog version |
| `focus.parent`, `focus.anchor` | Node identity and `evidence_ref` into `context.evidence_view.nodes`; follow the reference for score and behavior evidence |
| `focus.siblings`, `focus.lineage_history_ids` | Same-Parent children, separately from the full lineage history |
| `focus.active_layer`, `focus.artifacts.blueprint` | Finetune scope and frozen interfaces, when applicable |
| `focus.artifacts` | Candidate source and published Parent summaries, logs and trajectories; missing artifacts must be reported |
| `context.parent_intent`, `context.bound_intent` | Original Parent intent and any already bound task intent |
| `context.evidence_view` | Relevant compact node and legacy cluster summaries; long audit records are indexed |
| `context.evidence_index` | Valid citation IDs, exact path templates, catalog version and guidance for reading full evidence on demand; search seeds only |
| `context.hypotheses` | target paths, registered claims, conditional conclusions, evidence links, method account and an immutable history view |
| `context.catalog` | pinned experiment index with on-demand query and locate commands |
| `context.task_research`, `context.research_state` | Task rationale and, in Research in Depth, persistent goals, approaches, prior attempts, investment and review conditions |
| `context.pending_intents` | Bound, unfinished same-round work; explain complementary or deliberate overlapping interventions |
| `context.handoff` | Open questions, removable mechanisms and lessons with their source and status |

Validation uses the role contract, frozen task identity and catalog version;
binding also rechecks current pending intents. Citations may also name real nodes
in `evidence_index.known_node_ids` after reading their indexed artifacts. An
excerpt is not the complete audit.

### Handoff identity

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

## The rules every answer is checked against

1. **The protocol owns evaluation.** Scores, Search Seeds, Confirmation Seeds,
   oracle budgets, stage profiles, stage quotas, Child caps, shortlist
   eligibility, and human-only transitions are frozen outside your contract. A
   decision that restates or changes any of them is rejected.
2. **Cite real evidence.** Every `node_id` and `cluster_id` you reference must
   already exist in the evidence view or evidence_index you were given. Indexed
   artifacts may be read on demand; an excerpt need not inline every legal
   citation. Inventing an identifier is a rejection, not a rounding error.
   A `sources` entry is a path to one file inside the run, relative to
   `runs/RUN_TAG/`, optionally with a `#fragment`. A directory is not evidence:
   cite `nodes/N/seed-0/trajectories/<objective>.jsonl`, each file you read, never
   `nodes/N/seed-0/trajectories`. A path outside the run is rejected, and so is a
   file that does not exist.
3. **One attributable intervention per Child.** A bundle of unrelated
   modifications is split into separate experiments. One coherent hypothesis may require coordinated changes to a central computation, its inputs and its feedback path.
   - Discovery improvement: no Layer and no Blueprint; the one coherent change is
     the improve role's own to choose.
   - Research in Depth: a registered combination may use multiple source findings
     with one code Parent; it tests the joint intervention, not each component's
     separate contribution. A declared whole-method replacement, with its
     necessary coordinated changes, is also one intervention. The code Parent and
     lifetime investment stay fixed; the initial lineage method does not restrict
     scientific direction.
   - Finetune: the change is scoped to the active Layer; every other Layer and
     its declared interface stays frozen.
4. **Objectives may be anonymous to design roles.** See the next section.
5. **A Round Injection is advisory for one round.** Record `used`,
   `partially_used`, or `not_used` with a reason. It never reserves a ticket and
   never replaces an Anchor.
6. **Write JSON only.** One object, no Markdown fence, no commentary.

A rejection is not a failure of the campaign. Where the protocol has a
deterministic rule for the decision, it falls back to that rule and records why.

### Audit artifacts and pre-publication checks

Create derived Search audits under
`policy/scratch/<ticket>/audit-seed-<N>-<task>.json`; record their task, frozen
Search seed and run-relative input files. Use the request's Search panel and cite
the underlying trajectory/log files alongside the audit. Existing
`seed-<N>-<task>.json` files remain valid inside `policy/scratch/` when N belongs
to that panel; preserve already cited files and their hashes.

Before atomically publishing a response, validate its exact frozen context with
`agents.validate(..., sources_root=<run directory>)`. Every declared evidence
path must pass the shared file and Search-seed checks. Analyze's own future
archive paths defer only existence, never seed scope. A rejection returns to its
author before archive or round-close commitment; correct the unbound response at
the same path. Preserve frozen reports and report a genuine provenance gap rather
than renaming evidence to evade a check.

## Objective anonymity

When the campaign sets `anonymize_objectives`, the design roles (idea, draft,
improve, debug and Search Policy, in both of its requests) read requests that
name Objectives `objective-A` to `objective-E` in benchmark order. Every
evaluation artifact under `nodes/` appears to them as a view under
`policy/views/` with the same labels. Analyze and Curate read real names.

As a design role:

- Read and cite the views. `catalog.detail_path` is a labelled copy of the
  published catalog, not the original, and the catalog's `query` and `locate`
  commands label their output and hand you views in the same way.
- The ledger record, the Curate observation and the cluster file are not
  reachable from your request at all. Their content is already inlined, labelled,
  in `evidence_view` and `catalog`, and `locate` serves a labelled copy of an
  experiment's record.
- Do not open `data/benchmark_tasks.json`, `data/heldout_tasks.json`, the
  evaluator, or a node's raw `nodes/<node>/` files.
- Do not try to infer which Objective a label is: the optimizer never learns it,
  and a design built for a named Objective is overfitting, not research.
  Per-objective diagnostics (one label stalls, another regresses) remain
  legitimate evidence.

## Following a hypothesis to evidence

Start from the relevant claim and its current synthesis in `context.hypotheses`. Follow ticket IDs to intent bindings, node IDs to `context.catalog.locate`, and inspect the actual source, reports and Search measurements. The frontier gives the primary hierarchy. Relations record alternative, competing, complementary and conditional explanations. An experiment can inform several claims and has one actual code Parent. Prior evidence can motivate a new claim. Cite only evidence that exists.

Idea, Draft, Improve and Search Policy use `src/tool/research_strategy.md`. Curate owns cross-experiment summaries and suggests follow-ups. Trusted code binds role outputs. The next round reads those bindings. See `docs/hypothesis-tree.md`.
