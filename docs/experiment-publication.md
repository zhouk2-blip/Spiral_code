# Publishing archived experiments

`agent/root` contains the framework: scheduler, evaluator, schemas, role prompts,
tests, documentation and publication tools. Its tracked tree excludes `runs/`.
`experiments` is an independent branch containing the actual finalized archives
under `runs/<RUN_TAG>/nodes/<NODE_ID>/`, with a root index, a run index, and a
source-derived README for every node.

## Publish new archives

From the server's framework checkout, after `slot_finalize.sh` has completed:

```bash
python3 -B scripts/publish_experiments.py --run-tag SPIRAL2 preview
python3 -B scripts/publish_experiments.py --run-tag SPIRAL2 publish
```

Omit `--run-tag` to publish all server runs. Repeat it to select several runs.
The command reads archives and ledger evidence; it never evaluates a candidate,
consumes oracle budget, records a result or advances the campaign. Nonterminal
tickets and archives without matching source/lock/result identities are listed
in the index as unpublished. Execution failures are published when their archive
is finalized. Missing historical reports are marked as absent.

For a local review before pushing:

```bash
python3 -B scripts/publish_experiments.py build
python3 -B scripts/publish_experiments.py verify
python3 -B scripts/publish_experiments.py push
```

The isolated Git repository, incremental fingerprints, build report, verification
report and push checkpoints live in `.experiment-publish/`, ignored by the
framework branch. Repeating `publish` reuses unchanged exports. If SSH or a push
fails, repeat `push`; it verifies the export and resumes from the remote commit.
Completed experiments are not rerun. Pushes use a lease and bounded checkpoints,
so concurrent remote changes are rejected rather than silently overwritten.
Use `--refresh-docs build` to regenerate source-derived pages while reusing
unchanged compressed artifacts. A resumed build also commits cached exports
that were completed immediately before an interrupted Git commit.

Keep `.experiment-publish/` for fast recovery. If it is lost, rebuild all runs and
explicitly replace the independent publication history with:

```bash
python3 -B scripts/publish_experiments.py --replace publish
```

This changes only the remote `experiments` branch. Server archives remain the
source of truth. Publish the framework explicitly with
`git push origin agent/root`; old local `node/...` branches are historical
provenance and are not publication branches.

## Files and lossless restoration

Each node retains its actual code, environment lock, seed summaries, trajectories,
logs, smoke artifacts, analysis, molecular report when available, assembled
result, result, and original `source.ref` / `source.sha`. Environment directories,
wheelhouses, download caches, bytecode and temporary staging are excluded.

Logs, trajectories and text files of at least 1 MiB are gzip-compressed with
deterministic headers. Compressed files larger than 40 MiB are split into ordered
parts, keeping every Git blob below GitHub's file limit. No log lines are removed.
`publication.json` maps every original file to its published file(s), original
size and SHA-256; each stored part also has a SHA-256. `FILES.md` links all parts.
Original files whose names conflict with generated publication documentation are
stored below `original-artifacts/` and restored to their original paths.

From a checkout of `experiments`:

```bash
python3 restore_archives.py runs/SPIRAL2/nodes/n-0a6bb09846c7 \
  --output /tmp/SPIRAL2-n-0a6bb09846c7
```

Add `--verify-only` to verify stored parts and reconstructed original hashes
without writing restored files. Restoration can be retried safely; a differing
existing output file is rejected. The output directory must be separate from
the publication directory. A full clone can be large; use a shallow clone or
Git's partial clone and sparse checkout when inspecting selected nodes.

## Source inheritance and finalization

New worktrees start detached from the current `agent/root`. Parent source and
lock are copied from the finalized server archive after checking the evaluated
code hash. Thus a cleaned-up historical GitHub branch is not a prerequisite for
creating a Child, baseline or replication. `source.framework.sha` records the
framework version. New candidate commits are retained locally under
`refs/archive/<RUN_TAG>/<NODE_ID>/<TICKET_ID>`; these refs are not pushed as
experiment branches. Historical `source.ref` and `source.sha` are preserved.

Finalization writes its marker before archive publication, then exposes a
completed directory by rename. Re-entry uses the marker and durable result even
if recording succeeded and worktree cleanup was interrupted. Later replication
reports are stored under `attempts/<TICKET_ID>/`; previously absent seed
directories are also added at node level. Existing archive reports and recovered
seed attempts remain intact. The GitHub publisher is a separate step and holds
no experiment slot.

The node README statically parses the final archived source. Its Mermaid graph
shows resolvable call relationships, not a claim that every branch executed.
Function changes and code excerpts are computed against the archived Parent.
Registered expectations, original Analyze conclusions and descriptive matched
seed comparisons are separate. `evidence/` is an additive ledger snapshot and
can contain later replication information beyond the original `analysis.json`.
