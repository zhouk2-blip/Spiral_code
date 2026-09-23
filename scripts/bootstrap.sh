#!/usr/bin/env bash
# Start one campaign from a versioned settings artifact.
# Usage: bootstrap.sh run_tag=NAME settings=PATH [smoke=on|off]
#
# Bootstrap builds the separate Candidate and Evaluator environments, validates
# and freezes the campaign settings through the Campaign module, and creates one
# Execution Slot per assigned GPU. It holds no stage policy of its own: batch
# sizes, seeds, and timeouts live in the settings artifact.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

UV_BIN="$(command -v uv || true)"
if [ -z "$UV_BIN" ] && [ -x "${HOME}/.local/bin/uv" ]; then UV_BIN="${HOME}/.local/bin/uv"; fi
[ -n "$UV_BIN" ] || { echo "bootstrap: uv is required" >&2; exit 1; }
PYTHON_SPEC="3.10"
TORCH_INDEX="${TORCH_INDEX_URL:-https://download.pytorch.org/whl/cu121}"

run_tag=""; settings=""; smoke=on
for kv in "$@"; do
  case "$kv" in
    run_tag=*) run_tag="${kv#*=}" ;;
    settings=*) settings="${kv#*=}" ;;
    smoke=*) smoke="${kv#*=}" ;;
    *) echo "bootstrap: unknown argument $kv" >&2; exit 2 ;;
  esac
done
[[ "$run_tag" =~ ^[A-Za-z0-9._-]+$ ]] \
  || { echo "bootstrap: run_tag must use letters, digits, dot, underscore, hyphen" >&2; exit 2; }
[ -s "$settings" ] || { echo "bootstrap: settings=PATH is required" >&2; exit 2; }
[ -n "${SLURM_JOB_ID:-}" ] && command -v srun >/dev/null 2>&1 \
  || { echo "bootstrap: requires an active Slurm allocation and srun" >&2; exit 2; }
[ "$(git branch --show-current)" = agent/root ] \
  || { echo "bootstrap: checkout agent/root first" >&2; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "bootstrap: working tree must be clean" >&2; exit 1; }
[ ! -e "runs/$run_tag" ] || { echo "bootstrap: runs/$run_tag already exists" >&2; exit 1; }
campaign_root="runs/$run_tag"

# 1. Trusted Evaluator environment. It is never mounted for a Candidate.
if [ ! -x .evaluator-venv/bin/python ]; then
  "$UV_BIN" venv --python "$PYTHON_SPEC" .evaluator-venv
fi
VIRTUAL_ENV=.evaluator-venv "$UV_BIN" pip install --quiet -r requirements-evaluator.txt
.evaluator-venv/bin/python -c 'import poli,tdc,rdkit,numpy'

# 2. Content-addressed wheelhouse and the public Candidate base environment.
mkdir -p "$campaign_root"
wheel_download="$(mktemp -d "${TMPDIR:-/tmp}/haco-base-wheels.XXXXXX")"
cleanup_wheel_download() {
  case "$wheel_download" in
    "${TMPDIR:-/tmp}"/haco-base-wheels.*) rm -rf -- "$wheel_download" ;;
  esac
}
trap cleanup_wheel_download EXIT
.evaluator-venv/bin/python -m pip --isolated download --quiet --only-binary=:all: \
  --index-url https://pypi.org/simple --extra-index-url "$TORCH_INDEX" \
  --dest "$wheel_download" -r requirements-candidate.txt
.evaluator-venv/bin/python scripts/wheelhouse.py ingest "$wheel_download" \
  "$campaign_root/wheelhouse" >/dev/null
.evaluator-venv/bin/python scripts/wheelhouse.py verify "$campaign_root/wheelhouse" >/dev/null

"$UV_BIN" venv --clear --python "$PYTHON_SPEC" .candidate-base-venv
VIRTUAL_ENV=.candidate-base-venv "$UV_BIN" pip install --quiet --no-index \
  --find-links "$campaign_root/wheelhouse/index" -r requirements-candidate.txt
VIRTUAL_ENV=.candidate-base-venv "$UV_BIN" pip freeze > "$campaign_root/base.lock"
[ -s "$campaign_root/base.lock" ] || { echo "bootstrap: base.lock is empty" >&2; exit 1; }
.evaluator-venv/bin/python scripts/wheelhouse.py verify-lock \
  "$campaign_root/base.lock" "$campaign_root/wheelhouse" >/dev/null
.evaluator-venv/bin/python prepare.py

# 3. Check the assigned GPUs really exist before the settings are frozen.
command -v nvidia-smi >/dev/null 2>&1 || { echo "bootstrap: nvidia-smi is required" >&2; exit 1; }
nvidia-smi --query-gpu=index,name,memory.total --format=csv,noheader > "$campaign_root/gpu_inventory.csv"
.evaluator-venv/bin/python - "$settings" "$campaign_root/gpu_inventory.csv" <<'PY'
import json, sys
settings = json.load(open(sys.argv[1]))
present = {int(line.split(",")[0]) for line in open(sys.argv[2]) if line.strip()}
missing = sorted(set(int(i) for i in settings["assigned_gpu_ids"]) - present)
if missing:
    raise SystemExit(f"bootstrap: assigned_gpu_ids {missing} are not present on this node")
PY

# 4. Validate and freeze the settings; this creates the slots and the snapshot.
.evaluator-venv/bin/python scripts/graph_policy.py init --run-tag "$run_tag" --settings "$settings"
.evaluator-venv/bin/python scripts/research_catalog.py --run-tag "$run_tag" initialize

if [ "$smoke" = on ]; then
  echo "bootstrap: run 'scripts/slot_run.sh <slot> $run_tag <seed> --smoke' on the first node"
  echo "bootstrap: the first normal smoke evaluation validates CUDA and the Candidate path"
fi
echo "bootstrap ok: run_tag=$run_tag settings=$settings"
