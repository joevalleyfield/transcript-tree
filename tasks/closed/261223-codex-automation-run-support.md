Filed as: 261223-codex-automation-run-support
FKA:
AKA:
Legacy index:

keywords: codex, adapters, automation, subagent

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261128-fix-codex-and-toas-discovery, 261129-skip-auto-approval-traffic

# Parse Codex root `automation_run` rollouts

Codex scheduled automations deliver their prompt as a `response_item` with
`payload.type == "function_call_output"` and `payload.name == "automation_run"`,
while their only `role == "user"` message contains `# AGENTS.md instructions`
and `<environment_context>` boilerplate stripped by `_extract_codex_text()`.
Because `parse_codex_jsonl()` never opened a turn, every scheduled Codex root
automation rollout was silently dropped with `0` turns.

## Scope

- Track the first `session_meta` entry in `parse_codex_jsonl()` (`src/transcript_tree/adapters.py`)
  to detect Codex subagent rollouts (`isinstance(source, dict) and "subagent" in source`).
- For non-subagent rollouts, treat non-empty `response_item` / `function_call_output`
  entries with `name == "automation_run"` as turn-starting user prompts.
- Continue dropping Codex subagent rollouts (whose `agent_message` task payloads
  are encrypted and whose `FINAL_ANSWER` is already folded into the root rollout),
  including forked subagents that replay the parent's `session_meta` and
  `automation_run` entries.
- Add regression tests in `tests/test_transcript_tree.py` covering root
  `automation_run` parsing, empty `automation_run` output, and forked subagent
  exclusion.

## Acceptance

- Root Codex `automation_run` rollouts parse as `work` sessions with the
  automation brief, assistant text, and tool names intact.
- Forked and non-forked Codex subagent rollouts are not ingested via
  `automation_run`, while guardian `auto_approval` sidecars remain classified
  as `auto_approval`.
- `./scripts/check` passes with `100.00%` statement and branch coverage.
