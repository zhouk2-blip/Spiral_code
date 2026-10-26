#!/usr/bin/env bash
# Export the campaign record and publish it to the GitHub Pages repository in one step.
# Usage: publish_site.sh [--dry-run] [src/dashboard/export_site.py options...]
#
# The site checkout (SPIRAL_SITE_DIR, default ./site) is a clone of
# SPIRAL_SITE_REMOTE; it is cloned on first use. `graph_policy.py close-round`
# runs this after every closed round, and the daily schedule catches up on
# anything a failed run missed. An export that changes nothing but the
# generation timestamp is discarded, so only a moved research record commits.
# A commit whose push failed is pushed on the next run. --dry-run exports and
# prints the change without committing. The record is published per node;
# --inline (one site-data.js) is refused because it outgrows GitHub's file limit.
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"
site_dir="${SPIRAL_SITE_DIR:-$repo_root/site}"
site_remote="${SPIRAL_SITE_REMOTE:-git@github.com:zhouk2-blip/Spiral-site.git}"
site_branch="${SPIRAL_SITE_BRANCH:-main}"
site_title="${SPIRAL_SITE_TITLE:-SPIRAL campaign}"

dry_run=0
export_args=()
for arg in "$@"; do
  case "$arg" in
    --dry-run) dry_run=1 ;;
    --inline)
      echo "publish_site: --inline writes one site-data.js over GitHub's 100 MB file limit; publish the per-node export" >&2
      exit 2 ;;
    --title|--title=*) site_title="" ; export_args+=("$arg") ;;
    *) export_args+=("$arg") ;;
  esac
done
[ -z "$site_title" ] || export_args=(--title "$site_title" ${export_args[@]+"${export_args[@]}"})

log() { echo "publish_site: $*"; }

if [ ! -d "$site_dir/.git" ]; then
  log "cloning $site_remote into $site_dir"
  git clone --quiet --branch "$site_branch" "$site_remote" "$site_dir"
fi

# One publisher at a time. A round close waits for a running publish rather than
# skipping, so the newest round is exported after the older one finishes.
exec 9>"$site_dir/.git/publish_site.lock"
flock -w "${SPIRAL_SITE_LOCK_WAIT:-1500}" 9 || { log "another publish held the lock too long; skipping"; exit 0; }

site_git() { git -C "$site_dir" "$@"; }

current="$(site_git symbolic-ref --short HEAD)"
[ "$current" = "$site_branch" ] || { log "site checkout is on $current, expected $site_branch" >&2; exit 1; }

site_git fetch --quiet origin "$site_branch"
if ! site_git merge --ff-only --quiet "origin/$site_branch" 2>/dev/null; then
  log "site checkout has diverged from origin/$site_branch; resolve it by hand" >&2
  exit 1
fi

# A Slurm scrontab login shell can resolve python3 to the system 3.6, which
# cannot import the dashboard; prefer the repository's own interpreter.
python_bin="${HACO_DASHBOARD_PYTHON:-python3}"
[ -n "${HACO_DASHBOARD_PYTHON:-}" ] || [ ! -x "$repo_root/.evaluator-venv/bin/python" ] \
  || python_bin="$repo_root/.evaluator-venv/bin/python"
(cd "$repo_root" && "$python_bin" src/dashboard/export_site.py --repo "$repo_root" \
  --out "$site_dir" ${export_args[@]+"${export_args[@]}"})

# GitHub rejects any file over 100 MB, and once committed it blocks every push.
oversized="$(find "$site_dir" -path "$site_dir/.git" -prune -o -type f -size +95M -print)"
if [ -n "$oversized" ]; then
  log "refusing to commit files over 95 MB: $oversized" >&2
  exit 1
fi

# Every export restamps generated_at (site-config.js and each state.json) and
# index.html pins its assets to a digest over that stamp; none of that alone is
# a reason to publish. sed without /g strips only the first, top-level stamp.
normalize() { sed -E 's/"generated_at":"[^"]*",?//; s/\?v=[0-9a-f]+//g'; }
only_stamp_changed() {
  local path status
  while IFS=$'\t' read -r status path; do
    [ "$status" = "M" ] || return 1
    case "$path" in site-config.js|index.html|data/*/state.json) ;; *) return 1 ;; esac
    [ "$(site_git show "HEAD:$path" | normalize)" = "$(normalize < "$site_dir/$path")" ] || return 1
  done < <(site_git diff --cached --name-status)
}

site_git add -A
if only_stamp_changed; then
  site_git reset --quiet
  site_git checkout --quiet -- .
  log "research record unchanged; nothing to commit"
elif [ "$dry_run" -eq 1 ]; then
  site_git diff --cached --stat | tail -n 1
  site_git reset --quiet
  log "dry run: export left uncommitted in $site_dir"
  exit 0
else
  site_git commit --quiet -m "Update campaign record ($(date '+%Y-%m-%d %H:%M %Z'))"
  log "committed $(site_git rev-parse --short HEAD): $(site_git show --stat --format= HEAD | tail -n 1)"
fi

[ "$dry_run" -eq 1 ] && exit 0

ahead="$(site_git rev-list --count "origin/$site_branch..HEAD")"
if [ "$ahead" -gt 0 ]; then
  site_git push --quiet origin "HEAD:$site_branch"
  log "pushed $ahead commit(s) to $site_remote"
fi
