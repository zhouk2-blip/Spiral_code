#!/usr/bin/env bash
# Install one slot's Candidate environment; slot_setup.sh starts it in the background.
# Usage: slot_environment.sh N run_tag lock node_wheelhouse_source parent_node
#
# Writes .slots/slot-N.env: {"status": "ready"} on success, {"status": "failed"}
# otherwise; each step is timestamped in .slots/slot-N.env.log.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

N="$1"; run_tag="$2"; lock="$3"; node_wheelhouse_source="$4"; parent_node="$5"; WT=".worktrees/slot-$N"
marker=".slots/slot-$N.env"
evaluator_py="$PWD/.evaluator-venv/bin/python"
step() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1"; }
trap 'printf "{\"status\": \"failed\", \"log\": \".slots/slot-%s.env.log\"}\n" "$N" > "$marker"' ERR

UV_BIN="$(command -v uv || true)"
if [ -z "$UV_BIN" ] && [ -x "${HOME}/.local/bin/uv" ]; then UV_BIN="${HOME}/.local/bin/uv"; fi
[ -n "$UV_BIN" ] || { echo "slot_environment: uv is required" >&2; false; }

step start
base_wheelhouse="runs/$run_tag/wheelhouse"
node_wheelhouse="$WT/runs/staging/wheelhouse"
if [ -n "$node_wheelhouse_source" ]; then
  mkdir -p "$node_wheelhouse"
  cp -a "$node_wheelhouse_source/." "$node_wheelhouse/"
  "$evaluator_py" scripts/wheelhouse.py verify "$node_wheelhouse" >/dev/null
fi
step verify-wheelhouse
"$evaluator_py" scripts/wheelhouse.py verify "$base_wheelhouse" >/dev/null

step venv
"$UV_BIN" venv --python 3.10 "$WT/runs/staging/.venv"
install_args=(--quiet --no-index --find-links "$base_wheelhouse/index")
wheelhouse_args=("$base_wheelhouse")
if [ -s "$node_wheelhouse/manifest.json" ]; then
  install_args+=(--find-links "$node_wheelhouse/index")
  wheelhouse_args+=("$node_wheelhouse")
fi
"$evaluator_py" scripts/wheelhouse.py verify-lock "$lock" "${wheelhouse_args[@]}" >/dev/null
step install
VIRTUAL_ENV="$WT/runs/staging/.venv" "$UV_BIN" pip install "${install_args[@]}" -r "$lock"
"$evaluator_py" -c 'import pathlib, sys; from scripts.candidate_environment import record_ready; record_ready(pathlib.Path(sys.argv[1]))' "$WT"
step assets
if [ -s "$WT/assets.json" ]; then
  "$evaluator_py" scripts/candidate_asset.py hydrate "$WT" "$run_tag"
fi

step done
printf '{"status": "ready"}\n' > "$marker"
