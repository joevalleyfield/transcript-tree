Filed as: 261203-unbounded-distill-default
FKA:
AKA:
Legacy index:

keywords: distill-toas, count, unbounded, cli

# Make distill-toas count unbounded by default

## Current Reality

`scripts/distill-toas` defaults `--count` to `3`, requiring a large explicit
`--count` flag to drain the pending queue.

## Desired Reality

- `count` defaults to `""` (unbounded, runs until `next-window` is `idle`).
- `--count N` / `-n N` remains supported to cap a run to `N` windows.
