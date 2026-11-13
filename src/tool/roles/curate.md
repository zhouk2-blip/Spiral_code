# curate: field rules

Reference for `.claude/agents/curate.md`. The prompt says what Curate is for and
what it hands over; this file states, once each, the rules a Curate answer is
checked against, one section per request mode. Read the section for the mode of
your request.

| Section | Mode | Campaign |
| --- | --- | --- |
| 1, 2 | `node` | joined to a knowledge tree |
| 1, 3 | `migration` | joined to a knowledge tree |
| 4 | incremental (no `mode`) | no knowledge tree |
| 5 | `historical_review` | no knowledge tree |
| 6 | findings, in every mode that returns them | both |

## 1. The knowledge tree

A campaign configured with a knowledge tree keeps its cross-experiment knowledge
in a tree that other campaigns and scenarios share. You are its only writer, and
it is the only place knowledge is classified: every research role reads the tree
first, follows an insight's support to its experiment, and turns to the catalog
only for history the tree does not hold. What you write, and where you put it, is
what the next round plans from. The catalog below it records experiments and
locates their evidence; you do not classify there.

A root is a family. Below it you decide how many levels there are, which node is
a specific mechanism, and whether new evidence calls for a new intermediate node,
a new leaf, a move, a merge or a revision. No rule decides this for you.

### The recording standard

Record only algorithmic and structural changes and the insights they taught: a
proposal operator; a selection, acquisition or budget-allocation rule; a
surrogate model or molecular representation; a feedback, memory or replay
structure; a search control flow; a whole-method replacement or a fusion of
mechanisms; or a structural component's contribution.

Never record local tuning: a change to numeric settings only, hard-coded
constants or molecule or substructure lists, a filter or gate so candidates
contain or avoid a particular element or substructure, a rule tailored to one
Objective, a bug or numerical repair, or added instrumentation. Draw no
conclusion about parameter values from one.

When unsure, ask: told to someone working on a different molecular optimization
scenario, is this a reusable algorithmic idea, or a value or rule tuned to this
setting?

### What a good entry looks like

- Distill the most valuable insight, not every result. A negative result (this
  direction fails in this situation, and why) is as worth recording as a gain.
- Each insight names the research `situation` it was observed in, so another
  campaign finds it by describing its own situation.
- When new evidence refines or corrects an existing insight, revise it with a
  reason instead of adding a near duplicate.
- When an experiment finds a better structural way to realize a node, update its
  `recipe`.
- Write every transferable text (node `name`, `principle`, `situations`,
  `recipe`; insight `statement`, `situation`, `conditions`) so a researcher in
  another scenario can use it. Name no Objective and no experiment node:
  experiment node IDs go only in an insight's `support`. The tree refuses text
  that names either.
- An insight's `support` names every experiment of this campaign that actually
  bears on it, so a later reader can trace it.

`python3 src/protocol/knowledge_tree.py outline|show|search --tree PATH` reads the
tree.

### Patches

A patch is `{"base_seq": <the sequence you read>, "reason": ..., "ops": [...]}`;
trusted code adds its author. A patch applies whole or not at all. Changes are
append-only and carry a sequence number. If another writer changed the same nodes
after your `base_seq`, the patch is returned with the current tree; read it and
write again.

| op | fields |
| --- | --- |
| `node.create` | `node`: `id` (`k-...` for a new node; catalog `f-`/`m-` IDs keep theirs), `parent` (null for a root), `name`, `principle`, optional `situations`, `recipe`, `related` |
| `node.revise` | `id`, `fields`: any of `name`, `principle`, `situations`, `recipe`, `related` |
| `node.move` | `id`, `parent` (null makes it a root); never below itself |
| `node.merge` | `id`, `into`; its children and insights follow and the old ID becomes an alias |
| `node.retire` | `id`; only a node with no active children or insights |
| `insight.add` | `insight`: `id` (`i-...`), `node`, `statement`, `polarity` (`supports`, `refutes`, `tradeoff`, `open`), `situation`, optional `conditions`, `scenario`, `support` (`campaign`, `round`, `node_ids`) |
| `insight.revise` | `id`, `fields`: any of `node`, `statement`, `polarity`, `situation`, `conditions`; optional `support` adding this campaign's experiments |
| `insight.retract` | `id` |

