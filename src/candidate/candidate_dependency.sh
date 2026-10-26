#!/usr/bin/env bash
# Resolve the full node declaration, fetch verified wheels, and sync offline.
# Usage: candidate_dependency.sh WORKTREE RUN_TAG 'package requirement'
#        candidate_dependency.sh WORKTREE RUN_TAG --remove PACKAGE
#        candidate_dependency.sh WORKTREE RUN_TAG --sync [--offline]
set -euo pipefail
repo="$(git rev-parse --show-toplevel)"
cd "$repo"

evaluator_py="$repo/.evaluator-venv/bin/python"
[ -x "$evaluator_py" ] || { echo "candidate_dependency: Evaluator Python is missing" >&2; exit 1; }
exec "$evaluator_py" "$repo/src/candidate/candidate_environment.py" "$@"
