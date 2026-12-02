# HACO Molecular Design contract

`src/protocol/graph_policy.py` is the CLI adapter for the Research Graph Protocol. It
is the only authority that may create a Research Ticket, bind a Research Intent,
record an Evaluation Replica, select an Anchor, or advance a stage. The rules it
enforces live in `src/protocol/policy_core/`; the payload contracts live in
`schemas/research_protocol.schema.json` and each role's `.claude/agents/<role>.md`.

## Data

`src/evaluator/prepare.py` writes the deterministic data directory: the unlabeled GuacaMol
corpus, `initial_smiles.json` holding the ten fixed initial molecules, and
`manifest.json` recording their content hashes. Candidate code sees the corpus
and the initial observations. It never sees the oracle, the task identity, the
seed panel, or any evaluator internal.

## Protocol (hard constraints — never violate)

- The benchmark contains five independent maximization objectives, in the fixed
  order `benchmark_tasks.json` gives. It is not a joint multi-objective problem.
  The roles that design the optimizer never learn which objectives these are:
  their requests name them `objective-A` to `objective-E` in that order.
- The same task-agnostic implementation is restarted as a new process with clean
  state for every objective. Labeled observations never cross tasks.
- Each task has exactly 300 valid unique oracle calls: 10 fixed initial
  molecules plus 290 accepted proposals. A successful node therefore uses
  exactly 1500 calls.
- Every optimizer proposes molecules through de novo generation. Corpus-pool
  ranking, virtual screening, retrieval over a finite library, and enumeration
  of a fixed candidate set are outside the benchmark, whatever else a method
  does with them internally.
- RDKit canonical/isomeric SMILES is the identity key. Invalid molecules,
  previously evaluated molecules, and within-batch duplicates are rejected
  without spending budget. The evaluator truncates the final accepted batch.
- Every `suggest` message contains exactly the number of SMILES the evaluator
  announced in `init`. That number is campaign stage policy, not a constant:
  Discovery uses 10, and the agent selects one of `[1, 2, 5, 10]` for a
  Research-in-Depth profile epoch, which Finetune and hidden confirmation keep.
  Multi-lineage search uses the configured Discovery batch and timeout for every
  root, Child and final confirmation.
  Candidate code reads it from the protocol and must never assume a value.
- Batch size controls feedback frequency only. The oracle budget is 300 per task
  at every batch size.
- A task is `BUGGY` after malformed or non-JSON stdout, early exit, a wrongly
  sized batch, more than 3000 proposals, failure to exit silently after `stop`,
  or a timeout. Oracle and infrastructure failures are `RETRYABLE`.
- Candidate runtime is offline: no network, downloads, telemetry, or package
  installation. Research in Depth may use registered external models and
  pretrained weights fetched during trusted construction; Finetune uses the ones
  its node inherited and registers no new one. Their fixed public
  provenance, license, training-data description and content hashes live in the
  node's assets manifest; verified blobs are exposed read-only. Benchmark labels,
  known answers and equivalent target-oracle access remain forbidden. Online
  learning uses only the current Objective Session's budgeted observations.
  Child processes stay inside the same
  process group and are terminated with the owning Objective Session.
- Candidate source must not import POLI or TDC, inspect evaluator internals,
  mention task slugs, or branch on hidden task identity. The evaluator alone owns
  the oracle and the budget ledger.
