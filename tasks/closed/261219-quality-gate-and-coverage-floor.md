Filed as: 261219-quality-gate-and-coverage-floor
FKA:
AKA:
Legacy index:

keywords: quality-gate, coverage, pytest-cov, ruff, scripts-check, verification

Parent:
Depends on:
Blocks: 261219-coverage-ratchet-to-100
Blocked by:
Related: 261219-day-resolution-naming

# Adopt `scripts/check` quality gate with branch coverage ratchet floor

Adopt the `vcs-tree` verification discipline in `transcript-tree`: a single pre-commit `scripts/check` gate running `ruff format --check`, `ruff check`, `pytest` with statement-and-branch coverage, and `uv build`, backed by `AGENTS.md` guidance. Baseline coverage is 71% (`474` missed statements, `144` partial branches, heavily concentrated in `toas_config.py` at 30%), so this task establishes the gate immediately at a `75%` ratchet floor and opens `261219-coverage-ratchet-to-100` to climb module-by-module to 100%.

## Scope

- Add `pytest-cov>=6.0` to `[dependency-groups].dev` and configure `[tool.pytest.ini_options]` and `[tool.coverage.*]` (`branch = true`, `--cov=transcript_tree`, `--cov-fail-under=75`) in `pyproject.toml`.
- Add `scripts/check` running `ruff format --check`, `ruff check`, `uv run pytest -q`, and `uv build`.
- Add `.coverage` / `.coverage.*` to `.gitignore`.
- Document the `scripts/check` verification gate in `AGENTS.md`.
- Fix current Ruff formatting/lint issues (`RUF012` on `InventoryLedger._LEGACY_NODE_DIRS` and formatting in 4 files).
- Add regression tests for the `day`/`group` boundary fixes from `ksoxvyxt` and any minimal targeted coverage needed to cleanly clear the `75%` floor.

## Acceptance

- `scripts/check` exists, is executable, and passes cleanly (`ruff format --check`, `ruff check`, `uv run pytest -q` with `--cov-fail-under=75` and `branch = true`, and `uv build`).
- `AGENTS.md` documents `scripts/check` as the pre-commit quality gate.
- `tasks/open/261219-coverage-ratchet-to-100.md` tracks the staged climb to 100% statement-and-branch coverage.
- Regression tests cover pre-existing `search.sqlite` `'group'` rows, `load_node` `day:`/`group:` fallback, `load_nodes("group")` precedence over stale legacy nodes, and direct `record_node(resolution="group")`.

## Evidence

- Baseline measurement on `ksoxvyxt` (`70220277`): 4 files unformatted (`cli.py`, `ledger.py`, `models.py`, `tests/test_transcript_tree.py`), 1 Ruff error (`RUF012` in `ledger.py:213`), and 71% combined statement+branch coverage (`33 passed`).

## Closure Decisions & Verification

- Adopted the `vcs-tree` quality gate in `scripts/check` (`ruff format --check`, `ruff check`, `uv run pytest -q`, `uv build`) and documented it in `AGENTS.md`.
- Configured `pytest-cov>=6.0` with `branch = true`, `--cov=transcript_tree`, `--cov-report=term-missing:skip-covered`, and `--cov-fail-under=75` in `pyproject.toml`, and added `.coverage` / `.coverage.*` to `.gitignore`.
- Fixed `RUF012` on `InventoryLedger._LEGACY_NODE_DIRS` (`ClassVar[dict[str, str]]`) and formatted all source/test files.
- Added regression tests covering pre-existing `search.sqlite` `'group'` rows, `load_node` `day:`/`group:` fallback, `load_nodes("group")` precedence over legacy nodes, direct `record_node(resolution="group")`, and `toas_config.main()` paths.
- Opened `tasks/open/261219-coverage-ratchet-to-100.md` to track the staged climb from `75%` to `100%`.
- Verified end-to-end with `env NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost ./scripts/check`: `ruff format --check` (12 files formatted), `ruff check` (all checks passed), `pytest` (`34 passed`, `75.51%` statement+branch coverage >= `75%`), and `uv build` (sdist + wheel built).
