Filed as: 261128-add-pi-and-opencode-adapters
FKA:
AKA:
Legacy index:

keywords: pi, opencode, sqlite, adapters

# Add pi and opencode source adapters

## Current Reality

`transcript-tree` supports Antigravity, TOAS, Codex, and Claude Code, while
`~/.pi/agent/sessions` (JSONL) and `~/.local/share/opencode/opencode.db`
(SQLite) are present on disk without adapters.

## Desired Reality

- `discover_pi_sessions` / `parse_pi_jsonl` in `adapters.py`.
- `discover_opencode_sessions` in `adapters.py` using read-only `sqlite3`.
- `--pi-root` and `--opencode-db` flags + defaults in `cli.py`, `README.md`,
  and tests.
