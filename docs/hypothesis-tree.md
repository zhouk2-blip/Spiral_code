# Campaign hypotheses

Development started from `ce095aebaf1b6c61b818f5048de6bd8e266c5d79`.
At checkout, GitHub's `new_arch`, the local `code/new_arch` tracking ref and
`hypothesis_structure` all pointed to this commit.

## What a campaign remembers

| Record | Owner and meaning |
| --- | --- |
| Campaign root | Initialization opens the broad research question. |
| Scientific claim | Idea opens a direction during Discovery. Discovery Improve can propose a refinement. Search Policy can add or revise claims in method research. Each claim has a stable ID, one primary parent, conditional predictions, rationale, assumptions, uncertainty, next test and optional typed cross-references. Earlier claims retain their revision and provenance. |
| Method account | Search Policy's sourced explanation, observations, failure cases, important unknowns, hypotheses considered and proposed architectural tests. Each version has a content hash. |
| Goal and approach | The existing ResearchStore owns goal criteria, approach transitions, dependencies, admission and investment. A Depth ticket links these records to its scientific targets and account revision. |
| Experiment | The design ticket and its intent journal identify the frozen comparison. One ticket can link to several hypotheses. A claim can have many tickets. The ledger records the actual code Parent and the catalog indexes its source version, reports, evaluation artifacts and performance. |
| Attempt | A seed panel, replication, baseline or repair points to its design, measured Algorithm Node and accepted seed IDs. The replica records resolve the immutable artifact directories. Each attempt retains its ticket identity and Analyze report hash. |
| Synthesis | Curate records a conditional assessment, evidence IDs, remaining uncertainty and next test for each affected hypothesis and its ancestors. Revisions are append-only. The root synthesis addresses the broader campaign question. |

The authoritative tree is in the campaign snapshot. Protocol code commits changes
under the campaign lock, alongside existing binding and round transactions.
Published experiment archives and ledger records retain their existing paths.
Compact role views include relevant paths, latest summaries, method sources, and
the catalog's query and locate commands. The immutable `hypotheses.history_path`
supports deeper inspection under the request's objective-visibility rules.

## Role handoffs

1. **Idea → Draft.** A valid method proposal cites a primary source, distinguishes
   its evidence from transfer assumptions, and supplies an initial design and a
   conditional hypothesis. Binding it commits the claim and the original
   proposal together, before Draft receives its request. Draft implements the
   complete proposed design as the lineage root. If a compatible released
   implementation of the paper exists, the root carries a paired screening-seed
   evaluation under `paper-baseline/`. Analyze receives its status and measured
   delta. The absolute score of the root determines eligibility. The redesign's
   joint effect can motivate subsequent single-mechanism experiments.
2. **Draft or Improve → implementation.** Register the source and candidate
   computations, an alternative architecture, decision rationale, capabilities,
   observables, conditions and falsifier. Protocol code binds the design before
   issuing the apply request. Idea may redesign multiple mechanisms. Each Improve
   Child tests a single algorithmic intervention against its actual Parent. A seal or evaluation evidence freezes the design for every seed.
   A new design motivated by the results requires another ticket. Debug binds a
   repair that preserves the intended design. When Debug returns a design obstacle,
   Depth sends it back to Search Policy. In Discovery the protocol reopens the
   unfilled screening position for Draft or Improve and cites the failed attempt.
3. **Analyze → Curate.** Analyze traces implementation, activation, decisions,
   downstream behavior and measured score. Its report compares predictions with
   alternatives and labels post-hoc interpretations. Curate synthesizes results
   across experiments, including counterexamples and conditions. Additional
   implications can connect an experiment to other existing hypotheses. The
   binding preserves which associations were registered ahead of evaluation.
   A later replica inherits the design's registered targets. It may contribute
   further exploratory evidence to a previously suggested association.
   Curate records each hypothesis's suggested experiment in `next_test` and
   reports transferable lessons in `findings`. Search Policy reads these
   findings through the catalog handoff when choosing the next experiment.
