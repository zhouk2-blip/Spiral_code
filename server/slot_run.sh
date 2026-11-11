#!/usr/bin/env bash
# Evaluate one Evaluation Replica: one Algorithm Node under one seed.
# Usage: slot_run.sh N run_tag seed [--smoke]
#
# Every stage policy value — seed, oracle feedback batch, task timeout, prepare
# timeout, node timeout, CPU and memory — arrives from the frozen stage profile
# recorded in the ticket file. This script holds no stage constants.
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"
cd "$(git rev-parse --show-toplevel)"

N="$1"; run_tag="$2"; seed="$3"; mode="${4:-}"; repo="$PWD"; WT=".worktrees/slot-$N"
ticket_file=".slots/slot-$N.ticket.json"
require_evaluator slot_run
# One evaluation per slot at a time. The lock is inherited by the background
# evaluation below and released only when it exits, so a second dispatch of a
# running seed (or of the next seed) is refused instead of sharing its staging.
mkdir -p .slots
exec 8>".slots/slot-$N.run.lock"
# Wait briefly: the previous seed's runner releases the lock just after its receipt appears.
flock -w 30 8 || { echo "slot_run: slot $N is already running an evaluation" >&2; exit 1; }
# A seed is finished once its exit receipt exists, success or failure.
if [ "$mode" != --smoke ] && [ -e "$WT/runs/staging/seed-$seed/execution.json" ]; then
  echo "slot_run: slot $N seed $seed already has an exit receipt" >&2; exit 1
fi
fields="$("$evaluator_py" -B server/slot_receipts.py check --slot "$N" --run-tag "$run_tag" --seed "$seed" --ready \
  --fields stage_profile.suggestion_batch_size stage_profile.task_timeout_seconds \
    stage_profile.prepare_timeout_seconds stage_profile.node_timeout_seconds stage_profile.cpu_cores \
    stage_profile.memory_mb stage_profile.oracle_budget_per_task stage_profile.gpu_count \
    ticket.ticket_id stage_profile.stage)"
mapfile -t profile <<< "$fields"
candidate_staging="$WT/runs/staging"
candidate_py="$candidate_staging/.venv/bin/python"
[ -s "$WT/optimize.py" ] || { echo "slot_run: missing optimize.py" >&2; exit 1; }
[ -x "$candidate_py" ] || { echo "slot_run: missing Candidate venv" >&2; exit 1; }
[ -s "$ticket_file" ] || { echo "slot_run: missing reserved ticket" >&2; exit 1; }
batch="${profile[0]}"; task_timeout="${profile[1]}"; prepare_timeout="${profile[2]}"
node_timeout="${profile[3]}"; cpu_cores="${profile[4]}"; memory_mb="${profile[5]}"
budget="${profile[6]}"; gpu_count="${profile[7]}"; ticket_id="${profile[8]}"
stage="${profile[9]}"

staging="$candidate_staging/seed-$seed"
[ "$mode" = --smoke ] && staging="$candidate_staging/smoke"
mkdir -p "$staging" "$repo/.slots" "$repo/.candidate-cache"

require_uv slot_run
VIRTUAL_ENV="$candidate_staging/.venv" "$UV_BIN" pip freeze > "$candidate_staging/requirements.lock"
# Use the same canonical representation as dependency resolution before hashing.
"$evaluator_py" -c 'from pathlib import Path; from src.candidate.candidate_environment import normalize_lock; import sys; normalize_lock(Path(sys.argv[1]))' "$candidate_staging/requirements.lock"

base_wheelhouse="$repo/runs/$run_tag/wheelhouse"
node_wheelhouse="$candidate_staging/wheelhouse"
# verify-lock fully verifies every wheelhouse it is given before checking the lock.
wheelhouse_args "$base_wheelhouse" "$node_wheelhouse"
"$evaluator_py" src/candidate/wheelhouse.py verify-lock "$candidate_staging/requirements.lock" \
  "${wheelhouse_args[@]}" >/dev/null
