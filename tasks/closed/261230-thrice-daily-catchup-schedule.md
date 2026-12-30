# Thrice-Daily Catch-Up Schedule (`07:20`, `15:20`, `23:20`)

## Context

`transcript-tree.catchup` previously ran once nightly at `23:35`, accumulating
~40–50 sessions (~20–32 min runtime), which left `search.sqlite` un-rebuilt
during the `23:49` nightly inventory review and occasionally ran past `00:05`,
causing the hourly `transcript-tree.turns` job to skip on `.catchup.lock`.

## Decisions

- Extended `src/transcript_tree/service.py` and `src/transcript_tree/cli.py` to
  support multiple daily catch-up hours (`DEFAULT_NIGHTLY_HOURS = (7, 15, 23)`,
  `DEFAULT_NIGHTLY_MINUTE = 20`, CLI `--nightly-hours`, preserving single-hour
  `--nightly-hour` compatibility) across `launchd` (`<array>` of
  `StartCalendarInterval` dicts), `systemd` (`OnCalendar=*-*-* 07,15,23:20:00`),
  and Windows Task Scheduler (multiple `<CalendarTrigger>` entries).
- Aligned legacy `launchd/local.transcript-tree.catchup.plist.tmpl` to the same
  `07:20`, `15:20`, `23:20` schedule.
- Graduated the host macOS LaunchAgents from `scripts/install-launchd.sh` to
  `transcript-tree service install`.

## Verification

- `./scripts/check` passes Ruff format/lint, full pytest suite at `100.00%`
  statement and branch coverage, and `uv build`.
- `transcript-tree service install` and `transcript-tree service status`
  confirmed both `local.darkengram.tim.transcript-tree.catchup` (`07:20`,
  `15:20`, `23:20`) and `local.darkengram.tim.transcript-tree.turns` (`:05`)
  installed and active under `launchd`.
