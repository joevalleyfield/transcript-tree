Filed as: 261219-day-resolution-naming
FKA:
AKA:
Legacy index:

keywords: resolution, naming, group, day, cli, compatibility

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261202-fts5-search-and-period-rollups, 261219-configurable-day-boundaries

# Expose `day` as the primary resolution name for daily rollups

In the current resolution ladder (`turn` -> `session` -> `group` -> `weekly` -> `monthly`), `group` means a calendar day (`YYYY-MM-DD`) everywhere in practice, yet uses an opaque name that reads like a topical cluster. Callers and prompts have to remember that `--resolution group` selects daily summaries while `weekly` and `monthly` use temporal names, and `group:YYYY-MM-DD` obscures whether non-day grouping exists.

## Scope

Introduce `day` as the primary resolution name across CLI subcommands (`pending`, `next-window`, `record-node`, `show`, `search`, `reindex`), `scripts/distill-toas`, documentation, and summary output, while preserving backward compatibility with existing `group:` nodes, `group_watermarks`, and `--resolution group` / `--stage group` invocations (via aliasing or a documented, non-destructive migration path).

## Acceptance

- CLI commands (`show`, `search`, `next-window`, `record-node`, `pending`) accept and display `day` cleanly alongside `turn`, `session`, `weekly`, and `monthly`.
- Existing state roots containing `nodes/group/*.json`, `group:<YYYY-MM-DD>` node IDs, and `group_watermarks` continue to load, search, and roll up into `weekly`/`monthly` without data loss or forced re-distillation.
- Legacy `--resolution group` and `--stage group` CLI inputs remain accepted (as aliases) or emit a clear migration path without breaking existing scripts or launchd jobs.
- `README.md`, `AGENTS.md`, and `skills/transcript-distiller/SKILL.md` reflect the `turn` -> `session` -> `day` -> `weekly` -> `monthly` ladder consistently.

## Evidence

- `src/transcript_tree/models.py` (lines 11–30) defines `Resolution = Literal["turn", "session", "group", "weekly", "monthly"]` and feeds `group` target IDs directly into `period_key(day_str, period)` expecting `YYYY-MM-DD`.
- `src/transcript_tree/refinement.py` (lines 407–420) already labels each `group` node as `"day": d.target_id` when building weekly/monthly payloads.
- `src/transcript_tree/cli.py` and `src/transcript_tree/ledger.py` expose `group` across CLI choices and `pending` output despite every `group_key` being a date string.
