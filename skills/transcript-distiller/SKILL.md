---
name: transcript-distiller
description: Context-bounded progressive summarizer for transcript-tree. Pulls one bounded window at a time (turn -> session -> day -> weekly -> monthly), distills it, and records the node to advance watermarks without loading raw transcripts into context.
---

# Transcript Distiller Skill

`[transcript-tree:distillation]`

You are running a **windowed progressive distillation pass** over
`transcript-tree`. Because this session is itself a distillation run, keep the
`[transcript-tree:distillation]` marker at the top so future scans record
provenance only and never recursively summarize this session.

## Context-Management Rules

1. **Never read raw transcript files directly.** Only read the bounded JSON
   returned by `transcript-tree next-window`.
2. **One bite at a time:** Process one window, write it back with
   `transcript-tree record-node`, and stop or continue only within your step
   budget.
3. **Preserve provenance & intent:** Keep concrete file paths, decisions,
   discarded directions, and open questions; drop tool-output noise. The
   per-resolution prompts externalized in `transcript_tree/prompts/` already
   encode this — render the active prompt with
   `transcript-tree render-prompt --resolution <resolution>` and follow it.

## Procedure

1. Pull the next bounded work item:

   ```bash
   transcript-tree next-window --state-root ~/.local/state/transcript-tree
   ```

   If `status` is `"idle"`, stop.

2. Distill `payload` using `context` (preceding turn summaries or prior
   session/day summary), following the externalized prompt for the window's
   `resolution`:

   ```bash
   transcript-tree render-prompt --resolution <resolution>
   ```

   The bundled prompt is the authoritative instruction; higher resolutions
   (`session`/`day`/`weekly`/`monthly`) carry forward epistemic claims —
   `decided`, `rejected`, `inferred`, `tentative`, `superseded`, `open` — as
   `Claim [...]: <one clause>` lines, so a rejected direction is recorded as
   rejected rather than compressed away. Inspect the rendered text before
   relying on it, and override any resolution with `--prompts-dir` (or
   `TRANSCRIPT_TREE_PROMPTS_DIR` / the XDG user dir) to iterate without editing
   repo code.

3. Persist the distilled node and advance the watermark:

   ```bash
   transcript-tree record-node \
     --state-root ~/.local/state/transcript-tree \
     --resolution <resolution> \
     --target-id <target_id> \
     --start-turn <start_turn> \
     --end-turn <end_turn> \
     --source-hashes <comma-joined-hashes> \
     --text "<distilled summary>"
   ```
