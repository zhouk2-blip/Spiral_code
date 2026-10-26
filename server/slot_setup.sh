#!/usr/bin/env bash
# Create one build worktree and node venv for a reserved Research Ticket.
# Usage: slot_setup.sh N run_tag
#
# A build worktree owns no execution hardware. The Execution Slot is claimed by
# `graph_policy.py next` and released by `graph_policy.py record`.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

N="$1"; run_tag="$2"; WT=".worktrees/slot-$N"; ticket_file=".slots/slot-$N.ticket.json"
evaluator_py="$PWD/.evaluator-venv/bin/python"
[ -x "$evaluator_py" ] || { echo "slot_setup: missing Evaluator venv" >&2; exit 1; }
[ ! -e "$WT" ] || { echo "slot_setup: occupied slot $N" >&2; exit 1; }
[ -s "$ticket_file" ] || { echo "slot_setup: slot $N has no reserved ticket" >&2; exit 1; }
"$evaluator_py" -B server/slot_receipts.py check --slot "$N" --run-tag "$run_tag" >/dev/null

mapfile -t ticket < <("$evaluator_py" -c '
import json, sys
payload = json.load(open(sys.argv[1]))
ticket = payload.get("ticket", payload)
print(ticket["ticket_id"])
print(ticket["kind"])
print(ticket["lineage_id"])
# A replication or baseline re-runs an existing node, so it inherits that
# node source; every other kind branches from its Parent.
print(ticket.get("node_id") or ticket.get("parent_node_id") or "")
' "$ticket_file")
ticket_id="${ticket[0]}"; kind="${ticket[1]}"; lineage="${ticket[2]}"; parent_node="${ticket[3]}"
if [ "$kind" = blueprint ]; then
  echo "slot_setup: Blueprint reads archived source; no worktree or environment is needed"
  exit 0
fi

UV_BIN="$(command -v uv || true)"
if [ -z "$UV_BIN" ] && [ -x "${HOME}/.local/bin/uv" ]; then UV_BIN="${HOME}/.local/bin/uv"; fi
[ -n "$UV_BIN" ] || { echo "slot_setup: uv is required" >&2; exit 1; }

framework_ref="agent/root"
lock="runs/$run_tag/base.lock"
node_wheelhouse_source=""
if [ -n "$parent_node" ]; then
  parent_dir="runs/$run_tag/nodes/$parent_node"
  [ -d "$parent_dir" ] || { echo "slot_setup: missing parent node $parent_node" >&2; exit 1; }
  [ -s "$parent_dir/requirements.lock" ] && lock="$parent_dir/requirements.lock"
  [ -d "$parent_dir/wheelhouse" ] && node_wheelhouse_source="$parent_dir/wheelhouse"
fi

mkdir -p .slots
git worktree add --detach "$WT" "$framework_ref"
ln -s ../../../data/guacamol "$WT/data/guacamol"
ln -s ../../.candidate-cache "$WT/.candidate-cache"
mkdir -p "$WT/runs/staging"
git -C "$WT" rev-parse HEAD > "$WT/runs/staging/source.framework.sha"
if [ -n "$parent_node" ]; then
  "$evaluator_py" -B gitpush/node_archive.py inherit "$parent_dir" "$WT"
fi
chmod 444 "$WT/src/evaluator/evaluate.py" "$WT/src/evaluator/prepare.py" "$WT/data/benchmark_tasks.json" \
  "$WT/src/evaluator/candidate_execution.py" "$WT/src/evaluator/prepared_artifact.py" \
  "$WT/src/evaluator/evaluation_contract.py" "$WT/schemas/"*.json \
  "$WT/src/tool/program.md" "$WT/src/tool/contract.md" \
  "$WT/requirements.txt" "$WT/requirements-candidate.txt" "$WT/requirements-evaluator.txt"

base_wheelhouse="runs/$run_tag/wheelhouse"
node_wheelhouse="$WT/runs/staging/wheelhouse"
if [ -n "$node_wheelhouse_source" ]; then
  mkdir -p "$node_wheelhouse"
  cp -a "$node_wheelhouse_source/." "$node_wheelhouse/"
  "$evaluator_py" src/candidate/wheelhouse.py verify "$node_wheelhouse" >/dev/null
fi
[ -s "$lock" ] || { echo "slot_setup: missing environment lock $lock" >&2; exit 1; }
"$evaluator_py" src/candidate/wheelhouse.py verify "$base_wheelhouse" >/dev/null

"$UV_BIN" venv --python 3.10 "$WT/runs/staging/.venv"
install_args=(--quiet --no-index --find-links "$base_wheelhouse/index")
wheelhouse_args=("$base_wheelhouse")
if [ -s "$node_wheelhouse/manifest.json" ]; then
  install_args+=(--find-links "$node_wheelhouse/index")
  wheelhouse_args+=("$node_wheelhouse")
fi
"$evaluator_py" src/candidate/wheelhouse.py verify-lock "$lock" "${wheelhouse_args[@]}" >/dev/null
VIRTUAL_ENV="$WT/runs/staging/.venv" "$UV_BIN" pip install "${install_args[@]}" -r "$lock"
cp "$lock" "$WT/runs/staging/requirements.lock"
"$evaluator_py" - "$WT" "$lock" "$parent_node" <<'PY'
import pathlib, sys
from src.candidate.candidate_environment import initial_requirements, record_ready
worktree, lock, parent = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3]
if not parent:
    (worktree / 'requirements.in').write_text('\n'.join(initial_requirements(pathlib.Path('requirements-candidate.txt'), lock)) + '\n')
record_ready(worktree)
PY
if [ -s "$WT/assets.json" ]; then
  "$evaluator_py" src/candidate/candidate_asset.py hydrate "$WT" "$run_tag"
fi

printf '%s\n' building > ".slots/slot-$N.state"
echo "slot_setup ok: slot=$N ticket=$ticket_id kind=$kind lineage=$lineage parent=${parent_node:-none}"
