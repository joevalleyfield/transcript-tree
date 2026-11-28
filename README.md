# transcript-tree

`transcript-tree` is a unified incremental transcript inventory and
multi-resolution summarization ledger. It complements `vcs-tree` (which tracks
repository/code movement) by tracking **session transcripts** across sources
and distilling them progressively—one bite at a time:

1. **Unified Inventory & Watermarks:** Discovers sessions across Antigravity,
   TOAS, Codex, Claude Code, `pi`, and OpenCode, normalizes them into canonical
   turns, and maintains a machine-local ledger of what has already been seen
   and up to which turn/offset.
2. **Meta-Transcript Guard:** Sessions tagged `[transcript-tree:distillation]`
   (or invoking `transcript-distiller` / `transcript-tree next-window`) are
   recorded for provenance only and never recursively summarized.
3. **Multi-Resolution Progressive Refinement:**
   - **Turn-by-turn (`turn`):** Distills each new turn with a small sliding
     context window into a compact factual turn record.
   - **Conversation-by-conversation (`session`):** Incrementally rolls turn
     records into a session narrative as new turns arrive.
   - **Group-by-group (`group`):** Aggregates session narratives across time
     windows (daily / weekly / monthly) or project clusters.

## Installation

```bash
uv tool install --editable /Users/tim/Documents/Projects/transcript-tree
ln -sfn /Users/tim/Documents/Projects/transcript-tree/skills/transcript-distiller \
  ~/.agents/skills/transcript-distiller
```

## Quick Start

```bash
transcript-tree init
transcript-tree scan        # defaults to Antigravity, Codex, Claude, pi, OpenCode, and ~/Documents/.toas
transcript-tree pending
transcript-tree refine --dry-run
transcript-tree show --resolution group
```

Pass explicit `--antigravity-root`, `--codex-root`, `--claude-root`,
`--pi-root`, `--opencode-db`, or `--toas-root` flags to override the default
roots.

## Skill-Driven Starter Loop (2–3 Bites)

For real semantic distillation without blowing an agent's context window, use
`next-window` + `record-node` with [skills/transcript-distiller/SKILL.md](skills/transcript-distiller/SKILL.md)
in a small bounded starter loop (2–3 fresh steps):

```bash
for i in 1 2 3; do
  status=$(transcript-tree next-window | python3 -c 'import sys, json; print(json.load(sys.stdin)["status"])')
  [ "$status" = "idle" ] && break
  # Invoke pi or toas with:
  # "[transcript-tree:distillation] Distill one window using transcript-distiller."
done
```
