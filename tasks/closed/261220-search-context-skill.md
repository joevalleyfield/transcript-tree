Filed as: 261220-search-context-skill
FKA:
AKA:
Legacy index:

keywords: search, discover, show, window, skill, context, recall, FTS5

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261211-search-discovery-and-turn-windows, 261220-externalize-distillation-prompts

# Add a transcript-tree search-context skill for active sessions

Claim: active sessions have no sanctioned way to recall prior distilled
context without reading raw transcripts, so agents either re-derive facts
from scratch or violate the distiller's no-raw-transcripts rule by grepping
source files. Failure modes: repeated discovery of already-distilled
decisions, context-window blowouts from raw JSONL, and inconsistent
citation (no node_id / target_id / turn range to point back to). Desired
property: a read-only, bounded recall path - cheap discovery first, narrow
expansion second, cited nodes only - that never advances watermarks.

## Scope

- New skill at skills/transcript-tree-search/SKILL.md. Decided (cycle):
  separate skill, not an extension of transcript-distiller, because the
  distiller is a distillation-run protocol with a meta-guard and a write
  path (next-window / record-node), while this skill is read-only recall
  for ordinary sessions and must never record nodes or advance watermarks.
  An idea of mine: name it transcript-tree-search to mirror the CLI
  subcommand, rather than search-context, so install and invocation read
  the same. Reason: the skill's entire job is the search/show surface.
- Frontmatter name: transcript-tree-search, with a description that
  distinguishes it from transcript-distiller (recall vs. distillation)
  and states the read-only, no-raw-transcripts contract.
- Workflow, in order:
  1. Formulate an FTS5 query from distinctive terms (file paths, error
     strings, decisions). Prefer session or day rollups first; fall to
     turn only when detail is needed.
  2. Discover cheaply: search QUERY --discover, one representative hit
     per target with a bounded snippet. Inspect snippet, resolution,
     target_id, turns, and timestamp before expanding anything.
  3. Expand narrowly: show --node-id ID --window N only for turn anchors
     when neighboring turns are needed. Read the anchor first; widen N
     once at most, then stop.
  4. Synthesize only from shown nodes, citing node_id, target_id,
     resolution, turn range, and source_timestamp for every claim drawn
     from the tree. State explicitly when discovery found nothing.
  5. Stop conditions: empty discover -> broaden the query once, then
     stop. Do not run scan, distill-toas, next-window, record-node, or
     reset-watermarks from this skill.
- Document the flag surface accurately:
  - search QUERY [--resolution ...] [--source-kind ...] [--since YYYY-MM-DD]
    [--until YYYY-MM-DD] [--limit N] [--discover] [--snippet-tokens N]
    [--json] [--state-root PATH]
  - show --resolution ... --node-id ID [--window N] [--json]
    [--state-root PATH] (also --target-id listing form)
  - Plain search returns full node text ranked by bm25; --discover
    returns one hit per target with a bracketed match snippet and
    match_field (user_text vs. text). Use --discover to find the right
    target, plain search only when full text of many hits is wanted.
  - --window is turn-only and symmetric: up to N neighboring turn nodes
    on each side for the same target. For session, day, weekly, and
    monthly anchors, show returns the anchor only. A missing node_id
    prints to stderr and exits 1; do not retry blindly under a different
    resolution.
  - Use --json when parsing programmatically; use the human form when
    reading. Use an explicit --state-root ~/.local/state/transcript-tree
    in examples (as the distiller does); the default comes from
    _default_state_root().
- Guardrails: never read raw transcript files; never record nodes,
  advance watermarks, or re-distill from this skill. The CLI may rebuild
  the derived search.sqlite automatically when it is missing; that is
  the only permitted side effect.
- README: add a symlink install line for the new skill alongside the
  existing transcript-distiller line, without changing the distiller
  install.
- No CLI or script changes in scope. If a genuine CLI gap appears (for
  example, window expansion wanted for non-turn anchors), file a
  follow-up task and state the gap in this task's resolution; do not
  silently expand the CLI inside a skill-authoring change.

## Acceptance

- skills/transcript-tree-search/SKILL.md exists with frontmatter,
  workflow, guardrails, citation format, and worked discover -> show
  --window examples.
