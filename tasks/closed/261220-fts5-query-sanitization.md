Filed as: 261220-fts5-query-sanitization
FKA:
AKA:
Legacy index:

keywords: fts5, search, query, sanitize, quoting, sqlite, traceback

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261220-search-context-skill, 261211-search-discovery-and-turn-windows

# Sanitize FTS5 queries so hyphenated/dotted terms do not crash search

Claim: transcript-tree passes the raw `search` query straight into an
FTS5 `MATCH ?` expression, so ordinary distinctive terms containing
hyphens or dots - file names, kebab-case identifiers, error strings -
crash with an sqlite3.OperationalError traceback and exit 1 instead
of returning hits or a clean no-hit. Failure modes: agents misread
the traceback as a no-hit, the quoting workaround is undocumented,
and the search skill has to teach a workaround instead of a fix.
Desired property: any reasonable query string either searches or
prints an actionable stderr diagnostic and exits 1 without a
traceback; no-hit stays rc 0 with "No matching distilled nodes."

## Scope

- Reproduce: `search inventory.json --discover` and
  `search zzz-no-such-term` against a seeded scratch state root
  (verified 2026-12-20).
- Choose and document one behavior (decided (cycle) preferred):
  escape/quote each whitespace-separated token as an FTS5 phrase, or
  sanitize to alphanumeric tokens while preserving phrase quoting the
  user supplied. Do not change ranking, snippets, or one-per-target
  discover grouping.
- Catch sqlite3.OperationalError in the search handler and print an
  actionable stderr message (suggest quoting / simplifying the query)
  with exit 1 instead of a traceback.
- Tests in tests/test_transcript_tree.py covering hyphenated, dotted,
  quoted-phrase, and malformed queries in both the search_nodes and
  discover_nodes paths; keep ./scripts/check at 100% coverage.
- Update skills/transcript-tree-search/SKILL.md quoting guidance if
  the fix makes quoting unnecessary.

## Acceptance

- `transcript-tree search inventory.json --discover` and
  `transcript-tree search zzz-no-such-term` return hits or
  "No matching distilled nodes." with rc 0, never a traceback.
- Quoted phrases still work as phrases; plain no-hit unchanged.
- ./scripts/check passes at 100% coverage.

## Evidence

Verified 2026-12-20 against a scratch state root seeded via
InventoryLedger.save_node:

- `search inventory.json --discover` -> sqlite3.OperationalError:
  fts5: syntax error near "." (traceback, rc=1).
- `search zzz-no-such-term --discover` -> sqlite3.OperationalError:
  no such column: no (traceback, rc=1).
- `search '"zzz-no-such-term"' --discover` -> "No matching distilled
  nodes." rc=0.
- `search zzznohit` and `search zzznohit --discover` -> "No matching
  distilled nodes." rc=0.
- src/transcript_tree/search.py search_nodes (lines 82-143) and
  discover_nodes (lines 145-228) bind the raw query as the MATCH
  parameter with no sanitization; cli.py search handler (lines
  471-530) has no OperationalError handling.

## Resolution (2026-12-20)

Behavior decided (cycle): sanitize in `search.py` with
`_sanitize_fts5_query` — every whitespace-separated token and every
user-supplied quoted phrase becomes a quoted FTS5 phrase, joined with
`AND`; punctuation-only tokens are dropped and a query with nothing
searchable returns `[]` (a clean no-hit). Quoting the phrase lets the
`unicode61` tokenizer split `inventory.json` / `zzz-no-such-term` into
terms instead of the FTS5 parser treating `.` / `-` as operators; user
quotes are preserved as phrases, and operators such as `OR` / `*` are
neutralized as literal phrase text. Ranking, snippets, and
one-per-target discover grouping are unchanged. As a backstop, the
`search` handler in `cli.py` catches `sqlite3.OperationalError` and
prints an actionable stderr diagnostic with exit 1 instead of a
traceback.

Tests added to `tests/test_transcript_tree.py`:
`test_sanitize_fts5_query`, `test_fts5_query_sanitization_search_and_discover`
(both `search_nodes` and `discover_nodes`, plus CLI), and
`test_search_cli_operational_error_backstop`. `./scripts/check`
passes at 100% coverage (51 passed). Installed binary verified
against the scratch state root: `search inventory.json --discover`
returns a hit (node=turn:demo-session:1) and `search
zzz-no-such-term` (both paths) prints "No matching distilled
nodes." with rc 0. `SKILL.md` quoting guidance updated: hyphens/dots
need no quoting; quotes only preserve multi-word phrase order.

