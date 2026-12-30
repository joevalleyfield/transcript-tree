# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Decoupled, plain-`uv` release script (`scripts/release`) with explicit `--version` bumping, `./scripts/check` gating, wheel and sdist prompt verification, local annotated git tagging, and opt-in `--push`.
- Portable installation and release documentation in `README.md`.

## [0.1.0] - 2026-12-30

### Added

- Unified incremental transcript inventory and watermark ledger across Antigravity, TOAS, Codex (including `automation_run` and `.jsonl.zst` archives), Claude Code, `pi`, OpenCode, and ChatGPT exports, with meta-transcript exclusion guards.
- Multi-resolution progressive refinement (`turn` -> `session` -> `day` -> `weekly` -> `monthly`), configurable `day_boundary` rollovers, declarative noise rules, and `next-window` / `record-node` CLI primitives.
- Externalized resolution-aware distillation prompts under `src/transcript_tree/prompts/` with layered override resolution (`--prompts-dir`, `TRANSCRIPT_TREE_PROMPTS_DIR`, XDG config, and bundled fallback) and `render-prompt`.
- Derived SQLite FTS5 search index (`reindex`, `search --discover`, `show --node-id --window`), `claims` extraction, and chronological `harness-activity` export.
- Portable `distill`, `catchup` (`turns` and `nightly` modes), and cross-platform `service install|status|uninstall` (`launchd`, `systemd`, Windows Task Scheduler) with `07:20` / `15:20` / `23:20` default catch-up schedule.
- Agent skills (`skills/transcript-distiller`, `skills/transcript-tree-search`) and repository quality gate (`scripts/check`) enforcing Ruff formatting, Ruff linting, 100% statement/branch test coverage, and `uv build`.
