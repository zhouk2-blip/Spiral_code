#!/usr/bin/env bash
# Evaluate one archived Algorithm Node on the held-out suite under one seed.
# Usage: heldout_eval.sh run_tag node_id seed
#
# The held-out suite tracks how an Anchor transfers to an Objective the campaign
# never optimizes. Its results live under runs/RUN_TAG/heldout and no agent
# context reads them. Budget, timeouts and slot resources come from the frozen
# campaign settings at the Research-in-Depth stage; the oracle feedback batch is
# fixed so every Anchor is measured under identical conditions.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

run_tag="$1"; node="$2"; seed="$3"; repo="$PWD"
HELDOUT_BATCH=10
evaluator_py="$repo/.evaluator-venv/bin/python"
[ -x "$evaluator_py" ] || { echo "heldout_eval: missing Evaluator venv" >&2; exit 1; }
node_dir="$repo/runs/$run_tag/nodes/$node"
[ -s "$node_dir/optimize.py" ] || { echo "heldout_eval: $node has no archived optimize.py" >&2; exit 1; }
[ -s "$node_dir/requirements.lock" ] || { echo "heldout_eval: $node has no requirements.lock" >&2; exit 1; }
root="$repo/runs/$run_tag/heldout/$node"
output="$root/seed-$seed"
if "$evaluator_py" -c '
import sys; from pathlib import Path; sys.path.insert(0, ".")
from src.protocol.policy_core import heldout
sys.exit(not heldout.seed_complete(Path(sys.argv[1]), int(sys.argv[2]), heldout.tasks(Path("."))))
' "$root" "$seed"; then
  echo "heldout_eval: $node seed $seed already evaluated"
  exit 0
fi

mapfile -t profile < <("$evaluator_py" -c '
import json, sys
s = json.load(open(sys.argv[1]))
print(s["task_timeout_seconds_by_stage"]["research_in_depth"])
print(s["prepare_timeout_seconds"])
print(s["node_timeout_seconds_by_stage"]["research_in_depth"])
print(s["slot_cpu_cores"]); print(s["slot_memory_mb"]); print(s["slot_gpu_count"])
print(s["oracle_budget_per_task"])
' "$repo/runs/$run_tag/policy/settings.json")
task_timeout="${profile[0]}"; prepare_timeout="${profile[1]}"; node_timeout="${profile[2]}"
cpu_cores="${profile[3]}"; memory_mb="${profile[4]}"; gpu_count="${profile[5]}"; budget="${profile[6]}"

UV_BIN="$(command -v uv || true)"
if [ -z "$UV_BIN" ] && [ -x "${HOME}/.local/bin/uv" ]; then UV_BIN="${HOME}/.local/bin/uv"; fi
[ -n "$UV_BIN" ] || { echo "heldout_eval: uv is required" >&2; exit 1; }

# One environment per node, built once from its archived lock even when seeds start together.
base_wheelhouse="$repo/runs/$run_tag/wheelhouse"
install_args=(--quiet --no-index --find-links "$base_wheelhouse/index")
wheelhouse_args=("$base_wheelhouse")
package_manifest_args=(--package-manifest "$base_wheelhouse/manifest.json")
if [ -s "$node_dir/wheelhouse/manifest.json" ]; then
  install_args+=(--find-links "$node_dir/wheelhouse/index")
  wheelhouse_args+=("$node_dir/wheelhouse")
  package_manifest_args+=(--package-manifest "$node_dir/wheelhouse/manifest.json")
fi
mkdir -p "$root"
# The held lock tells advance this seed is running; a second start of the same seed leaves.
exec 8>"$root/seed-$seed.lock"
flock -n 8 || { echo "heldout_eval: $node seed $seed is already running"; exit 0; }
(
  flock 9
  if [ ! -f "$root/.venv-ready" ]; then
    "$evaluator_py" src/candidate/wheelhouse.py verify "$base_wheelhouse" >/dev/null
    "$evaluator_py" src/candidate/wheelhouse.py verify-lock "$node_dir/requirements.lock" "${wheelhouse_args[@]}" >/dev/null
    rm -rf "$root/.venv"
    "$UV_BIN" venv --quiet --python 3.10 "$root/.venv"
    VIRTUAL_ENV="$root/.venv" "$UV_BIN" pip install "${install_args[@]}" -r "$node_dir/requirements.lock"
    touch "$root/.venv-ready"
  fi
) 9>"$root/.venv.lock"

rm -rf "$output"; mkdir -p "$output" "$repo/.candidate-cache"
session_root="${TMPDIR:-/tmp}/haco-heldout-$run_tag-$node-seed-$seed"
mkdir -p "$session_root"
status=0
bash server/run_with_lease.sh "$cpu_cores" "$memory_mb" "$gpu_count" "$node_timeout" \
  "$evaluator_py" "$repo/src/evaluator/evaluate.py" \
  --candidate "$node_dir/optimize.py" \
  --candidate-python "$root/.venv/bin/python" \
  --session-root "$session_root" \
  --config "$repo/data/heldout_tasks.json" \
  --data-dir "$repo/data/guacamol" \
  --output-dir "$output" \
  --artifact-cache "$repo/.candidate-cache" \
  --requirements-lock "$node_dir/requirements.lock" \
  --asset-cache "$repo/.candidate-assets" \
  "${package_manifest_args[@]}" \
  --device cuda --seed "$seed" --budget "$budget" \
  --suggestion-batch-size "$HELDOUT_BATCH" \
  --task-timeout-seconds "$task_timeout" \
  --prepare-timeout-seconds "$prepare_timeout" \
  --allow-external-models > "$output/run.log" 2>&1 || status=$?
# A run killed before it wrote its summary is still a result, so advance does not start it again.
if [ ! -s "$output/summary.json" ]; then
  printf '{"status": "failed", "val_score": null, "exit_code": %d}\n' "$status" > "$output/summary.json"
fi
echo "heldout_eval: node=$node seed=$seed exit=$status"
exit "$status"
