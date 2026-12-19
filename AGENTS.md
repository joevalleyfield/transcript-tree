# transcript-tree Agent Notes

## Orientation

`transcript-tree` maintains an incremental, machine-local inventory of
session transcripts across heterogeneous sources and drives multi-resolution
progressive refinement (`turn` -> `session` -> `day` -> `weekly` -> `monthly`).

## VCS

This project uses Git+jj colocation. Prefer `jj` for repository operations
(`jj status`, `jj diff`, `jj log`, `jj commit`).

## Task Discipline

- Any repo-modifying work must have an associated file in `tasks/open/`.
- Close work by moving its task to `tasks/closed/` with decisions and evidence,
  and keep `tasks/WORKBOARD.md` aligned.

## Design Boundaries

- Keep source transcript directories strictly read-only.
- Store watermarks, inventory state, and distilled nodes in the machine-local
  state root (`~/.local/state/transcript-tree` by default), never inside
  cloud-synced source repositories.
- Keep discovery/watermarking deterministic and testable without network/LLM
  calls; treat model-backed summarization as a pluggable backend.
