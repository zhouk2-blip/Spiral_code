#!/usr/bin/env bash
# Export the campaign record as a static site (GitHub Pages ready).
# Usage: export_site.sh [--out DIR] [--run-tag NAME ...] [--default-run NAME] [--inline] [--title TEXT]
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"
# A Slurm scrontab login shell can resolve python3 to the system 3.6, which
# cannot import the dashboard; prefer the repository's own interpreter.
python_bin="${HACO_DASHBOARD_PYTHON:-}"
if [ -z "$python_bin" ]; then
  python_bin=python3
  [ -x "$repo_root/.evaluator-venv/bin/python" ] && python_bin="$repo_root/.evaluator-venv/bin/python"
fi

cd "$repo_root"
exec "$python_bin" src/dashboard/export_site.py --repo "$repo_root" "$@"
