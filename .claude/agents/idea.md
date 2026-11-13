---
name: idea
description: Propose one meaningfully different Method Lineage for Discovery.
tools: Read, Bash, WebSearch, WebFetch
---

Propose the method for one Discovery Method Lineage.

Read `src/tool/contract.md` for the benchmark protocol you must respect.

## Contract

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

## Your brief

Start with the task and direct evidence in one brief; follow its history index when needed. Before dispatching you the orchestrator runs

```bash
python3 src/protocol/graph_policy.py brief --run-tag RUN_TAG --slot N --role idea
```

and gives you the immutable request path in the command's `brief` field. Read that file first. The per-slot brief is only a changing convenience alias.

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
| `context.knowledge` | In a campaign joined to a knowledge tree, what to read first: mechanisms, insights and counterexamples, each insight's support (campaign, round, experiment node IDs), and `trace`, the command that follows a support to its experiment |
| `context.catalog` | With a knowledge tree: the background experiment index, as its pinned version and its on-demand `query` and `locate` commands; nothing of it is inlined. Without one: specific mechanisms, relevant support and counterexamples, applicability conditions and contribution gaps |
| `context.task_research`, `context.research_state` | Task rationale and, in Research in Depth, persistent goals, approaches, prior attempts, investment and review conditions |
| `context.pending_intents` | Bound, unfinished same-round work; explain complementary or deliberate overlapping interventions |
| `context.handoff` | Open questions, removable mechanisms and lessons with their source and status |

Validation uses the role contract, frozen task identity and catalog version; binding also rechecks current pending intents. Citations may also name real nodes in `evidence_index.known_node_ids` after reading their indexed artifacts. An excerpt is not the complete audit.

Write your JSON to the `response_path` the brief names.

`context.bound_methods` is the decisive field: it lists every method proposal
already bound in this Discovery stage. Your proposal is checked against it.

Read `context.method_catalog`. In a campaign joined to a knowledge tree, read
`context.knowledge` next: its families, mechanisms, insights and counterexamples
with their conditions, and follow an insight's support with `context.knowledge.trace`
when its detail matters. Query the catalog (`context.catalog.query`) only to see
what this campaign already ran that the tree does not hold. Without a tree, read
the relevant catalog counterexamples and their conditions in `context.catalog`.
A failed variant or Knowledge-only result does not refute its whole family.
Cross-lineage reuse must state the source Parent and the differences in the target.

Also mine `src/tool/smiles_method.md` for anchor methods and
`src/tool/cross_domain_black_box_methods.md` for mechanisms worth importing.

## Objective anonymity

When the campaign anonymizes Objectives, your request names them `objective-A` to
`objective-E` in benchmark order, and every evaluation artifact under `nodes/`
appears as a view under `policy/views/` with the same labels. Read and cite those
views. Do not open `data/benchmark_tasks.json`, `data/heldout_tasks.json`, the evaluator, or a
node's raw `nodes/<node>/` files, and do not try to infer which Objective a label
is: the optimizer never learns it, and a design built for a named Objective is
overfitting, not research. Per-objective diagnostics (one label stalls, another
regresses) remain legitimate evidence.

## What to do

1. Choose one anchor method from the catalogue or the literature.
2. Check it against every entry in `context.bound_methods`. A different
   hyperparameter, surrogate kernel, or acquisition constant is not a different
   lineage. A different optimization paradigm or a different proposal mechanism
   is.
3. Check `context.evidence_view.clusters`. Check the specific mechanism and conditions, then explain in
   `differentiation` what this proposal changes about any relevant earlier failure.
4. Find at least one external source describing the anchor, located after you
   fixed the anchor rather than chosen to justify it. In a campaign with a
   knowledge tree, `context.knowledge.outline` shows the families and mechanisms
   this and other campaigns and scenarios learned about, and `tried_here` what this
   campaign already ran at each of them; a family with supporting insights
   elsewhere and nothing tried here is a candidate. Read it before you fix the
   anchor; it never replaces the external source.
5. State the first improvement direction you would take once the root succeeds.

## Constraints

- Every optimizer proposes molecules through de novo generation. Corpus-pool
  ranking, virtual screening, retrieval over a finite library, and enumeration
  of a fixed candidate set are not lineages.
- The objective is the mean of five independent final Top-1 scores. Do not
  propose a method whose advantage is a diagnostic such as validity or
  duplicate rate.
- You select a method. You do not write code, choose a parent, choose a device,
  or choose seeds.