- Operators may edit the worktree Candidate bundle: `optimize.py`, its
  `external/` package, model-asset manifest and dependency declaration. Improve
  agents may repair external-model integration and modify model source and
  internal architecture within that bundle; follow the authorization in
  [Candidate bundles](../../docs/candidate-bundles.md#authorized-external-model-integration-repairs).
  Authorized shared-helper repairs follow `src/tool/program.md`'s project-development scope.
  The evaluator, preparation,
  Candidate Execution, Prepared Artifact Publication, the Evaluation Contract,
  benchmark data and configuration, both dependency specifications, the policy
  core, agent contracts, schemas, orchestration, guard, scripts, and tests are
  protected.
- Before execution, `draft`, `improve`, and `debug` may add a justified public
  package with `src/candidate/candidate_dependency.sh`. A Child inherits its Parent's
  declaration, lock and wheelhouse; it may add, upgrade, downgrade or remove its
  own dependencies. Base versions initialize roots rather than constrain future
  Children. Trusted resolution fetches wheels only, verifies exact locked
  versions and their content hashes, and synchronizes the node venv offline.
  `src/candidate/candidate_asset.py` registers and hydrates pinned model assets in
  Research in Depth. See [Candidate bundles](../../docs/candidate-bundles.md).
  The frozen lock must not contain POLI or TDC. Direct URLs, environment
  markers, source distributions, and a lock not fully backed by the verified
  campaign and node wheelhouses fail closed.
- Build worktrees own no execution hardware. An Execution Slot is claimed by
  `graph_policy.py next` and released by `graph_policy.py record`. Every replica
  runs under `srun --exclusive --exact --gres=gpu:1` with the CPU cores and
  memory named in the campaign settings, and routes tensor work to logical
  `cuda:0`. Device choice is not an operator decision. A slot runs one seed of
  its ticket at a time unless the campaign settings carry
  `slot_seed_concurrency`; then that many seeds of the ticket share the slot's
  one `srun` step, each with its own session root, staging directory and exit
  receipt, and the slot's resource boundary does not grow.
- This is a cooperative-Candidate trust model. Separate Candidate and Evaluator
  environments prevent dependency contamination, and `srun` bounds resources. It
  is not a sandbox for hostile code. Untrusted third-party code would require a
  real sandbox and a renewed isolation audit. The exception is a controlled
  preparation (requested by `preparation_inputs.json`): its preparation and
  Objective Sessions run in a bubblewrap namespace sandbox with only declared
  inputs mounted, and only such a preparation's recorded artifact may become an
  inheritable checkpoint, continued read-only by a Child of the same code
  ancestry. A hash still proves which bytes were used, not that they never saw
  benchmark answers. Oracle-fitted state stays in its Objective Session.
- Smoke uses the deterministic fake oracle and one suggestion batch per
  Objective (the ten initial observations plus one batch), and is
  never a research score. A failed smoke is an execution failure, not an
  isolation certificate.
- The oracle budget an evaluation runs under is the campaign's frozen
  `oracle_budget_per_task`, passed on the evaluator command line. The oracle
  receipt proves the run respected it; nothing else may relax it.

## Research Graph Protocol

- An **Algorithm Node** is one Code Hash under one profile epoch, carrying one
  Research Intent. `code_hash` is computed automatically from the effective
  source, every owned external file, dependency declaration, registered asset
  manifest and frozen dependency lock; it proves that replicas evaluated
  identical code and is not a human-facing research identifier.
- An **Evaluation Replica** is one evaluation of that node under one seed.
  Replica uniqueness is `code_hash + seed`. Re-running the same Code Hash and
  seed is recovery and can never count as an additional independent seed.
- The graph is single-parent. A **Child** differs from its **Parent** by one
  coherent, pre-registered intervention. A Discovery improvement is free inside
  its lineage's method: no Blueprint or Layer scopes it. Finetune keeps the
  single-Layer mechanism rule. Research in Depth may replace the complete method, including
  necessary coordinated changes, as one declared intervention. The selected
  lineage preserves ancestry and investment; its initial paradigm is a starting
  point. Whole-method results establish joint effects, not individual component
  attribution. Unrelated changes remain separate experiments.
- A Research-in-Depth improve intent requires literature review for stagnation,
  a progress blocker, a literature-based position, a method change or new external
  assets/dependencies. Other intents may omit it; supplied reviews are validated.
  Reviews record actual queries, sources, applicability, basis, adopted elements
  and deviations, or reuse the review a cited node actually holds (or the frozen
  planning review) and state its current applicability. Introduced models and
  dependencies are measured against the code Parent at binding and before the
  seal, and the intent registers them. Internal-evidence
  basis requires empty adoptions and a reason. A confirmed literature/mixed recipe
  may continue with an evidence-backed structured continuation inside the shared
  exploration window. No literature-specific follow-up limit applies. If no
  concrete adjustment is justified, perform Iterative Review first. Historical
  intents remain readable; rebind substantive changes before formal evaluation.

- Before the first formal replica, the Candidate bundle and dependency lock are
  sealed. Subsequent replicas require the same seal. Changes create a new Child;
  shared model blobs remain immutable and each Objective starts with clean state.
- In `explore_exploit`, all roots complete the Search panel. Search Policy selects
  one measured code Parent per round across the campaign. Each execution slot tests
  a distinct sibling question. Registering the round charges the Parent once.
  `max_parent_rounds` defaults to three. A Child starts with its own full quota.
  A human may nominate a measured node between search rounds for hidden confirmation.
- In staged campaigns the **Anchor** is the lineage's formal reference, retained for the next Sibling
  Wave or exploration window. It is selected for the work it supports next, not
  defined as the highest single result. A **Parent** is what one experiment
  inherits. The two are distinct: in a Discovery or Finetune wave every Child's
  Parent is the Anchor, and in Research in Depth the Search Policy names a Parent
  per experiment, which need not be the Anchor and promotes nothing.
- The staged workflow runs four stages: **Discovery**, **Research in Depth**,
  **Finetune** and hidden **Confirmation**. Discovery screens the Method
  Lineages and then gives each finalist a configured budget of free improvement
  (`discovery_improvement_budget` Children, in waves of
  `discovery_improvement_wave_size`); there is no separate Development stage and
  no Blueprint before the human gate. Only human actions move the campaign from
  Discovery to Research in Depth, from there to Finetune, and from Finetune to
  Confirmation.
- Primary ranking is `macro_mean`, the arithmetic mean of seed-level macro
  scores. Standard deviation, per-task means and deviations, and paired per-seed
  deltas remain visible evidence and never fold into a hidden composite.
- Comparable nodes share a Search Seed panel, an oracle budget, a scoring
  procedure, a stage profile, and an evaluator version. A result that exceeds or
  cannot prove budget compliance is ineligible for ranking and Anchor selection.
- Every experiment records two independent fields. `mechanism_result` answers
  whether the intended mechanism happened; `anchor_eligibility` answers whether
  the node has enough score and task evidence to compete for the next Anchor. A
  mechanism that activated but scored materially worse is a Knowledge-only
  Finding, not a failure.
- **Finetune** refines one Algorithm Node a human selected after stopping
  Research in Depth. The node keeps its record; Finetune branches below it under
  the same profile epoch, and every refinement is a new Child. It spends at most
  `finetune_max_children` Children in waves of `finetune_wave_size`, replaces no
  method and introduces no new external model.
- A **Layer Blueprint** is written once, when Finetune opens, and is the selected
  node's fixed decomposition and refinement plan. Each Child changes one mechanism inside one Layer while
  every other Layer and its declared interfaces stay frozen. A revision is the
  bounded exception for a structural result: it lands at a wave boundary,
  advances the version, maps every previous Layer onto the new graph, keeps the
  role of any Layer whose name it keeps, carries closed Layers and spent waves
  forward, and never rewrites an earlier version.
- An Anchor decision happens only after every required replica reaches a
  terminal state, the two result fields are calculated, Curate records the new
  evidence, the protocol builds an Eligible Shortlist, the Search Policy returns
  a valid Anchor selection or abstains, and deterministic validation accepts the
  decision or applies the deterministic fallback. The boundaries are prescribed:
  the close of a finalist's free-improvement wave in Discovery, an ended
  exploration window in Research in Depth, and the close of a Layer wave in
  Finetune. The Discovery screen itself is deterministic and asks no one.
- In the staged workflow, the **Search Policy** holds both research decisions, as two
  requests under two contracts. Asked to plan, it arranges each experiment's
  Parent and change and returns a `search_policy` portfolio. Asked with
  `mode: anchor_selection`, it selects the Anchor and returns an
  `anchor_decision`. A portfolio never moves the Anchor and an Anchor selection
  never plans an experiment; an answer of the other kind is refused.
- Research in Depth uses exploration windows of at most 20 registered improve/ablation
nodes across all descendants. Ordinary rounds follow the **Round capacity** rule
in `src/tool/program.md` section 9. There are no per-Parent or per-route quotas.
Read `exploration_window` and existing
`research_state.approaches`. Any evaluated, analyzed node of the lineage in the
current epoch may be a Parent, whatever its score or Anchor eligibility. A
non-Anchor Parent requires structured `continuation`
with result citations, interpretation, obstacle, concrete change, expected
observable and falsifier, true `testable_adjustment` and
`hard_constraints_satisfied`, and a `mechanism_change` relating the Child to what
the Parent tested. A refuted mechanism ends that intervention's prediction, not
its approach and not the scored code: its node may still be a Parent through a
different mechanism or an intervention on the obstacle it showed, never the same
mechanism extended, retuned or renamed. Every Research in Depth position is an
algorithmic or structural change; changing only numeric settings, hard-coding
constants or molecule or substructure lists, a filter or gate so candidates contain
or avoid a particular element or substructure, or a rule tailored to one Objective
is local tuning, not a research experiment. Each Child tests one frozen intervention;
technical failure, insufficient evidence, no score improvement and a refuted
mechanism are recorded separately. Ending an approach or goal needs a `stop_basis`
whose evidence covers the direction, not one Child's falsifier. An ablation
answers a stated question with an `ablation_basis` and is never a quota. Read
`docs/exploration-windows.md` for exact fields, counting and boundary handshakes.
- Research in Depth selects only at an ended exploration window, via
`reselect-anchor`, not at each batch close. One candidate pool holds the current
formal Anchor and every window-produced research node, including intermediates
and descendants. Require complete three-seed, valid-receipt, same-epoch evidence.
A mechanism verdict is evidence about a prediction, not a gate: a node whose
mechanism was refuted or inconclusive is selectable on its score. Read `window_selection.anchor_comparisons`: task regression
is material only when paired mean loss exceeds both the task margin and twice
the paired standard error. Task safety cannot be waived; Parent-relative
anchor_eligibility is not a separate gate. A candidate's mean may trail the
formal Anchor's by at most `score_tolerance` (0.05). `score_floor` stays fixed
however high the window's best score rises. Return `selection_evidence` with
`observed_facts`, `unverified_hypotheses` and known `evidence_node_ids`. A node
below the formal Anchor or the highest-scoring candidate also needs
`score_tradeoff` and a concrete `follow_up_test`. Mechanism potential is a
legitimate reason for that choice when measured evidence supports it: a
mechanism that activated, observable, search-behavior or generated-output changes in
the intended direction, or a Curate structural-limitation lesson it addresses.
Plausibility alone is not. Every claim cites supplied evidence. Fallback uses mean, source complexity and node ID. There is no
two-Anchor trial or potential candidate; such actions are refused. See
`docs/exploration-windows.md`.
- Lifetime action/oracle ceilings are removed; accounting and progress reviews remain.
  Only a human stops Research in Depth. Window completion starts formal selection,
  not a campaign stop. Two unchanged windows with no other eligible candidate
  raise a saturation notice. Historical frozen selections remain consumable.

- Entering Research in Depth requires one human-selected Method Lineage and an
  audit-only Selection Rationale. That rationale is persisted with the human
  action and excluded from every agent input; it cannot reserve a ticket,
  constrain a direction. There is no persistent human brief or constraint list:
  the Agent derives its direction from the campaign's global objective and the
  selected lineage's evidence, and a human steers one round at a time with a
  Round Injection, which the Agent may decline with a reason.
- Stopping Research in Depth is a human action, and so is the next one:
  `select_finetune_node` names the Algorithm Node Finetune refines, with an
  audit-only rationale. The node must belong to the selected lineage and hold
  complete Search Seed evidence in the current profile epoch.
- Three Confirmation Seeds are reserved before the campaign starts and are
  invisible to every search role. A human nominates the final node at a closed
  multi-lineage search round, or after Finetune in a staged campaign. Hidden
  confirmation evaluates the nominated node and locks the campaign afterwards.
- A repository may carry a held-out suite (`data/heldout_tasks.json`: Osimertinib
  MPO and Amlodipine MPO) of Objectives the campaign never optimizes. Each
  Research-in-Depth Anchor is evaluated on it under eight fixed seeds before the
  next round is planned. Its results are for the human only: no agent input
  reads them, they never enter Anchor selection, and a Candidate may not name
  its tasks or its config.

## Ticket lifecycle

- `graph_policy.py plan` freezes the work plan for the current boundary and
  records its `plan_hash`. Wave size is a research quantity and does not change
  with the GPU count.
- `graph_policy.py next --slot N` reserves one ticket, claims the Execution
  Slot, and returns the frozen stage profile: seed panel, oracle batch, oracle
  budget, task timeout, prepare timeout, node timeout, CPU cores, and memory.
  Execution scripts consume those values and hold no stage constants.
- `graph_policy.py bind-idea` and `bind-intent` attach the validated agent
  decisions before any evaluation runs. An intent whose oracle batch, minimum
  effect, evidence references, or Layer scope disagrees with the frozen profile
  is rejected. Each accepted response is journaled per ticket. The same
  response replays without re-binding. A revised intent before the Candidate
  seal keeps the superseded binding in its journal; after the seal the intent
  cannot change.
- `graph_policy.py record` ingests the assembled result: one replica per seed
  with its oracle and resource receipts, plus the Analyze report. It computes the
  aggregate evidence, the two result fields, and the immutable Curate
  observation, then releases the slot.
- Failed attempts retain their repair target and cumulative `recovery_attempts`
  for audit. That counter cannot eliminate or replace a lineage, complete a
  stage, or terminate a campaign. The legacy `recovery_attempt_limit` setting is
  accepted but ignored. Normal repair and retry paths, per-execution timeouts,
  Child allowances, and budget admission checks still apply.
- `graph_policy.py close-round` runs Curate, freezes the Eligible Shortlist,
  asks the Search Policy for its Anchor selection, applies the decision or the
  fallback, advances Layer and stage state, and writes the round report. Plan and close save a
  run-control transaction before committing, independent of the knowledge
  catalog, so a retry finishes the remaining work without closing a round,
  charging a budget or applying an Anchor twice.

## Slot finalization

- New worktrees use the current framework and inherit the Parent's evaluated
  complete Candidate bundle and lock directly from its archive. Historical Git branch names
  are provenance, not a dependency for Child creation.

- Before moving a staging directory or removing a worktree, `slot_finalize.sh`
  persists one Finalization Marker holding the run tag, slot, ticket, node, and
  phase.
- Finalization is idempotent. Re-entry uses the marker's original identity,
  reconciles whether staging or the published artifact exists, and continues
  rather than recomputing an outcome from a partially removed worktree.
- After successful archive publication and `record`, finalization releases the
  worktree and ends. It pushes nothing: the archive under `runs/RUN_TAG/nodes/` is
  the experiment's record and stays on the server. The campaign site,
  republished at round close, is the only publication.
- `graph_policy.py sync` consumes a marker only after artifact publication.
  Malformed or conflicting marker identity fails closed.

## `optimize.py` contract

`optimize.py` must be import-safe and implement both modes below. Seed Python,
NumPy, and framework RNGs from the seed supplied in `init`. Logs go to stderr.

The optional unlabeled preparation mode may read the unlabeled corpus, bundled
implementation/configuration and permitted registered model assets, and write
only inside `artifact-dir`. It never receives task labels or oracle access.
A method that needs no preparation must still accept the command and exit zero.
Its artifact is cached by the complete Candidate bundle, data
manifest, node dependency and package manifests, preparation seed, selected
device, and Candidate runtime identity, then mounted read-only for all five
Objective Sessions.

Prepared Artifact Publication uses a private same-filesystem staging directory,
a renewable per-identity lease, a content-hash manifest, and an atomic rename.
Only regular files and directories with Candidate-owned single-link inodes are
allowed; symbolic links, extra hard links, sockets, devices, and reserved
publication metadata are Candidate policy violations. A cache entry is reused
only after its identity, manifest, file hashes, and read-only permissions
verify. Corrupt entries are quarantined, stale staging may be recovered, and no
partial directory is a Prepared Artifact.

The run mode reads one JSON object per line from stdin and writes one JSON
object per line to stdout. The evaluator first sends:

```json
{"type":"init","protocol_version":1,"seed":1,"initial_observations":[{"smiles":"...","score":0.1}],"budget_remaining":290,"corpus_path":"...","artifact_dir":"...","device":"cuda"}
```

The optimizer requests scores with a batch of exactly the announced size:

```json
{"type":"suggest","smiles":["CCO","..."]}
```

The evaluator answers with:

```json
{"type":"observe","accepted":[{"smiles":"CCO","canonical_smiles":"CCO","score":0.2}],"rejected":[],"evaluations_used":11,"budget_remaining":289,"best_so_far":0.2}
```

Each rejected entry has `smiles` and reason `invalid`, `duplicate`, or
`budget_full`. When the ledger reaches 300, the evaluator sends one `stop`
message containing `evaluations_used` and `final_best`. The optimizer must then
exit zero without printing another line.

## Required CLI and outputs

```text
optimize.py prepare --corpus PATH --artifact-dir DIR --seed INT --device cuda
optimize.py run --artifact-dir DIR --device cuda
```

- `prepare` writes reusable unlabeled artifacts only under `artifact-dir`.
- `run` writes protocol JSONL only to stdout and diagnostics only to stderr.
- Both modes receive `--device cuda`; the assigned physical GPU is exposed as
  logical `cuda:0`.
- `src/evaluator/evaluate.py` writes, per seed, `summary.json`, `resource_usage.json`, one
  task result JSON, one optimizer log, and one trajectory JSONL per objective,
  plus `candidate_execution.json` carrying Candidate identity, the resource
  profile, the Prepared Artifact identity and content hash, and scratch
  summaries without host paths.
- `summary.json` records `seed`, `budget_per_task`, `suggestion_batch_size`,
  `initial_evaluations`, `total_oracle_evaluations`, `val_score`, and the task
  results. It has `schema_version=1`, matches the protected JSON Schema, and
  passes cross-field Evaluation Contract checks before it is written or consumed.
  Unknown fields, non-finite numbers, inconsistent counters or rates, duplicate
  or reordered objectives, incorrect totals, a disallowed batch size, and an
  incorrect macro score are all rejected.
- A successful task result records `proposal_attempts`, `accepted_attempts`,
  `invalid_attempts`, `duplicate_attempts`, `budget_full_attempts`, `validity`,
  `duplicate_rate`, `valid_rate`, AUC, oracle time, and wall time.
  `proposal_attempts` is the sum of accepted, invalid, duplicate, and
  budget-full proposals.
- `graph_policy.py record` derives the **oracle receipt** and the **resource
  receipt** from that summary. The oracle receipt proves the frozen budget and
  batch were respected; the resource receipt records the slot, GPU, stage,
  timeout profile, and the campaign settings hash. A replica without a compliant
  oracle receipt cannot rank.
- `val_score` is the equal-weight mean of the five independent final Top-1
  values for one seed. A partial suite never receives a numeric `val_score`.
- The node record under `runs/<run_tag>/policy/nodes/` holds the Code Hash, the
  Research Intent, the replica seeds, the aggregate evidence, the activation
  evidence, `mechanism_result`, `anchor_eligibility`, the retained mechanisms,
  and the source complexity. Trusted code derives every number from the
  Evaluation Replicas; agent arithmetic is never ingested.
- A malformed or internally inconsistent evaluator summary is infrastructure
  `RETRYABLE`. The protocol records the contract error and never ingests its
  metrics or admits the node to a shortlist.

## Required print at end

`optimize.py` has no human-readable final print. The evaluator alone ends its
log with exactly this stable block:

```text
---
status: ok
task_scores: <objective>=<float> (one entry per objective, in benchmark order)
oracle_calls: 1500
val_score: <float>
seed: <int>
suggestion_batch_size: <int>
```

For `buggy` or `retryable`, unavailable task scores and `val_score` are `nan`,
and `oracle_calls` is the actual billed count. AUC, validity, timing, and error
details belong in JSON artifacts, not this block.
