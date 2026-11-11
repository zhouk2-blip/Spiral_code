#!/usr/bin/env bash
# Install one slot's Candidate environment; slot_setup.sh starts it in the background.
# Usage: slot_environment.sh N run_tag lock node_wheelhouse_source parent_node
#
# Writes .slots/slot-N.env: {"status": "ready"} on success, {"status": "failed"}
# otherwise; each step is timestamped in .slots/slot-N.env.log.
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"
cd "$(git rev-parse --show-toplevel)"

N="$1"; run_tag="$2"; lock="$3"; node_wheelhouse_source="$4"; parent_node="$5"; WT=".worktrees/slot-$N"
marker=".slots/slot-$N.env"
step() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1"; }
# Any exit before the ready marker is a failed install, whichever step stopped it.
trap '[ "$?" -eq 0 ] || printf "{\"status\": \"failed\", \"log\": \".slots/slot-%s.env.log\"}\n" "$N" > "$marker"' EXIT

require_evaluator slot_environment
require_uv slot_environment

step start
base_wheelhouse="runs/$run_tag/wheelhouse"
node_wheelhouse="$WT/runs/staging/wheelhouse"
if [ -n "$node_wheelhouse_source" ]; then
  mkdir -p "$node_wheelhouse"
  cp -a "$node_wheelhouse_source/." "$node_wheelhouse/"
  "$evaluator_py" src/candidate/wheelhouse.py verify "$node_wheelhouse" >/dev/null
fi

step venv
"$UV_BIN" venv --python 3.10 "$WT/runs/staging/.venv"
wheelhouse_args "$base_wheelhouse" "$node_wheelhouse"
# verify-lock fully verifies every wheelhouse it is given before checking the lock.
"$evaluator_py" src/candidate/wheelhouse.py verify-lock "$lock" "${wheelhouse_args[@]}" >/dev/null
step install
# Compile bytecode now: a sandboxed Candidate sees its interpreter read-only and
# would otherwise recompile every imported module in memory in every session.
VIRTUAL_ENV="$WT/runs/staging/.venv" "$UV_BIN" pip install "${install_args[@]}" --compile-bytecode -r "$lock"
"$evaluator_py" -c 'import pathlib, sys; from src.candidate.candidate_environment import record_ready; record_ready(pathlib.Path(sys.argv[1]))' "$WT"
step assets
if [ -s "$WT/assets.json" ]; then
  "$evaluator_py" src/candidate/candidate_asset.py hydrate "$WT" "$run_tag"
fi

step done
printf '{"status": "ready"}\n' > "$marker"
