Filed as: 261128-source-timestamp-and-verbatim-user-text
FKA:
AKA:
Legacy index:

keywords: timestamp, verbatim, user_text, codex, show

# Preserve source_timestamp and verbatim user_text on distilled nodes

## Current Reality

`SummaryNode` only records `created_at` (when the summary was generated) and
does not preserve Tim's `user_text` verbatim. Also, Codex `response_item`
`role: "user"` entries can include harness `<environment_context>` /
`<user_instructions>` boilerplate.

## Desired Reality

- `SummaryNode` includes `source_timestamp` (best estimate of original
  content time) and `user_text` (verbatim user prompt for `turn` nodes).
- `record_node` and `ProgressiveRefiner` populate both automatically from the
  underlying `TurnRecord` / `SessionRecord`.
- `parse_codex_jsonl` skips pure harness-boilerplate `role: "user"` blocks.
- `transcript-tree show` displays `source_timestamp` and verbatim `user_text`.
