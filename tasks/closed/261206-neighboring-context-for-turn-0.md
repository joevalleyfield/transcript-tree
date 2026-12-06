Filed as: 261206-neighboring-context-for-turn-0
FKA:
AKA:
Legacy index:

keywords: next-window, context, turn-0, session, group, refinement

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261206-o1-turn-context-lookup

# Bring in prior neighboring distillations for turn 0 context

Include `group_key` and `source_kind` in `turn` windows, and when `turn_idx == 0` (no prior turn in the same session), seed `context` with the most recent distilled `session` (or `group`) summary for that `group_key`.

## Transformations
- Update `next_windows` in `src/transcript_tree/refinement.py` to include `group_key` and `source_kind`, and fall back to the latest neighboring `session` or `group` summary in `group_key` when `turn_idx == 0`.
- Add a unit test in `tests/test_transcript_tree.py`.

## Evidence
- `ruff format --check src tests` passed (12 files left unchanged).
- `ruff check src tests` passed.
- `PYTHONPATH=src pytest tests` passed (30 passed).

## Decisions
- When `turn_idx == 0` and `group_key` is non-empty, seed `context` with the latest neighboring `session` summary in `group_key` (falling back to the `group` summary if no neighboring `session` summary exists).
