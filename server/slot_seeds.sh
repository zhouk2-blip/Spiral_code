#!/usr/bin/env bash
#
# Run the seed evaluations the protocol makes due, each slot advancing on its own.
#
# `slot_run.sh` launches a slot's due seeds and returns at once, so a seed work
# item finishes when every `execution.json` in its `receipts` exists (one seed
# alone names its receipt in `done_when`). This watches those receipts and
# re-runs `advance` the moment any item is complete, so a slot that finishes
# early starts its next seeds instead of waiting for the slowest slot. How many
# seeds a slot runs together is the campaign's `slot_seed_concurrency`; `advance`
# hands them out, and there is no barrier between slots.
#
# It decides nothing. Every command it runs is a command `advance` handed it,
# and it stops at the first thing it is not meant to do: any work that is not a
# seed, a launch that fails, or a receipt that lands without the protocol moving
# on. Then the orchestrator takes over.
#
# Usage: slot_seeds.sh RUN_TAG [poll_seconds] [stall_seconds]

set -uo pipefail

run_tag=${1:?usage: slot_seeds.sh RUN_TAG [poll_seconds] [stall_seconds]}
poll=${2:-5}
# A node's own time limit is 7200s and the longest formal run on record is
# 6304s, so a receipt that has not landed well past that is a stall, not a slow
# seed. run_with_lease writes a receipt even when it kills the run.
stall=${3:-9000}

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$repo" || exit 1

work=$(mktemp -d) || exit 1
trap 'rm -rf "$work"' EXIT

declare -A pending=()   # work id -> receipt paths of a launched item, joined by the unit separator
declare -A done_ids=()  # work id -> 1 once every receipt landed
sep=$'\x1f'

landed() {  # every receipt of one launched item exists
    local receipt
    local IFS=$sep
    for receipt in $1; do
        [ -e "$receipt" ] || return 1
    done
    return 0
}

stamp() { date -u +%H:%M:%SZ; }

seed_work() {
    python3 - "$1" <<'PY'
import json, sys
try:
    data = json.load(open(sys.argv[1]))
except Exception as exc:                      # noqa: BLE001 - reported by the caller
    print(f'unreadable advance output: {exc}', file=sys.stderr)
    raise SystemExit(2)
for item in data.get('work') or []:
    if item.get('kind') != 'slot':
        continue
    if item.get('step') != 'seed':
        print(f"other:{item.get('step')}:{item.get('id')}")
        continue
    receipts = item.get('receipts') or [item['done_when']]
    print('seed\t' + '\t'.join([item['id'], item['commands'][0], '\x1f'.join(receipts)]))
PY
}

launched=0
while :; do
    python3 src/protocol/graph_policy.py advance --run-tag "$run_tag" \
        > "$work/advance.json" 2> "$work/advance.err"
    status=$?
    # 0 is a completed step, 3 is an agent request waiting. Anything else is real.
    if [ "$status" -ne 0 ] && [ "$status" -ne 3 ]; then
        echo "slot_seeds: advance failed (exit $status)" >&2
        cat "$work/advance.err" >&2
        exit "$status"
    fi

    rows=$(seed_work "$work/advance.json") || exit 2
    due=0
    while IFS= read -r row; do
        [ -n "$row" ] || continue
        case $row in
            other:*)
                # Setup, smoke and finalize stay with the orchestrator: their
                # done_when is prose, and smoke runs in the foreground anyway.
                echo "slot_seeds: $(stamp) ${row#other:} is due and is not a seed; stopping"
                exit 0
                ;;
        esac
        IFS=$'\t' read -r _ id command receipt <<<"$row"
        due=1
        if [ -n "${done_ids[$id]+set}" ]; then
            echo "slot_seeds: $id is due again although its receipt landed; stopping" >&2
            exit 1
        fi
        [ -n "${pending[$id]+set}" ] && continue
        read -r -a argv <<<"$command"
        echo "slot_seeds: $(stamp) launching $id"
        if ! "${argv[@]}"; then
            echo "slot_seeds: launching $id failed" >&2
            exit 1
        fi
        pending[$id]=$receipt
        launched=$((launched + 1))
    done <<<"$rows"

    if [ ${#pending[@]} -eq 0 ]; then
        [ "$due" -eq 0 ] && echo "slot_seeds: $(stamp) no seed work due; ran $launched seed(s)"
        exit 0
    fi

    # Wait for the first receipt to land, then advance again at once.
    waited=0
    while :; do
        moved=0
        for id in "${!pending[@]}"; do
            if landed "${pending[$id]}"; then
                echo "slot_seeds: $(stamp) $id finished"
                done_ids[$id]=1
                unset 'pending['"$id"']'
                moved=1
            fi
        done
        [ "$moved" -eq 1 ] && break
        if [ "$waited" -ge "$stall" ]; then
            echo "slot_seeds: no receipt in ${stall}s from: ${!pending[*]}" >&2
            exit 1
        fi
        sleep "$poll"
        waited=$((waited + poll))
    done
done
