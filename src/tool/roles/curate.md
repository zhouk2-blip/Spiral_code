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

Use the existing `findings` handoff for a lesson, open question or removable
mechanism with its conditions and experiment IDs. Supply `method_review_reason`
when a contradiction, architecture change or persistent obstacle warrants a
new account. An optional `strategy_proposal` records a principle, scope,
uncertainty and source_node_ids as a versioned advisory proposal. Search Policy
owns the next decision. Trusted code owns binding and validation.

For an explicit historical catalog review, follow the `catalog_review` schema
and cited review scope. Historical records retain their original identifiers
and contracts.
