Filed as: 261128-add-codex-claude-and-skill-protocol
FKA:
AKA:
Legacy index:

keywords: codex, claude, adapters, skill, windowing, meta-guard

# Add Codex/Claude adapters, meta-session guard, and skill window protocol

## Current Reality

`transcript-tree` supports Antigravity and TOAS markdown sessions and an
in-process `ExtractiveSummarizer`, without Codex/Claude adapters, a
meta-transcript guard for distillation sessions, or a CLI window handoff for a
skill-based summarizer.

## Desired Reality

- `discover_codex_sessions` and `discover_claude_sessions` in `adapters.py`.
- `session_kind` (`"work"` | `"distillation"`) on `SessionRecord` with
  automatic detection of `[transcript-tree:distillation]` / `transcript-tree`
  meta-sessions so they record provenance only and are not recursively distilled.
- `next-window` and `record-node` CLI subcommands for context-bounded
  skill-driven summarization.
- `skills/transcript-distiller/SKILL.md` defining the skill protocol.
