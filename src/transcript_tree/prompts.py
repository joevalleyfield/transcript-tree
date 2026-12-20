"""Resolution-aware distillation prompt loading with layered overrides.

Default prompts are bundled as standalone Markdown files keyed by canonical
resolution. Operators may override any subset per resolution via a CLI directory,
an environment directory, or the XDG user directory; lookup walks those tiers and
falls back per-file to the bundled defaults.
"""

from __future__ import annotations

import os
from importlib import resources
from pathlib import Path
from typing import get_args

from transcript_tree.models import Resolution, normalize_resolution

__all__ = [
    "ENV_PROMPTS_DIR",
    "RESOLUTIONS",
    "load_prompt",
    "normalize_resolution",
    "resolve_prompt",
    "resolve_prompt_env",
]

#: Canonical resolutions, derived from the single source of truth in models.
RESOLUTIONS: tuple[str, ...] = get_args(Resolution)
ENV_PROMPTS_DIR = "TRANSCRIPT_TREE_PROMPTS_DIR"


def _bundled_prompt_text(resolution: str) -> str:
    resource = resources.files("transcript_tree") / "prompts" / f"{resolution}.md"
    return resource.read_text(encoding="utf-8")


def resolve_prompt(
    resolution: str,
    *,
    prompts_dir: str | None = None,
    env_dir: str | None = None,
    xdg_dir: str | None = None,
) -> tuple[str, str, str]:
    """Return ``(canonical_resolution, tier, text)`` for a requested resolution.

    Tier precedence (first tier providing ``<resolution>.md`` wins):
    ``prompts_dir`` (CLI) > ``env_dir`` > ``xdg_dir`` > bundled defaults.
    Legacy ``group`` normalizes to ``day``. Raises ``FileNotFoundError`` when the
    resolution is unknown, an explicit ``prompts_dir`` or ``env_dir`` does not
    exist as a directory, or no tier — including the bundled defaults — provides
    the file. Raises ``ValueError`` when a matching override file is empty or
    whitespace-only.
    """
    canonical = normalize_resolution(resolution)
    if canonical not in RESOLUTIONS:
        raise FileNotFoundError(f"unknown resolution: {resolution!r}")
    candidates: list[tuple[str, Path]] = []
    if prompts_dir:
        cli_path = Path(prompts_dir)
        if not cli_path.is_dir():
            raise FileNotFoundError(f"prompts directory not found: {prompts_dir}")
        candidates.append(("cli", cli_path / f"{canonical}.md"))
    if env_dir:
        env_path = Path(env_dir)
        if not env_path.is_dir():
            raise FileNotFoundError(f"prompts directory not found: {env_dir}")
        candidates.append(("env", env_path / f"{canonical}.md"))
    if xdg_dir:
        candidates.append(("xdg", Path(xdg_dir) / f"{canonical}.md"))
    for tier, path in candidates:
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            if not text.strip():
                raise ValueError(f"prompt file is empty: {path}")
            return canonical, tier, text
    return canonical, "bundled", _bundled_prompt_text(canonical)


def _env_xdg_dirs() -> tuple[str | None, str | None]:
    """Discover the env-var and XDG override directories from the environment."""
    env_dir = os.environ.get(ENV_PROMPTS_DIR) or None
    xdg_base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    xdg_dir = str(Path(xdg_base) / "transcript-tree" / "prompts")
    return env_dir, xdg_dir


def resolve_prompt_env(resolution: str, *, prompts_dir: str | None = None) -> tuple[str, str, str]:
    """Like :func:`resolve_prompt`, discovering env/XDG directories from the environment."""
    env_dir, xdg_dir = _env_xdg_dirs()
    return resolve_prompt(resolution, prompts_dir=prompts_dir, env_dir=env_dir, xdg_dir=xdg_dir)


def load_prompt(resolution: str, *, prompts_dir: str | None = None) -> str:
    """Load effective prompt text, resolving env/XDG directories from the environment."""
    return resolve_prompt_env(resolution, prompts_dir=prompts_dir)[2]
