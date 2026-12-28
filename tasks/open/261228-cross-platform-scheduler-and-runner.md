# Cross-Platform Scheduler & Catch-Up Runner (Retire POSIX/macOS-Only Debt)

- **Status:** open
- **Origin:** 2026-12-28 operator direction (hourly turns + nightly rollups split)

## Problem

`scripts/run-catchup.sh` (bash + POSIX lockdir/`kill -0`), `scripts/distill-toas`,
`scripts/install-launchd.sh`, and `launchd/*.plist.tmpl` are currently
POSIX/macOS-only. Scheduling, locking, and catch-up orchestration should not
remain tied to POSIX shells or macOS `launchd`.

## Desired Property

- Move catch-up orchestration (`scan` → `pending` → distill → `reindex`) and
  single-flight locking into a portable Python CLI subcommand (e.g.
  `transcript-tree catchup --mode turns|nightly`) runnable identically on macOS,
  Linux, and Windows.
- Support OS-native scheduler adapters (`launchd`, `systemd` user timers,
  Windows Task Scheduler) invoking the same portable CLI entrypoint.
