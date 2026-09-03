#!/usr/bin/env bash
# Classify one finished Evaluation Replica.
# Usage: slot_parse.sh N run_tag seed exit_code
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
N="$1"; run_tag="$2"; seed="$3"; code="$4"
staging=".worktrees/slot-$N/runs/staging/seed-$seed"
ticket_file=".slots/slot-$N.ticket.json"
mkdir -p "$staging"

budget="$(python3 -c '
import json, sys
print(json.load(open(sys.argv[1]))["stage_profile"]["oracle_budget_per_task"])
' "$ticket_file")"

status="buggy"
summary="$staging/summary.json"
if [ -f "$summary" ] && python3 evaluation_contract.py "$summary" >/dev/null 2>&1; then
  status="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["status"])' "$summary")"
  if [ "$status" = ok ] && ! python3 evaluation_contract.py "$summary" \
      --require-standard --budget-per-task "$budget" >/dev/null 2>&1; then
    status=retryable
  fi
elif [ -f "$summary" ]; then
  status=retryable
elif [ "$code" = 124 ] || [ "$code" = 137 ] || [ "$code" = 143 ]; then
  # Timeout or kill without a summary is infrastructure, not a Candidate defect.
  status=retryable
fi

printf 'status=%s\nseed=%s\nexit=%s\n' "$status" "$seed" "$code" > "$staging/parsed.env"
printf '%s\n' "parsed seed=$seed" > ".slots/slot-$N.state"
echo "slot_parse ok: slot=$N seed=$seed status=$status"
