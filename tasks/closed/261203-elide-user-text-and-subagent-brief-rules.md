Filed as: 261203-elide-user-text-and-subagent-brief-rules
FKA:
AKA:
Legacy index:

keywords: user_text, elide, subagent, orchestrator, rules

# Elide non-Tim user_text in place and detect orchestrator/subagent briefs

## Current Reality

- `SummaryNode` stores both `user_text` (raw) and `tim_text` (extracted),
  duplicating real prose and retaining extraneous non-Tim text.
- Orchestrator/subagent briefs (role assignments, `SELECTED ISSUE:` /
  `YOUR JOB:` / `WRITE SCOPE:` / `RETURN:`, third-person `"for Tim"` /
  `"needing Tim"`, `LLM-Model:` trailers) are classified as `real_prose`.

## Desired Reality

- `SummaryNode` stores only `user_text` (containing only extracted Tim prose,
  or `""` when elided) plus `user_text_kind`.
- `apply_rules_to_ledger` re-evaluates rules from cached `TurnRecord`s in
  `turns/` so elided `SummaryNode`s can always be reclassified.
- `rules.py` includes `regex` rules catching orchestrator/subagent briefs.
