#!/usr/bin/env bash
# Create one build worktree for a reserved Research Ticket and start its node venv.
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
  --fields ticket.ticket_id ticket.kind ticket.lineage_id framework_ref 'ticket.node_id|ticket.parent_node_id')"
mapfile -t ticket <<< "$fields"
# A root draft has no parent; $(...) drops that trailing empty line.
ticket_id="${ticket[0]}"; kind="${ticket[1]}"; lineage="${ticket[2]}"; framework_ref="${ticket[3]}"; parent_node="${ticket[4]:-}"
if [ "$kind" = blueprint ]; then
  echo "slot_setup: Blueprint reads archived source; no worktree or environment is needed"
  exit 0
fi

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

[ -s "$lock" ] || { echo "slot_setup: missing environment lock $lock" >&2; exit 1; }
# The declaration a research agent may edit exists before it starts.
cp "$lock" "$WT/runs/staging/requirements.lock"
if [ -z "$parent_node" ]; then
  "$evaluator_py" - "$WT" "$lock" <<'PY'
import pathlib, sys
from src.candidate.candidate_environment import initial_requirements
worktree, lock = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
(worktree / 'requirements.in').write_text('\n'.join(initial_requirements(pathlib.Path('requirements-candidate.txt'), lock)) + '\n')
PY
fi

# The source is in place: research agents may start now. The Candidate
# environment installs in the background; only smoke waits for it.
printf '%s\n' building > ".slots/slot-$N.state"
printf '{"status": "installing", "pid": null}\n' > ".slots/slot-$N.env"
nohup bash server/slot_environment.sh "$N" "$run_tag" "$lock" "$node_wheelhouse_source" "$parent_node" \
  > ".slots/slot-$N.env.log" 2>&1 </dev/null &
printf '{"status": "installing", "pid": %s}\n' "$!" > ".slots/slot-$N.env"
echo "slot_setup ok: slot=$N ticket=$ticket_id kind=$kind lineage=$lineage parent=${parent_node:-none}; environment installing"
