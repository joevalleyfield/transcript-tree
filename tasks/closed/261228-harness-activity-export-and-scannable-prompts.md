# Read-only `harness-activity` export and scannable turn/session prompts

- **Status:** closed (2026-12-28)
- **Origin:** `Journal/objectives/attribute-human-presence-and-transcript-provenance.md` and `Journal/inbox.md` (2026-12-27)

## Summary

- Added strictly read-only `export_harness_activity()` in `src/transcript_tree/search.py` and `transcript-tree harness-activity` CLI subcommand (`--since`, `--until`, `--limit`, `--json`) ordering turns by `CAST(start_turn AS INTEGER) ASC, source_timestamp ASC` so human-presence classification inspects the true earliest turn.
- Updated bundled `src/transcript_tree/prompts/turn.md` and `src/transcript_tree/prompts/session.md` to emit a crisp 1-sentence lead plus optional short `- ` bullets and blank-line-separated `Claim <status>: ... — basis:` lines for human scanning in `overlook`.

## Verification

- `./scripts/check` (`ruff format --check`, `ruff check`, `pytest` at `100.00%` statement+branch coverage, `uv build`).
