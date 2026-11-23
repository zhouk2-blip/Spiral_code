# Cross-experiment synthesis

For each ID in `hypotheses.round_scope`, return one row in
`hypothesis_summaries`. Use `hypothesis_id`, `assessment` (unknown, supports,
challenges or mixed), `conclusion`, `conditions`, `uncertainty`, `next_test`
and `source_node_ids`. Cite every current experiment listed for that ID and
any earlier experiment the conclusion depends on. Explain how the joint
evidence bears on the ancestor's own question. Use unknown when execution
failed or the relevant decision was unobservable.

A replica adds evidence about the same experiment. A repair preserves the
registered design. Different outcomes can coexist under different conditions.
Report score, execution and mechanism evidence separately. State which
uncertainty would justify investing in a different design.

Use `next_test` for the experiment that would resolve a hypothesis's remaining
uncertainty. For a lesson, open question or removable mechanism that applies
across experiments or directions, use `findings` and cite its conditions and
source node IDs. Supply `method_review_reason` when a contradiction, architecture
change or persistent obstacle warrants a new account. Search Policy uses these
records to choose the next experiment.

For an explicit historical catalog review, follow the `catalog_review` schema
and cited review scope. Each of its `sources` is one existing file inside the
run, relative to `runs/RUN_TAG/`, never a directory. Historical records retain
their original identifiers and contracts.
