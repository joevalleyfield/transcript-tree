from __future__ import annotations

import json
import os
import plistlib
import stat
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).parents[1]
INSTALL_SCRIPT = REPO_ROOT / "scripts" / "install-launchd.sh"
RUN_SCRIPT = REPO_ROOT / "scripts" / "run-catchup.sh"


def _write_executable(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def test_install_dry_run_renders_valid_plist_and_label(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    agents_dir = tmp_path / "agents"
    logs_dir = tmp_path / "logs"

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(fake_home),
            "LAUNCHD_HOSTNAME": "My Host!",
            "LAUNCHD_USER": "Alice_01",
            "LAUNCHD_AGENTS_DIR": str(agents_dir),
            "LAUNCHD_LOGS_DIR": str(logs_dir),
        }
    )

    result = subprocess.run(
        [str(INSTALL_SCRIPT), "--dry-run"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    assert "# Label: local.my-host.alice_01.transcript-tree.catchup" in result.stdout
    assert "# Label: local.my-host.alice_01.transcript-tree.turns" in result.stdout
    xml_blocks = result.stdout.split("<?xml")
    assert len(xml_blocks) == 3

    catchup_plist = plistlib.loads(("<?xml" + xml_blocks[1].split("# Label:")[0]).encode("utf-8"))
    turns_plist = plistlib.loads(("<?xml" + xml_blocks[2]).encode("utf-8"))

    assert catchup_plist["Label"] == "local.my-host.alice_01.transcript-tree.catchup"
    assert catchup_plist["ProgramArguments"] == ["/bin/bash", str(RUN_SCRIPT)]
    assert catchup_plist["WorkingDirectory"] == str(fake_home / "Documents")
    assert catchup_plist["StartCalendarInterval"] == [
        {"Hour": 7, "Minute": 20},
        {"Hour": 15, "Minute": 20},
        {"Hour": 23, "Minute": 20},
    ]
    assert str(fake_home / ".local/bin") in catchup_plist["EnvironmentVariables"]["PATH"]
    assert catchup_plist["StandardOutPath"] == str(logs_dir / "transcript-tree-catchup.log")
    assert catchup_plist["StandardErrorPath"] == str(logs_dir / "transcript-tree-catchup.log")

    assert turns_plist["Label"] == "local.my-host.alice_01.transcript-tree.turns"
    assert turns_plist["ProgramArguments"] == ["/bin/bash", str(RUN_SCRIPT), "--mode", "turns"]
    assert turns_plist["StartCalendarInterval"] == {"Minute": 5}
    assert turns_plist["StandardOutPath"] == str(logs_dir / "transcript-tree-turns.log")
    assert not agents_dir.exists()


def test_install_and_uninstall_are_idempotent_with_mock_launchctl(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    agents_dir = tmp_path / "agents"
    logs_dir = tmp_path / "logs"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    launchctl_log = tmp_path / "launchctl.log"

    _write_executable(
        bin_dir / "launchctl",
        f"""#!/usr/bin/env bash
echo "$*" >> "{launchctl_log}"
exit 0
""",
    )

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(fake_home),
            "PATH": f"{bin_dir}:{env['PATH']}",
            "LAUNCHD_HOSTNAME": "testhost",
            "LAUNCHD_USER": "tim",
            "LAUNCHD_AGENTS_DIR": str(agents_dir),
            "LAUNCHD_LOGS_DIR": str(logs_dir),
        }
    )

    subprocess.run([str(INSTALL_SCRIPT)], env=env, check=True, capture_output=True, text=True)
    plist_path = agents_dir / "local.testhost.tim.transcript-tree.catchup.plist"
    turns_plist_path = agents_dir / "local.testhost.tim.transcript-tree.turns.plist"
    assert plist_path.is_file()
    assert turns_plist_path.is_file()
    assert logs_dir.is_dir()

    subprocess.run([str(INSTALL_SCRIPT)], env=env, check=True, capture_output=True, text=True)
    subprocess.run(
        [str(INSTALL_SCRIPT), "--uninstall"],
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    assert not plist_path.exists()
    assert not turns_plist_path.exists()

    calls = launchctl_log.read_text(encoding="utf-8").splitlines()
    assert any("bootstrap gui/" in line for line in calls)
    assert any("bootout gui/" in line for line in calls)


def test_install_rejects_conflicting_or_unknown_flags() -> None:
    conflict = subprocess.run(
        [str(INSTALL_SCRIPT), "--dry-run", "--uninstall"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert conflict.returncode == 2

    unknown = subprocess.run(
        [str(INSTALL_SCRIPT), "--bogus"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert unknown.returncode == 2


def test_run_catchup_skips_distill_when_no_pending_work(tmp_path: Path) -> None:
    call_log = tmp_path / "calls.log"
    pending_json = json.dumps(
        {
            "summary": {
                "pending_turn_count": 0,
                "total_work_sessions": 4,
                "done_sessions": 4,
                "pending_group_count": 0,
                "pending_weekly_count": 0,
                "pending_monthly_count": 0,
            }
        }
    )

    tt_stub = _write_executable(
        tmp_path / "transcript-tree",
        f"""#!/usr/bin/env bash
echo "tt:$*" >> "{call_log}"
if [ "$1" = "pending" ]; then
  printf '%s\\n' '{pending_json}'
fi
""",
    )
    distill_stub = _write_executable(
        tmp_path / "distill-toas",
        f"""#!/usr/bin/env bash
echo "distill:$*" >> "{call_log}"
""",
    )

    env = os.environ.copy()
    env.update(
        {
            "TRANSCRIPT_TREE_BIN": str(tt_stub),
            "DISTILL_TOAS_SCRIPT": str(distill_stub),
            "TRANSCRIPT_TREE_STATE_ROOT": str(tmp_path / "state"),
        }
    )

    proc = subprocess.run([str(RUN_SCRIPT)], env=env, capture_output=True, text=True, check=True)
    assert "No pending work; skipping distill-toas." in proc.stdout
    calls = call_log.read_text(encoding="utf-8").splitlines()
    assert any(line.startswith("tt:scan --state-root") for line in calls)
    assert any(line.startswith("tt:pending --state-root") for line in calls)
    assert not any(line.startswith("distill:") for line in calls)
    assert any(line.startswith("tt:reindex --state-root") for line in calls)


def test_run_catchup_invokes_unbounded_distill_when_pending_exists(tmp_path: Path) -> None:
    call_log = tmp_path / "calls.log"
    pending_json = json.dumps(
        {
            "summary": {
                "pending_turn_count": 2,
                "total_work_sessions": 4,
                "done_sessions": 4,
                "pending_group_count": 0,
                "pending_weekly_count": 0,
                "pending_monthly_count": 0,
            }
        }
    )

    tt_stub = _write_executable(
        tmp_path / "transcript-tree",
        f"""#!/usr/bin/env bash
echo "tt:$*" >> "{call_log}"
if [ "$1" = "pending" ]; then
  printf '%s\\n' '{pending_json}'
fi
""",
    )
    distill_stub = _write_executable(
        tmp_path / "distill-toas",
        f"""#!/usr/bin/env bash
echo "distill:$*" >> "{call_log}"
""",
    )

    state_root = tmp_path / "state"
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(tmp_path / "home"),
            "XDG_CONFIG_HOME": str(tmp_path / "xdg"),
            "TRANSCRIPT_TREE_BIN": str(tt_stub),
            "DISTILL_TOAS_SCRIPT": str(distill_stub),
            "TRANSCRIPT_TREE_STATE_ROOT": str(state_root),
        }
    )
    env.pop("TRANSCRIPT_TREE_TOAS_CONFIG", None)
    env.pop("TRANSCRIPT_TREE_TOAS_TARGETS", None)

    proc = subprocess.run([str(RUN_SCRIPT)], env=env, capture_output=True, text=True, check=True)
    assert "Found 2 pending item(s); invoking distill-toas (unbounded)." in proc.stdout
    calls = call_log.read_text(encoding="utf-8").splitlines()
    assert f"distill:--state-root {state_root}" in calls
    assert f"tt:reindex --state-root {state_root}" in calls
    assert calls.index(f"distill:--state-root {state_root}") < calls.index(
        f"tt:reindex --state-root {state_root}"
    )


def test_run_catchup_forwards_toas_config_and_targets(tmp_path: Path) -> None:
    call_log = tmp_path / "calls.log"
    pending_json = json.dumps(
        {
            "summary": {
                "pending_turn_count": 1,
                "total_work_sessions": 1,
                "done_sessions": 1,
                "pending_group_count": 0,
                "pending_weekly_count": 0,
                "pending_monthly_count": 0,
            }
        }
    )

    tt_stub = _write_executable(
        tmp_path / "transcript-tree",
        f"""#!/usr/bin/env bash
if [ "$1" = "pending" ]; then
  printf '%s\\n' '{pending_json}'
fi
""",
    )
    distill_stub = _write_executable(
        tmp_path / "distill-toas",
        f"""#!/usr/bin/env bash
echo "distill:$*" >> "{call_log}"
""",
    )

    state_root = tmp_path / "state"
    toas_cfg = tmp_path / "catchup.toml"
    toas_cfg.write_text("[llm]\n", encoding="utf-8")

    env = os.environ.copy()
    env.update(
        {
            "TRANSCRIPT_TREE_BIN": str(tt_stub),
            "DISTILL_TOAS_SCRIPT": str(distill_stub),
            "TRANSCRIPT_TREE_STATE_ROOT": str(state_root),
            "TRANSCRIPT_TREE_TOAS_CONFIG": str(toas_cfg),
            "TRANSCRIPT_TREE_TOAS_TARGETS": "qwen38,qwen4",
        }
    )

    subprocess.run([str(RUN_SCRIPT)], env=env, capture_output=True, text=True, check=True)
    calls = call_log.read_text(encoding="utf-8").splitlines()
    assert (
        f"distill:--state-root {state_root} --toas-config-file {toas_cfg} --targets qwen38,qwen4"
        in calls
    )


def test_run_catchup_uses_default_xdg_toas_config_when_present(tmp_path: Path) -> None:
    call_log = tmp_path / "calls.log"
    pending_json = json.dumps(
        {
            "summary": {
                "pending_turn_count": 1,
                "total_work_sessions": 1,
                "done_sessions": 1,
                "pending_group_count": 0,
                "pending_weekly_count": 0,
                "pending_monthly_count": 0,
            }
        }
    )

    tt_stub = _write_executable(
        tmp_path / "transcript-tree",
        f"""#!/usr/bin/env bash
if [ "$1" = "pending" ]; then
  printf '%s\\n' '{pending_json}'
fi
""",
    )
    distill_stub = _write_executable(
        tmp_path / "distill-toas",
        f"""#!/usr/bin/env bash
echo "distill:$*" >> "{call_log}"
""",
    )

    state_root = tmp_path / "state"
    xdg_dir = tmp_path / "xdg"
    default_cfg = xdg_dir / "transcript-tree" / "toas.toml"
    default_cfg.parent.mkdir(parents=True)
    default_cfg.write_text("[llm]\n", encoding="utf-8")

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(tmp_path / "home"),
            "XDG_CONFIG_HOME": str(xdg_dir),
            "TRANSCRIPT_TREE_BIN": str(tt_stub),
            "DISTILL_TOAS_SCRIPT": str(distill_stub),
            "TRANSCRIPT_TREE_STATE_ROOT": str(state_root),
        }
    )
    env.pop("TRANSCRIPT_TREE_TOAS_CONFIG", None)
    env.pop("TRANSCRIPT_TREE_TOAS_TARGETS", None)

    subprocess.run([str(RUN_SCRIPT)], env=env, capture_output=True, text=True, check=True)
    calls = call_log.read_text(encoding="utf-8").splitlines()
    assert f"distill:--state-root {state_root} --toas-config-file {default_cfg}" in calls


def test_run_catchup_runs_weekly_monthly_rollups_and_reindex(tmp_path: Path) -> None:
    call_log = tmp_path / "calls.log"
    marker = tmp_path / "auto_done"
    pre_auto_json = json.dumps(
        {
            "summary": {
                "pending_turn_count": 1,
                "total_work_sessions": 1,
                "done_sessions": 1,
                "pending_group_count": 0,
                "pending_weekly_count": 0,
                "pending_monthly_count": 0,
            }
        }
    )
    post_auto_json = json.dumps(
        {
            "summary": {
                "pending_turn_count": 0,
                "total_work_sessions": 1,
                "done_sessions": 1,
                "pending_group_count": 0,
                "pending_weekly_count": 2,
                "pending_monthly_count": 1,
            }
        }
    )

    tt_stub = _write_executable(
        tmp_path / "transcript-tree",
        f"""#!/usr/bin/env bash
echo "tt:$*" >> "{call_log}"
if [ "$1" = "pending" ]; then
  if [ -f "{marker}" ]; then
    printf '%s\\n' '{post_auto_json}'
  else
    printf '%s\\n' '{pre_auto_json}'
  fi
fi
""",
    )
    distill_stub = _write_executable(
        tmp_path / "distill-toas",
        f"""#!/usr/bin/env bash
echo "distill:$*" >> "{call_log}"
touch "{marker}"
""",
    )

    state_root = tmp_path / "state"
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(tmp_path / "home"),
            "XDG_CONFIG_HOME": str(tmp_path / "xdg"),
            "TRANSCRIPT_TREE_BIN": str(tt_stub),
            "DISTILL_TOAS_SCRIPT": str(distill_stub),
            "TRANSCRIPT_TREE_STATE_ROOT": str(state_root),
        }
    )
    env.pop("TRANSCRIPT_TREE_TOAS_CONFIG", None)
    env.pop("TRANSCRIPT_TREE_TOAS_TARGETS", None)

    subprocess.run([str(RUN_SCRIPT)], env=env, capture_output=True, text=True, check=True)
    calls = call_log.read_text(encoding="utf-8").splitlines()
    assert calls == [
        f"tt:scan --state-root {state_root}",
        f"tt:pending --state-root {state_root} --json",
        f"distill:--state-root {state_root}",
        f"tt:pending --state-root {state_root} --json",
        f"distill:--state-root {state_root} --stage weekly",
        f"distill:--state-root {state_root} --stage monthly",
        f"tt:reindex --state-root {state_root}",
    ]


