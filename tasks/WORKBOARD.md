# transcript-tree Workboard

> **Status:** Bootstrapping unified inventory and multi-resolution refinement MVP
> **Last Sync:** 2026-12-20

## 1. Open Queue

<!-- WORKBOARD:OPEN:START -->
- `261220-decoupled-release-process` - Add a plain-uv, path-free `scripts/release` (explicit version, `scripts/check` + `uv build` + wheel prompt verification, local annotated `vX.Y.Z` tag, opt-in push) plus `CHANGELOG.md` and portable README install, decoupled from Tim's machine and from PyPI by default.
- `261220-push-to-github` - Create the first `origin` remote and push full jj+git history (all decisions recorded 2026-12-20: personal owner, public, MIT, default branch main, topics, description); pre-flight clean `@`, branch/bookmark, `.gitignore` and secret/history audit, then create + push, no force-push.


<!-- WORKBOARD:OPEN:END -->

## 2. Recent Closures

- `261220-fts5-query-sanitization` — Sanitized raw `search` queries in `search.py` (`_sanitize_fts5_query`: quote each token/user phrase as an FTS5 phrase, `AND`-joined; punctuation-only tokens dropped, nothing searchable → clean no-hit) and added an `OperationalError` backstop in the `cli.py` search handler (stderr diagnostic, rc 1, no traceback); hyphenated/dotted terms now return hits or `No matching distilled nodes.`; added 3 tests and updated `SKILL.md` quoting guidance; verified `./scripts/check` passes at `100.00%` coverage (`51 passed`) and the installed binary against the scratch state root.
- `261220-search-context-skill` - Added read-only `skills/transcript-tree-search/` skill (discover -> `show --node-id --window`, turn-only windows, citation format, guardrails) with every example verified against a seeded scratch state root; README install updated; FTS5 quoting gap filed as `261220-fts5-query-sanitization`.

