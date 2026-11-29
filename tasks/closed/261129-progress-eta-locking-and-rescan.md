Filed as: 261129-progress-eta-locking-and-rescan
FKA:
AKA:
Legacy index:

keywords: locking, pending, denominator, eta, distill-toas

# Add inventory locking, full pending denominators, and distill-toas ETA/rescan

## Current Reality

- `InventoryLedger` writes `inventory.json` without `flock` or atomic replace.
- `pending` prints only session queue counts without total denominators.
- `scripts/distill-toas` prints `[i/count]` without `min(requested, pending)`,
  periodic `transcript-tree scan`, or rate/ETA estimates.

## Desired Reality

- `InventoryLedger` uses `fcntl.flock` + atomic `os.replace` for
  `inventory.json` mutations.
- `pending_work()` includes `summary` with full turn/session/group denominators
  and skipped counts, and `transcript-tree pending` prints them clearly.
- `scripts/distill-toas` runs `transcript-tree scan` every `--scan-interval`
  seconds (default 300s), computes `min(count, pending)`, and prints rate + ETA.
