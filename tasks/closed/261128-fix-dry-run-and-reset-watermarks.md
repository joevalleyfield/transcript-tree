Filed as: 261128-fix-dry-run-and-reset-watermarks
FKA:
AKA:
Legacy index:

keywords: dry-run, watermarks, reset, cli

# Fix refine --dry-run mutation and add reset-watermarks command

## Current Reality

`transcript-tree refine --dry-run` ignores `--dry-run` and writes extractive
`SummaryNode`s and advances watermarks across all discovered sessions, leaving
`pending` empty for `./scripts/distill-toas`.

## Desired Reality

- `transcript-tree refine --dry-run` does not mutate `inventory.json` or write
  to `nodes/`; it prints the pending counts that would be processed.
- `transcript-tree reset-watermarks [--extractive-only | --all]` resets
  watermarks (and removes matching extractive nodes) so sessions can be
  re-queued for real distillation.
