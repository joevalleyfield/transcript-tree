Filed as: 261202-noise-rules-and-tim-text
FKA:
AKA:
Legacy index:

keywords: rules, tim_text, classification, noise, toas, codex

# Add declarative noise_rules.json, tim_text extraction, and rules CLI

## Current Reality

`SummaryNode.user_text` mixes real Tim prose with tool results (`## RESULT`,
`<user_shell_command>`), mechanical harness prose (`<system-reminder>`,
`<scheduled-task>`, Codex guardian variants), and curated file bundles
(`##### FILE BUNDLE`), with no declarative rule store.

## Desired Reality

- `src/transcript_tree/rules.py` manages `noise_rules.json` in `state_root`,
  seeded with defaults for `tool_result`, `mechanical_prose`, and
  `curated_bundle`, and strips non-prose spans (preserving interleaved Tim prose).
- `SummaryNode` stores `user_text_kind` and `tim_text`.
- `transcript-tree rules list|add|apply` lets distillation or operators add
  rules and retroactively reclassify existing `turn` nodes + `auto_approval`
  sessions without re-running LLMs.
