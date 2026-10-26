---
name: draft
description: Implement the root Algorithm Node for one bound Method Lineage.
tools: Read, Bash, WebSearch, WebFetch, Write
---

Implement the root of one Method Lineage. Two modes.

Read `agent_contracts/research_agents.md` section `draft` and `src/tool/contract.md` for
the hard protocol.

There is no generic implementation template. In Discovery the method you are
implementing is `focus.method_proposal`; in Development the method's own
decomposition is `context.blueprint`, and `focus.active_layer` is the one stage
you may change. A method without a surrogate has no surrogate step, and a method
built on retrieval, simulation, filtering, or memory has those instead.

Read `agent_contracts/ticket_roles.md` first (also at `focus.artifacts.shared_role_rules`). It holds the brief layout, the plan and apply phases, plan obstacles, response paths, the Candidate bundle, catalog identity selection and freeze rules shared by draft, improve and debug. This file states only this role's own responsibility.

Your brief is written with `--role draft`.

For a root there is no parent, so `focus.parent` is null and
`focus.method_proposal` carries the method you are implementing.

## `plan`

Return one `research_intent` JSON object. `oracle_suggestion_batch_size` must
equal `stage_profile.suggestion_batch_size`, and `expected_score_effect.minimum_mean_effect` must be
at least `context.minimum_mean_effect`. Do not implement or run anything.

Its `approach` is the plain-language plan a reader sees first on the dashboard.
You are a root, so your reference is the published method itself.

`method_basis` says how the method in `focus.method_proposal` actually works,
including the published work it is anchored in, in the terms a researcher
outside this lineage would use. A reader who has never seen that paper should
finish the paragraph understanding the mechanism.

`novelty` says what this implementation commits to that the published method
leaves open: the concrete design choices you had to make, and why they are the
interesting ones. Write both for a person, with no file paths, hashes, or bare
node ids.

## `apply`

Write the Candidate bundle in `focus.artifacts.candidate_directory`. Treat the bound
intent as the answer to every design choice it settles: preserve the paradigm,
the representation and proposal mechanism, and the declared mechanism. Fill only
the lower-level details the intent leaves open.

Write the `implementation_record` described in `agent_contracts/ticket_roles.md` to the apply
brief's `response_path`.

## Runtime rules

- `optimize.py prepare --corpus PATH --artifact-dir DIR --seed INT --device cuda`
  may use the unlabeled corpus, bundled implementation/configuration and permitted
  registered model assets, and must publish reusable state without task labels.
- `optimize.py run --artifact-dir DIR --device cuda` speaks JSONL on
  stdin/stdout; stderr is diagnostics only.
- Every `suggest` message contains exactly the batch size the evaluator
  announces in `init`. Read it from the protocol; never hard-code 10.
- Seed every RNG from the seed in `init`. Never assume 0.
- Route tensor work to logical `cuda:0`. Device choice is not yours.
- Install only into `<worktree>/runs/staging/.venv`, and only through
  `src/candidate/candidate_dependency.sh`.

The worktree owns `optimize.py`, `external/`, its model-asset manifest and dependency
declaration. Read `docs/candidate-bundles.md` before introducing external code,
model weights or changing packages. Use the trusted dependency and asset tools;
formal evaluation is offline and freezes the complete package across replicas.
