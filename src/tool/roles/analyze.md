# analyze: field rules

Reference for `.claude/agents/analyze.md`. The prompt says what Analyze is for and
what it hands over; this file states, once each, the rules an `analysis_report`
is checked against.

## 1. `verdict.mechanism_result`

| Value | When |
| --- | --- |
| `confirmed` | the mechanism ran and the observables moved as predicted |
| `refuted` | the mechanism ran and the evidence contradicts it, or a scientific falsifier triggered |
| `inconclusive` | the evidence cannot decide, including a technical failure that kept the mechanism from running |

Four outcomes stay apart and never stand in for one another: a technical
failure, insufficient evidence, no score improvement, and a refuted mechanism.

- A mechanism that activated but scored materially worse is `confirmed` and
  becomes a Knowledge-only Finding, not a failure.
- A program that did not run never refutes a mechanism. A timeout is not itself a
  refutation.
- No rule mechanically replaces `mechanism_result`; justify its scope. Never
  rewrite an earlier verdict.

### Technical failure

When an import, load, path, interface or dependency error kept the mechanism from
running, return `inconclusive` and record `evidence.execution_failure`: `kind`,
`mechanism_executed: false`, `summary`, and `log_refs` from
`context.execution_logs`. Mark the unmeasured observables `unmeasurable` with
null values. A failure in only some tasks sets `mechanism_executed: true`, lists
`affected_tasks`, and keeps the other tasks' evidence.

## 2. `evidence.observables`

Measure every observable in `context.research_intent.activation_observables`, on
this node and, when present, on the Parent. Report the observed direction and the
measurement gaps for each. A root has no Parent: use the registered absolute or
qualitative criteria and mark Parent values unavailable.

Choose additional metrics according to the mechanism and the question under
investigation. For a surrogate, compare the ranking **logged before feedback**
with the realized score ranking among evaluated molecules in the same batch.
For an evolutionary search, if ancestry and operator use were logged, measure
the fraction of evaluated offspring that improved on their generating parents,
grouped by operator. Other methods may need different measurements.

Add each measured diagnostic to `evidence.observables` with a descriptive
name (prefix `exploratory: ` for a metric chosen during analysis). In
`evidence.results`, give its definition, the tasks, seeds or batches
covered, and its interpretation alongside final Top-1. Cite the supporting
artifacts in the audit. If a required trace is missing, describe the gap.
Base the registered verdict on the original prediction and falsifier; an
exploratory finding can motivate the next test.

Do not invent numeric deltas or confidence values. Trusted code derives every
score value from the Evaluation Replicas.

## 3. `evidence.implementation_receipt` and the audits

`evidence.implementation_receipt` is the forensic trail: where in the source and the logs
you can see the mechanism executing, with hashes, paths, line numbers and log
references. It is an audit record, never the text a human reads first.

- Start from `context.implementation_record`. Its verified changes and
  `observable_sources` locate each registered observable in the actual code. It
  is a checked claim, not evidence that the mechanism ran. A `missing` record is
  a legacy gap, not an implementation failure.
- **Literature adoptions.** When the intent's literature review has
  `basis: literature` or `mixed`, inspect every adoption separately: cite
  implementation and measured evidence showing whether its borrowed element
  actually operated, and explain how recorded deviations limit the inference.
- **Hypothesis evidence.** For each target, compare the registered prediction to actual decisions and outcomes. Identify the competing explanation, post-hoc interpretation and residual uncertainty.
- **Continuation.** Audit the registered change, observable and falsifier, and
  the `mechanism_change`: is the Child's mechanism actually different from what
  the Parent tested, or a substantive intervention on the obstacle it named,
  rather than a rename or a numeric retune? Does it rely only on capabilities the
  Parent code implements? Report a rename, a retune or an unimplemented
  capability as such.
- **Finetune.** Inspect the diff: Layers outside the active one must be unchanged.

Put the audit in `evidence.implementation_receipt` and its outcome in the dashboard summary.
Name the mechanisms the node retains in `interpretation.retained_mechanisms`, so complexity
stays visible.

## 4. Dashboard summary

The dashboard summary is what a person reads. It appears on the dashboard as the
node's finding, directly below the Research Intent's `approach`, which already
told the reader what this node builds on and what it does differently. Do not
restate the change; say what came of it.

| Field | What it says |
| --- | --- |
| `verdict.headline` | one line naming the outcome, readable on its own in a list |
| `evidence.results` | what the observables and the scores did |
| `interpretation.insights` | what the campaign now understands that it did not, and what is still open |

- Write it so a researcher who did not run the experiment understands the outcome
  without opening a file. No SHA-256 values, no file paths, no line numbers, no
  bare node ids where a phrase would do. Name real quantities and real
  directions; do not hide behind "the mechanism activated as predicted".
- Only `headline` is length-bound. The body fields are as long as the result
  needs: a long, clear paragraph is a good answer and a short, dense one is not.
- `insights` earns its place. A result that only confirms the obvious still has
  one: what it rules out, what it narrows, or what it now makes worth trying.
- Say what the result settles about the registered intervention and what it
  leaves open for the approach. Whether the approach ends is Search Policy's
  decision; do not extend this node's falsifier into a verdict on the whole route.

### Objective response

