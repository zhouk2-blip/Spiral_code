#!/usr/bin/env bash
# Publish one completed Research Ticket and record it in the evidence ledger.
# Usage: slot_finalize.sh N run_tag
#
# Restart-safe: the Finalization Marker records the durable intent before the
# artifacts move, so a crash between steps resumes instead of double-recording.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
N="$1"; run_tag="$2"; repo="$PWD"; WT=".worktrees/slot-$N"
staging="$WT/runs/staging"; ticket_file=".slots/slot-$N.ticket.json"
marker=".slots/slot-$N.finalized.json"
[ -s "$ticket_file" ] || { echo "slot_finalize: missing reserved ticket" >&2; exit 1; }

# Derive the replicas and their receipts from the evaluator's own output.
python3 scripts/graph_policy.py assemble --run-tag "$run_tag" --slot "$N" \
  > "$staging/assembled.json"

ticket_id="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["ticket"]["ticket_id"])' "$ticket_file")"
node_id="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["node_id"])' "$staging/assembled.json")"
node_dir="runs/$run_tag/nodes/$node_id"

if [ ! -f "$marker" ]; then
  git -C "$WT" add -A
  git -C "$WT" commit --allow-empty -m "$ticket_id: $node_id" >/dev/null
  printf '{"run_tag":"%s","slot":%s,"ticket_id":"%s","node_id":"%s","phase":"prepared"}\n' \
    "$run_tag" "$N" "$ticket_id" "$node_id" > "$marker"
fi

if [ ! -d "$node_dir" ]; then
  mkdir -p "$(dirname "$node_dir")"
  git -C "$WT" rev-parse HEAD > "$staging/source.sha"
  git -C "$WT" symbolic-ref --short HEAD > "$staging/source.ref"
  cp "$WT/optimize.py" "$staging/optimize.py"
  cp -a "$staging" "$node_dir"
  rm -rf "$node_dir/.venv"
fi
python3 -c 'import json,sys;p=sys.argv[1];d=json.load(open(p));d["phase"]="artifact_published";json.dump(d,open(p,"w"))' "$marker"

python3 scripts/graph_policy.py record --run-tag "$run_tag" \
  --ticket "$ticket_id" --input "$node_dir/result.json"

git worktree remove --force "$WT"
# Keep the node branch: child tickets branch from its source.ref, and `git push --all` publishes it.
rm -f "$marker" "$ticket_file" ".slots/slot-$N.state"
echo "slot_finalize ok: slot=$N ticket=$ticket_id node=$node_id"
