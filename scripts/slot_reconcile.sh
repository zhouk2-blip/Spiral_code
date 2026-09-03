#!/usr/bin/env bash
# Reconcile every Execution Slot after an orchestrator restart.
# Usage: slot_reconcile.sh run_tag
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
run_tag="$1"

python3 scripts/graph_policy.py sync --run-tag "$run_tag"

for ticket_file in .slots/slot-*.ticket.json; do
  [ -e "$ticket_file" ] || continue
  slot="$(basename "$ticket_file" | sed -e 's/^slot-//' -e 's/\.ticket\.json$//')"
  marker=".slots/slot-$slot.finalized.json"
  if [ -f "$marker" ]; then
    echo "slot_reconcile: slot=$slot resuming finalization"
    bash scripts/slot_finalize.sh "$slot" "$run_tag"
    continue
  fi
  state="$(cat ".slots/slot-$slot.state" 2>/dev/null || echo unknown)"
  echo "slot_reconcile: slot=$slot state=$state ticket=$(basename "$ticket_file")"
done
