# transcript-tree

`transcript-tree` is a unified incremental transcript inventory and
multi-resolution summarization ledger. It complements `vcs-tree` (which tracks
repository/code movement) by tracking **session transcripts** across sources
and distilling them progressively—one bite at a time:

1. **Unified Inventory & Watermarks:** Discovers sessions across sources
   (Antigravity `transcript.jsonl`, TOAS `.toas/` sessions, Codex/markdown logs),
   normalizes them into canonical turns, and maintains a machine-local ledger
   of what has already been seen and up to which turn/offset.
2. **Multi-Resolution Progressive Refinement:**
   - **Turn-by-turn (`turn`):** Distills each new turn with a small sliding
     context window into a compact factual turn record.
   - **Conversation-by-conversation (`session`):** Incrementally rolls turn
     records into a session narrative as new turns arrive.
   - **Group-by-group (`group`):** Aggregates session narratives across time
     windows (daily / weekly / monthly) or project clusters.

## Quick Start

```bash
uv run transcript-tree init --state-root ~/.local/state/transcript-tree
uv run transcript-tree scan --state-root ~/.local/state/transcript-tree --antigravity-root ~/.gemini/antigravity/brain
uv run transcript-tree pending --state-root ~/.local/state/transcript-tree
uv run transcript-tree refine --state-root ~/.local/state/transcript-tree --dry-run
```