# Models and dependencies introduced relative to the code Parent must be
# registered and reviewed before anything is sealed or evaluated.
"$evaluator_py" -B server/slot_receipts.py check --slot "$N" --run-tag "$run_tag" --seed "$seed" --ready --changes >/dev/null
if [ "$mode" != --smoke ]; then
  "$evaluator_py" src/candidate/candidate_snapshot.py "$WT" "$stage" "$repo/.candidate-assets"
fi

session_root="${TMPDIR:-/tmp}/haco-$run_tag-slot-$N-seed-$seed"
mkdir -p "$session_root"
command=(
  "$evaluator_py" "$repo/src/evaluator/evaluate.py"
  --candidate "$WT/optimize.py"
  --candidate-python "$candidate_py"
  --session-root "$session_root"
  --config "$repo/data/benchmark_tasks.json"
  --data-dir "$repo/data/guacamol"
  --output-dir "$staging"
  --artifact-cache "$repo/.candidate-cache"
  --requirements-lock "$candidate_staging/requirements.lock"
  --asset-cache "$repo/.candidate-assets"
  "${package_manifest_args[@]}"
  --device cuda
  --seed "$seed"
  --suggestion-batch-size "$batch"
  --task-timeout-seconds "$task_timeout"
  --prepare-timeout-seconds "$prepare_timeout"
)
if [ "$stage" = research_in_depth ] || [ "$stage" = confirmation ]; then
  command+=(--allow-external-models)
fi
# A smoke run derives its own one-batch budget; only a formal replica uses the
# frozen per-task oracle budget.
if [ "$mode" != --smoke ]; then
  command+=(--budget "$budget")
fi

"$evaluator_py" -B src/protocol/graph_policy.py execution-started --run-tag "$run_tag" --ticket "$ticket_id" >/dev/null
if [ "$mode" = --smoke ]; then
  # The first normal smoke evaluation validates the real CUDA and
  # Candidate-to-Evaluator path. A failure here is an execution failure. The
  # slot state records the outcome for `graph_policy.py advance`.
  printf '%s\n' smoke_running > ".slots/slot-$N.state"
  if ! bash server/run_with_lease.sh "$cpu_cores" "$memory_mb" "$gpu_count" "$node_timeout" \
    "${command[@]}" --smoke > "$staging/smoke.log" 2>&1; then
    printf '%s\n' smoke_failed > ".slots/slot-$N.state"
    echo "slot_run smoke failed: slot=$N seed=$seed log=$staging/smoke.log" >&2
    exit 1
  fi
  printf '%s\n' smoke_passed > ".slots/slot-$N.state"
  echo "slot_run smoke ok: slot=$N seed=$seed batch=$batch"
  exit 0
fi

printf '%s\n' "running seed=$seed" > ".slots/slot-$N.state"
nohup bash -c '
  runner="$1"; log="$2"; events="$3"; slot="$4"; run_tag="$5"; ticket="$6"; seed="$7"
  cores="$8"; memory="$9"; gpus="${10}"; limit="${11}"; evaluator_py="${12}"; shift 12
  bash "$runner" "$cores" "$memory" "$gpus" "$limit" "$@" > "$log" 2>&1
  code=$?
  "$evaluator_py" -B "${runner%/*}/slot_receipts.py" parse --slot "$slot" --run-tag "$run_tag" \
    --ticket "$ticket" --seed "$seed" --exit-code "$code" >> "$log" 2>&1
  printf "run_tag=%s slot=%s ticket=%s seed=%s exit=%s\n" \
    "$run_tag" "$slot" "$ticket" "$seed" "$code" >> "$events"
' _ "$repo/server/run_with_lease.sh" "$staging/run.log" "$repo/.slots/events.log" \
  "$N" "$run_tag" "$ticket_id" "$seed" "$cpu_cores" "$memory_mb" "$gpu_count" "$node_timeout" \
  "$evaluator_py" \
  "${command[@]}" </dev/null >/dev/null 2>&1 &

echo "slot_run launched: slot=$N ticket=$ticket_id seed=$seed batch=$batch budget=$budget"
