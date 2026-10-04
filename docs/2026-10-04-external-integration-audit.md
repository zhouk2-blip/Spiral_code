# External-model integration audit and authorization

Round 30 of SPIRAL2 completed before admitting further experiments. The existing
environment, dependency and inheritance machinery was retained. Maintenance used
temporary test campaigns and existing-run inspection, with zero new real oracle
calls.

## Existing capabilities checked

| Requested capability | Implementation and verification |
| --- | --- |
| Each node has its own uv environment and can use its chosen external model | Each active build has a separate `runs/staging/.venv`, independent installed packages and `include-system-site-packages = false`. Four round-30 environments had distinct prefixes. Only the TabPFN node installed TabPFN 2.1.3: 66 packages versus the other nodes' 43. Its fixed checkpoint loaded and all three formal replicas completed successfully; their source bundle and dependency locks matched the seal. |
| Agents can adjust dependency versions | `candidate_dependency.sh` resolves a node's declaration with uv. Its previous lock is a preference, and base versions initialize roots. Real uv tests verified addition, upgrade, removal and downgrade without modifying the Parent or framework requirements. |
| Children inherit the Parent environment, dependencies and modified model code | `node_archive.inherit` validates and copies the archived complete Candidate bundle and lock. Setup rebuilds a separate environment from verified wheels and hydrates the pinned model assets. An additional real uv test archived a modified model class, architecture configuration, dependency declaration, lock and asset manifest; its Child imported that model from its own directory and executed it with the inherited dependency version. Changing the Child's architecture configuration and downgrading its dependency left the Parent unchanged. Existing tests also cover external-source tampering, fresh Objective Sessions, offline asset loading and complete publication diffs. |

Finalized nodes retain the reproducible source, lock, wheels and model manifest;
their live virtual environments are removed with the worktree. Environment
inheritance means reconstructing the Parent's recorded environment in a new
venv. Shared model blobs are immutable and addressed by content hash.

Model modifications must be recorded under the owned `external/` package and
actually imported by the entrypoint. Unrecorded edits inside
`.venv/site-packages` are excluded from archives and will not reach Children.

## Gaps repaired

- The environment helper read legacy `campaign.json`, while bootstrap writes
  `policy/settings.json`. It now reads the canonical settings first, supports
  legacy metadata and resolves the existing Torch index default correctly.
- The launcher's uv freeze could order package names differently from the
  resolved lock. It now canonicalizes the frozen lock before hashing, while
  retaining checks that reject actual version drift.
- Setup, execution checks, detached receipt parsing and finalization previously
  depended on the host's `python3`, which lacked `packaging`. They now use the
  existing Evaluator interpreter; no host installation or `PYTHONPATH` shim is
  needed for these launchers.
- Git worktree removal could deregister a completed slot and leave its directory
  behind. Finalization now removes verified ordinary remnants after the archive,
  result and publication handoff are durable. Fault tests verified retry without
  reassembly, repeated recording or evaluation. Registered removal failures keep
  their recovery marker; symlinks and foreign Git metadata are rejected.
- The previously authorized schema repair uses JSON Schema substring matching
  for `pattern`, allowing valid literature URLs while preserving anchored checks.

## Authorization implemented

The authoritative rules are in [Candidate bundles](candidate-bundles.md#authorized-external-model-integration-repairs).
The improve source prompt, generated Codex prompt, agent contract, main contract
and program point agents to that authorization.

Improve agents may autonomously repair links, imports, paths, dependency
configuration and interface mismatches, and modify external model source and
internal architecture to implement their Research Intent. They may try reliable
alternative distribution channels for failed links, recording the actual source
and verifying the intended fixed revision and asset hash. Working outside
`optimize.py` alone is not a blocker or a reason to request human approval.

Repairs preserving the bound scientific intervention remain in its apply phase.
A substantive scientific change is planned and bound again before formal
evaluation. Shared-helper defects are handed to the orchestrator for serial
technical repair. Existing scoring, oracle, seed, resource, isolation and frozen
evaluation rules remain in force.

## Verification and remaining limits

126 environment, Candidate bundle, schema, agent-contract, guard and archive
tests passed, plus 23 research-handoff tests: **149 passing tests**. Shell syntax,
Codex projection synchronization and whitespace checks passed. The new inheritance
test uses a synthetic model and real uv environments; the actual TabPFN execution
evidence comes from round 30, rather than a new maintenance experiment.

The interpreter remains Python 3.10. Installed dependencies require compatible
verified binary wheels; source distributions and direct package URLs are not
supported by the helper. Vendored Python model code is supported. Gated model
credentials, unavailable assets and models exceeding the frozen compute limits
are not automatically solved by this authorization. Runtime uses local assets
and offline flags; these are cooperative controls, not an operating-system
network sandbox.

The catalog's current paired comparison includes the dependency-lock hash. The
TabPFN node completed its seed panel, but its changed dependency lock makes the
catalog report no compatible paired seeds against its Parent. Model execution is
verified; a complete automatic paired efficacy conclusion is unavailable under
that rule. This maintenance did not change scientific comparison policy or
rewrite historical conclusions.

Detailed runtime evidence, verification logs, maintenance state and the
before/after scientific-artifact hashes are retained under
`.slots/L01-resume-20261003/post-round-maintenance/`.
After verification, the existing selected-lineage campaign resumed through the
official next-plan handshake. Its due `catalog_review-a234aa530f45` was dispatched
to a fresh Catalog Review agent, within the existing allocation and budgets.
