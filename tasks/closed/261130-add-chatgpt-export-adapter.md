Filed as: 261130-add-chatgpt-export-adapter
FKA:
AKA:
Legacy index:

keywords: chatgpt, export, adapter, cli

# Add ChatGPT data-export adapter

## Current Reality

ChatGPT data exports (`conversations.json` or `conversations-*.json` with
`mapping` + `current_node` trees) are not indexed by `transcript-tree`.

## Desired Reality

- `discover_chatgpt_sessions(export_root)` parses `conversations.json` and
  `conversations-*.json`, walking `current_node` -> `parent` to extract the
  active linear turn sequence into canonical `TurnRecord` / `SessionRecord`.
- `transcript-tree scan --chatgpt-root PATH` indexes ChatGPT exports into the
  unified ledger.
