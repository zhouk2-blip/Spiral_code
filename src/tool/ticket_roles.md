# Rules shared by draft, improve and debug

This file is copied into the draft, improve and debug agent files between
generated markers by `src/tool/sync_agents.py`. Edit it here, never inside an
agent file. Each agent file keeps only its own role's responsibility.

### The brief

Start with the task and direct evidence in one brief; follow its history index
when needed. Before dispatching you the orchestrator runs

```bash
python3 src/protocol/graph_policy.py brief --run-tag RUN_TAG --slot N --role ROLE
```

and gives you the immutable request path in the command's `brief` field. Read
that file first. The per-slot brief is only a changing convenience alias. Write
your JSON to the `response_path` the brief names.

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

Validation uses the role contract, frozen task identity and catalog version;
binding also rechecks current pending intents. Citations may also name real nodes
in `evidence_index.known_node_ids` after reading their indexed artifacts. An
excerpt is not the complete audit.

### Objective anonymity

When the campaign anonymizes Objectives, your request names them `objective-A` to
`objective-E` in benchmark order, and every evaluation artifact under `nodes/`
appears as a view under `policy/views/` with the same labels. Read and cite those
views. `catalog.detail_path` is a labelled copy of the published catalog, not the
original, and the catalog's `query` and `locate` commands label their output and
hand you views in the same way. The ledger record, the Curate observation and the
cluster file are not reachable from your request at all - their content is already
inlined, labelled, in `evidence_view` and `catalog`, and `locate` serves a labelled
copy of an experiment's record. Do not open `data/benchmark_tasks.json`,
`data/heldout_tasks.json`, the evaluator, or a node's raw `nodes/<node>/` files, and do
not try to infer which Objective a label is: the optimizer never learns it, and a
design built for a named Objective is overfitting, not research. Per-objective diagnostics (one label stalls, another
regresses) remain legitimate evidence.

### Plan, then apply

Use the explicit `phase` in the brief.

**plan** returns a Research Intent without editing source. The ticket is frozen:
the Agent Search Policy, Blueprint or Discovery gate already chose the goal,
Parent, intervention direction, combination, continuation (with its
`mechanism_change`) and, for a probe, `ablation_basis`. Add only the
experiment design it leaves open: which algorithm behavior changes, the mechanism
and its path of effect, the implementation scope, the observables and how they are
measured, the falsifier, and the dependencies, assets and exact literature
adoptions the implementation needs. Do not choose another Parent, restate the
round's portfolio, add ablation arms or controls, or rewrite the frozen goal.
Changing a frozen field is refused.

If the direction is infeasible, the evidence is insufficient, or the design would
need a different frozen scope, do not substitute another experiment. In Research
in Depth return a `plan_obstacle` instead of an intent: `obstacle`
(`infeasible`, `insufficient_evidence` or `requires_scope_change`),
`explanation`, `evidence_node_ids`, `requested_change` and `blocked_fields`.
Binding it cancels the unstarted ticket and returns it to the Agent Search Policy,
which must dispose of it; a direction stopped by two obstacles in one window must
change. Elsewhere, state the limitation in the intent's applicability conditions.

**apply** implements `context.bound_intent` from the fresh brief returned by
`bind-intent`, even if you wrote the plan. Its `intent_hash` identifies the
normalized binding. The apply brief carries the complete bound intent and its
constraints; planning history stays in `evidence_index` to read when the
implementation needs it. Fill in implementation details the intent leaves open;
never re-plan its mechanism, goal or falsifier. If the implementation would change
the method, mechanism, observables or applicability conditions, return to planning
and bind a revised intent before formal evaluation.

After apply, write an `implementation_record` to the apply brief's
`response_path` (`...-implementation.json`); the orchestrator binds it with
`bind-implementation`. It names `ticket_id`, the brief's `intent_hash`, `status`
(`implemented`, `incomplete` or `blocked`), the `changes` (path, optional
locator, summary), an `observable_sources` entry (path and locator) for every
registered activation observable, `deviations`, `missing` items, an optional
`smoke_log` and, when blocked, the `obstacle`. Trusted code checks it against
the actual files and the code Parent: a claimed change must really differ, and
each locator must appear in its file. A record that disagrees is refused.
`implemented` is a claim, never mechanism evidence. Only an implemented record
for the unchanged files lets evaluation start. A legacy one-line
`implemented_intent:` acknowledgement still works and is shown to Analyze as a
missing record, not as a failure.

