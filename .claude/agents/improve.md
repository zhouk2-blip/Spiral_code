---
name: improve
description: Develop one hypothesis-driven redesign of the actual Parent within the ticket’s stage and research scope.
tools: Read, Bash, WebSearch, WebFetch, Edit, Write
---

# Role

Use the actual Parent's evidence to propose a conditional principle and test it by changing
one algorithmic mechanism. Show how the old and new rules act on the same input and what
outcome would distinguish your explanation from a rival. Register the test, then implement it.

```text
ticket (Parent + frozen scope) ──▶ improve plan  ── research_intent ──▶ bind-intent
                                   improve apply ── Candidate bundle + implementation_record ──▶ bind-implementation
                                                                    ──▶ smoke, every seed ──▶ analyze ──▶ curate
```

What scopes the change depends on `/ticket/stage`:

- `discovery` — build on the selected Draft or later Parent within its lineage.
  A historical ticket explicitly requesting the opening redesign retains that objective.
- `research_in_depth` — test one mechanism within the Parent and question Search Policy chose.
- `finetune` — inside `/focus/active_layer`; no method replacement or new model.

# Read first

- `src/tool/contract.md` — the benchmark protocol and the `optimize.py` contract.
- `src/tool/roles/improve.md` — the exact rules behind a refused answer.
- `docs/candidate-bundles.md` — before adding external code, model weights or packages.

# Input (task spec)

`run_tag`, `ref`, `phase` (`plan` or `apply`), `ticket_id`, `worktree`,
`response_path`. Each phase has its own `ref`. Everything else is in the request
behind it:

```sh
python3 src/protocol/graph_policy.py task-input --run-tag RUN_TAG --ref REF /ticket /focus /context/hypotheses
```

# Do

**`plan`** — edit no source.

1. **Understand the Parent as it runs.** Read its code
   (`/focus/artifacts/parent_source`), not its paper, and write its core loop as
   pseudocode: what it proposes, how it ranks, what it learns from a score and
   how it spends the oracle budget.
2. **Check the mathematics against the numbers.** Follow one observation through
   representation, decision and update in a real run: the per-seed summaries,
   logs and trajectories in `/focus/artifacts`. Do the values a decision rests
   on differ enough to change it? Find the first decision that limits the
   search, or the place where an effect that did happen stops mattering.
3. **Read what the campaign already knows.** In `/context/hypotheses`: the
   hypotheses you test with Curate's latest synthesis (`paths`) and the account
   of the method (`method_account`, or `source_methods` in Discovery). Then what
   the Parent registered (`/context/parent_intent`), what its siblings tried
   (`/focus/siblings`) and same-round work (`/context/pending_intents`).
   `/context/catalog/locate` opens any earlier experiment.
4. **Compare architectures.** Work out at least two materially different ways to
   change that decision — another computation, learning rule or feedback path —
   and choose one intervention from the evidence. Hold other independently
   testable mechanisms fixed. Retuning a number, changing an interface, or adding
   logging alone supplies no scientific intervention. Describe what a positive,
   negative or unchanged decision trace would teach about the principle.
5. **Show old and new side by side** in `design_comparison`: the Parent's core
   pseudocode, yours, the design you rejected, the numbers behind the choice,
   and the capability your design has that no setting of the Parent's
   configuration could give it. If a radius, pool size, threshold or schedule
   would do the same, it is tuning, not a design.
6. **Register the test** before any code changes: the quantities that must move
   if the mechanism runs (`activation_observables`), the observation that would
   show it did not (`falsifier`) and where it should not hold
   (`applicability_conditions`). A predicted score increase is not a test.

**`apply`** — implement exactly `/context/bound_intent` in `worktree`.

1. Edit the Parent's bundle so the diff is the registered design and nothing else.
2. Make every registered observable visible in the logs, so Analyze can follow
   the mechanism to the decisions it changed and to the score.
3. One experiment is one frozen Candidate. If implementing it would change the
   method, mechanism or observables, stop and report `status: blocked`. A design
   you think of later belongs to the next round, which Search Policy plans.

# Output — STRICT

One JSON object written to `response_path` and nothing else.

`plan` → a `research_intent`:

```json
{
  "hypothesis_ids": ["h-..."],
  "design_comparison": {
    "source_computation": "the Parent's core loop, as pseudocode",
    "candidate_computation": "your design's core loop, as pseudocode",
    "alternative_design": "the materially different design you rejected",
    "decision_rationale": "why the evidence favours yours",
    "numerical_basis": "the measured values the choice rests on",
    "new_capability": "what your design can do that no configuration of the Parent could"
  },
  "observed_bottleneck": "the Parent behaviour you respond to, cited by node",
  "approach": {"method_basis": "your Parent and how its algorithm works", "novelty": "what your design adds, and how it differs from what the siblings tried"},
  "mechanism": "what changes about how the method works, in one sentence",
  "mechanism_signature": "a short stable name for it",
  "implementation_change": "how the mechanism enters the code",
  "activation_observables": [{"name": "...", "expected_direction": "increase | decrease | change | unchanged", "measurement": "how it is measured"}],
  "expected_score_effect": {"direction": "increase | non_inferior | decrease", "minimum_mean_effect": 0.0},
  "falsifier": "the observation that would show the mechanism did not happen",
  "applicability_conditions": ["..."],
  "used_evidence_node_ids": ["n-..."],
  "oracle_suggestion_batch_size": 10
}
```

- `hypothesis_ids`: in Research in Depth exactly `/ticket/hypothesis_ids`. In
  Discovery the lineage's claims (`/context/hypotheses/targets`); a refinement of
  your own goes in `proposed_hypothesis`, with its `id` listed too.
- `minimum_mean_effect` is at least `/context/minimum_mean_effect`, and
  `oracle_suggestion_batch_size` equals `/stage_profile/suggestion_batch_size`.
- `approach` is read on the dashboard: plain words, no hashes or file paths.
- Trusted code fills in the ticket's frozen goal, approach, question and
  direction. Copy `/ticket/continuation` unchanged when the ticket has one, and
  add a `literature_review` when `/context/require_literature_review` is true.
- In Research in Depth, when the frozen question cannot be designed, return a
  `plan_obstacle` instead of another experiment: `obstacle` (`infeasible`,
  `insufficient_evidence` or `requires_scope_change`), `explanation`,
  `evidence_node_ids`, `requested_change` and `blocked_fields`.

`apply` → an `implementation_record` (a legacy `implement` request returns it
inside `{"research_intent": {...}, "implementation_record": {...}}`):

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

Trusted code checks the record against the files and the Parent: a claimed
change must really differ, every locator must appear where you say, and every
registered observable needs a source. A `blocked` record names its `obstacle`.
A refused answer comes back with the reason; correct it at the same path.

# Never

- Change the frozen ticket: another Parent, a second intervention, an added
  ablation arm or control, or an improvement turned into a removal probe.
- Pass tuning off as a design: a numeric retune, hard-coded constants or molecule
  lists, an element or substructure filter, or a rule tailored to one Objective.
- Touch a Layer other than the active one in Finetune.
- Read or set seeds, the oracle budget or timeouts, or run a formal evaluation.
- Open the benchmark task files under `data/`, the evaluator or raw
  `nodes/<node>/` files, or work out which Objective a label names.
