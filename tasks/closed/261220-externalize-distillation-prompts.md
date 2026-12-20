Filed as: 261220-externalize-distillation-prompts
FKA:
AKA:
Legacy index:

keywords: prompts, distillation, epistemic claims, resolution, override, testing

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261219-day-resolution-naming, 261206-default-toas-config-path

# Externalize and allow overriding resolution-aware distillation prompts

`scripts/distill-toas` currently hardcodes a single 3-line instruction string inside its inline Python payload builder (lines 306–314) and applies it identically to all five resolutions (`turn`, `session`, `day`, `weekly`, `monthly`). Because every resolution is told `"Distill this single bounded window into 1-3 concise factual sentences ... Reply with ONLY plain prose summary text."`, higher-level rollups (`day`/`weekly`/`monthly`) compress away rejected alternatives, tentative hypotheses, and open questions, while `skills/transcript-distiller/SKILL.md`'s guidance to preserve discarded directions and open questions is never passed to the model. Hardcoding the prompt in bash also makes prompt iteration and A/B testing against a scratch `--state-root` unnecessarily awkward.

## Scope

Move distillation prompt text out of `scripts/distill-toas` into inspectable, editable prompt files (one default file per resolution, or a single structured directory such as `prompts/` or `src/transcript_tree/assets/prompts/`), and add an explicit override mechanism (`--prompts-dir PATH` / `TRANSCRIPT_TREE_PROMPTS_DIR` and/or XDG default discovery under `${XDG_CONFIG_HOME:-$HOME/.config}/transcript-tree/prompts/`) so operators can test alternate prompts against a scratch `--state-root` without editing repo code.

Resolution-aware defaults should stay compact (no full compaction-script bloat on `turn`):
- Keep `turn` concise (1–2 factual sentences), emitting optional `Claim [observed|decided|rejected|inferred|tentative|open]: <one clause>` lines only when a claim is actually present.
- Let `session`, `day`, `weekly`, and `monthly` keep a short narrative arc plus carried-forward epistemic claims (`decided`, `rejected`, `inferred`, `tentative`, `superseded`, `open`) without forcing 30–200 sessions into 3 plain-prose sentences.
- Keep `nodes_fts` plain-text storage unchanged (no SQLite schema migration).
- Align `skills/transcript-distiller/SKILL.md` so the skill references the same resolution contract.

Keep prompt lookup deterministic and testable without network/LLM calls (e.g., a small helper or `python3 -m` entrypoint with unit tests covering resolution selection, legacy `group` → `day` normalization, override precedence, missing-file error handling, and `distill-toas` wiring).

## Acceptance

- No distillation prompt prose remains hardcoded inside `scripts/distill-toas`.
- Default prompts exist as standalone files keyed by canonical resolution (`turn`, `session`, `day`, `weekly`, `monthly`), with legacy `group` normalizing to `day`.
- Prompt override precedence is explicit and tested: CLI flag (`--prompts-dir PATH`) > env var (`TRANSCRIPT_TREE_PROMPTS_DIR`) > XDG user dir (if present) > bundled repo defaults.
- Overriding a single resolution file (e.g., only `day.md` or `turn.md`) falls back cleanly to the next tier for the remaining resolutions—making side-by-side prompt testing trivial.
- `scripts/distill-toas` accepts `--prompts-dir PATH` and passes the resolved prompt text for `w["resolution"]` into the `## TOAS:USER` message while keeping the `[transcript-tree:distillation]` meta-transcript guard intact.
- A `--dry-run-prompt` (or small inspection helper) prints the exact rendered prompt for a given resolution without invoking `toas`, so prompt experiments can be verified offline.
- `skills/transcript-distiller/SKILL.md` is updated to match the externalized prompt contract.
- `./scripts/check` passes (keeping the `100.00%` statement and branch coverage requirement).

## Evidence

