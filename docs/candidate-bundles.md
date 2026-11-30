# Candidate bundles, external research and model assets

Research in Depth uses the selected lineage as its starting algorithm and code
ancestry. Its original paradigm does not constrain later scientific choices.
An observed bottleneck may justify a component change, a declared combination,
or replacement of the complete method. Every Child has one code Parent; method
replacement preserves the history and lifetime investment of the selected lineage.
Finetune keeps its active Layer and Blueprint preservation rules, uses the models its node inherited and registers no new one; a Discovery improvement is bound by no Layer.

## Plan from evidence and literature

Inspect Parent behavior before improving it. In Research in Depth, stagnation,
a progress blocker, a literature-based portfolio position, a method change or
new external assets/dependencies triggers a review of relevant primary papers,
official releases and implementations. Otherwise review is optional. A supplied
`literature_review` in the Research Intent records:

- `status`: `searched` or `reused`.
- `queries`: actual queries used; nonempty for a new search.
- `sources`: title, HTTPS URL, finding and applicability for each useful source.
- `source_node_ids`: recorded node reviews used instead of repeating a search.
- `source_review_refs`: a frozen planning review id/path when reusing that review.
- `basis`: `literature`, `internal_evidence` or `mixed`.
- `adoptions`: borrowed source elements, their code implementation and deviations
  (`paper_setting`, `adopted_setting`, `reason`); source URLs match `sources`.
- `conclusion`: what to adopt, adapt or reject, and why the conditions fit.

An empty source list is valid after a real search with no useful findings. Never
invent citations. A reused review names the node that actually holds a recorded
review, or the ticket's frozen `search_policy_review`. The system reads cited
nodes from the evidence index and offers the nearest review on the Parent's code
ancestry as `inherited_literature`; missing records, review-less nodes and cyclic
ancestry are refused. A reused review carries only the cited reviews' sources, and
each adoption states its `applicability` to the current node, because a historical
source proves only that the source exists.

New models and dependencies are measured against the actual code Parent's
archived bundle (`parent_changes`), never against the lineage: a model a sibling
used is still introduced on this branch. Models are compared by name, content,
purpose and provenance (added, replaced, reconfigured, renamed, removed);
declarations are compared with declarations and locks with locks. Added,
replaced or re-purposed models, new or re-specified declarations and newly locked
packages need the review; removals, renames and lock version drift do not. The
intent registers what it introduces in `new_assets` and `new_dependencies`. The
same rule runs at binding and, through `slot_receipts.py check --changes`, before
the Candidate is sealed, so apply cannot add an unregistered model. Cached weights
(`cached_assets`) and other branches' use (`lineage_asset_uses`) are reusable
evidence, not a substitute for the Parent comparison. Literature/mixed
basis requires an adoption; internal-evidence basis requires empty adoptions and
`internal_evidence_reason`. Historical intents remain readable without new fields.

A below-threshold recipe may continue when a structured `continuation` supports
a concrete testable adjustment. Iterative Review precedes experiments without
such a justified change. There is no literature-specific follow-up allowance;
all improve/ablation descendants share the 20-position exploration window.

Search remains available during construction. If its results substantially change
the intervention, return to planning and bind a revised intent before evaluation.
A complete method replacement additionally declares `method_change` with `scope:
method_replacement`, `previous_method`, `proposed_method`, and an evidence-based
`rationale`. It cites the actual code Parent. Necessary coordinated changes form
one joint intervention; whole-method gains do not establish component attribution.

## Inspect research in the dashboard

The Candidate inspector shows a node's recorded `literature_review` alongside
the existing method provenance and approach. It includes the observed bottleneck,
conclusion, source links, findings and applicability. Search queries are available
in a collapsed section. Reused reviews link to their source nodes when those nodes
are present in the campaign view. A search with no useful sources is shown explicitly.

A declared `method_change` shows the previous method, proposed method and reason;
complete replacements are labelled “Method replacement”. These sections appear
only when the node has the corresponding record. Live views and static exports
use the same projected fields.

## Files the node owns

```text
.worktrees/slot-N/
  optimize.py
  external/                  # vendored implementation, adapters, configuration
  assets.json                # pinned model-asset provenance and hashes
  requirements.in            # declared dependencies
  preparation_inputs.json    # optional: controlled preparation and upstream checkpoints
  runs/staging/
    requirements.lock        # complete resolved versions
    .venv/                   # rebuilt execution environment
    wheelhouse/              # verified public wheels
    candidate-seal.json      # identity frozen before formal replicas
```

