# Cross-Platform Scheduler & Catch-Up Runner (Retire POSIX/macOS-Only Debt)

- **Status:** closed (2026-12-30)
- **Origin:** 2026-12-28 operator direction (hourly turns + nightly rollups split)

## Summary

Replaced the POSIX/macOS-only catch-up runner and scheduler assumption with
portable Python CLI surfaces while retaining existing shell scripts for backward
compatibility:

- Replaced bare `import fcntl` in `src/transcript_tree/ledger.py` with a
  cross-platform `file_lock()` helper supporting POSIX `fcntl.flock` and Windows
  `msvcrt.locking`.
- Added `src/transcript_tree/catchup.py` and CLI subcommands
  `transcript-tree distill` and `transcript-tree catchup --mode turns|nightly`
  (`src/transcript_tree/cli.py`) for portable `scan -> pending -> distill ->
  reindex` orchestration, single-flight non-blocking `.catchup.lock` locking,
  temp-dir TOAS session rendering, multi-target failover, and rotating
  `--log-file` / `--tee-log` output.
- Added `src/transcript_tree/service.py` and `transcript-tree service
  install|status|uninstall` (`--backend auto|launchd|systemd|windows`,
  `--job all|nightly|turns`) supporting macOS `launchd`, Linux `systemd` user
  services/timers, and Windows Task Scheduler XML tasks, plus
  `src/transcript_tree/__main__.py`.
- Added unit and CLI tests in `tests/test_service.py` and documented the
  portable commands in `README.md`.

## Verification

- `./scripts/check`: `ruff format --check` (22 files), `ruff check`, `pytest`
  (65 passed, `100.00%` statement and branch coverage across 2978 statements /
  1128 branches), and `uv build`.
