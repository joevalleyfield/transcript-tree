Filed as: 261219-coverage-ratchet-to-100
FKA:
AKA:
Legacy index:

keywords: coverage, testing, ratchet, pytest-cov, branch-coverage

Parent:
Depends on: 261219-quality-gate-and-coverage-floor
Blocks:
Blocked by:
Related:

# Ratchet statement and branch coverage from 75% to 100%

Raise `transcript-tree`'s `pyproject.toml` `--cov-fail-under` threshold from the initial `75%` floor to `100%` statement-and-branch coverage (matching `vcs-tree`), closing uncovered paths module by module with deterministic, network-free tests.

## Scope

**Cadence:** Interleave one dedicated quality/coverage-ratchet commit between every feature commit until `--cov-fail-under=100` is reached. Do not stack consecutive feature commits without an intervening quality commit that raises `--cov-fail-under` in `pyproject.toml`.

Ratchet coverage upward in coherent module slices, raising `--cov-fail-under` in `pyproject.toml` alongside each slice until `100%` statement and branch coverage passes in `scripts/check`:

1. `search.py` (97%), `rules.py` (94%), `models.py` (93%), `ledger.py` (93%)
2. `refinement.py` (88%), `cli.py` (81%)
3. `adapters.py` (83%)
4. `toas_config.py` (30% — largest gap: TOML parsing, target probing with local/mocked HTTP, CLI entrypoint)

## Acceptance

- `pyproject.toml` enforces `--cov-fail-under=100` with `branch = true`.
- `scripts/check` passes with 100% statement and branch coverage across all modules in `src/transcript_tree/` without network or LLM calls.
- Any genuinely unreachable defensive branches are either simplified or explicitly documented if excluded.

## Evidence

- Baseline coverage measured on `ksoxvyxt` (`70220277`): 71% overall (`2,035` statements, `474` missed; `876` branches, `144` partial).
