Filed as: 261220-decoupled-release-process
FKA:
AKA:
Legacy index:

keywords: release, version, tag, changelog, wheel, uv, publish, README

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261220-push-to-github, 261220-externalize-distillation-prompts

# Decouple the release process from machine-specific setup

Claim: releasing transcript-tree is currently implicit - scripts/check
runs uv build as a quality gate, the version is a hardcoded 0.1.0, and
the README installs from an absolute /Users/tim path - so cutting a
release requires Tim's machine and manual steps, with no tag, no
changelog, and no wheel-content verification. Failure modes: version
drift between pyproject.toml and docs, a wheel that builds but ships
without the prompt data files (runtime failure, not build failure),
and install instructions that break on any other machine or in CI.
Desired property: a single-command, plain-uv, path-free release that
checks, versions, builds, verifies the wheel, and tags locally, with
publishing as an explicit opt-in after the GitHub push task lands.

## Scope

- Version source of truth: pyproject.toml [project] version, decided
  (cycle). The release takes an explicit version and never auto-guesses
  the next number; the operator supplies the bump.
- New scripts/release (bash, set -euo pipefail, project_root derived
  from BASH_SOURCE as in scripts/check). Plain uv only - no uvt or
  other machine-specific wrapper, no absolute paths, no ~/.toas
  assumptions, no gh requirement for local modes. Modes:
  - --help: usage and exit 0.
  - --check: run ./scripts/check only; no version change, no tag.
  - --build-only: run ./scripts/check, then uv build; no version
    change, no tag.
  - --version X.Y.Z [--dry-run] [--push]: validate X.Y.Z as
    MAJOR.MINOR.PATCH, update pyproject.toml, run ./scripts/check,
    uv build, verify the wheel (below), then create annotated git
    tag vX.Y.Z locally. --dry-run prints the planned steps and writes
    nothing. --push additionally pushes the version commit and the tag
    only if an origin remote exists; without a remote it fails with an
    actionable message pointing at 261220-push-to-github and creates
    no remote implicitly. Never force-push.
- Wheel verification (stdlib-only inline Python, bash glue as in
  scripts/distill-toas; do not promote to package code to chase the
  coverage gate): open dist/*.whl as a zip and assert all five
  transcript_tree/prompts/{turn,session,day,weekly,monthly}.md are
  present, and assert the sdist contains the same files. A missing
  prompt file fails the release even though uv build succeeded.
- CHANGELOG.md: new file, Keep a Changelog style. An idea of mine:
  draft each release section from the WORKBOARD:CLOSED entries since
  the previous tag, then let the operator review before tagging.
  Reason: the workboard already records what shipped; duplicating it
  by hand invites drift. The script prints a proposed section; it does
  not rewrite history silently.
- README install decoupled: remove the /Users/tim/Documents/Projects
  editable path. Document, in order: uv tool install transcript-tree
  once published; uv tool install --from . transcript-tree from a
  checkout; uv tool install --from git+https://github.com/<owner>/transcript-tree
  after the push task lands. Skill symlinks become relative
  (ln -sfn "$PWD/skills/transcript-distiller" ~/.agents/skills/transcript-distiller)
  with a note that the path is from the checkout root. No machine-specific
  paths in README.md or scripts/.
- jj + git colocation: version and changelog changes are committed
  with jj (repo preference); the tag is created on the resulting git
  commit. Document that tags point at commits, not change ids, and
  that the commit carries provenance trailers per operator notes.
- Publishing: decided (cycle) GitHub Releases / local artifacts only
  by default. No uv publish or twine upload without an explicit
  --publish-pypi flag and a token supplied via environment; PyPI
  publication itself is an open question below, not a default.

## Acceptance

- scripts/release --help, --check, and --build-only work; --check and
  --build-only change no version and create no tag.
- --version with --dry-run prints the plan and writes nothing.
  A real --version bump, run in a jj scratch workspace, updates
  pyproject.toml, passes ./scripts/check, builds, verifies the wheel,
  and creates annotated tag vX.Y.Z; the wheel-missing-prompt negative
  case (prompt file removed in the scratch copy) fails verification.
- --push without an origin remote fails closed with an actionable
  message; with a remote it pushes commit and tag only, never with
  force.
- grep -rn "/Users/" README.md scripts/ returns nothing (tasks/
  history excluded).
- CHANGELOG.md exists with an Unreleased section and a first release
  entry; ./scripts/check still passes.

## Evidence

Verified (2026-12-20):
- pyproject.toml: version = "0.1.0" hardcoded, hatchling backend,
  no dynamic versioning; console script transcript-tree = transcript_tree.cli:main.
- scripts/check runs ruff format --check, ruff check, pytest with
  --cov-fail-under=100, then uv build - a gate, not a release (no
  version bump, tag, changelog, or publish step).
- README.md Installation uses uv tool install --editable
  /Users/tim/Documents/Projects/transcript-tree and an absolute
  symlink path - machine-specific.
- ls of the tree shows no .github/, no CHANGELOG.md, and scripts/
  contains only check, distill-toas, install-launchd.sh, run-catchup.sh;
  rg for release/publish found only search-index rebuild references.
  Tag state was not enumerated; confirm with git tag -l during
  implementation before assuming none exist.
- Prior wheel inspection (261220-externalize-distillation-prompts)
  confirmed hatchling bundles src/transcript_tree/prompts/*.md, but
  nothing gates that on future builds - hence the verification step.
- Operator notes prefer plain uv in shared scripts and instructions.

## Notes

- Decided (cycle): explicit version, local tag by default, push as
  opt-in. Releasing should never surprise the operator with a push
  or a guessed version.
- Depends on 261220-push-to-github only for --push / GitHub Release
  publishing. Local --check, --build-only, --dry-run, and version
  bumping work before any remote exists.

## Open Questions

- PyPI: publish to PyPI at all, or stay GitHub-only? No action until
  the operator decides; the --publish-pypi flag stays unimplemented
  until then.
- GitHub Releases: create a Release object from the tag (gh release
  create) as part of --push, or tag only and let the operator attach
  notes? Default in this task: tag only.

## Resolution (2026-12-30)

- Added executable `scripts/release` using plain `uv` and stdlib Python helpers (`--help`, `--check`, `--build-only`, `--version X.Y.Z [--dry-run] [--push]`, reserving `--publish-pypi` as unimplemented).
- Wheel and sdist verification in `scripts/release` inspects built `dist/*.whl` and `dist/*.tar.gz` artifacts to require all five `transcript_tree/prompts/{turn,session,day,weekly,monthly}.md` files before committing or creating annotated tag `vX.Y.Z` on the resulting git commit SHA.
- `scripts/release --version` prints a proposed `CHANGELOG.md` section derived from `WORKBOARD:CLOSED` entries since the previous `v*` tag without silently rewriting history.
- Added `CHANGELOG.md` (Keep a Changelog format with `[Unreleased]` and `[0.1.0] - 2026-12-30`), decoupled `README.md` install commands and relative skill symlink commands (`Releasing` section documenting `jj`+`git` tag semantics and provenance trailers), and added `tests/test_release.py`.
- Verified `./scripts/check` passes (`69 passed`, `100.00%` statement/branch coverage), `rg -n "/Users/" README.md scripts/` returns no matches, and both `--version 0.2.0` and the missing-prompt negative case behave as specified in an isolated `jj` scratch workspace (cleaned up after verification).