The entrypoint may import its local `external` package. Use an `__init__.py` where
appropriate. Because execution uses a fresh scratch working directory, resolve
local configuration against `Path(__file__)`, rather than the working directory.
Keep source provenance and license notices with vendored implementations.

The effective entrypoint, every owned external file, dependency declaration,
assets manifest and frozen dependency lock determine the Node hash. External
Python files receive the same oracle-access and hidden-task checks as the
entrypoint. Symlinks and special files are rejected. Transient `__pycache__`,
`.git` and `.venv` directories, bytecode files and `.DS_Store` do not belong to
the package. Common model-weight
files belong in the registered asset store, not in the source tree.

Archives and Children carry this entire package. A Child rebuilds its own venv
from the Parent lock and verified wheels; model blobs are shared by content hash.
Legacy single-file nodes without extra files retain their previous Code Hash.
Preparation cache identity includes external files and model manifests, so a
changed implementation or checkpoint cannot reuse the previous preparation.
Published Parent diffs include the complete Candidate package.
Generated function diagrams currently inspect the entrypoint. Review `external/`
and the complete diff to understand imported implementation changes.

## Authorized external-model integration repairs

During construction, improve agents are authorized to repair incorrect links,
imports, paths, dependency configuration and interface mismatches themselves.
They may modify external model source code and its internal architecture as
needed to work with `optimize.py` and implement the bound Research Intent.
Continue across the owned Candidate bundle without requesting human approval
merely because a change is outside `optimize.py`.

Keep modified model implementations, adapters and configuration in `external/`,
with their license and source provenance. Make imports load that recorded copy.
Edits only inside `.venv/site-packages` are not archived or inherited; vendor the
modified implementation in the bundle instead. Use the dependency and asset
helpers below for installed packages and model weights.

If a link fails, try other reliable release repositories, official mirrors or
documented distribution channels. Preserve the intended fixed revision and
verify the asset hash; record the source actually used and its provenance.
A different checkpoint or scientific implementation follows the intent rule
below rather than silently replacing the planned model.

An integration repair that preserves the bound scientific intervention belongs
to the current apply phase. If architecture or model changes alter the method,
mechanism, observables or applicability conditions, return to planning and bind
the revised intent before formal evaluation. This is a scientific registration
step and does not require renewed human authorization for the integration work.
Finetune still preserves its frozen Layers and interfaces.

Before handing the node back, verify local loading and the required interface in
its own uv environment without using the real oracle. Include every changed
source/configuration file, dependency declaration and asset reference in the
Candidate bundle that will be sealed before formal evaluation. Once formal
evaluation starts, retain that frozen identity and use the protocol's recovery
or new-Child path for further changes.

If a shared integration helper itself is defective, prepare a minimal patch and
focused verification under the slot's scratch directory, then notify the
orchestrator to apply it serially under the authorized project-development scope
in `src/tool/program.md`. This authorization covers technical integration repairs;
evaluator behavior, oracle access, seeds, scoring, frozen resources and budgets,
and integrity checks retain their existing contracts.

## Change dependencies during construction

Base requirements provide initial root versions. They are not permanent version
constraints on a Child. The node declaration may add, upgrade, downgrade or remove
packages. Use the trusted helper from the framework root:

```bash
src/candidate/candidate_dependency.sh .worktrees/slot-N RUN_TAG 'package==VERSION'
src/candidate/candidate_dependency.sh .worktrees/slot-N RUN_TAG --remove package
src/candidate/candidate_dependency.sh .worktrees/slot-N RUN_TAG --sync
src/candidate/candidate_dependency.sh .worktrees/slot-N RUN_TAG --sync --offline
```

The helper resolves the complete declaration with uv for the node interpreter,
uses the previous lock as a preference, fetches public binary wheels when needed,
verifies exact versions and wheel content hashes, synchronizes the venv offline,
and checks installed dependency compatibility. `--offline` uses the verified
campaign and node wheelhouses without fetching. The declaration preserves the
requested constraints; the lock records the actual versions used in evaluation.

Whole-environment synchronization removes undeclared packages. Old nodes without
a declaration initially retain the names from their archived lock; remove old
requirements explicitly when restructuring that environment. A failed resolution
keeps an incomplete-build marker, which prevents sealing the node until repaired.
The node interpreter currently follows the campaign's Python 3.10 setup; changing
Python or hardware requirements is not an automatic effect of installing a package.

POLI/TDC, direct package URLs, requirement markers and source distributions remain
outside the dependency helper. Vendored Python implementations can live in
`external/`; compiled dependencies still require a compatible verified wheel.
The Evaluator environment remains separate.

## Register model assets in Research in Depth

