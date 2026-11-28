Filed as: 261128-fix-codex-and-toas-discovery
FKA:
AKA:
Legacy index:

keywords: codex, toas, discovery, adapters

# Fix Codex response_item user messages and recursive TOAS discovery

## Current Reality

- `parse_codex_jsonl` only recognizes `event_msg` `user_message`, missing
  newer Codex rollout logs that emit `response_item` `message` with
  `role: "user"`.
- `discover_toas_sessions` only globs `session-*.md` directly inside
  `~/Documents/.toas`, missing `.toas/session*.md` scattered across
  `~/Documents/Projects/*/.toas/`.

## Desired Reality

- `parse_codex_jsonl` handles both `event_msg` `user_message` and
  `response_item` `message` (`role: "user"`), and default roots include
  `~/.codex/archived_sessions`.
- `discover_toas_sessions` handles both a direct `.toas` directory and
  recursive discovery under a workspace root (e.g. `~/Documents`) while
  pruning `.git`, `.jj`, `node_modules`, `.venv`, `.cache`, and `Archive`.
