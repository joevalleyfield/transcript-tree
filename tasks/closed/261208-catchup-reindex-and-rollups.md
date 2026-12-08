Filed as: 261208-catchup-reindex-and-rollups
FKA:
AKA:
Legacy index:

keywords: launchd, catchup, reindex, search, sqlite, fts5, weekly, monthly, rollup

# Update `scripts/run-catchup.sh` to refresh `search.sqlite` and period rollups

## Current Reality

- `scripts/run-catchup.sh` runs `transcript-tree scan`, checks `pending --json` (summing `turn`, `session`, `group`, `weekly`, and `monthly` counts), and invokes `scripts/distill-toas` with default `--stage auto`.
- `scripts/distill-toas --stage auto` only drains `turn`, `session`, and `group` windows; `weekly` and `monthly` rollups are only processed when `--stage weekly` or `--stage monthly` is passed explicitly.
- `scripts/run-catchup.sh` never runs `transcript-tree reindex`, leaving `~/.local/state/transcript-tree/search.sqlite` stale after nightly distillation.

## Desired Reality

- `scripts/run-catchup.sh` drains `auto` (`turn`/`session`/`group`), then `weekly` and `monthly` rollups when pending, and runs `transcript-tree reindex --state-root "$state_root"` so `search.sqlite` stays current.
- `tests/test_launchd.py` covers `reindex` execution and `weekly`/`monthly` rollup invocation.
- `~/.local/state/transcript-tree/search.sqlite` is reindexed and verified against `nodes/session/*.json` on disk.

## Decisions

- Keep `weekly` and `monthly` rollups in `scripts/run-catchup.sh` rather than a separate `launchd` job: they depend directly on daily `group` nodes produced during the `auto` pass, running them sequentially avoids `state_root` / LLM endpoint contention, and steady-state nightly overhead is 0–2 windows.
- Run `transcript-tree reindex --state-root "$state_root"` unconditionally at the end of `scripts/run-catchup.sh` (even when `pending_total == 0`) so `search.sqlite` stays current after manual daytime distillation runs as well.

## Evidence

- `ruff format --check src tests && ruff check src tests && PYTHONPATH=src pytest -q` (via `Projects/vcs-tree/.venv/bin/`): `12 files already formatted`, `All checks passed!`, `32 passed in 2.89s`.
- `/Users/tim/.local/bin/transcript-tree reindex --state-root /Users/tim/.local/state/transcript-tree` rebuilt `search.sqlite` cleanly: `{"total": 33552, "turn": 29444, "session": 2994, "group": 867, "weekly": 198, "monthly": 49}`.