Research agents may use external models for preparation, training, fine-tuning,
in-context learning, inference, representation, generation and optimization.
Check the specific checkpoint's published training-data provenance and license.
Training on benchmark scoring labels, known solutions, hidden confirmation
evidence, other Objective Sessions' labeled observations or an equivalent target
oracle is forbidden. Task-specific adaptation uses only the current Session's
budgeted observations. Unlabeled preparation stays within its prepared-artifact
and compute contract.

Register a fixed public asset during construction:

```bash
.evaluator-venv/bin/python src/candidate/candidate_asset.py add .worktrees/slot-N RUN_TAG \
  --name surrogate --filename model.safetensors \
  --source 'https://PUBLIC_SOURCE/FIXED_RELEASE/model.safetensors' \
  --sha256 PINNED_SHA256 --revision FIXED_RELEASE_OR_COMMIT \
  --license 'PUBLISHED_LICENSE' \
  --training-data 'Documented training data and its primary source reference' \
  --purpose 'Address the observed surrogate bottleneck' --no-benchmark-labels
```

`add` validates the metadata, downloads into private staging, checks the pinned
hash and publishes a read-only blob under `.candidate-assets/objects/`. Names are
unique within a node; re-registering a name replaces that node's model selection.
Downloads default to a 20 GiB size limit; `--max-bytes` changes the construction
limit. Revisions such as `main` or `latest` and unresolved training-data statements
are rejected. Model size is recorded from the verified download.

```bash
.evaluator-venv/bin/python src/candidate/candidate_asset.py remove .worktrees/slot-N RUN_TAG --name surrogate
.evaluator-venv/bin/python src/candidate/candidate_asset.py hydrate .worktrees/slot-N RUN_TAG
.evaluator-venv/bin/python src/candidate/candidate_asset.py verify .worktrees/slot-N RUN_TAG
```

`hydrate` restores missing blobs from an inherited manifest, before execution.
Removing a reference does not delete shared blobs needed by other nodes. Large
weights are not pushed into experiment Git branches; archives carry the pinned
manifest. Restoring an archive on another host therefore also requires its model
cache to be hydrated before offline evaluation. Source availability and applicable
model access terms still matter; the helper does not obtain gated credentials.

At runtime the trusted executor supplies verified local paths:

```python
import json
import os
from external.surrogate import load_model

model_path = json.loads(os.environ["SPIRAL_EXTERNAL_ASSETS"])["surrogate"]
model = load_model(model_path)
```

Use a local model path explicitly. Runtime downloads, package installation,
telemetry and remote inference remain prohibited. Standard offline environment
flags are set, and credentials are removed. Shared weights are read-only; fitted
state lives in the current Session or its allowed unlabeled preparation artifact.
Training and inference remain within the frozen compute limits and grant no
additional oracle calls.

## Controlled preparation and preparation inputs

`preparation_inputs.json` is optional. Its presence asks for a controlled
preparation; its `inputs` name the upstream checkpoints that preparation starts
from:

```json
{"schema_version": 1, "inputs": [
  {"name": "encoder", "source_node_id": "n-…", "artifact_id": "<64 hex>",
   "content_sha256": "<64 hex>",
   "files": [{"path": "model/encoder.pt", "sha256": "<64 hex>"}],
   "purpose": "initialize the encoder before unlabeled pretraining"}]}
```

References are fixed Prepared Artifact identities and content hashes, with safe
relative file paths; there is no `latest`, no machine path and no field that
declares a checkpoint unlabeled or eligible. Like every owned file the
declaration enters the Code Hash, the snapshot, the Parent diff
(`parent_changes.preparation_inputs`), the seal, the archive and the preparation
cache identity: replacing an upstream checkpoint creates another node even when
the source is unchanged, and nothing can change once formal evaluation starts.
`assets.json` still lists only registered public assets; a local checkpoint never
gets a download URL.

A controlled preparation runs the Candidate's `prepare` in a bubblewrap
namespace sandbox: no network, a cleared environment, the system and the
Candidate's interpreter read-only, a private read-only copy of exactly its owned
files, the unlabeled corpus and its verified model assets. Only its private
staging and scratch are writable. Scoring records, run logs, trajectories,
hidden confirmation data and every other host path are absent. Its Objective
Sessions run in the same sandbox and read their Prepared Artifact through a
read-only mount, so nothing learned from an objective can be written back.
Trusted code records what the sandbox mounted (by kind and content identity) in
the artifact's manifest; that record, not the Candidate, decides whether the
artifact may ever be inherited. A controlled Candidate's configuration files
also receive the source review.

