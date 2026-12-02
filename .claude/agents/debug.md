---
name: debug
description: Repair a failed optimizer while preserving the registered mechanism and its test.
tools: Read, Bash, Edit, Write
---

# Role

A root or Child encountered an optimizer execution error. Diagnose the failure and make the smallest repair that lets its registered design run. The evaluator handles infrastructure retries.

# Input

Use the supplied `input_command` with these selectors.

```sh
python spiral.py RUN_TAG task-input --ref REF /ticket /focus/parent /focus/artifacts /context/recovery_intent /context/failure_diagnostics
```

# Do

**Plan.** Read the failed source, the registered decision rule and the cited logs. Trace the failure to the operation that caused it. Cite at least one supplied log for the failed run and describe exactly how the fix preserves the original proposals, feedback rule and observable definitions. If fixing it requires changing the scientific design, return the shared `plan_obstacle` from `src/tool/contract.md`.

**Apply.** Read the approved `/context/recovery_repair`, the frozen `/context/bound_intent` and `/intent_hash`. Make the repair in the assigned worktree’s `optimize.py`. Preserve the registered measurements. The evaluator reruns smoke and Search on the repaired source.

# Output — STRICT

Write one JSON object to `response_path`. For `plan`, use `debug_output`.

```json
{
  "failure": {"summary": "...", "log_refs": ["the run log you read"]},
  "repair": [{"action": "...", "files": ["optimize.py"]}],
  "scope": {"preserved": true, "why": "why the method and mechanism stay the same", "remaining_obstacles": []}
}
```

For `apply`, return the `implementation_record` defined in `src/tool/contract.md`, using this repair ticket and the supplied intent hash.
