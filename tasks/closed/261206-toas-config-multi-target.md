Filed as: 261206-toas-config-multi-target
FKA:
AKA:
Legacy index:

keywords: toas, config, distill-toas, run-catchup, multi-target, fallback

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261204-launchd-catchup-template

# Support --toas-config-file and multi-target fallback in distill-toas

Allow `scripts/distill-toas` and `scripts/run-catchup.sh` to accept a `toas` `config.toml` via `--toas-config-file` (or `TRANSCRIPT_TREE_TOAS_CONFIG`), probe configured targets via `GET <base_url>/models`, select a live matching target without mutating the source config, fail over on connection errors, and exit cleanly when no targets are reachable.

## Current Reality
`scripts/distill-toas` invokes `toas step` without selecting among configured `[llm.targets.*]` entries or probing endpoint health, causing `ConnectError` aborts and post-step failures when the default target port is down.

## Desired Reality
`scripts/distill-toas` accepts `--toas-config-file <path>` (or `TRANSCRIPT_TREE_TOAS_CONFIG`) and `--targets <list>` (or `TRANSCRIPT_TREE_TOAS_TARGETS`), probes `GET <base_url>/models` with a short timeout and model verification, exports `TOAS_SYSTEM_CONFIG` and `TOAS_LLM_*` overrides to `toas`, fails over on mid-run connection errors, and exits cleanly when zero targets are up.

## Transformations
- Add `src/transcript_tree/toas_config.py` to parse `toas` `config.toml`, resolve targets (`[llm].target` first, supporting both `endpoints = [...]` and `[llm.endpoints.<id>]`), and probe `GET <base_url>/models`.
- Update `scripts/distill-toas` with `--toas-config-file` and `--targets` support, pre-flight probing, mid-run failover, and clean zero-target exit.
- Update `scripts/run-catchup.sh` to forward `TRANSCRIPT_TREE_TOAS_CONFIG` and `TRANSCRIPT_TREE_TOAS_TARGETS`.
- Update `tests/test_toas_config.py` and `tests/test_launchd.py` with unit and integration tests.

## Evidence
- `ruff check src tests` passed.
- `ruff format --check src tests` passed (12 files already formatted).
- `PYTHONPATH=src pytest tests` passed (21 passed).

## Decisions
- Pass selected config and target to `toas` via `TOAS_SYSTEM_CONFIG`, `TOAS_LLM_BASE_URL`, `TOAS_LLM_MODEL`, `TOAS_LLM_API_KEY`, and `TOAS_LLM_PROVIDER` without mutating the source `config.toml`.
- Bypass `HTTP_PROXY` for loopback hosts (`127.0.0.1`, `localhost`, `::1`) during `GET <base_url>/models` probing.
- Exit cleanly (`0`) without calling `next-window` or `record-node` when zero configured targets are reachable.
