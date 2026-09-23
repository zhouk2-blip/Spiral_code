# Experiment publication acceptance report

Verified on 2026-09-22 against the server archives and the GitHub remote.

## Published content

| Run | Archived Algorithm Nodes | Complete ticket branches | Failed uploads | Unarchived tickets skipped |
| --- | ---: | ---: | ---: | ---: |
| SPIRAL | 54 | 70 | 0 | 1 |
| SPIRAL2 | 118 | 128 | 0 | 0 |
| Total | 172 | 198 | 0 | 1 |

Every completed archive has a verified ticket mapping. A node can have several
ticket branches because replication and baseline tickets evaluate an existing
implementation. The branch README identifies that relationship and separates
ticket-specific records from cumulative node evidence. Recovery tickets retain
their recorded experimental identity.

`SPIRAL/r0008-14-improve-L08` is recorded as `running`, with no finalized node
archive. It was skipped and its existing branch was preserved. The unrelated
`fix/site-export-inline-fallback` branch was also preserved. No completed-node
mapping remains ambiguous.

- [agent/root](https://github.com/zhouk2-blip/SPIRAL_expeiment/tree/agent/root)
  contains the framework, evaluator, schemas, roles, tests and documentation;
  its file tree contains no `runs/` data.
- Each `node/RUN/TICKET` branch contains its corresponding experiment at the
  repository root: actual source, original provenance, available reports,
  seed/smoke artifacts, comparisons, source index, supplementary evaluations,
  English README, Mermaid diagram, manifest and restoration script.
- [experiments](https://github.com/zhouk2-blip/SPIRAL_expeiment/tree/experiments)
  contains the run/node archive index and links to each complete ticket branch.
  [Branch mappings](https://github.com/zhouk2-blip/SPIRAL_expeiment/blob/experiments/branch-mapping.json)
  record the identity evidence and limitations; [publication receipts](https://github.com/zhouk2-blip/SPIRAL_expeiment/blob/experiments/branch-publications.json)
  record exact publication commits and trees.

The archive manifests cover 12,802 original files, totaling 48,577,395,634 bytes
before lossless compression. Their stored representation totals 7,761,232,291
bytes, excluding generated documentation and additive evidence exports. Large
logs and trajectories use gzip and, when needed, ordered parts; `FILES.md` and
`publication.json` enumerate both the original and stored representations.
Environments, wheelhouses, download caches and temporary staging are excluded.

## Historical evidence limitations

The published population includes 17 finalized nodes marked `buggy` by the
original records: eight in SPIRAL and nine in SPIRAL2. Their failed execution is
reported as such; it is not an upload failure or a rewritten scientific verdict.

Twenty-six tickets have no separate surviving assembled result packet: 16
SPIRAL replication tickets and ten SPIRAL2 original tickets whose root reports
were replaced by historical replication. Their branches explicitly state the
scope of the surviving root result. The publisher additionally recovered 330
ticket-specific Analyze/Molecular reports and supplemental audits from the
server's policy responses into `ticket-history/`, with original paths and
SHA-256 hashes. These records do not fabricate missing assembled results.

Root `molecular.json` is absent in 65 original node archives (54 SPIRAL, 11
SPIRAL2). Missing files, failed seeds and incomplete Parent comparisons are
identified in the generated documentation. Original artifacts and their
scientific conclusions remain unchanged.

## Implementation and automatic trigger

| Files | Responsibility |
| --- | --- |
| `scripts/publish_experiments.py` | Single/batch publication, bounded artifact transport, explicit leased pushes, indexes and retryable prepared commits |
| `scripts/policy_core/publication.py` | Server inventory, artifact filtering/compression, source-derived English documentation and deterministic indexes |
| `scripts/policy_core/publication_branches.py` | Evidence-backed ticket mapping, per-ticket root trees, report recovery, README links and independent remote verification |
| `scripts/policy_core/publication_queue.py` | Durable pending jobs, worker locking, failure retention and retry |
| `scripts/node_archive.py` | Archive/record handoff, local source provenance, archive-based Child setup and resumable finalization |
| `tests/test_publication.py`, `tests/test_publication_branches.py`, `tests/test_node_archive.py` | Publication, archive and recovery regressions |
| `docs/experiment-publication.md`, `README.md`, `contract.md` | Operating instructions and framework contract |

`scripts/slot_finalize.sh` invokes `scripts/node_archive.py`. After the archive
and successful policy record exist, `_finalize` durably queues publication.
The outer finalizer releases the experiment slot and finalization lock, then
runs the publisher in its separate work directory. A network failure leaves a
pending job with the error and attempt count. Retrying only publishes stored
results; it never repeats evaluation or spends oracle budget. Original
`source.ref` and `source.sha` retain their source-provenance meaning. Child
creation reads verified source and lock files from the server archive.

## Commands

Run these from the server framework checkout:

```bash
# One experiment, including all ticket views of the same Algorithm Node.
python3 -B scripts/publish_experiments.py --run-tag SPIRAL2 \
  --ticket r0011-00-improve-L03 publish

# Backfill all finalized server archives; also resumes an interrupted backfill.
python3 -B scripts/publish_experiments.py publish

# Retry pending automatic publication jobs without rerunning experiments.
python3 -B scripts/publish_experiments.py retry

# Inspect pending jobs and independently verify GitHub contents.
python3 -B scripts/publish_experiments.py queue-status
python3 -B scripts/publish_experiments.py verify-remote
```

See the [operating guide](experiment-publication.md) for preview, build,
prepared-commit push, restoration, concurrency conflicts and recovery.

## Acceptance results

- Full regression suite: **305 tests passed** using
  `python3 -B -m unittest discover -s tests -q`.
- Tests exercise evidence-backed mappings, conflicting identities, initial
  publication, old-branch replacement, exact-lease conflicts, repeated
  publication, additional replicas, queue failure/retry, interrupted
  finalization, branch-root README links and restoration.
- A local remote with a deliberately small receive-pack limit reproduces the
  large-upload failure and verifies the bounded transport/object-reuse fix.
- An independent GitHub fetch verified **198 branch commits and complete file
  trees**, covering **172 unique nodes and 17,660 branch file instances**.
  Manifests, ticket identities and source bytes were fetched independently;
  source SHA-256 hashes match the server. Each remote tree matches its validated
  export, including the stored-file manifest hashes. No node's results were
  assigned to another node's branch.
- Both example branches below were materialized from the independent remote
  fetch. Their root-level `restore_archives.py --verify-only` checks each passed
  for **90 original files**, including decompressed original hashes.
- An actual retry found all **198 node branches unchanged**. Repeating the
  aggregate index publication retained the same commit and performed **zero
  pushes**. The full-publication regression also checks that identical inputs
  leave the aggregate commit unchanged.
- The server integrity check compared metadata for **16,055 original files**
  and SHA-256 for **1,500 critical records**, with **zero changes**. Original
  archives, scores, Anchor history and campaign snapshots were preserved.
- The pending experiment branch and unrelated fix branch retained their
  original remote commits. No formal experiment, oracle call, lineage
  selection or campaign transition was performed.

Detailed build, push, retry, source-integrity and remote-verification reports
remain under `.experiment-publish/` on the server. The public aggregate carries
the per-ticket success receipts and mapping limitations.

## Complete branch examples

1. [SPIRAL2 / r0011-00-improve-L03](https://github.com/zhouk2-blip/SPIRAL_expeiment/tree/node/SPIRAL2/r0011-00-improve-L03)
   is node `n-0a6bb09846c7`, matching its original archived `source.ref`.
2. [SPIRAL2 / r0013-03-improve-L01](https://github.com/zhouk2-blip/SPIRAL_expeiment/tree/node/SPIRAL2/r0013-03-improve-L01)
   is node `n-1faebb978a01`.

Both branches open directly on the experiment README and include source,
scores, analysis, three archived seed directories, smoke artifacts and original
source provenance. Their README links resolve from the branch root, including
the correct Parent and run index.
