# Rules shared by draft, improve and debug

The draft, improve and debug prompts list this file under **Read first**, after
`src/tool/shared_rules.md`. It holds what the three roles that write code share:
the phases of a ticket, the implementation record, and the Candidate package.
What a brief contains and Objective anonymity are in `src/tool/shared_rules.md`.

## The phases of a ticket

Your brief names one `phase`. Each phase is one request and one answer.

| `phase` | You return | Bound by | Then |
| --- | --- | --- | --- |
| `plan` | a `research_intent` (or a `plan_obstacle`); no source edits | `graph_policy.py bind-intent` | a fresh `apply` brief |
| `apply` | the edited Candidate bundle and an `implementation_record` | `graph_policy.py bind-implementation` | smoke, then every seed, then Analyze |
| `implement` | both at once, for a `single_phase` ticket | `graph_policy.py bind-implement` | smoke, then every seed, then Analyze |

## The Research Intent

The intent is a **causal claim**, not a score target: this change implements this
mechanism, that mechanism moves this observable, and that may move the score.
"Increase score" alone is refused.

```json
{
  "observed_bottleneck": "the behaviour in the Parent's evidence you respond to, cited by node",
  "approach": {
    "method_basis": "what this node builds on and how that algorithm works",
    "novelty": "the one mechanism added and what distinguishes it"
  },
  "mechanism": "the one thing that changes about how the method works",
  "mechanism_signature": "a short stable name for that mechanism",
  "implementation_change": "how the mechanism enters the code",
  "activation_observables": [
    {"name": "...", "expected_direction": "increase | decrease | change | unchanged", "measurement": "how it is measured"}
  ],
  "expected_score_effect": {"direction": "increase | non_inferior | decrease", "minimum_mean_effect": 0.0},
  "falsifier": "the observation that would show the mechanism did not happen",
  "applicability_conditions": ["where this result should and should not transfer"],
  "used_evidence_node_ids": ["nodes from context.evidence_view.nodes"],
  "oracle_suggestion_batch_size": 10
}
```

- `approach` is what a human reads first on the dashboard. Write both fields for
  a person: no hashes, no file paths, no line numbers, no bare node ids where a
  phrase would do. `mechanism` and `implementation_change` stay precise.
- `activation_observables` are the intermediate quantities that must move if the
  mechanism actually ran. Analyze measures every one of them.
- `expected_score_effect.minimum_mean_effect` is at least
  `context.minimum_mean_effect`. It comes from frozen stage policy after noise
  calibration; you do not invent it.
- `oracle_suggestion_batch_size` equals `stage_profile.suggestion_batch_size`.
- A ticket that carries `goal_id`, `approach_id`, `question`, `mechanism_ids`,
  `source_node_ids`, `conditions`, `rationale`, `catalog_version`,
  `intervention_direction`, `continuation` or `combination` has frozen them:
  preserve them in the intent unchanged. `direction` is one of add, modify,
  remove, validate or combination. Signatures remain legacy aliases, not identity.
- `parallel_rationale` explains deliberate overlap with an intent in
  `context.pending_intents`.
- In a campaign joined to a knowledge tree, `knowledge_basis` names what the
  change builds on (see `src/tool/shared_rules.md`).

## Plan, then apply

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

## Implement: plan and apply in one request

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

## Candidate package and dependencies

The worktree owns `optimize.py`, `external/`, its model-asset manifest and
dependency declaration. Read `docs/candidate-bundles.md` before introducing
external code, model weights or changing packages. Use the trusted dependency and
asset tools; formal evaluation is offline and freezes the complete package across
replicas. Models and dependencies introduced relative to the code Parent are
registered in the intent's `new_assets` and `new_dependencies`; the same check
runs at binding and before the Candidate is sealed.

## Candidate runtime rules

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
- The JSONL protocol, offline runtime, task agnosticism, candidate-side
  canonicalization and duplicate rejection, and bounded valid fallbacks all stay
  intact through every change.
- Seeds, oracle budget and timeouts arrive in `stage_profile`. Never read or set
  them yourself.

## Preparation inputs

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

## Mechanism identity in plan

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

## Freeze rules

A bound intent may be revised only before formal evaluation; each revision is
journaled and the earlier one is kept. The Candidate seal before the first formal
replica freezes the intent, the bundle and its dependency lock. Re-sending an
already accepted response binds nothing new.
