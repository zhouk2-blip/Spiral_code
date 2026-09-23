#!/usr/bin/env bash
# Persist and validate the completed process exit against its reserved ticket.
# Usage: slot_parse.sh N run_tag seed exit_code
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
python3 -B scripts/slot_receipts.py parse --slot "$1" --run-tag "$2" --seed "$3" --exit-code "$4"
