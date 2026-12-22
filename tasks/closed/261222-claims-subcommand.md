Filed as: 261222-claims-subcommand
FKA:
AKA:
Legacy index:

keywords: claims, epistemology, search, cli, sqlite

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261220-externalize-distillation-prompts, 261211-search-discovery-and-turn-windows

# Add read-only `transcript-tree claims` subcommand

The resolution-aware distillation prompts (`6872f6f9`) emit bounded
`Claim <status>: <one clause>` lines (and legacy `Claim [<status>]:` lines
from the prior prompt revision) directly into `nodes_fts`. Operators and
agents already use `transcript-tree search`, so exposing a zero-token,
read-only `transcript-tree claims` query right beside it turns `search.sqlite`
into a live epistemic view without adding a new repo, daemon, or SQLite schema.

## Scope

- Add `CLAIM_STATUSES` and `extract_claims()` in `src/transcript_tree/search.py`
  reading `search.sqlite` read-only (rebuilding it if missing, matching
  `search_nodes`).
- Match both `Claim <status>: <text>` and legacy `Claim [<status>]: <text>`,
  filtering to canonical statuses (`open`, `tentative`, `rejected`,
  `superseded`, `decided`, `inferred`, `observed`).
- Deduplicate exact `(status, claim.lower())` pairs keeping the newest hit.
- Support `--resolution` (comma-separated, default `day,weekly,monthly`),
  `--status` (comma-separated), `--since`, `--until`, `--limit`, and `--json`
  in `src/transcript_tree/cli.py`.
- Keep plain-text output grouped by status with `[node_id]` provenance.

## Acceptance

- `transcript-tree claims` parses both unbracketed and legacy bracketed claim
  lines and ignores unknown statuses.
- Filtering by `--resolution` (including legacy `group` -> `day`), `--status`,
  `--since`, `--until`, and `--limit` works deterministically.
- Duplicate claims across nodes collapse to the newest hit.
- `./scripts/check` passes with `100.00%` statement and branch coverage.