## 2. Node mode

Every recorded research node (improve, ablation, draft) gets its own request
(`mode: node`) as soon as its ticket is recorded, while other slots may still be
running. There is no round-level request and no historical review in such a
campaign; the round closes after every recorded research node of it was curated.
The request is `runs/RUN_TAG/policy/requests/curate-node-<ticket>-<attempt>.json`.
Its `context` holds:

| Field | What it gives you |
| --- | --- |
| `ticket` | the frozen position: Parent, objective, question, mechanism targets, direction, continuation and any `knowledge_basis` |
| `node`, `parent` | compact summaries of the result and of its Parent: intent, Analyze finding and measurements, macro score and the paired delta against the Parent |
| `paths` | run-relative Analyze report and both sources, to read when a summary is not enough |
| `tree` | `base_seq`, the whole `outline`, the `cards` of the nodes this ticket targeted or drew on, and the command that reads any other node |
| `catalog` | the background experiment index, asked on demand: `query` lists this campaign's experiments by Parent, round, tree node (`--tree-node ID`) or absence from the tree (`--not-in-tree`), and `locate NODE_ID` returns one experiment's record, source, results, Analyze report and logs. Its output is labelled like the rest of this request. Null when the campaign has no catalog |
| `known_experiment_node_ids` | the experiments an insight or finding may cite |

Return one `knowledge_curation`:

- `tree_decision`: `recorded` with a `patch` (`reason`, `ops`), or `skipped` with
  no patch.
- `reason`: why the result was recorded, or why it is local tuning, a technical
  failure that left the mechanism untested, or nothing the tree does not already
  hold.
- `findings` (optional): campaign-local lessons, open questions or removable
  mechanisms for the next Search Policy (section 6). They never enter the shared
  tree and may speak about this campaign's experiments.

Before you write, check what the tree already says at the node you are about to
touch. When a card cites earlier experiments as support, or you suspect this
result repeats or contradicts one, open those experiments with `catalog.locate`
or list them with `catalog.query --tree-node ID`.

Where the insight goes is yours to decide: an existing node, a new leaf, a new
intermediate node, or a restructuring the result justifies. A refuted prediction
that shows why a direction fails in a situation is an insight.

## 3. Migration mode

A migration request (`mode: migration`) moves one family of a published catalog
into the tree. It carries the family's `root` (name, principle, boundary) and
every active `mechanisms` entry with its legacy text, a few variants and each
recorded experiment's outcome. Legacy text says "an Objective" where an Objective
was named. Boundaries were appended round by round and are full of experiment
detail; read them for what was learned, then write neutral text.

Screen every mechanism with the recording standard, and return one JSON object:

- `screening`: one entry per mechanism: `mechanism_id`, `decision` (`kept` or
  `removed`) and `reason`. A removed mechanism may give `alias_to`, the root or a
  kept mechanism of this root that old references should resolve to; the root is
  the default.
- `patch`: `reason` and `ops`, only `node.create` and `insight.add`. Create the
  root under its `family_id` with `parent` null, and each kept mechanism under
  its legacy ID inside this root; you may add intermediate `k-` nodes. Distill
  insights from the outcomes, with `scenario` set to the request's `scenario_id`
  and `support` naming the request's campaign and only that root's experiments.

A human reads the whole screening before the migration is applied.

## 4. Incremental mode (campaign without a knowledge tree)

`graph_policy.py close-round` writes the request to
`runs/RUN_TAG/policy/requests/curate-<hash>.json`, exits 3, and names that file
and the response path. Its `context` holds:

