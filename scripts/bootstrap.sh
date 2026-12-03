#!/usr/bin/env bash
# Prepare the shared environments and corpus, then return the campaign's next work.
set -euo pipefail

usage='Usage: scripts/bootstrap.sh RUN_TAG [SETTINGS.json]'
if [[ ${1:-} == --help || ${1:-} == -h ]]; then
    echo "$usage"
    exit 0
fi
if (( $# < 1 || $# > 2 )) || [[ ! $1 =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]]; then
    echo "$usage" >&2
    exit 2
fi

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
run_tag=$1
runs_dir=$(realpath -m -- "${SPIRAL_RUNS_DIR:-$repo/runs}")
settings=
if [[ $# == 2 || ! -f "$runs_dir/$run_tag/campaign.json" ]]; then
    settings=$(realpath -m -- "${2-$repo/config/campaign_settings.example.json}")
    [[ -r "$settings" && -f "$settings" ]] || { echo "Cannot read settings: $settings" >&2; exit 2; }
fi
command -v uv >/dev/null || { echo 'Install uv and make it available on PATH.' >&2; exit 1; }
cd -- "$repo"

# Campaigns in the same checkout share both environments and the prepared corpus.
mkdir -p .scratch
(
    flock --exclusive 9
    for role in evaluator optimizer; do
        venv=".$role-venv"
        if [[ ! -x "$venv/bin/python" ]]; then
            uv venv --python 3.10 "$venv"
        fi
        if ! "$venv/bin/python" -I -c 'import sys; sys.exit(sys.version_info[:2] != (3, 10))'; then
            echo "$venv must use Python 3.10." >&2
            exit 1
        fi
        uv pip install --python "$venv/bin/python" -r "requirements-$role.txt"
    done
    .evaluator-venv/bin/python -m src.evaluator.prepare
) 9>.scratch/bootstrap.lock >&2

campaign=(.evaluator-venv/bin/python spiral.py "$run_tag" --runs-dir "$runs_dir")
if [[ -n $settings ]]; then
    "${campaign[@]}" init --settings "$settings" >/dev/null
fi
exec "${campaign[@]}" advance
