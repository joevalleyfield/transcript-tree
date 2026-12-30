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
   - **Day-by-day (`day`):** Aggregates session narratives across calendar
     days into compact daily arcs.

## Installation

```bash
uv tool install --editable /Users/tim/Documents/Projects/transcript-tree
ln -sfn /Users/tim/Documents/Projects/transcript-tree/skills/transcript-distiller \
  ~/.agents/skills/transcript-distiller
ln -sfn /Users/tim/Documents/Projects/transcript-tree/skills/transcript-tree-search \
  ~/.agents/skills/transcript-tree-search
```

## Quick Start

```bash
transcript-tree init
transcript-tree scan        # defaults to Antigravity, Codex, Claude, pi, OpenCode, and ~/Documents/.toas
transcript-tree pending
transcript-tree refine --dry-run
transcript-tree show --resolution day
```

Pass explicit `--antigravity-root`, `--codex-root`, `--claude-root`,
`--pi-root`, `--opencode-db`, `--chatgpt-root`, or `--toas-root` flags to
override or supplement the default roots.

## Skill-Driven Starter Loop (2–3 Bites)

For real semantic distillation without blowing an agent's context window, use
the included helper script (which seeds `## TOAS:SYSTEM` via `toas prompt`,
pulls one bounded window via `next-window`, runs `toas step -n 1`, and
persists via `record-node`):

```bash
./scripts/distill-toas              # unbounded: drains until idle (pass --count N to cap)
./scripts/distill-toas --stage monthly
transcript-tree show --resolution monthly
transcript-tree reindex
transcript-tree search "lossless" --resolution session
```

## Cross-Platform Catch-Up & Scheduled Services

Run the portable Python distillation loop, single-flight catch-up orchestrator,
and user-level background scheduler directly via the CLI on macOS (`launchd`),
Linux (`systemd` user timers), and Windows (Task Scheduler):

```bash
transcript-tree distill                         # drain pending windows using toas step
transcript-tree catchup --mode turns            # scan -> turn distillation -> reindex (if turns ran)
transcript-tree catchup --mode nightly          # scan -> auto + weekly + monthly -> reindex
transcript-tree service install --dry-run       # preview OS-native hourly turns + nightly catch-up jobs
transcript-tree service status
transcript-tree service uninstall
```

See [skills/transcript-distiller/SKILL.md](skills/transcript-distiller/SKILL.md)
for the underlying context-bounded distillation protocol.
