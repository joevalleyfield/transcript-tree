Filed as: 261206-default-toas-config-path
FKA:
AKA:
Legacy index:

keywords: toas, config, xdg, launchd, run-catchup, distill-toas

Parent:
Depends on: 261206-toas-config-multi-target
Blocks:
Blocked by:
Related: 261204-launchd-catchup-template

# Default to ~/.config/transcript-tree/toas.toml when present

Auto-discover `${XDG_CONFIG_HOME:-$HOME/.config}/transcript-tree/toas.toml` in `scripts/run-catchup.sh` and `scripts/distill-toas` when `--toas-config-file` and `TRANSCRIPT_TREE_TOAS_CONFIG` are unset, so the installed `launchd` job picks up the config without plist recreation.

## Current Reality
`scripts/run-catchup.sh` and `scripts/distill-toas` only enable multi-target config probing when `TRANSCRIPT_TREE_TOAS_CONFIG` or `--toas-config-file` is explicitly provided.

## Desired Reality
When `--toas-config-file` and `TRANSCRIPT_TREE_TOAS_CONFIG` are unset and `${XDG_CONFIG_HOME:-$HOME/.config}/transcript-tree/toas.toml` exists, both `scripts/run-catchup.sh` and `scripts/distill-toas` use it automatically.

## Transformations
- Update `scripts/run-catchup.sh` to fall back to `${XDG_CONFIG_HOME:-$HOME/.config}/transcript-tree/toas.toml` when present.
- Update `scripts/distill-toas` to fall back to `${XDG_CONFIG_HOME:-$HOME/.config}/transcript-tree/toas.toml` when present.
- Isolate `HOME`/`XDG_CONFIG_HOME` in existing `tests/test_launchd.py` tests and add coverage for default XDG config discovery.

## Evidence
- `ruff check src tests` passed.
- `ruff format --check src tests` passed (12 files already formatted).
- `PYTHONPATH=src pytest tests` passed (22 passed).

## Decisions
- Check `${XDG_CONFIG_HOME:-$HOME/.config}/transcript-tree/toas.toml` only when `--toas-config-file` and `TRANSCRIPT_TREE_TOAS_CONFIG` are unset, preserving explicit overrides and zero-config fallback behavior when the file is absent.
