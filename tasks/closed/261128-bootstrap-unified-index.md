Filed as: 261128-bootstrap-unified-index
FKA:
AKA:
Legacy index:

keywords: bootstrap, inventory, watermark, transcript, progressive-refinement

# Bootstrap unified transcript index and progressive refinement MVP

## Current Reality

Transcripts are scattered across Antigravity (`transcript.jsonl`), TOAS
(`.toas/session-*.md`), and Codex/ChatGPT exports with no unified incremental
inventory or multi-resolution (`turn` -> `session` -> `group`) refinement state.

## Desired Reality

A working `uv`-managed `transcript-tree` package with:
- Canonical `TurnRecord`, `SessionRecord`, and `SummaryNode` models.
- Machine-local `InventoryLedger` tracking seen sessions, turn watermarks, and
  content hashes so subsequent runs pick up incrementally.
- Read-only source adapters (Antigravity `transcript.jsonl`, TOAS/Markdown
  session files).
- Windowed progressive-refinement planner/runner (`turn` -> `session` ->
  `group`) with a pluggable `Summarizer` protocol and deterministic extractive
  fallback for testing.
- CLI (`init`, `scan`, `pending`, `refine`) and pytest suite.
