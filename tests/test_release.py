from __future__ import annotations

import os
import stat
import subprocess
import tarfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).parents[1]
RELEASE_SCRIPT = REPO_ROOT / "scripts" / "release"
PROMPTS = ("turn.md", "session.md", "day.md", "weekly.md", "monthly.md")


def _init_git_fixture(tmp_path: Path, *, exclude_prompts: bool = False) -> Path:
    repo = tmp_path / "fixture"
    (repo / "src" / "transcript_tree" / "prompts").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "scripts").mkdir()
    (repo / "tasks").mkdir()

    (repo / "src" / "transcript_tree" / "__init__.py").write_text(
        '__all__ = ["ok"]\n\ndef ok() -> bool:\n    return True\n',
        encoding="utf-8",
    )
    for name in PROMPTS:
        (repo / "src" / "transcript_tree" / "prompts" / name).write_text(
            f"# {name}\nPrompt body\n",
            encoding="utf-8",
        )

    wheel_exclude = 'exclude = ["src/transcript_tree/prompts/**"]\n' if exclude_prompts else ""
    (repo / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["hatchling>=1.27"]\nbuild-backend = "hatchling.build"\n\n'
        '[project]\nname = "transcript-tree"\nversion = "0.1.0"\n'
        'description = "Fixture"\nrequires-python = ">=3.11"\ndependencies = []\n\n'
        '[tool.hatch.build.targets.wheel]\npackages = ["src/transcript_tree"]\n'
        f"{wheel_exclude}\n"
        '[tool.hatch.build.targets.sdist]\ninclude = ["/pyproject.toml", "/src", "/tests", "/scripts"]\n',
        encoding="utf-8",
    )
    (repo / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n", encoding="utf-8")
    (repo / "tasks" / "WORKBOARD.md").write_text(
        "<!-- WORKBOARD:CLOSED:START -->\n"
        "- `261230-fixture-item` — Added fixture test coverage.\n"
        "<!-- WORKBOARD:CLOSED:END -->\n",
        encoding="utf-8",
    )
    check_script = repo / "scripts" / "check"
    check_script.write_text("#!/usr/bin/env bash\nset -euo pipefail\nuv build\n", encoding="utf-8")
    check_script.chmod(check_script.stat().st_mode | stat.S_IXUSR)

    rel_copy = repo / "scripts" / "release"
    rel_copy.write_text(RELEASE_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
    rel_copy.chmod(rel_copy.stat().st_mode | stat.S_IXUSR)

    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True, capture_output=True)
    return repo


def test_release_help_exits_zero() -> None:
    res = subprocess.run(
        [str(RELEASE_SCRIPT), "--help"], capture_output=True, text=True, check=True
    )
    assert "--version X.Y.Z" in res.stdout
    assert "--build-only" in res.stdout
    assert "git commits, not jj change IDs" in res.stdout


def test_release_rejects_invalid_args_and_publish_pypi() -> None:
    bad_ver = subprocess.run(
        [str(RELEASE_SCRIPT), "--version", "v1.2.3"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert bad_ver.returncode == 2
    assert "Invalid version" in bad_ver.stderr

    pypi = subprocess.run(
        [str(RELEASE_SCRIPT), "--publish-pypi"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert pypi.returncode == 2
    assert "unimplemented" in pypi.stderr


def test_release_dry_run_and_push_without_origin(tmp_path: Path) -> None:
    repo = _init_git_fixture(tmp_path)
    before_toml = (repo / "pyproject.toml").read_text(encoding="utf-8")

    dry = subprocess.run(
        [str(repo / "scripts" / "release"), "--version", "0.2.0", "--dry-run"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "[dry-run] Current version: 0.1.0 -> Target version: 0.2.0" in dry.stdout
    assert "`261230-fixture-item`: Added fixture test coverage." in dry.stdout
    assert (repo / "pyproject.toml").read_text(encoding="utf-8") == before_toml
    tags = subprocess.run(
        ["git", "tag", "-l"], cwd=repo, capture_output=True, text=True, check=True
    )
    assert tags.stdout.strip() == ""

    no_origin = subprocess.run(
        [str(repo / "scripts" / "release"), "--version", "0.2.0", "--push"],
        cwd=repo,
        check=False,
        capture_output=True,
        text=True,
    )
    assert no_origin.returncode == 1
    assert "261220-push-to-github.md" in no_origin.stderr
    assert (repo / "pyproject.toml").read_text(encoding="utf-8") == before_toml


def test_release_bump_tag_push_and_missing_prompt_failure(tmp_path: Path) -> None:
    repo = _init_git_fixture(tmp_path)
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", str(origin)], check=True, capture_output=True)
    subprocess.run(["git", "remote", "add", "origin", str(origin)], cwd=repo, check=True)

    env = os.environ.copy()
    env["PROVENANCE_TRAILERS"] = "LLM-Agent: test"

    res = subprocess.run(
        [str(repo / "scripts" / "release"), "--version", "0.2.0", "--push"],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Verified wheel" in res.stdout
    assert 'version = "0.2.0"' in (repo / "pyproject.toml").read_text(encoding="utf-8")

    with zipfile.ZipFile(repo / "dist" / "transcript_tree-0.2.0-py3-none-any.whl") as zf:
        names = set(zf.namelist())
        for name in PROMPTS:
            assert f"transcript_tree/prompts/{name}" in names

    with tarfile.open(repo / "dist" / "transcript_tree-0.2.0.tar.gz", "r:gz") as tf:
        sdist_names = tf.getnames()
        for name in PROMPTS:
            assert any(n.endswith(f"/src/transcript_tree/prompts/{name}") for n in sdist_names)

    tag_msg = subprocess.run(
        ["git", "tag", "-n9", "v0.2.0"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Release v0.2.0" in tag_msg.stdout

    remote_refs = subprocess.run(
        ["git", "ls-remote", str(origin)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "refs/heads/main" in remote_refs.stdout
    assert "refs/tags/v0.2.0" in remote_refs.stdout

    # Negative case: wheel missing prompt files fails verification before commit/tag.
    bad_repo = _init_git_fixture(tmp_path / "bad", exclude_prompts=True)
    bad = subprocess.run(
        [str(bad_repo / "scripts" / "release"), "--version", "0.2.0"],
        cwd=bad_repo,
        check=False,
        capture_output=True,
        text=True,
    )
    assert bad.returncode != 0
    assert "missing or empty prompt files" in bad.stderr
    bad_tags = subprocess.run(
        ["git", "tag", "-l"], cwd=bad_repo, capture_output=True, text=True, check=True
    )
    assert bad_tags.stdout.strip() == ""
