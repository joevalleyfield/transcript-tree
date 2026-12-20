Filed as: 261211-search-discovery-and-turn-windows
FKA:
AKA:
Legacy index:

keywords: search, FTS5, discovery, snippets, turn windows

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261202-fts5-search-and-period-rollups, 261206-o1-turn-context-lookup

# Discover conversations in search and open a bounded turn window

A keyword hit often identifies the question, while its resolution sits in a nearby turn. Search returns full distilled nodes and can spend several result slots on one session. The JSON result carries a node ID, but `show --resolution turn --target-id` returns every turn summary for the target. On the local index, a search for `watermark` returned fourteen results across eight distinct targets, totaling about 52,500 characters of summary and user text. In a seeded test, `timeout` found the discussion while the fix was in the next turn.

## Scope

Add an opt-in discovery view with a bounded match snippet and one representative hit per target. Include the representative node ID, resolution, target ID, and turn range where applicable. Make it possible to pass a turn hit directly to a read-only command that returns nearby distilled turns in chronological order. Use the existing node IDs and turn ranges to keep the hit and its context traceable.

## Acceptance

- A fixture with multiple hits in one target and a hit in another returns both targets when the discovery limit is two. The limit applies after grouping.
- Each representative result includes a snippet from the matching field and enough metadata to open that hit. A rollup result remains identifiable by resolution and target.
- Opening a turn hit returns the anchor and a bounded number of neighboring distilled nodes from the same target, including the next-turn fix in the fixture. Session boundaries and missing neighbors shorten the window. A stale or unknown anchor produces an actionable diagnostic.
- Existing search output, including its JSON fields, and existing `show` calls continue to work.
- Verify through the installed CLI with a synthetic state root. Keep this task focused on discovery and turn navigation. Literal query handling, index freshness, period-aware date filters, and semantic search are separate follow-ups.

## Evidence

- `src/transcript_tree/search.py` ranks individual indexed nodes and applies the limit to those rows.
- `src/transcript_tree/cli.py` exposes the search result and whole-target `show` paths.
- `InventoryLedger.load_node` already supports direct node lookup. The turn context lookup task documents the existing ID convention.

## Closure Decisions & Verification

- **Schema & discovery API (`search.py`)**: Added unindexed `start_turn` and `end_turn` columns to `nodes_fts` so discovery hits carry turn ranges without extra node reads. Added `discover_nodes()` which uses SQLite FTS5 `snippet()` on `user_text` and `text`, groups by `target_id` to emit one representative hit per target, reports `match_field` (`user_text` or `text`), and applies `limit` after grouping.
- **CLI surface (`cli.py`)**: Added opt-in `--discover` and `--snippet-tokens` (default `16`) to `transcript-tree search` while preserving existing `search` JSON/text output. Added `--node-id` and `--window` (default `0`) to `transcript-tree show`; on `turn` nodes with `--window > 0`, returns the anchor and up to `N` neighboring distilled turns from the same target in chronological order, and exits `1` with an actionable stderr diagnostic (referencing `reindex`) when an anchor is missing or stale.
- **Verification**: `./scripts/check` passed — Ruff format (`12 files already formatted`), Ruff lint (`All checks passed!`), pytest (`37 passed, 1 warning`, `77.22%` total coverage >= `77%` floor), and `uv build` succeeded.
