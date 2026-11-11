#!/usr/bin/env bash
# Finalize on the server: archive, record, release the slot. Nothing is pushed to GitHub.
# Usage: slot_finalize.sh N run_tag
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
evaluator_py="$PWD/.evaluator-venv/bin/python"
[ -x "$evaluator_py" ] || { echo "slot_finalize: missing Evaluator venv" >&2; exit 1; }
exec "$evaluator_py" -B scripts/node_archive.py finalize "$1" "$2"
