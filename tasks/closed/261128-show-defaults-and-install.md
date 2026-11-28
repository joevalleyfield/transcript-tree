Filed as: 261128-show-defaults-and-install
FKA:
AKA:
Legacy index:

keywords: cli, show, defaults, install, skill

# Add show subcommand, default scan roots, and install/skill setup

## Current Reality

`transcript-tree scan` requires explicit `--*-root` flags, there is no `show`
command to read distilled nodes as Markdown, and `README.md` only documents the
initial 4 quickstart commands.

## Desired Reality

- `transcript-tree scan` defaults to `~/.gemini/antigravity/brain`,
  `~/.codex/sessions`, `~/.claude/projects`, and `~/Documents/.toas` when no
  explicit root flags are supplied.
- `transcript-tree show` prints distilled `group`, `session`, or `turn` nodes
  as readable Markdown (or `--json`).
- `README.md` documents the full workflow including a small 2–3 iteration
  starter loop, and `transcript-tree` + `skills/transcript-distiller` are
  installed locally.
