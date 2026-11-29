Filed as: 261129-skip-auto-approval-traffic
FKA:
AKA:
Legacy index:

keywords: codex, auto-approval, filter, session_kind

# Skip Codex auto-approval review sessions from distillation

## Current Reality

Codex's internal auto-approval assessment threads (`"The following is the Codex
agent history added since your last approval assessment..."`) are classified as
normal `"work"` sessions and queued for verbatim `user_text` + distillation.

## Desired Reality

- `detect_session_kind` classifies auto-approval assessment threads as
  `"auto_approval"`.
- `InventoryLedger` records them in `inventory.json` (preserving counts) and
  marks them complete (`session_kind != "work"`) without queuing them in
  `pending_work()` or distilling them.
- Re-running `transcript-tree scan` updates existing unchanged entries when
  their `session_kind` changes.
