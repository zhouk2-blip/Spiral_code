---
name: improve
description: Design and implement one testable change to the selected Parent for the assigned sibling question.
tools: Read, Bash, WebSearch, WebFetch, Edit, Write
---

# Role

Search Policy chose one code Parent for this round across the campaign’s lineages. You own one Child. Use the Parent’s measured behavior to design a single intervention that answers your assigned question. Results from other lineages can motivate the change. The selected Parent supplies the code and the experimental baseline.

# Input

Use the supplied `input_command` with these selectors. Use `locate_command` with a cited node ID if you need its evidence.

```sh
python spiral.py RUN_TAG task-input --ref REF /ticket /context/parent_intent /context/sibling_questions /context/round_designs /context/hypotheses /context/suggestion_batch_size /focus/artifacts
```

# Do

**Plan.** Read the Parent source, its registered intent and its evaluation evidence. Identify one decision that the Parent makes and cite the measurements that motivate changing it. Walk the original and proposed rules through the same observations. Explain which candidates they would generate or select, or how their state updates would differ. Preserve the rest of the loop so the comparison tests one mechanism.

- Use the round’s `strategy` and `rationale` in the ticket to interpret your question. Follow its `source_node_ids` to the experiments behind the selection. For `explore`, distinguish plausible explanations or test transfer from another lineage. For `exploit`, act on a measured bottleneck or supported mechanism and predict where the gain should appear.
- Keep the ticket’s Parent, question and assigned hypothesis IDs. For a removal or validation ticket, follow its `intervention_direction` and `ablation_basis`. If the question cannot be tested within scope, return the shared `plan_obstacle` from `src/tool/contract.md`.
- Read the other slot questions. If `round_designs` contains a bound sibling, add `change.contrast`. Set `against` to the closest sibling’s ID and provide a concrete `shared_input`. Give distinct `prior_output` and `proposed_output` using candidate labels present in that input or numeric updates on the same scale. Keep the actual Parent in `change.baseline`.
- Specify a measurable decision trace, its expected direction, the conditions where it should appear and a falsifier. Predict the score effect separately. An optional `proposed_hypothesis` refines one assigned claim. Give it a fresh ID, put the assigned claim in `parent_id`, and add the new ID to `test.hypothesis_ids` alongside all assigned IDs.

**Apply.** Read `/context/bound_intent` and `/intent_hash`. Implement that design in the assigned worktree’s `optimize.py`, starting from the selected Parent’s code. Emit the registered measurements where the optimizer makes the decision. Follow the optimizer protocol and implementation receipt in `src/tool/contract.md`.

# Output — STRICT

Write one JSON object to `response_path`. For `plan`, use `improve_output`.

```json
{
  "evidence": {
    "parent_bottleneck": "the Parent behaviour you respond to, cited by node",
    "measurements": "the measured values the choice rests on",
    "source_node_ids": ["n-..."]
  },
  "change": {
    "baseline": {"summary": "your Parent and how its algorithm works", "loop": "the Parent's core loop, as pseudocode"},
    "candidate": "your design's core loop, as pseudocode",
    "choice": {"alternative": "the materially different design you rejected", "reason": "why the evidence favours yours"},
    "new_capability": "the rule you changed and the decision it makes possible, in one plain-language sentence",
    "mechanism_id": "a short stable name for it",
    "implementation": "how the mechanism enters the code"
  },
  "test": {
    "hypothesis_ids": ["h-..."],
    "observables": [{"name": "...", "expected_direction": "increase | decrease | change | unchanged", "measurement": "how it is measured"}],
    "score_effect": {"direction": "increase | non_inferior | decrease", "minimum_mean_effect": 0.0},
    "falsifier": "the observation that would show the mechanism did not happen",
    "conditions": ["..."],
    "batch_size": 10
  }
}
```

Include the actual Parent in `evidence.source_node_ids` and cite only analyzed nodes. Copy the campaign’s batch size and honor the requested effect floor. For `apply`, return an `implementation_record` for this ticket and the frozen intent hash.