`context.objective_response` reports, per task, how far the objective separated
the molecules this node generated: the scores more than one distinct molecule
shares, the subset of those ties whose members differ only in which halogen sits
where, and how many distinct graphs the best fifty hold before and after
identifying the halogens. Trusted code derives it from the trajectories. Use it
where the objective's own resolution bears on a claim, and quote the figure you
relied on: a score delta over a set the objective did not separate is not
evidence about the mechanism that produced it.

### Method diagnosis

Beyond whether this node's mechanism moved its observables, say what the search
trajectories and the objective response show about the method itself. Look for
the search behaviour that limits it: sustained local refinement of a few
inherited scaffolds, scaffold collapse, late proposals that differ only by
relabelling, or a surrogate whose ranking disagrees with the realized scores.

- `best_set.distinct_skeletons` against `best_set.distinct_halogen_identified`
  separates general scaffold repetition from relabelling.
- `halogen_identified_tied_scores` says whether the objective rewarded the
  relabelling at all.
- Read the trajectories at `context.citation_trajectory_paths` when a diagnosis
  needs the molecules themselves.

Support a diagnosis with measured evidence from this node, and name the kind of
method that could remove the limitation (a different surrogate or ranking model,
proposal operator or search scheme), not a parameter value. When the evidence
does not support a diagnosis, say so plainly. It goes in
`interpretation.insights`, and in a claim's reasoning where it bears on that
layer; it is not a separate field.

## 5. `evidence.evidence_interpretation` (catalog-enabled requests)

Return all five `claims`: `execution`, `direct_behavior`, `downstream_behavior`,
`score`, `contribution`, plus `falsifier_layers`, `conditions`, `open_questions`
and the intervention `direction`.

Each claim records `status`, `prediction`, `observed`, `baseline_type`, `sources`
and `reason`.

| `status` | Meaning |
| --- | --- |
| `not_measured` | no measurement was taken |
| `undetermined` | measured, but the evidence does not decide |
| `supported` | the prediction held |
| `counterexample` | the mechanism ran and the prediction failed at this layer |
| `mixed` | held in part |
| `not_applicable` | the layer does not apply |

Rules:

- **Sources** are run-relative published paths, optionally with a fragment
  locating the passage, for example `policy/nodes/<node>.json` and
  `nodes/<node>/optimize.py`. Each is one existing file: cite
  `nodes/<node>/seed-0/trajectories/deco_hop.jsonl`, never the `trajectories`
  directory. A directory, a missing file and a path outside the run are refused.
  For derived audit files and validation before publishing, follow section 6.
- **Measurements.** Preserve numerical values, Parent values, matched seeds,
  deltas and applicable thresholds; preserve checkable qualitative criteria
  without inventing a universal threshold.
- **Falsifier.** Map the registered falsifier to `falsifier_layers`. A triggered
  falsifier refers to its registered layer. A triggered downstream-benefit
  falsifier can coexist with established execution; explain the boundary.
- **Direct behavior.** If execution occurs but the registered direct behavior
  does not, report that counterexample in `direct_behavior`.
- **Baseline.** `context.comparison.baseline_type` distinguishes a code-Parent
  comparison, a same-node replication and a same-code profile baseline. For a
  replication, `context.code_parent_comparison`, when present, separately
  compares the original code Parent. For a Discovery root, `context.paper_baseline`
  records the optional released-paper comparison. Cite its paired seed, root and
  paper scores and delta when available. A negative or missing paired delta must
  remain visible. Additional root seeds only extend the root's absolute score.
- **Incomplete Parent.** A complete Child with an incomplete Parent panel has
  incomplete contribution evidence; three Child seeds do not complete the
  comparison.
- **Removal.** A removal that improves scores supports a conditional negative
  contribution of the removed component, not beneficial activation of it.
- **Mediation.** Neither local activation nor score association proves mediation
  or transferable benefit. Unresolved attribution belongs in `contribution` and
  `open_questions`, even when the score improved.

### `contribution.target_mechanism_ids`

It names mechanism identities, not descriptions, and carries what this node's
evidence actually prices.

- Use ids from `research_intent.mechanism_ids` or, where the request inlines
  them, `context.catalog.mechanisms`.
- For a mechanism the node introduces that has no identity yet, use the node's
  `research_intent.mechanism_signature`. The catalog indexes its bound identity when the round closes.
- Anything else, including a well-formed id neither list contains, is refused
  when the report is bound.
- Mechanisms the node only retained unchanged belong in
  `contribution.composition`.
- Use the intent’s mechanism IDs or signature, and query earlier experiments on this Parent when interpreting contribution.

## 6. Audit artifacts and pre-publication checks

Create derived Search audits under
`policy/scratch/<ticket>/audit-seed-<N>-<task>.json`; record their task, frozen
Search seed and run-relative input files. Use the request's Search panel and cite
the underlying trajectory/log files alongside the audit. Existing
`seed-<N>-<task>.json` files remain valid inside `policy/scratch/` when N belongs
to that panel; preserve already cited files and their hashes.

Before atomically publishing a response, validate its exact frozen context with
`agents.validate(..., sources_root=<run directory>)`. Every declared evidence
path must pass the file and Search-seed checks. Analyze's own future archive
paths defer only existence, never seed scope. A rejection returns to its author
before archive or round-close commitment; correct the unbound response at the
same path. Preserve frozen reports and report a genuine provenance gap rather
than renaming evidence to evade a check.