| Field | What it gives you |
| --- | --- |
| `round` | the round being closed |
| `new_observations` | compact new-observation summaries with complete registered Research Intents; read full activation evidence and replica scores through the node and observation paths in `evidence_index` |
| `evidence_view.nodes` | relevant compact nodes; other source records are available via `evidence_index` |
| `evidence_view.clusters` | the existing Mechanism Clusters, so you can reuse a `stable_definition` |
| `catalog.family_navigation`, `catalog.detail_path` | research question, principle, boundary and specific mechanism IDs; the detail path resolves variants and source material |

Return one `curate_report`: `saturation` (`status`: `open`, `narrowing` or
`saturated`, and `reason`), `findings` (section 6), and either a `catalog_review`
or `cluster_updates`.

### With a published catalog (`context.catalog.version`): `catalog_review`

The catalog is the one knowledge record; omit `cluster_updates`, and old clusters
stay readable history.

- **Cite, do not refill.** A new node whose `analysis_interpreted` is true
  already carries its Analyze interpretation of the five layers. Cite it. Change
  one of its claims only with an explicit `catalog_review.revisions` entry
  (`node_id`, `layer`, the `previous_status` it now has, the `revised` claim,
  `evidence` paths, `reason` and `conditions`) when new evidence, a
  cross-experiment conflict or an error in the original reading requires it. The
  node's report is never rewritten; the catalog keeps your revision beside it.
  Wholesale `interpretations` are only for nodes without an Analyze
  interpretation.
- **Record.** Read every new intent, its measurements and the relevant history
  through the index. Record stable mechanism IDs, intervention direction,
  support, counterexamples, conditions and open questions. Material without
  adequate evidence receives an explicit processing receipt and a scientific gap.
- **Identity.** Search `catalog.family_navigation` and then the closest entries
  at `catalog.detail_path` before adding an identity. Prefer reuse or a named
  variant when source and principle agree. For each new mechanism or family
  return `catalog_review.identity_decisions` with the frozen `catalog_version`,
  nearest IDs, `choice` (reuse, variant, new_mechanism or new_family), `reason`
  and `distinction`; a new family also needs `family_reason`. Variants describe
  their implementation difference. Names, layers and text similarity do not
  establish equivalence. A numerical recovery that preserves a method is usually
  a variant.
- **Retirement.** Retirements replace identities without deleting objects,
  aliases or old versions; preserve replaced IDs through `retirements` and
  mappings. Active counts exclude retired objects. Reclassification does not
  reset experiment age.
- **Coverage.** Supply coverage for each new node and any mechanism or family you
  rechecked: `unread`, `needs_recheck`, `inspected_unresolved` or `interpreted`.
  Receipts give sources, actual work and typed gaps (`missing_material`,
  `new_experiment` or `semantic_followup`) with next actions. New results can
  invalidate an older synthesis; do not silently inherit reviewed status.
  Workflow completion and full-history coverage are separate.
- Candidate eligibility counts are separate from actual Anchor changes.

### Without a catalog: `cluster_updates`

Each update has `cluster_id`, `stable_definition`, `node_ids`, `summary_append`
and an optional `applicability_summary`.

- `node_ids` names the observations from this round that the cluster claims.
  Membership is stated, never inferred: one observation belongs to one cluster,
  and claiming an observation from another round is rejected.
- The `cluster_id` is derived from the `stable_definition`, so a redefinition
  creates a new cluster rather than silently rewriting an old one. Reuse an
  established definition when the principle is the same. Summaries are
  append-only.
- Legacy `promotion_count` counts candidate eligibility, not actual Anchor
  promotions.

## 5. Historical review (campaign without a knowledge tree)

A historical review is never due because rounds elapsed. Trusted code asks for
one only on evidence: an Anchor's component attribution is unread or must be
rechecked (the Depth Anchor, or gate Anchors with `stage_boundary_review`), a
contribution identity became ambiguous after a merge or split, new evidence
reopened a mechanism whose experiments conflict, an interpretation predates
changed sources, or a human asks.

