Filed as: 261206-batch-next-window
FKA:
AKA:
Legacy index:

keywords: next-window, batch, limit, distill-toas, performance

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261206-toas-config-multi-target

# Batch next-window with --limit to amortize inventory and node scans

Add `--limit N` to `transcript-tree next-window` and consume batched windows in `scripts/distill-toas` so `0.85s` `next-window` overhead is paid once per batch instead of once per window.

## Transformations
- Refactor `next_window` in `src/transcript_tree/refinement.py` around `next_windows(..., limit=1)` loading `turn` nodes once per call.
- Add `--limit N` (default `1`) to `next-window` in `src/transcript_tree/cli.py`, preserving single-window output when `limit == 1` and emitting `{"status": ..., "windows": [...]}` when `limit > 1`.
- Update `scripts/distill-toas` to fetch batches of up to 20 windows via `--limit` while still recording each window immediately after `toas step`.
- Add tests in `tests/test_transcript_tree.py` and `tests/test_toas_config.py`.

## Evidence
- `ruff format --check src tests` passed (12 files already formatted).
- `ruff check src tests` passed.
- `PYTHONPATH=src pytest tests` passed (27 passed).

## Decisions
- Keep `next-window --limit 1` (default) returning the single-window JSON object for backward compatibility; `--limit N` (`N > 1`) returns `{"status": ..., "windows": [...]}`.
- `scripts/distill-toas` fetches up to `20` windows per `next-window` call (`TRANSCRIPT_TREE_WINDOW_BATCH`) while still persisting each distilled window immediately via `record-node`.
