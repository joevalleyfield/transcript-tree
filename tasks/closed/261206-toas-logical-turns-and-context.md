Filed as: 261206-toas-logical-turns-and-context
FKA:
AKA:
Legacy index:

keywords: toas, adapters, parse_toas_markdown, next-window, context, tool_result

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261206-batch-next-window

# Group TOAS tool-result turns logically and preserve running turn context

Collapse intermediate `tool_result` `## TOAS:USER` blocks and `## TOAS:ASSISTANT` replies into logical `<user> + <tools> + <assistant>` `TurnRecord`s in `parse_toas_markdown`, and limit `next_windows` to at most one turn per session per batch so each turn receives its live `t-1` running summary in `context`.

## Transformations
- Update `parse_toas_markdown` in `src/transcript_tree/adapters.py` to fold `tool_result` `## TOAS:USER` blocks into the preceding logical turn and populate `assistant_text` and `tool_names`.
- Update `next_windows` in `src/transcript_tree/refinement.py` to emit at most one pending turn per session per batch so `context` is never stale within a session.
- Add tests in `tests/test_transcript_tree.py`.

## Evidence
- `ruff format --check src tests` passed (12 files left unchanged).
- `ruff check src tests` passed.
- `PYTHONPATH=src pytest tests` passed (28 passed).

## Decisions
- Fold `tool_result` `## TOAS:USER` blocks (including `<toas-output` and `### RESULT`) into the preceding logical turn while keeping `mixed` and `curated_bundle` blocks as separate turns.
- Emit at most one pending turn per session per `next_windows` batch so each turn in a session receives the live `t-1` running summary in `context`.