- `scripts/distill-toas` lines 306–314 embed the sole prompt string for all resolutions: `"Distill this single bounded window into 1-3 concise factual sentences (what was asked, what changed or was decided, and key files/tools). Reply with ONLY plain prose summary text."`
- `skills/transcript-distiller/SKILL.md` lines 22–23 and 35–43 already describe distinct per-resolution shapes and preserving *"discarded directions, and open questions"*, which `scripts/distill-toas` does not currently forward.
- 2026-12-20 read-only epistemic pilot over `2026-12-13`–`2026-12-20` (209 `session` nodes, 7 `day` nodes) found that `day:*` nodes compressed away rejected alternatives and tentative hypotheses while targeted `session:*` searches recovered 8 high-signal epistemic claims (including a rejected locking protocol, a `decided (cycle)` vs. `NEEDS TIM` norm, and a tentative memory-stall hypothesis).

## Notes

- Do **not** alter `search.sqlite` schema or re-distill historical nodes as part of this task; testing new prompts should be done manually against a scratch `--state-root` or a bounded `--count` sample first.
- Preserve existing `scripts/distill-toas` marker sanitization (`<tool_call>`, `## TOAS:`) when embedding `payload_str` after the loaded prompt.
- Consider keeping the prompt loader compatible with `toas`'s `## TOAS:SYSTEM` seed without duplicating `[transcript-tree:distillation]`.

## Resolution (2026-12-20)

Externalized the distillation prompt and added layered overrides. All acceptance criteria met; `./scripts/check` passes at `100.00%` coverage (`48 passed`, `2012` statements, `808` branches, `0` missed, `0` partial).

Decisions (decided (cycle)):

- Loader lives in the package as `src/transcript_tree/prompts.py` (under the coverage gate; reusable and unit-tested), not in bash. `RESOLUTIONS` is derived from `models.Resolution` and `normalize_resolution` is reused from `models` (no duplicate alias map).
- Default prompts are standalone Markdown files under `src/transcript_tree/prompts/` (`turn.md`, `session.md`, `day.md`, `weekly.md`, `monthly.md`); verified bundled into the wheel by hatchling.
- Tier precedence is per-file with clean fallback: `--prompts-dir` (CLI) > `TRANSCRIPT_TREE_PROMPTS_DIR` (env) > XDG user dir > bundled defaults. `resolve_prompt` is the pure core; `resolve_prompt_env` and `load_prompt` discover env/XDG from the environment.
- `scripts/distill-toas` resolves the prompt per-window via the `transcript-tree render-prompt` console command (the same integration seam as `next-window`/`record-node`) and feeds the text into the stdlib-only inline builder as a new argv, keeping the builder import-free and the `payload_str` marker sanitization intact.
- New `transcript-tree render-prompt --resolution R [--prompts-dir DIR] [--json]` renders the effective prompt offline (no `toas`); `distill-toas --dry-run-prompt R` execs it for offline verification.
- `skills/transcript-distiller/SKILL.md` now points at the externalized contract via `render-prompt` instead of duplicating per-resolution shapes.

Evidence:

- `uv run pytest -k "prompts or render_prompt" --no-cov` gives `4 passed`.
- `./scripts/check` gives `48 passed`, `TOTAL 2012 0 808 0 100%`, `Required test coverage of 100% reached`, and a clean `uv build`.
- Dry-run smoke through the real `scripts/distill-toas`: `--dry-run-prompt day` renders the bundled `day` prompt; `group` normalizes to `day`; `bogus` exits rc=1 with `unknown resolution` on stderr; `--prompts-dir` with a `day.md` override wins; `--help` advertises `--prompts-dir` and `--dry-run-prompt`.
- `transcript-tree render-prompt --resolution group --json` reports `resolution: day`, `tier: bundled`.

Deferred (per task Notes, intentionally not done): no `search.sqlite` schema change and no historical re-distillation; prompt iteration stays manual against a scratch `--state-root` or a bounded `--count`.
