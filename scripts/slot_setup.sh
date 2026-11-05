#!/usr/bin/env bash
# Create one build worktree for a reserved Research Ticket and start its node venv.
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
"$evaluator_py" -B scripts/slot_receipts.py check --slot "$N" --run-tag "$run_tag" >/dev/null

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
ln -s ../../data "$WT/data"
ln -s ../../.candidate-cache "$WT/.candidate-cache"
mkdir -p "$WT/runs/staging"
git -C "$WT" rev-parse HEAD > "$WT/runs/staging/source.framework.sha"
if [ -n "$parent_node" ]; then
  "$evaluator_py" -B scripts/node_archive.py inherit "$parent_dir" "$WT"
fi
chmod 444 "$WT/evaluate.py" "$WT/prepare.py" "$WT/benchmark_tasks.json" \
  "$WT/candidate_execution.py" "$WT/prepared_artifact.py" \
  "$WT/evaluation_contract.py" "$WT/schemas/"*.json \
  "$WT/program.md" "$WT/contract.md" \
  "$WT/requirements.txt" "$WT/requirements-candidate.txt" "$WT/requirements-evaluator.txt"

[ -s "$lock" ] || { echo "slot_setup: missing environment lock $lock" >&2; exit 1; }
# The declaration a research agent may edit exists before it starts.
cp "$lock" "$WT/runs/staging/requirements.lock"
if [ -z "$parent_node" ]; then
  "$evaluator_py" - "$WT" "$lock" <<'PY'
import pathlib, sys
from scripts.candidate_environment import initial_requirements
worktree, lock = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
(worktree / 'requirements.in').write_text('\n'.join(initial_requirements(pathlib.Path('requirements-candidate.txt'), lock)) + '\n')
PY
fi

# The source is in place: research agents may start now. The Candidate
# environment installs in the background; only smoke waits for it.
printf '%s\n' building > ".slots/slot-$N.state"
printf '{"status": "installing", "pid": null}\n' > ".slots/slot-$N.env"
nohup bash scripts/slot_environment.sh "$N" "$run_tag" "$lock" "$node_wheelhouse_source" "$parent_node" \
  > ".slots/slot-$N.env.log" 2>&1 </dev/null &
printf '{"status": "installing", "pid": %s}\n' "$!" > ".slots/slot-$N.env"
echo "slot_setup ok: slot=$N ticket=$ticket_id kind=$kind lineage=$lineage parent=${parent_node:-none}; environment installing"
