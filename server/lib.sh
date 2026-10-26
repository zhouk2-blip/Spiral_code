# Shared helpers for the server/ scripts. Call them after `cd` to the repository root.
# Each helper takes the calling script's name for its error messages.

# evaluator_py: the trusted Evaluator interpreter, which every protocol check runs under.
require_evaluator() {
  evaluator_py="$PWD/.evaluator-venv/bin/python"
  [ -x "$evaluator_py" ] || { echo "$1: missing Evaluator venv" >&2; exit 1; }
}

# UV_BIN: uv from PATH, or the per-user install that login shells on MSI may not put on PATH.
require_uv() {
  UV_BIN="$(command -v uv || true)"
  if [ -z "$UV_BIN" ] && [ -x "${HOME}/.local/bin/uv" ]; then UV_BIN="${HOME}/.local/bin/uv"; fi
  [ -n "$UV_BIN" ] || { echo "$1: uv is required" >&2; exit 1; }
  # Copy packages out of uv's shared cache instead of hardlinking them: a Candidate
  # that edits its own site-packages must never edit files other environments share.
  export UV_LINK_MODE=copy
}

# Arguments for the campaign base wheelhouse plus an optional node wheelhouse:
#   install_args           uv pip install sources
#   wheelhouse_args        wheelhouses for `wheelhouse.py verify-lock`
#   package_manifest_args  --package-manifest flags for evaluate.py
# Usage: wheelhouse_args BASE_WHEELHOUSE [NODE_WHEELHOUSE]
wheelhouse_args() {
  install_args=(--quiet --no-index --find-links "$1/index")
  wheelhouse_args=("$1")
  package_manifest_args=(--package-manifest "$1/manifest.json")
  if [ -n "${2:-}" ] && [ -s "$2/manifest.json" ]; then
    install_args+=(--find-links "$2/index")
    wheelhouse_args+=("$2")
    package_manifest_args+=(--package-manifest "$2/manifest.json")
  fi
}
