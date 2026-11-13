# Rules shared by every research role

This file is copied into every `.claude/agents/*.md` between generated markers by
`src/tool/sync_agents.py`. Edit it here, never inside an agent file.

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
