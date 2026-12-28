#!/usr/bin/env bash
set -euo pipefail

# Runner for transcript-tree scheduled catch-up:
#   --mode nightly (default): scan -> auto (turn/session/day) + weekly + monthly -> reindex
#   --mode turns:             scan -> distill-toas --stage turn -> reindex (only if turns ran)
#
# Guarded by a non-blocking lockdir with stale-PID recovery so overlapping
# hourly/nightly runs skip cleanly instead of racing on state files.
# NOTE (cross-platform debt): tracked in tasks/open/261228-cross-platform-scheduler-and-runner.md.

mode="nightly"
while [ $# -gt 0 ]; do
  case "$1" in
    --mode)
      mode="${2:-}"
      shift 2
      ;;
    --help|-h)
      echo "Usage: $0 [--mode nightly|turns]"
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

case "$mode" in
  nightly|turns) ;;
  *)
    echo "Unsupported --mode: ${mode} (expected nightly or turns)" >&2
    exit 2
    ;;
esac

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
transcript_tree_bin="${TRANSCRIPT_TREE_BIN:-transcript-tree}"
distill_script="${DISTILL_TOAS_SCRIPT:-${repo_root}/scripts/distill-toas}"
state_root="${TRANSCRIPT_TREE_STATE_ROOT:-${HOME}/.local/state/transcript-tree}"

timestamp() {
  date -u '+%Y-%m-%dT%H:%M:%SZ'
}

mkdir -p "$state_root"
lock_dir="${state_root}/.catchup.lock"
lock_pid_file="${lock_dir}/pid"

acquire_lock() {
  if mkdir "$lock_dir" 2>/dev/null; then
    printf '%s\n' "$$" > "$lock_pid_file"
    return 0
  fi
  if [ -f "$lock_pid_file" ]; then
    old_pid="$(cat "$lock_pid_file" 2>/dev/null || true)"
    if [ -n "$old_pid" ] && kill -0 "$old_pid" 2>/dev/null; then
      echo "[$(timestamp)] Another transcript-tree catch-up (pid ${old_pid}) is already running; skipping (${mode})."
      return 1
    fi
  fi
  rm -rf "$lock_dir"
  if mkdir "$lock_dir" 2>/dev/null; then
    printf '%s\n' "$$" > "$lock_pid_file"
    return 0
  fi
  echo "[$(timestamp)] Could not acquire catch-up lock (${lock_dir}); skipping (${mode})."
  return 1
}

if ! acquire_lock; then
  exit 0
fi
trap 'rm -rf "$lock_dir"' EXIT

echo "[$(timestamp)] Starting transcript-tree catch-up (${mode}): state_root=${state_root}"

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
print(turns, turns + sessions + days, weekly, monthly)
'
}

build_distill_args() {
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
}

read -r turn_pending auto_pending weekly_pending monthly_pending < <(pending_counts)

if [ "$mode" = "turns" ]; then
  if [ "$turn_pending" -eq 0 ]; then
    echo "[$(timestamp)] No pending turns; skipping distill-toas."
    echo "[$(timestamp)] Completed transcript-tree catch-up (turns)."
    exit 0
  fi
  build_distill_args
  echo "[$(timestamp)] Found ${turn_pending} pending turn(s); invoking distill-toas --stage turn."
  "$distill_script" "${distill_args[@]}" --stage turn
  echo "[$(timestamp)] Rebuilding search index: ${state_root}/search.sqlite"
  "$transcript_tree_bin" reindex --state-root "$state_root"
  echo "[$(timestamp)] Completed transcript-tree catch-up (turns)."
  exit 0
fi

pending_total=$((auto_pending + weekly_pending + monthly_pending))

if [ "$pending_total" -eq 0 ]; then
  echo "[$(timestamp)] No pending work; skipping distill-toas."
else
  build_distill_args

  if [ "$auto_pending" -gt 0 ]; then
    echo "[$(timestamp)] Found ${auto_pending} pending item(s); invoking distill-toas (unbounded)."
    "$distill_script" "${distill_args[@]}"
    read -r _ _ weekly_pending monthly_pending < <(pending_counts)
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
echo "[$(timestamp)] Completed transcript-tree catch-up (nightly)."
