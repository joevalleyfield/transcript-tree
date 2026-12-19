#!/usr/bin/env bash
set -euo pipefail

# Nightly catch-up runner for transcript-tree:
# 1. `transcript-tree scan`
# 2. `transcript-tree pending --json` gating
# 3. `scripts/distill-toas` (unbounded) for auto (`turn`/`session`/`day`) and period (`weekly`/`monthly`) rollups
# 4. `transcript-tree reindex` to keep `search.sqlite` current

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
transcript_tree_bin="${TRANSCRIPT_TREE_BIN:-transcript-tree}"
distill_script="${DISTILL_TOAS_SCRIPT:-${repo_root}/scripts/distill-toas}"
state_root="${TRANSCRIPT_TREE_STATE_ROOT:-${HOME}/.local/state/transcript-tree}"

timestamp() {
  date -u '+%Y-%m-%dT%H:%M:%SZ'
}

echo "[$(timestamp)] Starting transcript-tree catch-up: state_root=${state_root}"

"$transcript_tree_bin" scan --state-root "$state_root"

pending_counts() {
  "$transcript_tree_bin" pending --state-root "$state_root" --json | python3 -c '
import json, sys
p = json.load(sys.stdin)
s = p.get("summary", {})
turns = max(0, int(s.get("pending_turn_count", 0)))
sessions = max(0, int(s.get("total_work_sessions", 0)) - int(s.get("done_sessions", 0)))
days = max(0, int(s.get("pending_day_count", s.get("pending_group_count", 0))))
weekly = max(0, int(s.get("pending_weekly_count", 0)))
monthly = max(0, int(s.get("pending_monthly_count", 0)))
print(turns + sessions + days, weekly, monthly)
'
}

read -r auto_pending weekly_pending monthly_pending < <(pending_counts)
pending_total=$((auto_pending + weekly_pending + monthly_pending))

if [ "$pending_total" -eq 0 ]; then
  echo "[$(timestamp)] No pending work; skipping distill-toas."
else
  default_toas_config="${XDG_CONFIG_HOME:-${HOME}/.config}/transcript-tree/toas.toml"
  toas_config="${TRANSCRIPT_TREE_TOAS_CONFIG:-}"
  if [ -z "$toas_config" ] && [ -f "$default_toas_config" ]; then
    toas_config="$default_toas_config"
  fi
  distill_args=(--state-root "$state_root")
  if [ -n "$toas_config" ]; then
    distill_args+=(--toas-config-file "$toas_config")
  fi
  if [ -n "${TRANSCRIPT_TREE_TOAS_TARGETS:-}" ]; then
    distill_args+=(--targets "$TRANSCRIPT_TREE_TOAS_TARGETS")
  fi

  if [ "$auto_pending" -gt 0 ]; then
    echo "[$(timestamp)] Found ${auto_pending} pending item(s); invoking distill-toas (unbounded)."
    "$distill_script" "${distill_args[@]}"
    read -r _ weekly_pending monthly_pending < <(pending_counts)
  fi

  if [ "$weekly_pending" -gt 0 ]; then
    echo "[$(timestamp)] Found ${weekly_pending} pending weekly rollup(s); invoking distill-toas --stage weekly."
    "$distill_script" "${distill_args[@]}" --stage weekly
  fi

  if [ "$monthly_pending" -gt 0 ]; then
    echo "[$(timestamp)] Found ${monthly_pending} pending monthly rollup(s); invoking distill-toas --stage monthly."
    "$distill_script" "${distill_args[@]}" --stage monthly
  fi
fi

echo "[$(timestamp)] Rebuilding search index: ${state_root}/search.sqlite"
"$transcript_tree_bin" reindex --state-root "$state_root"
echo "[$(timestamp)] Completed transcript-tree catch-up."
