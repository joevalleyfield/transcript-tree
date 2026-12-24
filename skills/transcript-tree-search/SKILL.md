---
name: transcript-tree-search
description: Read-only recall over distilled past agent sessions in transcript-tree. Use when recalling prior decisions, rejected directions, open questions, or context from earlier conversations (e.g., "what did we decide about...", "why did we reject...", "what was open last week", or checking history across Antigravity/Codex/Claude/TOAS sessions). Queries epistemic claims with `claims`, discovers topic hits with `search --discover`, expands narrowly with `show --node-id --window` (turn-only), and cites node_id/target_id/turn ranges. Never reads raw transcripts, records nodes, or advances watermarks. Not the transcript-distiller: no distillation runs here.
---

# Transcript-Tree Search Skill

Recall prior distilled context without reading raw transcripts and without
distilling anything. This is a read-only skill for ordinary sessions.

`transcript-tree` keeps a machine-local ledger of distilled nodes at
`turn`, `session`, `day`, `weekly`, and `monthly` resolutions. `search`
and `claims` query a derived SQLite FTS5 index over those nodes; `show`
prints nodes directly from the ledger. Nothing here writes nodes or
moves watermarks.

## Guardrails

1. **Never read raw transcript files.** If `claims`/`search`/`show` find
   nothing, say so - do not grep source transcripts to fill the gap.
2. **Read-only.** Never run `scan`, `next-window`, `record-node`,
   `refine`, `reset-watermarks`, or `scripts/distill-toas`. The only
   permitted side effect is the CLI rebuilding the derived
   `search.sqlite` automatically when it is missing.
3. **Bounded.** Discover first with a snippet; expand only the anchor
   that looks relevant, and widen at most once. Do not page through
   whole resolutions.
4. **Cited.** Every claim drawn from the tree carries its node
   citation (below). Do not present tree content as unattributed
   memory.

## Workflow

### 0. Check epistemic claims directly (when asking what's decided, rejected, or open)

If the question is cross-cutting ("what's still open?", "what directions
did we reject recently?", "what was decided this week?") rather than
keyword-specific, start with `claims`:

```bash
transcript-tree claims --status open,rejected --since 2026-12-15 --limit 10 \
  --state-root ~/.local/state/transcript-tree
```

`claims` extracts canonical `Claim <status>:` lines (`open`, `tentative`,
`rejected`, `superseded`, `decided`, `inferred`, `observed`) from
`day,weekly,monthly` rollups by default, deduplicating to the newest hit
and tagging each line with `[node_id]`. Pass `--resolution session` (or
comma-separated resolutions) to widen, and inspect any backing node with
`show --resolution <res> --node-id <node_id>`.

### 1. Formulate the query (for topic, path, or keyword recall)

Use distinctive terms: file paths, error strings, decisions, or
uncommon nouns. Query the rollups first - `--resolution session` or
`--resolution day` is cheaper and keeps this session's context small;
drop to `turn` only when you need the exact wording.

Hyphenated and dotted terms need no quoting: `transcript-tree search
inventory.json --discover` and `transcript-tree search
zzz-no-such-term --discover` are both handled (the CLI quotes each
term as an FTS5 phrase before querying). A plain no-hit prints
`No matching distilled nodes.` and exits 0. Use quotes only to search
for a multi-word phrase in order, e.g. `transcript-tree search
'"timeout behavior"' --discover`.


### 2. Discover cheaply

```bash
transcript-tree search "FTS5" --discover --state-root ~/.local/state/transcript-tree
```

`--discover` returns **one representative hit per target** with a
bounded snippet (default ~16 tokens; `--snippet-tokens N` to widen).
The matched term is bracketed (`[FTS5]`). Read the snippet, resolution,
target_id, turn range, and timestamp before expanding anything.
Because it is one-per-target, a `session` hit for a target can be
suppressed by a higher-ranked `turn` hit for the same target - add
`--resolution session` (or `day`) when you specifically want rollups.

Plain `search` (without `--discover`) prints full node text, best
matches first; use it only when you want full text of many hits.

### 3. Expand narrowly

```bash
transcript-tree show --resolution turn --node-id turn:demo-session:1 --window 1 \
  --state-root ~/.local/state/transcript-tree
```

`--window N` is **turn-only and symmetric**: up to N neighboring turn
nodes on each side for the same target. On `session`, `day`,
`weekly`, and `monthly` anchors it returns the anchor only. To list
every node for a target instead:

```bash
transcript-tree show --resolution turn --target-id demo-session \
  --state-root ~/.local/state/transcript-tree
```

A missing node_id prints `Node not found: ...` to stderr and exits 1;
do not retry blindly under a different resolution.

Use `--json` when parsing programmatically; the human form above is
for reading.

### 4. Synthesize with citations

Cite every claim drawn from the tree as:

```text
[node_id | resolution | target_id | turns start..end | source_timestamp]
```

Example: `[turn:demo-session:1 | turn | demo-session | turns 1..1 | 2026-12-20T09:05:00]`

### 5. Stop conditions

- Empty discover: broaden the query once (drop a term, or switch
  resolution), then stop and report that the tree has no matching
  distilled context.
- Anchor found: synthesize from the shown nodes only. Do not expand
  further windows without a concrete reason.

## Worked example (verified 2026-12-20 against a scratch state root)

Discovery returns one hit per target, best match first:

```text
### [day] 2026-12-20 (day | 2026-12-20T11:00:00) | node=day:2026-12-20 | turns 0..2
**[text]** Day arc: [FTS5] search design decided; BM25 tuning left open.

### [turn] demo-session (turn | 2026-12-20T09:00:00) | node=turn:demo-session:0 | turns 0..0
**[text]** Decided: keep the [FTS5] index derived and rebuild it from nodes on demand.
```

Expanding the turn anchor with `--window 1` shows turns 0, 1, and 2:

```text
## turn:demo-session:0 | 2026-12-20T09:00:00 (turns 0..0)
Decided: keep the FTS5 index derived and rebuild it from nodes on demand.

## turn:demo-session:1 | 2026-12-20T09:05:00 (turns 1..1)
Rejected: embedding a search index inside inventory.json; too coupled to watermarks.

## turn:demo-session:2 | 2026-12-20T09:10:00 (turns 2..2)
Open: whether to support BM25 tuning for turn snippets.
```

The same `--window 1` on the session anchor returns the anchor only.
A missing anchor, `turn:demo-session:99`, prints `Node not found` to
stderr and exits 1.

## Flag reference

- `claims [--resolution RES[,RES...]] [--status STATUS[,STATUS...]]
  [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--limit N] [--json]
  [--state-root PATH]` (default resolutions: `day,weekly,monthly`)
- `search QUERY [--resolution turn|session|day|group|weekly|monthly]
  [--source-kind KIND] [--since YYYY-MM-DD] [--until YYYY-MM-DD]
  [--limit N] [--discover] [--snippet-tokens N] [--json]
  [--state-root PATH]`
- `show [--resolution day|group|session|turn|weekly|monthly]
  [--target-id ID] [--node-id ID] [--window N] [--json]
  [--state-root PATH]`
- Default state root is `~/.local/state/transcript-tree`; examples pass
  it explicitly. `group` is a legacy alias for `day`.