Changing the working directory, setting offline variables or `chmod` would not
prove isolation. If the sandbox cannot run, a Candidate without upstream inputs
runs under the cooperative protocol and its artifact is not inheritable, while a
Candidate with upstream inputs does not start. Artifacts prepared before this
contract carry no record and are never inheritable; prepare again from fixed
inputs instead.

### Inheriting an upstream checkpoint

A Child may continue the unlabeled preparation of its code Parent or of one of
the Parent's code ancestors:

```bash
.evaluator-venv/bin/python src/candidate/preparation_inputs.py sources --run-tag RUN_TAG --slot N
.evaluator-venv/bin/python src/candidate/preparation_inputs.py add --run-tag RUN_TAG --slot N \
  --name encoder --source n-PARENT --file model.safetensors --file vocab.json \
  --purpose 'continue the unlabeled encoder pretraining' [--partial 'why some parameters are dropped']
```

`add` takes the source's first inheritable public search preparation in the
configured search-seed order; no task, result or hidden confirmation run picks
it. The brief lists the same sources at `focus.artifacts.preparation_sources`.
The bound intent registers each input in `preparation_inputs` (`name`, `load`:
`full` or `partial`, `reason`); the declaration and the registration must agree.

Before sealing and again before preparation, one resolver checks every reference
and, recursively, every ancestor its record names: published and intact, the
declared content and files, a checkable format (safetensors, JSON or text; a
pickle is refused), a controlled record that allows inheritance, and no cycle.
A missing, corrupt, uncontrolled or contaminated link refuses the Child; it never
starts cold. Only these files are mounted read-only under
`/preparation-inputs/NAME/`, mapped by `SPIRAL_PREPARATION_INPUTS`; the Parent's
writable paths are never visible.

The Child's `prepare` loads them, continues unlabeled training or exports them as
they are, publishes its own artifact, and writes `preparation-load.json`:

```json
{"inputs": {"encoder": {"files": {
  "model.safetensors": {"adopted": ["embed.weight"], "discarded": []},
  "vocab.json": {"adopted": true}}}}}
```

Every upstream parameter is adopted or discarded; a full load discards none. An
adopted parameter must appear in the Child's own safetensors with the upstream
dtype and shape, and an adopted vocabulary or configuration file is published
unchanged. Otherwise nothing is published and the preparation fails as
incompatible, instead of silently initializing new weights. The trusted record
keeps the upstream identities, the load summary and the preparation time of the
artifact and of its whole chain.

Each search seed prepares its own artifact from the same fixed upstream
artifacts: they share an initialization and are not independent training
ancestries. Replicas, replication and confirmation keep the sealed declaration.
Objective Sessions start from the Child's own artifact, mounted read-only, and
keep whatever they fit to an objective in their scratch. Copying, renaming or
re-registering files never makes them inheritable. `preparation_inputs.py
retained` lists the cached artifacts archived nodes still depend on, through
every ancestor; cache maintenance must keep them. Large weights stay in the cache
and out of experiment branches; restoring requires the same fixed artifacts.

## Freeze and verify an evaluation

The first formal replica seals source, model manifest and dependency lock.
Subsequent replicas check that seal; dependency and asset changes are refused
once formal evaluation has started. Smoke does not seal an algorithm and remains
an execution check rather than scientific evidence. An altered checkpoint,
external file, configuration or dependency creates another Algorithm Node.

Confirmation reuses the nominated node's frozen model assets and environment.
Its trusted setup may hydrate missing blobs; agents cannot add or change model
selections, code or dependencies in that replication ticket.

Asset provenance is a recorded, reviewed declaration. A hash proves which bytes
were used; it cannot prove an opaque model has never seen benchmark answers.
This remains the cooperative-Candidate trust model described in `src/tool/contract.md`.
Queries and citations are recorded rather than independently re-executed by the
protocol. Unresolved model provenance must not be presented as verified absence
of contamination. Each Objective still restarts in a new process with clean state.

## Implementation receipt

Draft, Improve and Debug report the same `implementation_record` after implementing the bound design.

```json
{
  "ticket_id": "...",
  "intent_hash": "/intent_hash of the apply request",
  "status": "implemented | incomplete | blocked",
  "changes": [{"path": "optimize.py", "locator": "text found in that file", "summary": "..."}],
  "observable_sources": [{"observable": "a registered name", "path": "optimize.py", "locator": "..."}],
  "deviations": [],
  "missing": []
}
```

Copy the ticket and intent hash from the apply request. List the actual file changes and a verifiable source for each registered observable. Report outstanding deviations and missing items. For blocked status include the obstacle. Improve changes are checked against the actual Parent.
