# Honest Multi-Day Transcript Representation via Lazy Dated Session Slices

## Context

`transcript-tree` currently buckets every `session:<sid>` node into `day:<YYYY-MM-DD>` solely by `session.updated_at` (`ledger.py:session_day_key`). When a user revisits a session days, weeks, or years later:

- **Historical erasure:** the revisited session migrates out of its original day bucket, invalidating the old day's watermark (and its old `weekly`/`monthly` rollups) and re-distilling them *without* that session (or leaving an orphaned `day` node if it was the only session on that day).
- **Present inflation:** today's `day` rollup absorbs the entire folded `session:<sid>` narrative as if all prior days' work happened today.

Observed on live inventory (`2026-12-30`):
- `299 / 3,541` work sessions (`8.4%`) span multiple calendar days (`138` adjacent-day, `97` spanning `2–6d`, `64` spanning `>=7d`, up to `753d`).
- `0 / 28,607` turns are missing `turn.created_at` across all 7 adapters (`antigravity`, `chatgpt`, `claude`, `codex`, `opencode`, `pi`, `toas`).
- `DayBoundaryConfig` is currently unset (`timezone=None, rollover_hour=0`, i.e., UTC midnight = `19:00 EST`), inflating adjacent-day splits.

## Desired Properties

1. **Three orthogonal projections over dated slices:**
   - **Calendar (`day` → `weekly` → `monthly`):** reflects only what actually happened on each date; historical days are immutable once their turns are complete.
   - **Thread (`session:<sid>`):** stays 1:1 with each transcript as the full-conversation arc (preserving compatibility with `overlook`, `show`, and `search`).
   - **Topical (follow-on in `261230-topical-grouping-over-dated-slices`):** can group dated slices chronologically without smeared multi-month blobs.
2. **Zero extra cost for single-day sessions:** single-day sessions (~91.6%) reuse `session:<sid>` directly as their day input without creating redundant slice nodes.
3. **Lazy per-day slices for multi-day sessions:** when a session's turns span >1 configured day, materialize one dated slice per active day (e.g., `session_day:<sid>:<YYYY-MM-DD>`) distilled strictly from that day's `turn` nodes, seeded with brief read-only prior-thread context so sparse revisits make sense without re-claiming earlier days' accomplishments as today's.
4. **Local day-boundary hygiene:** configure local `DayBoundaryConfig` (e.g., `America/New_York` with an appropriate `rollover_hour`) so evening sessions aren't artificially split at UTC midnight.

## Scope & Acceptance Criteria

- Partition a session's turns by `day_key_for_timestamp(turn.created_at, config=day_cfg)` (falling back to `session_day_key` only if a turn lacks `created_at`).
- For sessions with >1 distinct day key, plan and distill per-day slice nodes covering only that day's turn indices (`start_turn..end_turn` or turn index list) with a dedicated slice prompt that frames prior context as background only.
- Update `pending_work()`, `step_days()`, and `next_windows()` so `day:<date>` consumes single-day `session` nodes plus multi-day `session_day` slices for `<date>`, leaving prior days' watermarks untouched when a session receives new turns on a later day.
- Index dated slices in `search.sqlite` (and surface them cleanly in `show` / `search --discover`) so search hits on revisited threads land on the exact dated episode.
- Maintain `100.00%` statement and branch coverage in `./scripts/check`.

## Open Questions

- Exact node naming & storage (`nodes/session_day/` vs. a slice subtype) and whether `session:<sid>` should fold from slices or stay directly over `turn` nodes.
- Handling a session that starts as single-day (already has `day:<D1>` using `session:<sid>`) and later gains turns on `<D2>` without unnecessary re-distillation of `<D1>`.
