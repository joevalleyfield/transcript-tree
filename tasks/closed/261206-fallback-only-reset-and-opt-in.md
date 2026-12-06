Filed as: 261206-fallback-only-reset-and-opt-in
FKA:
AKA:
Legacy index:

keywords: reset-watermarks, fallback, distill-toas, opt-in

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261206-toas-config-multi-target

# Add --fallback-only reset and make distill-toas fallback opt-in

Add `--fallback-only` to `transcript-tree reset-watermarks` to clean up `[fallback]` nodes without touching real LLM summaries, and make `[fallback]` recording in `scripts/distill-toas` opt-in via `--allow-fallback`.

## Transformations
- Add `fallback_only` mode to `WatermarkLedger.reset_watermarks` and `--fallback-only` to `transcript-tree reset-watermarks`.
- Make `[fallback]` recording in `scripts/distill-toas` opt-in via `--allow-fallback` (or `TRANSCRIPT_TREE_ALLOW_FALLBACK=1`), exiting non-zero on empty summaries otherwise.
- Add tests in `tests/test_transcript_tree.py` and `tests/test_toas_config.py`.

## Evidence
- `ruff format --check src tests` passed (12 files left unchanged).
- `ruff check src tests` passed.
- `PYTHONPATH=src pytest tests` passed (25 passed).

## Decisions
- `reset-watermarks --fallback-only` removes `turn` nodes starting with `[fallback] ` plus `session` nodes for affected sessions and `group` nodes, while leaving real LLM summaries intact.
- `scripts/distill-toas` aborts with exit code 1 on empty `toas` output unless `--allow-fallback` (or `TRANSCRIPT_TREE_ALLOW_FALLBACK=1`) is passed.
