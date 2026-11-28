Filed as: 261128-support-codex-zst
FKA:
AKA:
Legacy index:

keywords: codex, zstd, archived_sessions, adapter

# Support compressed .jsonl.zst Codex archived sessions

## Current Reality

`~/.codex/archived_sessions/` contains 184 `.jsonl.zst` files that
`discover_codex_sessions` skips because it only globs `*.jsonl`.

## Desired Reality

`discover_codex_sessions` discovers both `*.jsonl` and `*.jsonl.zst`, and
`parse_codex_jsonl` decompresses `.zst` via `zstd -dc` when available.
