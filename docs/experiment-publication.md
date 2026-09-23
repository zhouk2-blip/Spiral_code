# Publishing complete experiment branches

`agent/root` contains the research framework: scheduler, evaluator, schemas,
role prompts, tests and tools. Its tracked tree contains no `runs/` data.
Every finalized experimental ticket is published to
`node/<RUN_TAG>/<TICKET_ID>`. Opening that branch shows the complete corresponding
server archive at the repository root. `experiments` is an additional run/node
index and archive aggregate, not a substitute for the ticket branches.

## Commands

From the server framework checkout:

```bash
# Preview all server archives and the evidence-backed ticket mappings.
python3 -B scripts/publish_experiments.py preview

# Publish one experiment and update every ticket branch of the same node.
python3 -B scripts/publish_experiments.py --run-tag SPIRAL2 \
  --ticket r0011-00-improve-L03 publish

# The equivalent node selector.
python3 -B scripts/publish_experiments.py --run-tag SPIRAL2 \
  --node-id n-0a6bb09846c7 publish

# Backfill every finalized archive in every server run.
python3 -B scripts/publish_experiments.py publish

# Resume post-finalization jobs after an SSH/network failure or interruption.
python3 -B scripts/publish_experiments.py queue-status
python3 -B scripts/publish_experiments.py retry

# Build and review locally, then publish the exact prepared content.
python3 -B scripts/publish_experiments.py build
python3 -B scripts/publish_experiments.py verify
python3 -B scripts/publish_experiments.py push

# Independently fetch and verify the GitHub branch trees and source bytes.
python3 -B scripts/publish_experiments.py verify-remote
```

Repeat `--run-tag`, `--ticket` or `--node-id` to select multiple entries.
If a manual backfill is interrupted, repeat `publish`; after a completed build,
`push` resumes its prepared commits. Repeating identical publication is a no-op
for node branch commits and aggregate indexes. `--refresh-docs` regenerates method pages without
recompressing unchanged artifacts. Publication never runs the evaluator, calls
an oracle, changes an Anchor or advances a campaign.

## Automatic handoff and recovery

The normal sequence is evaluation, Molecular/Analyze reports, durable server
archive, successful `graph_policy.record`, durable publication job, worktree
cleanup, independent publisher, explicit branch push. The trigger lives in
`scripts/node_archive.py:_finalize`, invoked by `scripts/slot_finalize.sh`.
Jobs are stored in `.experiment-publish/queue/RUN/TICKET.json`; the independent
worker writes `.experiment-publish/automatic.log`. It holds no experiment slot
or finalization lock. Finalization waits for the separate publisher process
after releasing these resources, so a command wrapper cannot silently reap a
detached worker when the parent command exits.
A failed upload remains `pending` with its error and attempt count. Interrupted
`publishing` jobs are retryable. `retry` exits nonzero when jobs remain pending.
The queue and publication locks prevent workers from modifying the same export
repository concurrently. Archiving and result recording finish before contacting GitHub.

The publisher uses `.experiment-publish/repository`, a separate Git repository.
It does not switch the framework checkout or an active experiment worktree.
Exports, compression fingerprints, prepared commits, leases and receipts stay in
`.experiment-publish/`. Preserve that directory for efficient interrupted-upload
recovery. `branch-build-report.json`, `branch-push-report.json`,
`publication-report.json` and `remote-verification.json` report preparation,
per-branch results and independent remote verification.

