Filed as: 261219-configurable-day-boundaries
FKA:
AKA:
Legacy index:

keywords: day boundaries, timezone, rollover, grouping, watermarks

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261202-fts5-search-and-period-rollups, 261219-day-resolution-naming

# Make daily rollup boundaries timezone-aware and configurable

`transcript-tree` currently hardcodes UTC midnight as the only daily rollup boundary by slicing `updated_at[:10]` during scan. In `America/New_York`, any session ending after 19:00 EST / 20:00 EDT lands in tomorrow's `group:YYYY-MM-DD` rollup (observed on 2026-12-18 when `group:2026-12-18` stopped at `22:47:02Z` and four evening EST sessions landed in `group:2026-12-19`), and late-night work past local midnight splits an evening across two days. Because `group_key` is baked into `SessionRecord` during `scan`, changing the boundary policy also forces a re-scan.

## Scope

Replace the hardcoded UTC `updated_at[:10]` slice with a configurable, deterministic day-bucketing rule based on local timezone (defaulting to the host local timezone or an explicit IANA zone) and a configurable day-rollover hour (e.g., `04:00` local, with optional flexibility for where the boundary lands). Compute or recompute session-to-day assignment cleanly from session timestamps so changing boundary settings re-buckets daily/weekly/monthly rollups without invalidating distilled `turn` or `session` nodes.

## Acceptance

- A session timestamped in the evening local time (e.g., `2026-12-19T02:57:54Z` in `America/New_York`) maps to local day `2026-12-18` rather than `2026-12-19`.
- With a non-midnight rollover hour configured (e.g., `04:00`), a late-night session at `01:30` local time maps to the prior working day while `05:30` local time maps to the new day.
- Day bucketing remains deterministic and testable without network or LLM calls (explicit timezone/rollover inputs in tests).
- Updating boundary configuration or re-bucketing existing inventory does not force re-distillation of `turn` or `session` nodes; only affected daily, weekly, and monthly rollups become pending.
- Existing `weekly` (`YYYY-Www`) and `monthly` (`YYYY-MM`) period rollups continue to derive cleanly from the resulting `YYYY-MM-DD` day keys.

## Evidence

- `src/transcript_tree/adapters.py` (`_append_session`, lines 509–510) sets `group_key = updated_at[:10]` on UTC-formatted `turns[-1].created_at`.
- `src/transcript_tree/ledger.py` (`pending_work`, line 234) and `src/transcript_tree/refinement.py` (`step_groups`, line 203) bucket sessions strictly by `entry.session.group_key`.
- Nightly catch-up on 2026-12-18 EST (`2026-12-19T04:05:05Z`) produced `group:2026-12-18` ending at `22:47:02Z` while putting the 19:30–21:57 EST sessions into `group:2026-12-19`.

## Decisions (2026-12-19)

- Added `DayBoundaryConfig(timezone=None, rollover_hour=0)` and `day_key_for_timestamp(timestamp, config=...)` in `src/transcript_tree/models.py` (`timezone=None` or `"local"` resolves to the host local timezone; invalid rollover hours outside `0..23` or unknown IANA zone names raise `ValueError`).
- Stored `day_boundary` in `inventory.json` and exposed `InventoryLedger.day_boundary_config()`, `set_day_boundary_config()`, and `session_day_key()` in `src/transcript_tree/ledger.py`.
- Recomputed day keys dynamically in `pending_work()`, `ProgressiveRefiner.step_days()`, `next_windows()`, `_next_non_turn_window()`, and `record_node()` from `session.updated_at` so updating boundary settings never forces a re-scan or invalidates distilled `turn` / `session` nodes.
- Added `transcript-tree day-boundary show|set --timezone <tz> --rollover-hour <0-23>` in `src/transcript_tree/cli.py`.
- Left `SessionRecord.group_key` intact as the fallback when `updated_at` is empty.

## Verification

- Added `test_configurable_day_boundaries_and_rebucketing` in `tests/test_transcript_tree.py` covering `America/New_York` evening EST (`2026-12-19T02:57:54Z` -> `2026-12-18`), late-night rollover (`01:30` vs `05:30` with `rollover_hour=4`), edge cases, CLI `day-boundary set|show`, and re-bucketing without re-queuing `turn` or `session` nodes.
- `./scripts/check` passed: Ruff format (`12 files already formatted`), Ruff lint (`All checks passed!`), pytest (`35 passed, 1 warning`, `76.13%` branch coverage >= `75%` floor), and `uv build`.
