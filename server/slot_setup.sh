#!/usr/bin/env bash
# Create one build worktree and node venv for a reserved Research Ticket.
# Usage: slot_setup.sh N run_tag
#
# A build worktree owns no execution hardware. The Execution Slot is claimed by
# `graph_policy.py next` and released by `graph_policy.py record`.
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"
cd "$(git rev-parse --show-toplevel)"

N="$1"; run_tag="$2"; WT=".worktrees/slot-$N"; ticket_file=".slots/slot-$N.ticket.json"
require_evaluator slot_setup
[ ! -e "$WT" ] || { echo "slot_setup: occupied slot $N" >&2; exit 1; }
[ -s "$ticket_file" ] || { echo "slot_setup: slot $N has no reserved ticket" >&2; exit 1; }
# A replication or baseline re-runs an existing node, so it inherits that node
# source; every other kind branches from its Parent.
fields="$("$evaluator_py" -B server/slot_receipts.py check --slot "$N" --run-tag "$run_tag" \
  --fields ticket.ticket_id ticket.kind ticket.lineage_id 'ticket.node_id|ticket.parent_node_id')"
mapfile -t ticket <<< "$fields"
# A root draft has no parent; $(...) drops that trailing empty line.
ticket_id="${ticket[0]}"; kind="${ticket[1]}"; lineage="${ticket[2]}"; parent_node="${ticket[3]:-}"
if [ "$kind" = blueprint ]; then
  echo "slot_setup: Blueprint reads archived source; no worktree or environment is needed"
  exit 0
fi

require_uv slot_setup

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
chmod 444 "$WT/src/evaluator/"*.py "$WT/data/benchmark_tasks.json" "$WT/schemas/"*.json \
  "$WT/src/tool/program.md" "$WT/src/tool/contract.md" \
  "$WT/requirements-candidate.txt" "$WT/requirements-evaluator.txt"

base_wheelhouse="runs/$run_tag/wheelhouse"
node_wheelhouse="$WT/runs/staging/wheelhouse"
if [ -n "$node_wheelhouse_source" ]; then
  mkdir -p "$node_wheelhouse"
  cp -a "$node_wheelhouse_source/." "$node_wheelhouse/"
  "$evaluator_py" src/candidate/wheelhouse.py verify "$node_wheelhouse" >/dev/null
fi
[ -s "$lock" ] || { echo "slot_setup: missing environment lock $lock" >&2; exit 1; }

"$UV_BIN" venv --python 3.10 "$WT/runs/staging/.venv"
wheelhouse_args "$base_wheelhouse" "$node_wheelhouse"
"$evaluator_py" src/candidate/wheelhouse.py verify-lock "$lock" "${wheelhouse_args[@]}" >/dev/null
# Compile bytecode now: a sandboxed Candidate sees its interpreter read-only and
# would otherwise recompile every imported module in memory in every session.
VIRTUAL_ENV="$WT/runs/staging/.venv" "$UV_BIN" pip install "${install_args[@]}" --compile-bytecode -r "$lock"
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
