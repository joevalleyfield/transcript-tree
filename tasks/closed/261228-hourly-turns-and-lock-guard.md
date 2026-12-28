# Split Hourly Turn Distillation (`:05`) from Nightly Rollups (`23:35`) + Overlap Lock

- **Status:** closed (2026-12-28)

## Summary

- Extended `scripts/run-catchup.sh` with `--mode nightly|turns` and a
  non-blocking lockdir (`.catchup.lock`) with stale-PID recovery so overlapping
  runs skip cleanly instead of racing on `inventory.json` / `search.sqlite`.
- Added `launchd/local.transcript-tree.turns.plist.tmpl` (hourly `:05`) and
  shifted `launchd/local.transcript-tree.catchup.plist.tmpl` to `23:35` (offset
  from `:05` and ahead of `23:49` nightly review); updated `scripts/install-launchd.sh`
  to manage both agents idempotently.
- Logged POSIX/macOS-only runner & scheduler debt in
  `tasks/open/261228-cross-platform-scheduler-and-runner.md`.

## Verification

- `./scripts/check` (`ruff`, `pytest` 100% coverage, `uv build`).
