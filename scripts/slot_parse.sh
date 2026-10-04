#!/usr/bin/env bash
# Persist and validate the completed process exit against its reserved ticket.
# Usage: slot_parse.sh N run_tag seed exit_code
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
evaluator_py="$PWD/.evaluator-venv/bin/python"
[ -x "$evaluator_py" ] || { echo "slot_parse: missing Evaluator venv" >&2; exit 1; }
"$evaluator_py" -B scripts/slot_receipts.py parse --slot "$1" --run-tag "$2" --seed "$3" --exit-code "$4"
