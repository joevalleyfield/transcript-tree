Filed as: 261224-search-skill-claims-and-triggers
FKA:
AKA:
Legacy index:

keywords: skill, search, claims, recall

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261220-search-context-skill, 261222-claims-subcommand

# Extend `transcript-tree-search` skill with `claims` and trigger cues

## Summary

`skills/transcript-tree-search/SKILL.md` predated `261222-claims-subcommand`
and had a mechanism-heavy frontmatter description without concrete user-intent
trigger cues. Updated the skill to:

- Cover `transcript-tree claims` (status/resolution/date/limit filters, default
  `day,weekly,monthly` rollups, `[node_id]` provenance, and read-only
  guardrail parity).
- Rewrite the frontmatter `description` to include explicit recall trigger
  cues ("what did we decide...", "why did we reject...", "what was open...",
  prior decisions/context across past agent sessions) while keeping the
  read-only and non-distiller boundaries.

## Verification

- Verified `transcript-tree claims --help` and live read-only sample
  (`transcript-tree claims --limit 3`) match every documented flag, default,
  and output shape.
- Verified global symlinks at `~/.agents/skills/transcript-tree-search` and
  `~/.claude/skills/transcript-tree-search` resolve to the updated `SKILL.md`.
