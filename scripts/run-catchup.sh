#!/usr/bin/env bash
set -euo pipefail

# Nightly catch-up runner for transcript-tree:
# 1. `transcript-tree scan`
# 2. `transcript-tree pending --json` gating
# 3. `scripts/distill-toas` (unbounded) when pending work exists

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
transcript_tree_bin="${TRANSCRIPT_TREE_BIN:-transcript-tree}"
distill_script="${DISTILL_TOAS_SCRIPT:-${repo_root}/scripts/distill-toas}"
state_root="${TRANSCRIPT_TREE_STATE_ROOT:-${HOME}/.local/state/transcript-tree}"

timestamp() {
  date -u '+%Y-%m-%dT%H:%M:%SZ'
}

echo "[$(timestamp)] Starting transcript-tree catch-up: state_root=${state_root}"

"$transcript_tree_bin" scan --state-root "$state_root"

pending_total="$("$transcript_tree_bin" pending --state-root "$state_root" --json | python3 -c '
import json, sys
p = json.load(sys.stdin)
s = p.get("summary", {})
turns = max(0, int(s.get("pending_turn_count", 0)))
sessions = max(0, int(s.get("total_work_sessions", 0)) - int(s.get("done_sessions", 0)))
groups = max(0, int(s.get("pending_group_count", 0)))
weekly = max(0, int(s.get("pending_weekly_count", 0)))
monthly = max(0, int(s.get("pending_monthly_count", 0)))
print(turns + sessions + groups + weekly + monthly)
')"

if [ "$pending_total" -eq 0 ]; then
  echo "[$(timestamp)] No pending work; skipping distill-toas."
  exit 0
fi

echo "[$(timestamp)] Found ${pending_total} pending item(s); invoking distill-toas (unbounded)."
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
"$distill_script" "${distill_args[@]}"
echo "[$(timestamp)] Completed transcript-tree catch-up."
