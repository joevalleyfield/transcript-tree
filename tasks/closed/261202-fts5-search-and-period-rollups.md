Filed as: 261202-fts5-search-and-period-rollups
FKA:
AKA:
Legacy index:

keywords: fts5, search, weekly, monthly, rollup, sqlite

# Add SQLite FTS5 search and weekly/monthly roll-up stages

## Current Reality

All 28,126 turns, 2,862 sessions, and 861 daily groups are distilled, but
there is no fast full-text search index over `nodes/` and no `weekly` /
`monthly` roll-up resolution above daily `group` nodes.

## Desired Reality

- `src/transcript_tree/search.py` builds a rebuildable SQLite `FTS5` index
  (`search.sqlite`) over all `SummaryNode`s with `source_kind`, `resolution`,
  and `source_timestamp` metadata.
- `transcript-tree search` and `transcript-tree reindex` CLI commands.
- `weekly` (`YYYY-Www`) and `monthly` (`YYYY-MM`) resolutions supported in
  `next-window`, `record-node`, `show`, and `scripts/distill-toas --stage`.