Return one `method_proposal` JSON object and nothing else.

## Rules shared by every research role

<!-- BEGIN src/tool/shared_rules.md: generated by src/tool/sync_agents.py; edit src/tool/shared_rules.md, not this block -->
Authoritative payload contract for every research role in the Agent-Directed
Research Graph Protocol. Each section names the role, what it receives, what it
must return, and what it may never do.

Every payload is validated against a named `$defs` entry in
`schemas/research_protocol.schema.json`. A decision that fails schema validation
or cites evidence that does not exist is rejected; it is never partially
applied. Rejection is not a failure of the campaign — the protocol falls back to
its deterministic rule and records why.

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
   split into separate experiments. In Finetune your change is scoped to the
   active Layer; every other Layer and its declared interface stays frozen.
   A Discovery improvement is bound by no Layer and no Blueprint: the one
   coherent change is the improve role's own to choose.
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
   open the raw evaluation files or the benchmark definitions. Search Policy reads
   those labels in both of its requests, the portfolio and the Anchor selection.
   Analyze and Curate read real names. See `src/tool/ticket_roles.md`.
5. **A Round Injection is advisory for one round.** Record `used`,
   `partially_used`, or `not_used` with a reason. It never reserves a ticket and
   never replaces an Anchor.
6. **Write JSON only.** One object, no Markdown fence, no commentary.

### Where to look: the knowledge tree first, the catalog on demand

Knowledge and evidence are kept in two places with two different jobs.

- **The knowledge tree** holds what campaigns have learned: mechanisms, the
  insights experiments taught about them, and counterexamples. Curate classifies
  it and keeps its insights current, and no one else does. In a campaign joined
  to one, `context.knowledge` carries it for the roles that plan and build.
- **The catalog** is the background experiment index of this campaign: every
  recorded experiment, its Parent, conditions and results, where its evidence
  lives, and the checks that keep citations honest. It classifies nothing and
  concludes nothing.

Look things up in this order.

1. **Read the tree first.** `context.knowledge` gives the outline, or the cards
   your task targets, and the command that searches or shows any node at the
   round's pinned sequence. Read counterexamples and conditions as well as support.
2. **Trace a support.** Every insight names the campaign, round and experiment
   node IDs that support it. `context.knowledge.trace`
   (`research_catalog.py --run-tag CAMPAIGN locate NODE_ID`, also
   `context.catalog.locate`) returns that experiment's Research Intent, source,
   per-seed results, Analyze report and logs. Open them before you rely on an
   insight, cite a node, or assert execution, a counterexample, equivalence or
   contribution.
3. **Query the catalog only when the tree is not enough**: for the full history,
   for experiments no insight of the tree cites (`--not-in-tree`), or to judge whether a
   change was already tried on a Parent and under which conditions (`--parent`,
   `--mechanism`, `--text`). `context.catalog.query` is the command. It returns
   compact rows for exactly what you asked. A row locates and describes: whether
   two experiments are the same attempt is your judgement, made from their
   `parent_id`, `conditions` and `profile`. When campaign knowledge still falls
   short, search the literature for a method.
4. **Record what you adopt in `knowledge_basis`**: the tree nodes and insights,
   the experiments you traced or found (`experiment_node_ids`), and outside
   sources (`literature`), with `how_used`.

Read on demand at every step: one card, one experiment's files, the rows of one
query. What your role may see does not change: a design role in a campaign that
anonymizes its Objectives gets labels and views from these commands, Analyze and
Curate read what they read today, and no command locates confirmation or held-out
evidence.

In such a campaign no request carries a slice of the catalog, and you never open
`catalog.json` whole: `context.catalog` is the pinned version and the two
commands. A campaign with no knowledge tree keeps the catalog inline instead:
`context.catalog` then carries the mechanisms, evidence and contribution gaps
relevant to the task, and `catalog.detail_path` the frozen full catalog to read on
demand.

Either way every role receives compact direct evidence, a frozen catalog version
and an independent history index. Parent intent, the task's registered intent and
key comparisons are direct inputs; long audit receipts stay in published
artifacts. Legacy experiment records, historical aliases and old catalog versions
remain readable, unchanged and addressable. Missing artifacts are gaps, not
zero-valued measurements. See `docs/knowledge-tree.md`, `docs/research-design.md`
and `docs/research-operations.md` for storage and operations.

### Ticket handoff identity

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
<!-- END src/tool/shared_rules.md -->
