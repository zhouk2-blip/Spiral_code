#!/usr/bin/env bash
# Finalize locally. GitHub export is an independent, safely retryable command.
# Usage: slot_finalize.sh N run_tag
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
exec python3 -B scripts/node_archive.py finalize "$1" "$2"