- Every command example is verified by running it against a scratch
  --state-root seeded with fixture nodes (or read-only against local
  state): record exit codes and output shape, including --window on a
  turn anchor, --window on a non-turn anchor (anchor only), and a
  missing node_id (stderr, exit 1).
- Plain search vs. --discover and turn-only --window semantics are
  documented as above, matching cli.py / search.py behavior.
- README install updated for the new skill; src/ and scripts/ unchanged
  unless a gap follow-up was filed.
- Task-only verification: no scripts/check run is required if no source
  or test files changed; example verification above is the gate.

## Evidence

Verified (2026-12-20 read of cli.py and search.py):
- cli.py search parser (lines 145-168) and handler (lines 471-530):
  --discover, --snippet-tokens (default 16), --limit (default 20),
  --resolution, --source-kind, --since, --until, --json.
- search.py search_nodes (lines 82-143) and discover_nodes (lines
  145-228): discover groups one-per-target post-query, picks snippet
  by bracket presence (user_text vs. text), auto-rebuilds the index
  when search.sqlite is missing.
- cli.py show parser (lines 121-140) and handler (lines 410-465):
  --node-id with --window only expands when resolution is turn and
  window > 0, loading turn nodes for the same target sorted by
  (start_turn, end_turn, node_id) and slicing +/- window; missing
  anchor prints to stderr and returns 1.
- find skills -type f shows only skills/transcript-distiller/SKILL.md;
  that skill is distillation-only (meta-guard
  [transcript-tree:distillation], next-window / render-prompt /
  record-node loop) with no search workflow.
- AGENTS.md states the default state root is ~/.local/state/transcript-tree
  and source transcript directories are strictly read-only.

## Notes

- Decided (cycle): prefer session/day rollups before turn-level windows.
  Rollups are cheaper and keep the active session's context small;
  turn windows are for disambiguation, not browsing.
- Decided (cycle): explicit --state-root in examples for portability
  and to match the distiller skill, even though a default exists.

## Resolution (2026-12-20)

Added `skills/transcript-tree-search/SKILL.md` (read-only recall: discover -> show --node-id --window, citations, guardrails, worked example) and a README install symlink line for the new skill. No CLI or script changes.

Decisions (decided (cycle)):

- Separate skill from `transcript-distiller` (distillation write path vs. read-only recall); named `transcript-tree-search` to mirror the CLI subcommand.
- Prefer `session`/`day` rollups before `turn` windows; explicit `--state-root` in examples.
- Document FTS5 quoting as a workaround and file `261220-fts5-query-sanitization` rather than silently fixing the CLI inside a skill-authoring change.

Evidence (all verified 2026-12-20 against scratch state root `${TMPDIR}/transcript-tree-search-skill-smoke` seeded via `InventoryLedger.save_node` with 3 turn + 1 session + 1 day fixtures):

- `search "FTS5" --discover` rc=0: one hit per target (`day:2026-12-20`, `turn:demo-session:0`; session suppressed by higher-ranked turn hit for the same target), bracketed `[FTS5]` snippet.
- `search "FTS5" --discover --json`: `match_field` `text`, start/end turns, `rank`.
- `show --resolution turn --node-id turn:demo-session:1 --window 1` rc=0: turns 0..2 symmetric expansion.
- `show --resolution session --node-id session:demo-session --window 1` and the `day` anchor rc=0: anchor only (turn-only `--window` confirmed).
- `show --resolution turn --node-id turn:demo-session:99` rc=1, stderr `Node not found: ... Run 'transcript-tree reindex' ...`.
- `show --resolution turn --target-id demo-session` rc=0: all 3 turns.
- `search zzznohit` (plain and `--discover`) rc=0: `No matching distilled nodes.`
- GAP found: unquoted `inventory.json` / `zzz-no-such-term` crash with FTS5 `OperationalError` tracebacks (rc=1); quoted `'"zzz-no-such-term"'` returns a clean no-hit. Filed `261220-fts5-query-sanitization`.

Verification: docs-only change; per task acceptance, example verification above is the gate; `./scripts/check` not run (no source or test files changed). `src/` and `scripts/` untouched.
