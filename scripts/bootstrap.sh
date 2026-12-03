#!/usr/bin/env bash
# Prepare the shared environments and corpus, then return the campaign's next work.
set -euo pipefail

usage='Usage: scripts/bootstrap.sh run_tag=NAME [settings=PATH]
       scripts/bootstrap.sh --run-tag NAME [--settings PATH]
       scripts/bootstrap.sh NAME [PATH]'
bad_args() {
    printf '%s\n%s\n' "$1" "$usage" >&2
    exit 2
}

run_tag=''
settings_arg=''
while (( $# )); do
    case $1 in
        -h|--help) echo "$usage"; exit 0 ;;
        run_tag=*|settings=*) key=${1%%=*}; value=${1#*=} ;;
        --run-tag|-run_tag|--settings)
            key=run_tag
            [[ $1 != --settings ]] || key=settings
            (( $# >= 2 )) || bad_args "Missing value for $1"
            shift
            value=$1 ;;
        -*) bad_args "Unknown argument: $1" ;;
        *) key=run_tag; [[ -z $run_tag ]] || key=settings; value=$1 ;;
    esac
    [[ -n $value ]] || bad_args "Missing value for $key"
    if [[ $key == run_tag ]]; then
        [[ -z $run_tag ]] || bad_args 'Supply one run tag.'
        run_tag=$value
    else
        [[ -z $settings_arg ]] || bad_args 'Supply one settings file.'
        settings_arg=$value
    fi
    shift
done
[[ $run_tag =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]] || bad_args 'Supply a valid run tag.'

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
runs_dir=$(realpath -m -- "${SPIRAL_RUNS_DIR:-$repo/runs}")
settings=
if [[ -n $settings_arg || ! -f "$runs_dir/$run_tag/campaign.json" ]]; then
    settings=$(realpath -m -- "${settings_arg:-$repo/config/campaign_settings.example.json}")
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
"${campaign[@]}" advance

# Both clients start in the checkout so they can load its project subagents.
printf -v archive_arg '%q' "${runs_dir#"$repo"/}"
prompt="Run campaign $run_tag using the project subagents. Follow src/tool/program.md. Begin by running .evaluator-venv/bin/python spiral.py $run_tag --runs-dir $archive_arg advance"
{
    printf '\nContinue campaign %s in either client from this checkout\n  cd -- %q\n' "$run_tag" "$repo"
    for client in claude codex; do
        printf '  '
        if [[ -n ${SPIRAL_RUNS_DIR:-} ]]; then
            printf 'SPIRAL_RUNS_DIR=%q ' "$runs_dir"
        fi
        printf '%s' "$client"
        if [[ $runs_dir/$run_tag != "$repo/"* ]]; then
            printf ' --add-dir %q --' "$runs_dir/$run_tag"
        fi
        printf ' %s\n' "${prompt@Q}"
    done
} >&2
