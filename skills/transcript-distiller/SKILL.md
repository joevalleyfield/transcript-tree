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
   discarded directions, and open questions; drop tool-output noise.

## Procedure

1. Pull the next bounded work item:

   ```bash
   transcript-tree next-window --state-root ~/.local/state/transcript-tree
   ```

   If `status` is `"idle"`, stop.

2. Distill `payload` using `context` (preceding turn summaries or prior
   session/day summary):
   - **`turn`:** 1–3 concise sentences capturing what was asked, what changed or
     was decided, and any tools/files involved.
   - **`session`:** Fold the new `turn` summaries onto `context` (the prior
     session summary) into a cohesive narrative: starting point, key shifts,
     landed artifacts, and next open question.
   - **`day`:** Synthesize the `session` summaries in the day window into
     a compact cross-session arc.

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
