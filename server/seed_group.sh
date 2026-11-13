#!/usr/bin/env bash
# Run several seeds of one ticket at once, inside the one resource lease its slot holds.
#
# Usage: seed_group.sh slot run_tag ticket seed[,seed...] cpu_cores memory_mb gpu_count \
#          node_timeout_seconds evaluator_python staging session_prefix command [args...]
#        seed_group.sh --inside staging session_prefix exit_prefix seed[,seed...] command [args...]
#
# slot_run.sh starts the first form in the background. It takes one lease from
# run_with_lease.sh and runs the second form inside it, so every seed shares
# the slot's GPU, cores and memory and the slot's boundary stays what the
# campaign settings name. Inside, each seed runs `command` with its own --seed,
# --session-root and --output-dir, writes its own run.log, and leaves its exit
# code beside the slot files. One seed failing does not stop the others: a
# failed seed is a result. When the lease ends, each seed's exit code becomes
# its receipt; a seed the lease ended first (the node time limit) takes the
# lease's exit code. This decides nothing: the seeds, the resources and the
# command are handed to it.
set -uo pipefail
server="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ "${1:-}" = --inside ]; then
  staging="$2"; sessions="$3"; exits="$4"; seed_list="$5"; shift 5
  [ "$#" -gt 0 ] || { echo "seed_group: no command" >&2; exit 2; }
  for seed in ${seed_list//,/ }; do
    mkdir -p "$staging/seed-$seed" "$sessions-$seed"
    (
      "$@" --seed "$seed" --session-root "$sessions-$seed" --output-dir "$staging/seed-$seed" \
        > "$staging/seed-$seed/run.log" 2>&1
      code=$?
      # Atomic, so the reader never sees an empty file.
      printf '%s\n' "$code" > "$exits-$seed.tmp" && mv "$exits-$seed.tmp" "$exits-$seed"
    ) &
  done
  wait
  exit 0
fi

slot="$1"; run_tag="$2"; ticket="$3"; seed_list="$4"; cores="$5"; memory="$6"; gpus="$7"; limit="$8"
evaluator_py="$9"; staging="${10}"; sessions="${11}"; shift 11
[ "$#" -gt 0 ] || { echo "seed_group: no command" >&2; exit 2; }
slots="${server%/*}/.slots"
exits="$slots/slot-$slot.exit"
for seed in ${seed_list//,/ }; do rm -f "$exits-$seed"; done

bash "$server/run_with_lease.sh" "$cores" "$memory" "$gpus" "$limit" \
  bash "$server/seed_group.sh" --inside "$staging" "$sessions" "$exits" "$seed_list" "$@" \
  > "$slots/slot-$slot.lease.log" 2>&1
lease=$?

for seed in ${seed_list//,/ }; do
  code="$(cat "$exits-$seed" 2>/dev/null || true)"
  if ! [[ "$code" =~ ^[0-9]+$ ]]; then
    code="$lease"; [ "$code" -ne 0 ] || code=1
  fi
  "$evaluator_py" -B "$server/slot_receipts.py" parse --slot "$slot" --run-tag "$run_tag" \
    --ticket "$ticket" --seed "$seed" --exit-code "$code" >> "$staging/seed-$seed/run.log" 2>&1
  printf "run_tag=%s slot=%s ticket=%s seed=%s exit=%s\n" \
    "$run_tag" "$slot" "$ticket" "$seed" "$code" >> "$slots/events.log"
  rm -f "$exits-$seed"
done
