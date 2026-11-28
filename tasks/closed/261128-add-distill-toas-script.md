Filed as: 261128-add-distill-toas-script
FKA:
AKA:
Legacy index:

keywords: toas, script, prompt, distillation, workaround

# Add scripts/distill-toas using toas prompt seeding

## Current Reality

The `toas` starter loop was documented as a raw inline snippet without
`## TOAS:SYSTEM` seeding via `toas prompt`.

## Desired Reality

- Executable `scripts/distill-toas` (`--count N`, `--state-root PATH`) that
  seeds `## TOAS:SYSTEM` using `toas prompt` (`no-chatty-wrapper_v1` and
  `no-provider-tools_v1`), pulls one window via `next-window`, steps `toas`
  for 1 turn, and records the result via `record-node`.
- `README.md` updated to point to `scripts/distill-toas`.
