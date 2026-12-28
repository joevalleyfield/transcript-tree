#!/usr/bin/env bash
set -euo pipefail

# Idempotent launchd installer for transcript-tree (hourly turns + nightly rollups).
# Usage: scripts/install-launchd.sh [--dry-run] [--uninstall]
# NOTE (cross-platform debt): tracked in tasks/open/261228-cross-platform-scheduler-and-runner.md.

dry_run=0
uninstall=0

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run)
      dry_run=1
      shift
      ;;
    --uninstall)
      uninstall=1
      shift
      ;;
    --help|-h)
      echo "Usage: $0 [--dry-run] [--uninstall]"
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

if [ "$dry_run" -eq 1 ] && [ "$uninstall" -eq 1 ]; then
  echo "Cannot combine --dry-run and --uninstall" >&2
  exit 2
fi

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
runner_path="${repo_root}/scripts/run-catchup.sh"

sanitize_label_part() {
  printf '%s' "$1" | tr '[:upper:]' '[:lower:]' | sed -E 's/[^a-z0-9._-]+/-/g; s/^-+//; s/-+$//'
}

raw_host="${LAUNCHD_HOSTNAME:-$(scutil --get LocalHostName 2>/dev/null || hostname -s)}"
raw_user="${LAUNCHD_USER:-${USER:-$(id -un)}}"
host_part="$(sanitize_label_part "$raw_host")"
user_part="$(sanitize_label_part "$raw_user")"

agents_dir="${LAUNCHD_AGENTS_DIR:-${HOME}/Library/LaunchAgents}"
logs_dir="${LAUNCHD_LOGS_DIR:-${HOME}/Library/Logs}"
working_dir="${TRANSCRIPT_TREE_WORKING_DIR:-${HOME}/Documents}"

escape_sed() {
  printf '%s' "$1" | sed -e 's/[\/&]/\\&/g'
}

jobs=(
  "catchup:${repo_root}/launchd/local.transcript-tree.catchup.plist.tmpl:${logs_dir}/transcript-tree-catchup.log"
  "turns:${repo_root}/launchd/local.transcript-tree.turns.plist.tmpl:${logs_dir}/transcript-tree-turns.log"
)

if [ "$uninstall" -eq 1 ]; then
  uid="$(id -u)"
  for spec in "${jobs[@]}"; do
    IFS=':' read -r job_name _ _ <<< "$spec"
    label="local.${host_part}.${user_part}.transcript-tree.${job_name}"
    plist_path="${agents_dir}/${label}.plist"
    launchctl bootout "gui/${uid}/${label}" 2>/dev/null || true
    rm -f "$plist_path"
    echo "Uninstalled ${label} (${plist_path})"
  done
  exit 0
fi

if [ ! -x "$runner_path" ]; then
  echo "Runner script is missing or not executable: ${runner_path}" >&2
  exit 1
fi

rendered_tmp="$(mktemp "${TMPDIR:-/tmp}/transcript-tree-plist.XXXXXX")"
trap 'rm -f "$rendered_tmp"' EXIT

uid="$(id -u)"
for spec in "${jobs[@]}"; do
  IFS=':' read -r job_name template_path log_path <<< "$spec"
  label="local.${host_part}.${user_part}.transcript-tree.${job_name}"
  plist_path="${agents_dir}/${label}.plist"

  if [ ! -f "$template_path" ]; then
    echo "Missing template: ${template_path}" >&2
    exit 1
  fi

  sed \
    -e "s/__LABEL__/$(escape_sed "$label")/g" \
    -e "s/__RUNNER_PATH__/$(escape_sed "$runner_path")/g" \
    -e "s/__WORKING_DIR__/$(escape_sed "$working_dir")/g" \
    -e "s/__HOME__/$(escape_sed "$HOME")/g" \
    -e "s/__LOG_PATH__/$(escape_sed "$log_path")/g" \
    "$template_path" > "$rendered_tmp"

  plutil -lint "$rendered_tmp" >/dev/null

  if [ "$dry_run" -eq 1 ]; then
    echo "# Label: ${label}"
    echo "# Target: ${plist_path}"
    cat "$rendered_tmp"
    continue
  fi

  mkdir -p "$agents_dir" "$logs_dir"
  cp "$rendered_tmp" "$plist_path"
  chmod 644 "$plist_path"

  launchctl bootout "gui/${uid}/${label}" 2>/dev/null || true
  launchctl bootstrap "gui/${uid}" "$plist_path"
  echo "Installed and bootstrapped ${label} at ${plist_path}"
done