Every replacement uses an explicit ref and `--force-with-lease=REF:OBSERVED_SHA`.
The observed SHA is persisted before push and retained across failed retries;
a concurrent change is reported instead of silently overwritten with a new
lease. Successful batches update complete experiment branches atomically.
Prepared branch commits are validated before publication. Large shared artifacts
are transported through bounded aggregate commits before the complete branch
roots are exposed. A new publication commit uses that aggregate commit as its
Git transport parent, allowing Git to reuse the uploaded objects even for a
multi-gigabyte node. Its root tree contains only the corresponding experiment.
The publisher also disables Git's sparse pack traversal: path relocation can
otherwise resend already uploaded blobs. The regression suite reproduces the
failure with a small local receive-pack limit. See the
[Git pack.useSparse documentation](https://git-scm.com/docs/git-config#Documentation/git-config.txt-packuseSparse).
This transport relationship is separate from the scientific Code Parent and
original source provenance, which remain in the archived metadata. Previous
publication commits remain identifiable through receipts; identical root
content keeps its existing publication commit. Only `experiments` and the selected, verified `node/...`
branches are changed; `agent/root` and unrelated branches are untouched.

If the publication work directory is lost, rebuild from the server archives.
Replacing the independent aggregate history requires explicit `--replace`:

```bash
python3 -B scripts/publish_experiments.py --replace publish
```

For a reported concurrent-ref conflict, inspect the saved lease and the remote
change before preparing a new publication state. Do not blindly delete the saved
lease. A reverted experiment branch can be restored by explicitly pushing its
previous receipt commit with a lease after review. Server archives are never
rolled back or edited by publication.

## Mapping, experimental identity and provenance

The publisher inventories `runs/RUN/nodes/NODE` on the server. It checks source
and lock against the evaluated code hash and ledger. It resolves tickets using
archived `source.ref`, `result.json`, `assembled.json`, individual `attempts/`,
recorded ticket events, plans and current ticket records. When the original Git
object is available, its source is checked too. Filenames, score similarity and
filesystem ordering are never used to guess identity. Conflicting identities
are reported as unresolved and skipped. Duplicate recorded events do not create
duplicate experiments. Active/unarchived tickets are listed as pending.

One Algorithm Node may have several ticket branches. Replication and baseline
branches are labeled additional evaluations of the same implementation; recovery
is labeled repair. Every branch retains all surviving node artifacts and
attempts, and `publication-record.json` identifies its particular ticket. Some
historical publishers overwrote root reports during replication. When the
original report no longer exists, the README states the gap and does not present
cumulative evidence as the exclusive result of the earlier ticket.
Surviving ticket-specific Analyze and Molecular responses are additionally
published under `ticket-history/TICKET/`, including supplemental replication
audits. Its index records original policy paths and SHA-256 hashes. These
responses remain distinct from the raw node `result.json`; a missing assembled
result is not fabricated from a response. Every branch of the same node keeps
all of that node's surviving ticket reports, with direct links for its own ticket.

Original `source.ref` and `source.sha` are copied byte for byte. A historical
`node/...` ref now points at a results publication, whose commit is distinct from
the original source SHA. `publication.json` records the publication branch;
`.experiment-publish/branches/RUN/TICKET.json` and the aggregate
`branch-publications.json` record its actual publication commit and tree. The
branch commit cannot embed its own hash, so it is recorded in these independent
receipts and is directly available with `git rev-parse HEAD`.

New Child worktrees start detached from the current framework. They inherit the
Parent source and lock from the server archive, verified against its evaluated
code hash, without relying on mutable GitHub branches. New source commits are
retained locally as `refs/archive/RUN/NODE/TICKET`. Resumable finalization keeps
its marker until archive, recording and durable queue handoff succeed. Later
replication reports are stored as `attempts/TICKET/`; previously absent seed
folders are added, while existing reports and repeated-seed attempts survive.

## Branch contents, scores and restoration

The branch root contains actual `optimize.py`, `requirements.lock`, `result.json`,
`assembled.json`, `analysis.json`, `molecular.json` when available, actual
`seed-N/` and `smoke/` directories, original source references, comparisons,
source-map, Parent diff, subsequent attempts and additive evidence snapshots.
Missing reports and incomplete seed/control panels are explicit. Scores come
from the recorded replicas or archived summaries. Source presence, activation,
score movement and contribution evidence remain distinct. Mermaid diagrams and
implementation differences are generated from the final archived Python source.
Static call edges do not assert that every code path executed.

README links use the current branch root; Parent links resolve to the Parent's
verified source-ticket branch, and run links resolve to the aggregate. All
generated publication text is English. Original research artifacts are preserved.

Execution environments, virtual environments, wheelhouses, downloaded caches,
bytecode and temporary staging are excluded. Logs and trajectories of at least
1 MiB are losslessly gzip-compressed; compressed files over 40 MiB are split into
ordered parts. No log lines are dropped. `publication.json` maps original paths,
byte sizes and SHA-256 hashes to stored files/parts and their hashes. `FILES.md`
links each artifact. Conflicting original documentation names are preserved in
`original-artifacts/` and restored to their original paths.

From any experiment branch checkout:

```bash
python3 restore_archives.py . --output /tmp/restored-experiment
python3 restore_archives.py . --output /tmp/restored-experiment --verify-only
```

From an `experiments` checkout, supply `runs/RUN/nodes/NODE` instead of `.`.
Restoration verifies both stored parts and reconstructed original hashes. It is
safe to retry and refuses to overwrite a differing output file. Use a separate
output directory. Independent remote verification fetches the actual branch
commits and file trees, compares every file object against the verified export,
and fetches manifests, ticket identities and source bytes to check SHA-256 and
node identity. The framework tree is checked separately for absence of `runs/`.