### Implement: plan and apply in one request

A Research-in-Depth improve or ablation ticket marked `single_phase` has one phase,
`implement`. The Search Policy position already froze its Parent, goal, direction,
continuation and the round's distinct directions, so there is no separate plan
request and no `pending_intents` to reconcile. Read the brief once, design the
experiment as plan would, implement it in the worktree as apply would, and write
one object to the brief's `response_path` (`...-implement.json`):

```json
{"research_intent": {...}, "implementation_record": {...}}
```

The intent follows every plan rule; the implementation record follows every apply
rule, except that trusted code fills its `ticket_id` and `intent_hash` from the
intent it binds. If the direction cannot be designed, return a `plan_obstacle`
object instead, exactly as in plan. The intent still binds before any smoke or
formal replica and freezes at the Candidate seal, so pre-registration is
unchanged. A refused part, a failed smoke or a `blocked` record comes back to the
same phase; answer with a corrected response at the same path.

### Candidate package and dependencies

The worktree owns `optimize.py`, `external/`, its model-asset manifest and
dependency declaration. Read `docs/candidate-bundles.md` before introducing
external code, model weights or changing packages. Use the trusted dependency and
asset tools; formal evaluation is offline and freezes the complete package across
replicas. Models and dependencies introduced relative to the code Parent are
registered in the intent's `new_assets` and `new_dependencies`; the same check
runs at binding and before the Candidate is sealed.

### Preparation inputs

An optional `preparation_inputs.json` asks for a controlled, sandboxed
preparation whose artifact can later be inherited; see `docs/candidate-bundles.md`.
Its `inputs` continue an unlabeled checkpoint of the code Parent or one of its
code ancestors (`focus.artifacts.preparation_sources`), named by fixed artifact
identity and content hash; add one with `src/candidate/preparation_inputs.py add`. In
plan, register each in the intent's `preparation_inputs` with `load` (`full` or
`partial`) and a reason. In apply, load only the mounted files, and write
`preparation-load.json` accounting for every upstream parameter. Never declare a
checkpoint unlabeled yourself; eligibility comes only from the trusted
preparation record.

### Mechanism identity in plan

In a campaign joined to a knowledge tree, classification is neither yours nor the
catalog's. Name the tree node or insight your change builds on in
`knowledge_basis`; Curate decides where the result belongs after it is recorded,
and no `catalog_selection` is needed. Before you bind, read the tree card you
target, and when it leaves doubt ask the catalog whether this change was already
run on this Parent (`context.catalog.query` with `--parent` and `--text` or
`--mechanism`). A matching row is a prior attempt only if its conditions and
profile match yours; say what differs in `revisit_rationale` or
`parallel_rationale`.

In a campaign without a knowledge tree the catalog also holds the identities.
When the request has a catalog version, inspect its global family navigation and
read the closest identities at catalog.detail_path. Bind an existing mechanism
ID for reuse or a variant whenever its principle is unchanged. Declaring a new
mechanism requires catalog_selection with catalog_version, nearest_mechanism_ids,
nearest_family_ids, choice, reason, distinction and family_ids. Choices are reuse,
variant, new_mechanism or new_family; variants describe their implementation
difference and new families provide family_reason. Do not infer equivalence from
wording, layer names or equal scores. Preserve the frozen ticket target, question,
source evidence and conditions. A repair that preserves the method normally
reuses its identity with an implementation variant.

### Freeze rules

A bound intent may be revised only before formal evaluation; each revision is
journaled and the earlier one is kept. The Candidate seal before the first formal
replica freezes the intent, the bundle and its dependency lock. Re-sending an
already accepted response binds nothing new.