4. **Method research → experiment planning.** Research in Depth requests
   `method_research` before its portfolio decision. A new account reconstructs
   the method, explains its assumptions and develops distinguishable
   architectural hypotheses. Ordinary rounds may explicitly reuse a revision.
   A method change or a Curate review reason calls for a substantive review.
   Once accepted, the account and handoff survive a restart while the portfolio
   is still unanswered. If review is due on an existing account, the new
   account must incorporate cited experimental evidence. A conclusion can
   survive a review that revises its supporting observations or conditions.
   The handoff keeps the review reason. `experiment_planning` cites that revision and explains
   each question, Parent's capabilities, timing and outcome-dependent decision.
   Improve owns the detailed design inside that scope.
5. **Selection and stage gates.** `anchor_selection` keeps its own shortlist and
   response contract. Discovery screening retains every direction's scientific
   record. Blueprint decomposes the human-selected Finetune node. Finetune
   keeps its Layer restrictions. Confirmation remains a separate hidden panel.

Read the current frontier or a single path with its revisions and experiment
links using these commands.

```bash
python3 src/protocol/graph_policy.py hypotheses --run-tag TAG
python3 src/protocol/graph_policy.py hypotheses --run-tag TAG --id HYPOTHESIS_ID
python3 src/protocol/research_catalog.py --run-tag TAG query --tree-node HYPOTHESIS_ID
python3 src/protocol/research_catalog.py --run-tag TAG locate NODE_ID
```

## Synthetic example

The multi-round integration test drives protocol commands through file requests
in a temporary repository. All scores and scientific responses are fixtures.

| Round | Observation and decision in one replay |
| --- | --- |
| 1–2 | Four Discovery directions register claims before Draft. Each tests an initial realization and an improvement. The fixture asks whether repeat observations redirect subsequent sampling. |
| 3–5 | Replication expands the Search panel. Finalists spend their improvement budgets. Directions removed by screening retain their original claims, results and open questions. |
| 6 | A simulated human selection opens Depth. Method research adds a refinement asking whether ranking discards the redirected samples. Restarting before experiment planning retrieves the same unanswered request. The selected implementation is re-baselined at 0.46. |
| 7 | A coordinated sampler and ranker design tests the direction and its refinement. The synthetic panel scores 0.19. Analyze records the observed decision switches. Curate records uncertainty about downstream retention and updates both hypotheses and the campaign root. |
| 8 | Search Policy reuses the method account and selects the 0.19 node as a code Parent. Its continuation cites the observed obstacle. Improve binds a separate ticket to test memory-conditioned joint ranking. This fixture scores 0.55. Both designs remain traceable to the same scientific questions. |

Run the example and migration checks locally with
`python3 -m unittest tests.test_hypothesis_campaign tests.test_hypothesis_adoption`.
The absolute score values exercise protocol behavior only.

## Adopting a historical campaign

Finish open work with its original framework and prompts. Use a settled,
unlocked boundary with completed transactions, bindings, tickets and catalog
reviews. The preview gives the source snapshot sequence, archive hash, imported
directions, proposed assignments and unassigned historical insights.

```bash
python3 src/protocol/graph_policy.py adopt-hypotheses --run-tag TAG
python3 src/protocol/graph_policy.py adopt-hypotheses --run-tag TAG --mapping mapping.json
python3 src/protocol/graph_policy.py adopt-hypotheses --run-tag TAG --mapping mapping.json --apply
```

The optional mapping is a JSON object such as
`{"i-batch-evidence":"h-L01"}`. Without an explicit assignment, an insight stays
in the unassigned historical findings. A method proposal supplies a historical
direction with an unknown assessment. Its lineage identifies the original
proposal and source nodes. Existing ResearchStore goals, approaches and catalog
revisions remain readable at their original locations.

Apply saves the legacy tree at the imported sequence, its full patch history,
scenario records, settings and ID aliases in
`policy/hypotheses/migration/<archive_hash>.json`. It then commits the new tree
and adoption receipt in the campaign snapshot. A repeated application returns
the committed receipt. Future planning uses campaign-local state and can
continue when the historical shared tree is offline.

Structural checks enforce identity, provenance, scope and handoff order.
Researchers judge whether a computation is substantive and what the evidence
supports. Historical correspondences with ambiguous scientific meaning require
human or research judgment.