<!-- WORKBOARD:CLOSED:START -->
- `261228-harness-activity-export-and-scannable-prompts` — Added read-only `export_harness_activity()` in `search.py` and `transcript-tree harness-activity` (`--since`/`--until`/`--limit`/`--json`) with earliest-turn ordering, plus updated bundled `turn.md` and `session.md` prompts for scannable lead + bullets formatting; verified `./scripts/check` passes at `100.00%` coverage.
- `261224-search-skill-claims-and-triggers` — Extended `skills/transcript-tree-search/SKILL.md` with `transcript-tree claims` workflow/flags and concrete recall trigger cues in the frontmatter `description`; verified against `transcript-tree claims --help` and live read-only output.
- `261223-codex-automation-run-support` — Added root Codex `automation_run` turn parsing (`function_call_output` with `name == "automation_run"`) in `adapters.py` while excluding Codex subagent rollouts via first-`session_meta` `source.subagent` detection (including forked subagents that replay parent `automation_run`); verified `./scripts/check` passes (`53 passed`, `100.00%` coverage) and live dry-run on `~/.codex/sessions/2026/12/22` recovers all 5 root PM automation rollouts.
- `261222-claims-subcommand` — Added read-only `extract_claims()` in `search.py` and `transcript-tree claims` in `cli.py` parsing both `Claim <status>:` and legacy `Claim [<status>]:` lines with status/resolution/date/limit filters, deduplication, and `[node_id]` provenance; verified `./scripts/check` passes (`52 passed`, `100.00%` coverage) and live smoke query returns grouped weekly/monthly claims.
- `261220-externalize-distillation-prompts` — Externalized the distillation prompt out of `scripts/distill-toas` into per-resolution files under `src/transcript_tree/prompts/` with a layered `prompts.py` loader (CLI `--prompts-dir` > `TRANSCRIPT_TREE_PROMPTS_DIR` > XDG > bundled, per-file fallback), added `transcript-tree render-prompt` and `distill-toas --dry-run-prompt` for offline prompt inspection, aligned `SKILL.md`, and kept `./scripts/check` at `100.00%` coverage (`48 passed`).
- `261219-coverage-ratchet-to-100` — Ratcheted statement and branch coverage from `75%` to **`100.00%`** across all 9 modules (`1959` statements, `792` branches, `0` missed, `0` partial), bumped `requires-python = ">=3.11"` (dropping the 251-line fallback TOML parser in `toas_config.py`), and enforced `--cov-fail-under=100` in `pyproject.toml`; verified `./scripts/check` passes (`44 passed`, `100.00%` coverage).
- `261211-search-discovery-and-turn-windows` — Added `start_turn`/`end_turn` to the FTS5 index and `discover_nodes()` in `search.py` (grouped one-per-target with bounded match snippets and post-grouping limit), wired `search --discover [--snippet-tokens N]` and `show --node-id ID [--window N]` in `cli.py` with actionable stderr diagnostics on missing/stale anchors; verified `./scripts/check` passes (`37 passed`, `77.22%` coverage).
- `261219-configurable-day-boundaries` — Added `DayBoundaryConfig` and `day_key_for_timestamp()` in `models.py`, persisted `day_boundary` in `inventory.json` with `InventoryLedger.session_day_key()` dynamic bucketing across `ledger.py` and `refinement.py`, and added `transcript-tree day-boundary show|set`; verified `./scripts/check` passes (`35 passed`, `76.13%` coverage).
- `261219-quality-gate-and-coverage-floor` — Adopted `scripts/check` (`ruff format --check`, `ruff check`, `pytest` with branch coverage, `uv build`), `pytest-cov` (`--cov-fail-under=75` ratchet floor), `AGENTS.md` verification gate, Ruff fixes (`RUF012` + formatting), and `day`/`group` + `toas_config` regression tests; verified `./scripts/check` passes (`34 passed`, `75.51%` coverage).
- `261219-day-resolution-naming` — Exposed `day` as the primary resolution name across CLI, `models.py`, `ledger.py`, `refinement.py`, `search.py`, `scripts/distill-toas`, and docs with backward compatibility for legacy `group:` nodes, `group_watermarks`, and `--resolution group` / `--stage group`; fixed search resolution normalization, `load_nodes` target-id deduplication, and `reset-watermarks` legacy cleanup; verified 33/33 tests pass.
- `261208-catchup-reindex-and-rollups` — Updated `scripts/run-catchup.sh` to run `--stage weekly` and `--stage monthly` rollups after `auto` distillation and rebuild `search.sqlite` via `transcript-tree reindex`; verified `2,994` session nodes indexed.
- `261206-neighboring-context-for-turn-0` — Added `group_key` and `source_kind` to `turn` windows and seeded `turn 0` `context` from the most recent neighboring `session` (or `group`) summary in the same `group_key`.
- `261206-o1-turn-context-lookup` — Replaced full `load_nodes("turn")` scan in `next_windows` with O(1) `load_node("turn", f"turn:{sid}:{idx}")` lookups.
- `261206-toas-logical-turns-and-context` — Folded `tool_result` `## TOAS:USER` blocks and `## TOAS:ASSISTANT` replies into logical turns in `parse_toas_markdown`, and kept `next_windows` to 1 turn per session per batch so running `context` stays fresh.
- `261206-batch-next-window` — Added `--limit N` to `transcript-tree next-window` and batched window fetching (`--limit 20`) in `scripts/distill-toas` to amortize `0.85s` per-call inventory/node scan overhead.
- `261206-fallback-only-reset-and-opt-in` — Added `--fallback-only` to `transcript-tree reset-watermarks` and made `[fallback]` recording in `scripts/distill-toas` opt-in via `--allow-fallback`.
- `261206-default-toas-config-path` — Auto-discovered `${XDG_CONFIG_HOME:-$HOME/.config}/transcript-tree/toas.toml` in `scripts/run-catchup.sh` and `scripts/distill-toas` when present so `launchd` jobs pick it up without plist recreation.
- `261206-toas-config-multi-target` — Added `--toas-config-file` / `TRANSCRIPT_TREE_TOAS_CONFIG` and `--targets` support to `scripts/distill-toas` and `scripts/run-catchup.sh`, with `GET <base_url>/models` probing, mid-run failover, and clean zero-target exit.
- `261204-launchd-catchup-template` — Added standalone `launchd` catch-up template (`23:05`), `scripts/run-catchup.sh` (`scan` + `pending` + unbounded `distill-toas`), idempotent `scripts/install-launchd.sh` (`--dry-run` / `--uninstall`), and tests.
- `261203-elide-user-text-and-subagent-brief-rules` — Elided non-Tim `user_text` in place (removing duplicate `tim_text`), updated `rules apply` to re-read cached `TurnRecord`s, and added `regex` rules for orchestrator/subagent briefs.
- `261203-unbounded-distill-default` — Made `scripts/distill-toas` `--count` unset/unbounded by default (draining until `idle`, while keeping `--count N` to cap).
- `261202-noise-rules-and-tim-text` — Added declarative `noise_rules.json`, 4-way `user_text_kind` + `tim_text` span extraction, 2nd Codex approval variant, and `transcript-tree rules list|add|apply`.
- `261202-fts5-search-and-period-rollups` — Added derived SQLite `FTS5` `search` + `reindex` commands and `weekly` (`YYYY-Www`) / `monthly` (`YYYY-MM`) roll-up stages across `next-window`, `record-node`, `show`, and `scripts/distill-toas`.
- `261130-add-chatgpt-export-adapter` — Added ChatGPT data-export adapter (`conversations.json` / `conversations-*.json`) and `--chatgpt-root` CLI flag.
- `261129-progress-eta-locking-and-rescan` — Added `fcntl.flock` + atomic `inventory.json` writes, full turn/session/group denominators to `pending`, and periodic `scan` + `min(requested, pending)` + ETA to `scripts/distill-toas`.
- `261129-skip-auto-approval-traffic` — Classified Codex auto-approval review sessions as `auto_approval` so they are counted in `inventory.json` and skipped from `pending_work()` and distillation.
- `261128-source-timestamp-and-verbatim-user-text` — Added `source_timestamp` and verbatim `user_text` to `SummaryNode`, populated automatically in `record_node` / `ProgressiveRefiner`, filtered Codex harness boilerplate, and updated `show`.
- `261128-fix-dry-run-and-reset-watermarks` — Fixed `refine --dry-run` so it does not mutate watermarks/nodes, and added `reset-watermarks [--extractive-only | --all]`.
- `261128-add-distill-toas-script` — Added executable `scripts/distill-toas` seeding `## TOAS:SYSTEM` via `toas prompt`, and updated `README.md`.
- `261128-support-codex-zst` — Added `.jsonl.zst` discovery and `zstd -dc` decompression in `discover_codex_sessions` / `parse_codex_jsonl` for `~/.codex/archived_sessions`.
- `261128-fix-codex-and-toas-discovery` — Added `response_item` user-message parsing for Codex rollouts, `~/.codex/archived_sessions` default root, and pruned recursive `.toas/session*.md` discovery under `~/Documents`.
- `261128-add-pi-and-opencode-adapters` — Added `pi` JSONL (`~/.pi/agent/sessions`) and OpenCode SQLite (`~/.local/share/opencode/opencode.db`) adapters, CLI flags/defaults, README updates, and tests.
- `261128-show-defaults-and-install` — Added `show` subcommand, default scan roots (`antigravity`, `codex`, `claude`, `toas`), updated `README.md` with 2–3 step starter loop, and installed CLI + skill.
- `261128-add-codex-claude-and-skill-protocol` — Added Codex & Claude adapters, `[transcript-tree:distillation]` meta-session guard, `next-window`/`record-node` CLI, and `skills/transcript-distiller/SKILL.md`.
- `261128-bootstrap-unified-index` — Bootstrapped canonical turn/session/summary models, machine-local watermark ledger, Antigravity/TOAS adapters, windowed progressive-refinement planner, CLI, and pytest suite.
<!-- WORKBOARD:CLOSED:END -->