def test_run_catchup_turns_mode_and_lock_guard(tmp_path: Path) -> None:
    call_log = tmp_path / "calls.log"
    pending_zero = json.dumps(
        {
            "summary": {
                "pending_turn_count": 0,
                "total_work_sessions": 2,
                "done_sessions": 1,
                "pending_day_count": 1,
                "pending_weekly_count": 0,
                "pending_monthly_count": 0,
            }
        }
    )
    pending_two = json.dumps(
        {
            "summary": {
                "pending_turn_count": 2,
                "total_work_sessions": 2,
                "done_sessions": 1,
                "pending_day_count": 1,
                "pending_weekly_count": 0,
                "pending_monthly_count": 0,
            }
        }
    )

    state_root = tmp_path / "state"
    payload_file = tmp_path / "pending.json"
    payload_file.write_text(pending_zero, encoding="utf-8")

    tt_stub = _write_executable(
        tmp_path / "transcript-tree",
        f"""#!/usr/bin/env bash
echo "tt:$*" >> "{call_log}"
if [ "$1" = "pending" ]; then
  cat "{payload_file}"
fi
""",
    )
    distill_stub = _write_executable(
        tmp_path / "distill-toas",
        f"""#!/usr/bin/env bash
echo "distill:$*" >> "{call_log}"
""",
    )

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(tmp_path / "home"),
            "XDG_CONFIG_HOME": str(tmp_path / "xdg"),
            "TRANSCRIPT_TREE_BIN": str(tt_stub),
            "DISTILL_TOAS_SCRIPT": str(distill_stub),
            "TRANSCRIPT_TREE_STATE_ROOT": str(state_root),
        }
    )
    env.pop("TRANSCRIPT_TREE_TOAS_CONFIG", None)
    env.pop("TRANSCRIPT_TREE_TOAS_TARGETS", None)

    # Zero pending turns -> skips both distill-toas and reindex even when session/day pending.
    proc0 = subprocess.run(
        [str(RUN_SCRIPT), "--mode", "turns"], env=env, capture_output=True, text=True, check=True
    )
    assert "No pending turns; skipping distill-toas." in proc0.stdout
    calls0 = call_log.read_text(encoding="utf-8").splitlines()
    assert not any(line.startswith("distill:") for line in calls0)
    assert not any(line.startswith("tt:reindex") for line in calls0)

    # Pending turns > 0 -> runs --stage turn + reindex (and no weekly/monthly).
    call_log.write_text("", encoding="utf-8")
    payload_file.write_text(pending_two, encoding="utf-8")
    subprocess.run(
        [str(RUN_SCRIPT), "--mode", "turns"], env=env, capture_output=True, text=True, check=True
    )
    calls1 = call_log.read_text(encoding="utf-8").splitlines()
    assert calls1 == [
        f"tt:scan --state-root {state_root}",
        f"tt:pending --state-root {state_root} --json",
        f"distill:--state-root {state_root} --stage turn",
        f"tt:reindex --state-root {state_root}",
    ]

    # Live lock held by current process -> skips cleanly without invoking scan.
    call_log.write_text("", encoding="utf-8")
    lock_dir = state_root / ".catchup.lock"
    lock_dir.mkdir(parents=True, exist_ok=True)
    (lock_dir / "pid").write_text(str(os.getpid()), encoding="utf-8")
    proc_locked = subprocess.run(
        [str(RUN_SCRIPT), "--mode", "turns"], env=env, capture_output=True, text=True, check=True
    )
    assert "already running; skipping" in proc_locked.stdout
    assert call_log.read_text(encoding="utf-8") == ""

    # Stale PID in lockdir -> recovers and runs cleanly.
    (lock_dir / "pid").write_text("999999", encoding="utf-8")
    subprocess.run(
        [str(RUN_SCRIPT), "--mode", "turns"], env=env, capture_output=True, text=True, check=True
    )
    assert not lock_dir.exists()
    assert any(
        line.startswith("distill:") for line in call_log.read_text(encoding="utf-8").splitlines()
    )

    # Invalid mode fails with exit 2.
    bad = subprocess.run(
        [str(RUN_SCRIPT), "--mode", "bogus"], env=env, capture_output=True, text=True, check=False
    )
    assert bad.returncode == 2
