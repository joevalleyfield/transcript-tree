Filed as: 261204-launchd-catchup-template
FKA:
AKA:
Legacy index:

keywords: launchd, schedule, distill-toas, catchup, host-ops

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261203-unbounded-distill-default

# Provide standalone launchd catch-up template and installer

Give `transcript-tree` a standalone, host-portable `launchd` template, runner, and installer for nightly `scan` + unbounded `distill-toas` catch-up so it runs directly on the host without agent-harness proxy interference.

## Current Reality
`transcript-tree` has `scripts/distill-toas` (unbounded by default as of `261203-unbounded-distill-default`), but nightly catch-up is triggered via interactive/agent sessions, where Antigravity's `HTTP_PROXY=http://127.0.0.1:57921` blocks `toas` from reaching `http://localhost:8080/v1/chat/completions` (`403 Forbidden: Port 8080 not allowed for HTTP`).

## Desired Reality
`Projects/transcript-tree` contains a standalone `launchd` plist template, a runner script, and an idempotent installer (`--dry-run` and `--uninstall` supported) that renders a host/user-scoped label (`local.<hostname>.<user>.transcript-tree.catchup`) into `~/Library/LaunchAgents/` when explicitly approved.

## Gap Analysis
- No `launchd/` template exists in `Projects/transcript-tree`.
- No runner script chains `transcript-tree scan`, `transcript-tree pending` gating, and unbounded `scripts/distill-toas` with `WorkingDirectory` `/Users/tim/Documents`.
- No idempotent `install-launchd.sh` renders `<hostname>`/`<user>`, validates with `plutil -lint`, and supports `--dry-run` / `--uninstall`.

## Known Facts / Assumptions / Unknowns
- **Fact:** `scripts/distill-toas` runs `toas` in the current working directory (expects `/Users/tim/Documents` so `/Users/tim/Documents/.toas` is used).
- **Fact:** `scripts/distill-toas` defaults to unbounded `--count` per `261203-unbounded-distill-default`.
- **Fact:** `~/Library/LaunchAgents/` runs in the per-user GUI domain (`gui/<uid>`).

## Investigations
- Check `scripts/distill-toas` and `tests/` conventions in `Projects/transcript-tree`.

## Models / Forecasts / Risks
- Running `launchctl bootstrap` during tests or unapproved agent runs would mutate host state; `--dry-run` and explicit user-approval gating prevent unintended side effects.

## Transformations
- Add `launchd/local.transcript-tree.catchup.plist.tmpl` (`StartCalendarInterval` `23:05`, `WorkingDirectory` `/Users/tim/Documents`, `PATH` including `/Users/tim/.local/bin`, logs to `~/Library/Logs/transcript-tree-catchup.log`).
- Add `scripts/run-catchup.sh` running `transcript-tree scan`, checking `transcript-tree pending`, and invoking `scripts/distill-toas` unbounded when pending work exists.
- Add `scripts/install-launchd.sh` supporting `--dry-run`, `--uninstall`, `plutil -lint`, and idempotent `launchctl bootout` / `bootstrap gui/$(id -u)`.
- Add tests covering template rendering, label generation, and pending-check gating.

## Evidence
- `scripts/install-launchd.sh --dry-run` rendered `local.darkengram.tim.transcript-tree.catchup` and passed `plutil -lint`.
- `ruff format --check src tests`, `ruff check src tests`, and `PYTHONPATH=src pytest -q` (run via `Projects/vcs-tree/.venv/bin/` in the offline sandbox) passed (16 passed) without touching `~/Library/LaunchAgents/` or live `launchd`.

## Decisions
- `transcript-tree` owns its own `launchd` template rather than deferring to `agent-boundaries`, and runs `distill-toas` unbounded on the host.
- `scripts/run-catchup.sh` checks `pending_turn_count`, `total_work_sessions - done_sessions`, `pending_group_count`, `pending_weekly_count`, and `pending_monthly_count` from `transcript-tree pending --json` before invoking `scripts/distill-toas`.

## Open Fronts
- Live `launchctl bootstrap` installation awaits explicit human approval after implementation.

## Next Actions
- Run `./scripts/install-launchd.sh` when ready to install and bootstrap `local.darkengram.tim.transcript-tree.catchup` on the host.