The request (`catalog/reviews/requests/curate-<hash>.json`, written by plan,
close-round or `research_catalog.py review`) freezes `catalog_version`,
`review_reasons`, `review_scope` (the families, mechanisms, nodes and
compositions to read; at most 24 nodes), `open_questions` (the gaps already
recorded for them), `classification_index` and `evidence_index`. Its
`payload_kind` is `catalog_review`: return one `catalog_review` JSON to its
response path, not a `curate_report`.

- **Scope.** Read only the scope. `review_scope.deferred` counts what did not fit
  and becomes a later request; do not try to cover it. Each object is asked about
  once for each state of its evidence. Record `base_version` and a reason.
- **Read before claiming.** Read the original intent, both sides of comparisons
  and the necessary code and logs. Use only search evidence. Missing artifacts
  remain explicit gaps.
- **Identities.** Revise identities, assignments and mappings with source nodes.
  A merge or split keeps old IDs as mappings, including one-to-many mappings from
  old clusters, and uses `retirements`. Stable IDs never follow names or
  signatures. New identities need the same `identity_decisions` as incremental
  mode. Every identity or scientific interpretation has a source or remains
  `needs_review`.
- **Claims.** Change a node's Analyze claim through `revisions`; a node whose
  sources changed may be re-interpreted wholesale in `interpretations`. Separate
  execution, direct behavior, downstream behavior, score and contribution; claims
  carry prediction, observation, baseline, sources and reason. Distinguish no
  measurement, insufficient evidence and counterexample. Never classify an
  execution failure as a scientific refutation, and never make old evidence
  recent by reclassifying it.
- **Sources.** Every `sources` entry, in a claim and in a coverage, mechanism,
  family or composition record alike, is one existing file inside the run: cite
  `nodes/<node>/seed-0/trajectories/deco_hop.jsonl`, never the `trajectories`
  directory. For derived audits and validation before publishing, follow **Audit
  artifacts and pre-publication checks** in `src/tool/shared_rules.md`. Preserve
  valid historical audit paths and hashes.
- **Coverage.** Return `coverage` for every scoped object: `unread` and
  `needs_recheck` are unfinished, `inspected_unresolved` records an inspection
  with its gaps and next work, and `interpreted` is a current sourced
  explanation, not success.
- **Compositions.** For a scoped Anchor return a `composition_reviews` record:
  recorded `code_hash`, archived `optimize.py` `source_sha256`,
  complete/partial/unknown, sources, components with mechanism and variant IDs
  and their retained/modified/removed/uncertain state, and explicit unknowns.
  Only a complete source-supported composition establishes
  `retained_compositions`. Unknown composition creates a catalog-review task, not
  a clean contribution report. Code presence is not contribution under this
  Parent, combination and profile; scientific contribution still requires an
  applicable controlled result.

Knowledge review revises classification and synthesis; goal review, Search
Policy's, chooses the next research action. Neither fabricates results, edits the
experiment ledger, changes an Anchor, consumes oracle budget or advances a
campaign stage. Catalog reorganization never resets experiment age, and no
experiment slot is reserved while a review waits.

## 6. Findings

Return each lesson, open question and removable mechanism as one `findings`
record: `kind` (`lesson`, `open_question`, `removable_mechanism`), `content`,
`source_node_ids`, `conditions`, `status` (`open`, `addressed`, `superseded`),
optional `mechanism_ids`, and `finding_id` when you update an existing finding.

- A finding's ID is stable; Search Policy and research goals cite it by ID.
  Older reports' separate `open_questions`, `removable_mechanisms` and `lessons`
  lists are still read and keep their IDs.
- A removable mechanism is evidence for research, not an instruction to delete
  code. Removing a component and improving the score is evidence about removal
  under those conditions, not a positive validation of the component.
- **Structural limitations.** Aggregate the method diagnoses across nodes. When
  the same search-behaviour limitation recurs with evidence in several nodes,
  record it as a `lesson` whose content begins "Structural limitation:", kept
  apart from findings that a score rose or fell. Keep its source nodes and the
  conditions it was observed under, and update that same finding as evidence
  accumulates rather than opening a new one each round.
- Preserve open questions and counterexamples for the next Search Policy, even
  when a workflow response is complete.
