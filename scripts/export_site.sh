#!/usr/bin/env bash
# Export the campaign record as a static site (GitHub Pages ready).
# Usage: export_site.sh [--out DIR] [--run-tag NAME ...] [--default-run NAME] [--inline] [--title TEXT]
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"
python_bin="${HACO_DASHBOARD_PYTHON:-python3}"

cd "$repo_root"
exec "$python_bin" dashboard/export_site.py --repo "$repo_root" "$@"
