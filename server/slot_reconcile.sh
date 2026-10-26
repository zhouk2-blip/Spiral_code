#!/usr/bin/env bash
# Reconcile every Execution Slot after an orchestrator restart.
# Usage: slot_reconcile.sh run_tag
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
run_tag="$1"

python3 src/protocol/graph_policy.py sync --run-tag "$run_tag"

for ticket_file in .slots/slot-*.ticket.json; do
  [ -e "$ticket_file" ] || continue
  slot="$(basename "$ticket_file" | sed -e 's/^slot-//' -e 's/\.ticket\.json$//')"
  marker=".slots/slot-$slot.finalized.json"
  # Global slots can belong to another run, including after an interrupted
  # finalization. Reconcile only this run's owner or durable marker.
  if ! python3 - "$ticket_file" "$marker" "$run_tag" <<'PY'
import json, pathlib, sys
ticket, marker, run_tag = sys.argv[1:]
payload = json.loads(pathlib.Path(marker if pathlib.Path(marker).is_file() else ticket).read_text())
if payload.get('run_tag') is not None:
    raise SystemExit(0 if payload['run_tag'] == run_tag else 1)
snapshot = json.loads((pathlib.Path('runs') / run_tag / 'policy/snapshot.json').read_text())
raise SystemExit(0 if payload.get('stage_profile', {}).get('settings_hash') == snapshot['settings_hash'] else 1)
PY
  then
    continue
  fi
  if [ -f "$marker" ]; then
    echo "slot_reconcile: slot=$slot resuming finalization"
    bash server/slot_finalize.sh "$slot" "$run_tag"
    continue
  fi
  state="$(cat ".slots/slot-$slot.state" 2>/dev/null || echo unknown)"
  echo "slot_reconcile: slot=$slot state=$state ticket=$(basename "$ticket_file")"
done
