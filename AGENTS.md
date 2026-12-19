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

## Verification

Before any code commit, run `scripts/check`. It is the repository-local quality
gate and must pass Ruff formatting, Ruff lint, the full pytest suite with the
statement-and-branch coverage requirement configured in `pyproject.toml`, and
`uv build`. Documentation and task-only commits may use narrower checks when no
source or test files are changed.

**Coverage ratchet cadence (until 100%):** Interleave a dedicated
quality/coverage-ratchet commit between every feature commit until
`--cov-fail-under=100` is reached (`tasks/open/261219-coverage-ratchet-to-100.md`).
Each quality commit closes uncovered statements/branches in a coherent slice and
raises `--cov-fail-under` in `pyproject.toml` to lock in the gain.
