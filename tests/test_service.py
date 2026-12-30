from __future__ import annotations

import io
import json
import os
import plistlib
import runpy
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest

import transcript_tree.catchup as catchup_mod
import transcript_tree.ledger as ledger_mod
import transcript_tree.service as service_mod
from transcript_tree.catchup import (
    build_toas_session_markdown,
    default_toas_config_path,
    distill_queue,
    extract_assistant_summary,
    fetch_toas_system_seed,
    format_eta,
    open_log_stream,
    pending_counts_for_catchup,
    resolve_toas_config_path,
    resolve_toas_executable,
    rotate_log_file,
    run_catchup,
)
from transcript_tree.cli import main
from transcript_tree.ledger import InventoryLedger, file_lock
from transcript_tree.models import SessionRecord, TurnRecord
from transcript_tree.service import (
    default_launchd_label,
    detect_service_backend,
    install_services,
    render_launchd_plist,
    render_systemd_service,
    render_systemd_timer,
    render_windows_task_xml,
    resolve_backend,
    resolve_jobs,
    resolve_transcript_tree_command,
    sanitize_label_part,
    services_status,
    uninstall_services,
    validate_hour,
    validate_minute,
)


def _seed_turn_ledger(tmp_path: Path) -> InventoryLedger:
    state_root = tmp_path / "state"
    ledger = InventoryLedger(state_root)
    ledger.init()
    turns = [
        TurnRecord(
            turn_index=0,
            created_at="2026-12-28T10:01:00Z",
            user_text="Implement cross-platform runner",
            assistant_text="Added catchup and service commands.",
        )
    ]
    session = SessionRecord(
        session_id="codex:s1",
        source_kind="codex",
        source_path=str(tmp_path / "s1.jsonl"),
        group_key="proj",
        updated_at="2026-12-28T10:05:00Z",
        turn_count=1,
        content_hash=turns[0].content_hash,
    )
    ledger.record_scan([session], {"codex:s1": turns})
    return ledger


def _write_toas_config(path: Path) -> Path:
    path.write_text(
        """
[llm]
target = "a"

[llm.endpoints.ep_a]
base_url = "http://127.0.0.1:8080/v1"
default_model = "model-a"
provider = "local"
api_key_ref = "TEST_KEY_A"

[llm.endpoints.ep_b]
base_url = "http://127.0.0.1:8081/v1"
default_model = "model-b"

[llm.targets.a]
endpoint = "ep_a"

[llm.targets.b]
endpoint = "ep_b"
""",
        encoding="utf-8",
    )
    return path


# ---------------------------------------------------------------------------
# Cross-platform file locking
# ---------------------------------------------------------------------------


def test_file_lock_posix_and_simulated_windows_and_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock_path = tmp_path / "locks" / "test.lock"
    with file_lock(lock_path, blocking=True, record_pid=True):
        assert lock_path.read_text(encoding="utf-8").strip() == str(os.getpid())

    # Simulate non-blocking contention on POSIX.
    with file_lock(lock_path, blocking=False, record_pid=False):
        pass

    # Simulate Windows msvcrt backend.
    calls: list[tuple[int, int]] = []

    class FakeMsvcrt:
        LK_LOCK = 1
        LK_NBLCK = 2
        LK_UNLCK = 0

        @staticmethod
        def locking(fd: int, mode: int, nbytes: int) -> None:
            calls.append((mode, nbytes))

    monkeypatch.setattr(ledger_mod, "_fcntl", None)
    monkeypatch.setattr(ledger_mod, "_msvcrt", FakeMsvcrt)

    with file_lock(lock_path, blocking=True):
        pass
    with file_lock(lock_path, blocking=False):
        pass
    assert calls == [(1, 1), (0, 1), (2, 1), (0, 1)]

    # No backend available raises RuntimeError.
    monkeypatch.setattr(ledger_mod, "_msvcrt", None)
    with (
        pytest.raises(RuntimeError, match="No supported file locking backend"),
        file_lock(lock_path),
    ):
        pass


# ---------------------------------------------------------------------------
# Catch-up helpers & distillation loop
# ---------------------------------------------------------------------------


def test_log_rotation_and_stream(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "catchup.log"
    assert rotate_log_file(log_path, max_bytes=10) is False
    assert rotate_log_file(log_path, max_bytes=0) is False

    log_path.parent.mkdir(parents=True)
    log_path.write_text("short", encoding="utf-8")
    assert rotate_log_file(log_path, max_bytes=100) is False

    log_path.write_text("0123456789abcdef", encoding="utf-8")
    assert rotate_log_file(log_path, max_bytes=10) is True
    assert log_path.with_name("catchup.log.1").read_text(encoding="utf-8") == "0123456789abcdef"
    assert log_path.read_text(encoding="utf-8") == ""

    buf = io.StringIO()
    with open_log_stream(None, stdout=buf) as stream:
        print("stdout-only", file=stream)
    assert "stdout-only" in buf.getvalue()

    buf_tee = io.StringIO()
    with open_log_stream(log_path, tee=True, max_bytes=100, stdout=buf_tee) as stream:
        print("teed-line", file=stream)
        stream.flush()
    assert "teed-line" in buf_tee.getvalue()
    assert "teed-line" in log_path.read_text(encoding="utf-8")

    with open_log_stream(log_path, tee=False, max_bytes=100, stdout=buf_tee) as stream:
        print("file-only", file=stream)
    assert "file-only" not in buf_tee.getvalue()
    assert "file-only" in log_path.read_text(encoding="utf-8")


def test_toas_config_path_resolution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("TRANSCRIPT_TREE_TOAS_CONFIG", raising=False)
    monkeypatch.setattr(catchup_mod.os, "name", "posix")

    fake_home = tmp_path / "home"
    assert default_toas_config_path(home_dir=fake_home) == (
        fake_home / ".config" / "transcript-tree" / "toas.toml"
    )
    assert resolve_toas_config_path(home_dir=fake_home) is None

    # Auto-discover default path when file exists.
    auto_cfg = fake_home / ".config" / "transcript-tree" / "toas.toml"
    auto_cfg.parent.mkdir(parents=True)
    auto_cfg.write_text("[llm]\n", encoding="utf-8")
    assert resolve_toas_config_path(home_dir=fake_home) == auto_cfg.resolve()

    # Windows APPDATA branch.
    appdata = tmp_path / "AppData"
    monkeypatch.setenv("APPDATA", str(appdata))
    assert default_toas_config_path(home_dir=fake_home, platform="win32") == (
        appdata / "transcript-tree" / "toas.toml"
    )
    monkeypatch.delenv("APPDATA", raising=False)
    assert default_toas_config_path(home_dir=fake_home, platform="win32") == (
        fake_home / ".config" / "transcript-tree" / "toas.toml"
    )

    # XDG_CONFIG_HOME branch.
    xdg = tmp_path / "xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    assert default_toas_config_path(home_dir=fake_home) == (xdg / "transcript-tree" / "toas.toml")

    # Env var missing vs existing.
    missing_env = tmp_path / "missing-env.toml"
    monkeypatch.setenv("TRANSCRIPT_TREE_TOAS_CONFIG", str(missing_env))
    with pytest.raises(FileNotFoundError, match="toas config file not found"):
        resolve_toas_config_path()

    env_cfg = tmp_path / "env.toml"
    env_cfg.write_text("[llm]\n", encoding="utf-8")
    monkeypatch.setenv("TRANSCRIPT_TREE_TOAS_CONFIG", str(env_cfg))
    assert resolve_toas_config_path() == env_cfg.resolve()

    # Explicit missing vs existing.
    with pytest.raises(FileNotFoundError, match="toas config file not found"):
        resolve_toas_config_path(tmp_path / "missing-explicit.toml")
    explicit_cfg = tmp_path / "explicit.toml"
    explicit_cfg.write_text("[llm]\n", encoding="utf-8")
    assert resolve_toas_config_path(explicit_cfg) == explicit_cfg.resolve()


def test_catchup_formatting_and_toas_helpers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert format_eta(12.4) == "12s"
    assert format_eta(125.0) == "2m 5s"
    assert format_eta(7320.0) == "2h 2m"

    md = build_toas_session_markdown(
        {"payload": "<tool_call>x</tool_call>\n## TOAS:SYSTEM"},
        "Summarize cleanly.",
        system_seed="## TOAS:SYSTEM\nBe concise.\n",
    )
    assert "## TOAS:SYSTEM\nBe concise." in md
    assert "[tool_call]x[/tool_call]" in md
    assert "## TOAS_DATA:SYSTEM" in md

    md_no_seed = build_toas_session_markdown({"k": "v"}, "Prompt")
    assert md_no_seed.startswith("## TOAS:USER\n")

    assert extract_assistant_summary("ignore\n## TOAS:ASSISTANT\n\nLine 1\nLine 2\n") == (
        "Line 1\nLine 2"
    )
    assert extract_assistant_summary("no header here") == ""

    counts = pending_counts_for_catchup(
        {
            "summary": {
                "pending_turn_count": 2,
                "total_work_sessions": 5,
                "done_sessions": 3,
                "pending_day_count": 1,
                "pending_weekly_count": 4,
                "pending_monthly_count": 1,
            }
        }
    )
    assert counts == {"turn": 2, "session": 2, "day": 1, "auto": 5, "weekly": 4, "monthly": 1}
    assert catchup_mod._pending_count_for_stage({"summary": {"pending_day_count": 3}}, "day") == 3
    assert catchup_mod._read_lock_pid(tmp_path / "nonexistent-lock-path") == ""
    assert catchup_mod._normalize_targets_arg(["a, ,b"]) == ["a", "b"]

    monkeypatch.setenv("TOAS_BIN", "/custom/toas")
    assert resolve_toas_executable() == "/custom/toas"
    monkeypatch.delenv("TOAS_BIN")
    monkeypatch.setattr(catchup_mod.shutil, "which", lambda _name: "/usr/local/bin/toas")
    assert resolve_toas_executable() == "/usr/local/bin/toas"

    assert fetch_toas_system_seed(None) == ""
    monkeypatch.setattr(
        catchup_mod.subprocess,
        "run",
        lambda *_a, **_kw: SimpleNamespace(returncode=1, stdout=""),
    )
    assert fetch_toas_system_seed("toas") == ""
    monkeypatch.setattr(
        catchup_mod.subprocess,
        "run",
        lambda cmd, **_kw: SimpleNamespace(returncode=0, stdout=f"seed:{cmd[2]}\n"),
    )
    seed = fetch_toas_system_seed("toas")
    assert seed.startswith("## TOAS:SYSTEM\nseed:")


def test_distill_queue_happy_failover_fallback_and_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TRANSCRIPT_TREE_TOAS_CONFIG", raising=False)
    monkeypatch.delenv("TRANSCRIPT_TREE_TOAS_TARGETS", raising=False)
    monkeypatch.setattr(
        catchup_mod, "default_toas_config_path", lambda **_kw: tmp_path / "none.toml"
    )

    # Idle queue returns immediately without requiring toas binary.
    idle_ledger = InventoryLedger(tmp_path / "idle_state")
    idle_ledger.init()
    out_idle = io.StringIO()
    res_idle = distill_queue(idle_ledger, output=out_idle)
    assert res_idle.status == "idle"
    assert res_idle.done_count == 0
    assert "Queue idle." in out_idle.getvalue()

    # Pending windows without toas executable raises FileNotFoundError.
    ledger = _seed_turn_ledger(tmp_path)
    monkeypatch.setattr(catchup_mod, "resolve_toas_executable", lambda: None)
    with pytest.raises(FileNotFoundError, match="toas executable not found"):
        distill_queue(ledger, scan_interval=0, output=io.StringIO())

    # No targets reachable exits cleanly.
    cfg = _write_toas_config(tmp_path / "toas.toml")
    monkeypatch.setattr(catchup_mod, "resolve_toas_executable", lambda: "toas")
    monkeypatch.setattr(
        catchup_mod,
        "select_live_target",
        lambda *_a, **_kw: (None, ["target 'a': down"]),
    )
    out_no_tgt = io.StringIO()
    err_no_tgt = io.StringIO()
    res_no_tgt = distill_queue(
        ledger,
        toas_config_file=cfg,
        targets=["a,b"],
        output=out_no_tgt,
        err_output=err_no_tgt,
    )
    assert res_no_tgt.status == "no_targets"
    assert "No configured targets are reachable" in out_no_tgt.getvalue()
    assert "[toas] target 'a': down" in err_no_tgt.getvalue()

    # Target failover mid-run: attempt 1 fails -> switches target a -> b -> succeeds.
    target_a = catchup_mod.ResolvedToasTarget(
        target_id="a",
        endpoint_id="ep_a",
        base_url="http://127.0.0.1:8080/v1",
        model="model-a",
        api_key_ref="TEST_KEY_A",
        provider="local",
    )
    target_b = catchup_mod.ResolvedToasTarget(
        target_id="b",
        endpoint_id="ep_b",
        base_url="http://127.0.0.1:8081/v1",
        model="model-b",
    )
    monkeypatch.setenv("TEST_KEY_A", "secret-key")
    select_calls = {"n": 0}

    def fake_select(*_a, **_kw):
        select_calls["n"] += 1
        return (target_a if select_calls["n"] == 1 else target_b), []

    monkeypatch.setattr(catchup_mod, "select_live_target", fake_select)
    monkeypatch.setattr(catchup_mod, "fetch_toas_system_seed", lambda _b: "")

    step_calls: list[dict[str, str]] = []

    def fake_step(toas_bin, session_path, *, target, effective_config):
        step_calls.append(catchup_mod._build_toas_env(target, effective_config))
        if len(step_calls) == 1:
            return 1, ""
        return 0, "## TOAS:ASSISTANT\n- Turn summary recorded.\n"

    monkeypatch.setattr(catchup_mod, "_run_toas_step", fake_step)
    out_ok = io.StringIO()
    res_ok = distill_queue(
        ledger,
        stage="turn",
        count=1,
        scan_interval=0,
        toas_config_file=cfg,
        output=out_ok,
    )
    assert res_ok.status == "ok"
    assert res_ok.done_count == 1
    assert res_ok.target_id == "b"
    assert step_calls[0]["TOAS_LLM_API_KEY"] == "secret-key"
    assert step_calls[0]["TOAS_LLM_PROVIDER"] == "local"
    assert "Switched target 'a' -> 'b'" in out_ok.getvalue()
    assert "[profile] 1 win(s):" in out_ok.getvalue()

    # Empty summary without allow_fallback raises RuntimeError; with allow_fallback records fallback.
    ledger2 = _seed_turn_ledger(tmp_path / "l2")
    monkeypatch.setattr(catchup_mod, "select_live_target", lambda *_a, **_kw: (target_b, []))
    monkeypatch.setattr(catchup_mod, "_run_toas_step", lambda *_a, **_kw: (0, ""))
    with pytest.raises(RuntimeError, match="Empty summary from toas"):
        distill_queue(
            ledger2,
            stage="turn",
            scan_interval=0,
            allow_fallback=False,
            output=io.StringIO(),
        )

    err_fb = io.StringIO()
    res_fb = distill_queue(
        ledger2,
        stage="turn",
        scan_interval=0,
        allow_fallback=True,
        output=io.StringIO(),
        err_output=err_fb,
    )
    assert res_fb.done_count == 1
    assert "recorded fallback" in err_fb.getvalue()
    assert ledger2.load_nodes("turn")[0].text.startswith("[fallback] turn codex:s1")

    # Mid-run all targets go down -> exits cleanly with no_targets.
    ledger3 = _seed_turn_ledger(tmp_path / "l3")
    mid_calls = {"n": 0}

    def fake_select_mid(*_a, **_kw):
        mid_calls["n"] += 1
        if mid_calls["n"] == 1:
            return target_a, []
        return None, ["all down"]

    monkeypatch.setattr(catchup_mod, "select_live_target", fake_select_mid)
    monkeypatch.setattr(catchup_mod, "_run_toas_step", lambda *_a, **_kw: (1, ""))
    out_mid = io.StringIO()
    res_mid = distill_queue(
        ledger3,
        stage="turn",
        scan_interval=0,
        toas_config_file=cfg,
        output=out_mid,
        err_output=io.StringIO(),
    )
    assert res_mid.status == "no_targets"
    assert "exiting cleanly" in out_mid.getvalue()

    # Same target recovered on retry + inner-loop count cap when next_windows returns > count.
    ledger4 = _seed_turn_ledger(tmp_path / "l4")
    monkeypatch.setattr(catchup_mod, "select_live_target", lambda *_a, **_kw: (target_a, []))
    same_attempts = {"n": 0}

    def fake_step_same(*_a, **_kw):
        same_attempts["n"] += 1
        if same_attempts["n"] == 1:
            return 1, ""
        return 0, "## TOAS:ASSISTANT\nRecovered same target.\n"

    monkeypatch.setattr(catchup_mod, "_run_toas_step", fake_step_same)
    monkeypatch.setattr(
        catchup_mod,
        "next_windows",
        lambda *_a, **_kw: [
            {
                "resolution": "turn",
                "target_id": "codex:s1",
                "start_turn": 0,
                "end_turn": 0,
                "source_hashes": ["h0"],
                "payload": {"user_text": "hi"},
            },
            {
                "resolution": "turn",
                "target_id": "codex:s1",
                "start_turn": 1,
                "end_turn": 1,
                "source_hashes": ["h1"],
                "payload": {"user_text": "hi2"},
            },
        ],
    )
    out_same = io.StringIO()
    res_same = distill_queue(
        ledger4,
        stage="turn",
        count=1,
        scan_interval=0,
        toas_config_file=cfg,
        output=out_same,
    )
    assert res_same.done_count == 1
    assert "Switched target" not in out_same.getvalue()


def test_distill_queue_periodic_rescan_and_step_subprocess(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = _seed_turn_ledger(tmp_path)
    # Add a second turn so periodic rescan triggers inside the loop.
    t2 = TurnRecord(
        turn_index=0,
        created_at="2026-12-28T11:01:00Z",
        user_text="Second turn",
        assistant_text="Done.",
    )
    ledger.record_scan(
        [
            SessionRecord(
                session_id="codex:s2",
                source_kind="codex",
                source_path=str(tmp_path / "s2.jsonl"),
                group_key="proj",
                updated_at="2026-12-28T11:05:00Z",
                turn_count=1,
                content_hash=t2.content_hash,
            )
        ],
        {"codex:s2": [t2]},
    )
    monkeypatch.setattr(
        catchup_mod, "default_toas_config_path", lambda **_kw: tmp_path / "none.toml"
    )
    monkeypatch.delenv("TRANSCRIPT_TREE_TOAS_CONFIG", raising=False)
    monkeypatch.setattr(catchup_mod, "resolve_toas_executable", lambda: "toas")
    monkeypatch.setattr(catchup_mod, "fetch_toas_system_seed", lambda _b: "")

    # Advance monotonic clock cleanly so scan_interval=5 fires between batches.
    ticks = iter([0.0, 6.0, 7.0, 7.0, 7.0, 7.5, 13.0, 14.0, 14.0, 14.0, 14.5, 14.5, 14.5])
    monkeypatch.setattr(
        catchup_mod.subprocess,
        "run",
        lambda *_a, **_kw: SimpleNamespace(
            returncode=0, stdout="## TOAS:ASSISTANT\nSummary line.\n"
        ),
    )
    rescans = {"n": 0}

    def fake_scan(_ledger):
        rescans["n"] += 1

    out = io.StringIO()
    res = distill_queue(
        ledger,
        stage="turn",
        scan_interval=5,
        scan_fn=fake_scan,
        output=out,
        monotonic_fn=lambda: next(ticks, 15.0),
    )
    assert res.done_count == 2
    assert rescans["n"] >= 1
    assert "[scan] Refreshing transcript inventory..." in out.getvalue()

    # Cover _build_toas_env without target, with missing key, and _normalize_targets_arg.
    assert catchup_mod._build_toas_env(None, None)["PATH"] == os.environ["PATH"]
    no_key_target = catchup_mod.ResolvedToasTarget(
        target_id="x",
        endpoint_id="e",
        base_url="http://127.0.0.1:8080/v1",
        model="m",
        api_key_source="keyring",
        api_key_ref="",
    )
    env_nk = catchup_mod._build_toas_env(no_key_target, tmp_path / "eff.toml")
    assert "TOAS_LLM_API_KEY" not in env_nk
    monkeypatch.setenv("TRANSCRIPT_TREE_TOAS_TARGETS", "a, b")
    assert catchup_mod._normalize_targets_arg(None) == ["a", "b"]


def test_run_catchup_modes_and_locking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = InventoryLedger(tmp_path / "state")
    ledger.init()

    with pytest.raises(ValueError, match="Unsupported catchup mode"):
        run_catchup(ledger, mode="invalid")  # type: ignore[arg-type]

    # Single-flight lock contention returns skipped_locked with exit 0 semantics.
    lock_path = ledger.state_root / ".catchup.lock"
    with file_lock(lock_path, blocking=True, record_pid=True):
        out_locked = io.StringIO()
        res_locked = run_catchup(ledger, mode="turns", stdout=out_locked)
        assert res_locked.status == "skipped_locked"
        assert "already running; skipping (turns)" in out_locked.getvalue()

    # Contention when lockfile cannot be read (simulate _read_lock_pid empty).
    monkeypatch.setattr(catchup_mod, "_read_lock_pid", lambda _p: "")

    def raise_lock(*_a, **_kw):
        raise OSError("busy")

    monkeypatch.setattr(catchup_mod, "file_lock", raise_lock)
    res_locked2 = run_catchup(ledger, mode="nightly", stdout=io.StringIO())
    assert res_locked2.status == "skipped_locked"
    monkeypatch.undo()

    # Idle turns mode skips distillation and reindex.
    res_turns_idle = run_catchup(
        ledger,
        mode="turns",
        scan_fn=lambda lgr: lgr.record_scan([], {}),
        stdout=io.StringIO(),
    )
    assert res_turns_idle.status == "idle"
    assert res_turns_idle.reindexed is False

    # Idle nightly mode skips distillation and runs reindex.
    res_nightly_idle = run_catchup(
        ledger,
        mode="nightly",
        scan_fn=lambda lgr: lgr.record_scan([], {}),
        stdout=io.StringIO(),
    )
    assert res_nightly_idle.status == "idle"
    assert res_nightly_idle.reindexed is True

    # Turns mode with pending turn runs distill + reindex.
    ledger_turns = _seed_turn_ledger(tmp_path / "turns_run")
    monkeypatch.setattr(
        catchup_mod,
        "distill_queue",
        lambda _lgr, stage="auto", **_kw: catchup_mod.DistillResult(
            stage=stage, done_count=1, status="ok"
        ),
    )
    res_turns_ok = run_catchup(
        ledger_turns,
        mode="turns",
        scan_fn=lambda lgr: lgr.record_scan([], {}),
        log_file=tmp_path / "turns.log",
        tee_log=True,
        stdout=io.StringIO(),
    )
    assert res_turns_ok.status == "ok"
    assert res_turns_ok.distilled_count == 1
    assert res_turns_ok.reindexed is True

    # Turns mode with no_targets and done_count=0 skips reindex.
    monkeypatch.setattr(
        catchup_mod,
        "distill_queue",
        lambda _lgr, stage="auto", **_kw: catchup_mod.DistillResult(
            stage=stage, done_count=0, status="no_targets"
        ),
    )
    res_turns_nt = run_catchup(
        ledger_turns,
        mode="turns",
        scan_fn=lambda lgr: lgr.record_scan([], {}),
        stdout=io.StringIO(),
    )
    assert res_turns_nt.status == "no_targets"
    assert res_turns_nt.reindexed is False

    # Nightly mode runs auto + weekly + monthly rollups when pending.
    monkeypatch.setattr(
        catchup_mod,
        "pending_counts_for_catchup",
        lambda _p: {"turn": 1, "session": 0, "day": 0, "auto": 1, "weekly": 1, "monthly": 1},
    )
    called_stages: list[str] = []

    def fake_distill(_lgr, stage="auto", **_kw):
        called_stages.append(stage)
        return catchup_mod.DistillResult(stage=stage, done_count=1, status="ok")

    monkeypatch.setattr(catchup_mod, "distill_queue", fake_distill)
    res_nightly_ok = run_catchup(
        ledger_turns,
        mode="nightly",
        scan_fn=lambda lgr: lgr.record_scan([], {}),
        stdout=io.StringIO(),
    )
    assert called_stages == ["auto", "weekly", "monthly"]
    assert res_nightly_ok.status == "ok"
    assert res_nightly_ok.distilled_count == 3
    assert res_nightly_ok.reindexed is True

    # Nightly mode stops rollups if auto returns no_targets.
    monkeypatch.setattr(
        catchup_mod,
        "distill_queue",
        lambda _lgr, stage="auto", **_kw: catchup_mod.DistillResult(
            stage=stage, done_count=0, status="no_targets"
        ),
    )
    res_nightly_nt = run_catchup(
        ledger_turns,
        mode="nightly",
        scan_fn=lambda lgr: lgr.record_scan([], {}),
        stdout=io.StringIO(),
    )
    assert res_nightly_nt.status == "no_targets"

    # Nightly mode with auto=0 runs rollups and propagates rollup no_targets.
    monkeypatch.setattr(
        catchup_mod,
        "pending_counts_for_catchup",
        lambda _p: {"turn": 0, "session": 0, "day": 0, "auto": 0, "weekly": 1, "monthly": 1},
    )
    res_rollup_nt = run_catchup(
        ledger_turns,
        mode="nightly",
        scan_fn=lambda lgr: lgr.record_scan([], {}),
        stdout=io.StringIO(),
    )
    assert res_rollup_nt.status == "no_targets"


# ---------------------------------------------------------------------------
# Cross-platform service installer (launchd, systemd, Windows Task Scheduler)
# ---------------------------------------------------------------------------


def test_service_helpers_and_renderers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert detect_service_backend("darwin") == "launchd"
    assert detect_service_backend("win32") == "windows"
    assert detect_service_backend("linux") == "systemd"
    assert resolve_backend("auto", platform="linux") == "systemd"
    assert resolve_backend("launchd") == "launchd"
    with pytest.raises(ValueError, match="Unsupported service backend"):
        resolve_backend("cron")

    assert resolve_jobs("all") == ("nightly", "turns")
    assert resolve_jobs("catchup") == ("nightly",)
    assert resolve_jobs("turns") == ("turns",)
    with pytest.raises(ValueError, match="Unsupported service job selector"):
        resolve_jobs("weekly")

    assert validate_minute(5) == 5
    with pytest.raises(ValueError, match="Minute must be between 0 and 59"):
        validate_minute(60)
    assert validate_hour(23) == 23
    with pytest.raises(ValueError, match="Hour must be between 0 and 23"):
        validate_hour(24)

    assert sanitize_label_part("My Host!") == "my-host"
    assert sanitize_label_part("!!!") == "local"
    assert (
        default_launchd_label("turns", host="H1", user="U1") == "local.h1.u1.transcript-tree.turns"
    )
    assert default_launchd_label("nightly", host="H1", user="U1") == (
        "local.h1.u1.transcript-tree.catchup"
    )

    assert service_mod._systemd_quote("plain-arg") == "plain-arg"
    assert service_mod._systemd_quote("arg with space%1") == '"arg with space%%1"'
    assert service_mod._windows_quote("plain") == "plain"
    assert service_mod._windows_quote('two "words"') == '"two \\"words\\""'

    fake_bin = tmp_path / "bin" / "transcript-tree"
    fake_bin.parent.mkdir()
    fake_bin.write_text("", encoding="utf-8")
    assert resolve_transcript_tree_command(str(fake_bin)) == [str(fake_bin.resolve())]
    monkeypatch.setenv("TRANSCRIPT_TREE_BIN", str(fake_bin))
    assert resolve_transcript_tree_command() == [str(fake_bin.resolve())]
    monkeypatch.delenv("TRANSCRIPT_TREE_BIN")
    monkeypatch.setattr(service_mod.sys, "argv", [str(fake_bin)])
    assert resolve_transcript_tree_command() == [str(fake_bin.resolve())]
    monkeypatch.setattr(service_mod.sys, "argv", ["pytest"])
    monkeypatch.setattr(service_mod.shutil, "which", lambda _n: str(fake_bin))
    assert resolve_transcript_tree_command() == [str(fake_bin.resolve())]
    monkeypatch.setattr(service_mod.shutil, "which", lambda _n: None)
    fake_exe_dir = tmp_path / "venv" / "bin"
    fake_exe_dir.mkdir(parents=True)
    fake_py = fake_exe_dir / "python"
    fake_py.write_text("", encoding="utf-8")
    sibling_tt = fake_exe_dir / "transcript-tree"
    sibling_tt.write_text("", encoding="utf-8")
    monkeypatch.setattr(service_mod.sys, "executable", str(fake_py))
    assert resolve_transcript_tree_command() == [str(sibling_tt.resolve())]
    sibling_tt.unlink()
    assert resolve_transcript_tree_command() == [str(fake_py.resolve()), "-m", "transcript_tree"]

    # Validate rendered templates across all 3 platforms.
    plist_turns = render_launchd_plist(
        job="turns",
        label="local.h.u.transcript-tree.turns",
        command=["/usr/local/bin/transcript-tree"],
        state_root=tmp_path / "state",
        working_dir=tmp_path / "docs",
        home_dir=tmp_path,
        log_path=tmp_path / "turns.log",
        turns_minute=5,
    )
    parsed_turns = plistlib.loads(plist_turns.encode("utf-8"))
    assert parsed_turns["StartCalendarInterval"] == {"Minute": 5}
    assert parsed_turns["ProgramArguments"][:4] == [
        "/usr/local/bin/transcript-tree",
        "catchup",
        "--mode",
        "turns",
    ]

    plist_nightly_default = render_launchd_plist(
        job="nightly",
        label="local.h.u.transcript-tree.catchup",
        command=["/usr/local/bin/transcript-tree"],
        state_root=tmp_path / "state",
        working_dir=tmp_path / "docs",
        home_dir=tmp_path,
        log_path=tmp_path / "catchup.log",
    )
    parsed_nightly_default = plistlib.loads(plist_nightly_default.encode("utf-8"))
    assert parsed_nightly_default["StartCalendarInterval"] == [
        {"Hour": 7, "Minute": 20},
        {"Hour": 15, "Minute": 20},
        {"Hour": 23, "Minute": 20},
    ]

    plist_nightly = render_launchd_plist(
        job="nightly",
        label="local.h.u.transcript-tree.catchup",
        command=["/usr/local/bin/transcript-tree"],
        state_root=tmp_path / "state",
        working_dir=tmp_path / "docs",
        home_dir=tmp_path,
        log_path=tmp_path / "catchup.log",
        nightly_hour=23,
        nightly_minute=35,
    )
    parsed_nightly = plistlib.loads(plist_nightly.encode("utf-8"))
    assert parsed_nightly["StartCalendarInterval"] == {"Hour": 23, "Minute": 35}

    assert service_mod.validate_hours([23, 7, 15, 7]) == (7, 15, 23)
    with pytest.raises(ValueError):
        service_mod.validate_hours([])
    assert service_mod.parse_hours("7, 15, 23") == (7, 15, 23)
    with pytest.raises(ValueError):
        service_mod.parse_hours(" , ")
    with pytest.raises(ValueError):
        service_mod.parse_hours("7,abc")

    svc_unit = render_systemd_service(
        job="turns",
        command=["/usr/bin/transcript-tree"],
        state_root=tmp_path / "state",
        working_dir=tmp_path / "docs",
    )
    assert "ExecStart=/usr/bin/transcript-tree catchup --mode turns" in svc_unit
    tmr_turns = render_systemd_timer(job="turns", service_unit="transcript-tree-turns.service")
    assert "OnCalendar=*-*-* *:05:00" in tmr_turns
    tmr_nightly = render_systemd_timer(
        job="nightly", service_unit="transcript-tree-catchup.service"
    )
    assert "OnCalendar=*-*-* 07,15,23:20:00" in tmr_nightly

    xml_turns = render_windows_task_xml(
        job="turns",
        command=["C:\\Python\\python.exe", "-m", "transcript_tree"],
        state_root=tmp_path / "state",
        working_dir=tmp_path / "docs",
        log_path=tmp_path / "turns.log",
    )
    root_turns = ElementTree.fromstring(xml_turns)
    assert root_turns.tag.endswith("Task")
    assert "<Interval>PT1H</Interval>" in xml_turns
    assert "--tee-log" in xml_turns

    xml_nightly = render_windows_task_xml(
        job="nightly",
        command=["C:\\Python\\transcript-tree.exe"],
        state_root=tmp_path / "state",
        working_dir=tmp_path / "docs",
        log_path=tmp_path / "catchup.log",
    )
    assert "<Interval>PT1H</Interval>" not in xml_nightly
    assert "2026-01-01T07:20:00" in xml_nightly
    assert "2026-01-01T15:20:00" in xml_nightly
    assert "2026-01-01T23:20:00" in xml_nightly
    root_nightly = ElementTree.fromstring(xml_nightly)
    assert root_nightly.tag.endswith("Task")


def test_service_install_status_uninstall_all_backends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("LAUNCHD_HOSTNAME", "host1")
    monkeypatch.setenv("LAUNCHD_USER", "alice")
    monkeypatch.setenv("LAUNCHD_AGENTS_DIR", str(tmp_path / "agents"))
    monkeypatch.setenv("LAUNCHD_LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    # Dry runs for all backends.
    for backend in ("launchd", "systemd", "windows"):
        dry = install_services(
            backend=backend,
            explicit_bin=sys.executable,
            home_dir=fake_home,
            dry_run=True,
        )
        assert len(dry) == 2
        assert all(r.dry_run for r in dry)
        dry_un = uninstall_services(backend=backend, home_dir=fake_home, dry_run=True)
        assert len(dry_un) == 2
        assert all(r.dry_run for r in dry_un)

    # Real install/status/uninstall with mocked _run_cmd for launchd, systemd, windows.
    cmd_calls: list[list[str]] = []

    def fake_run_ok(cmd: list[str]) -> SimpleNamespace:
        cmd_calls.append(cmd)
        if cmd[:2] == ["systemctl", "--user"] and cmd[2] == "is-active":
            return SimpleNamespace(returncode=0, stdout="active\n", stderr="")
        if cmd[:2] == ["schtasks", "/Query"]:
            return SimpleNamespace(
                returncode=0, stdout='"\\TranscriptTreeTurns","Ready"\n', stderr=""
            )
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(service_mod, "_run_cmd", fake_run_ok)

    for backend in ("launchd", "systemd", "windows"):
        res_in = install_services(backend=backend, explicit_bin=sys.executable, home_dir=fake_home)
        assert len(res_in) == 2
        assert all(r.installed and r.active for r in res_in)
        res_st = services_status(backend=backend, home_dir=fake_home)
        assert all(r.active for r in res_st)
        res_un = uninstall_services(backend=backend, home_dir=fake_home)
        assert all(not r.installed for r in res_un)

    # Status when stopped / not installed for launchd and systemd.
    monkeypatch.setattr(
        service_mod,
        "_run_cmd",
        lambda _cmd: SimpleNamespace(returncode=1, stdout="", stderr="err"),
    )
    assert services_status(backend="launchd", home_dir=fake_home)[0].detail == "not installed"
    assert services_status(backend="systemd", home_dir=fake_home)[0].detail == "not installed"
    assert services_status(backend="windows", home_dir=fake_home)[0].installed is False

    # Installed-but-stopped launchd agent branch.
    plist_file = tmp_path / "agents" / "local.host1.alice.transcript-tree.turns.plist"
    plist_file.parent.mkdir(parents=True, exist_ok=True)
    plist_file.write_text("<plist/>", encoding="utf-8")
    st_stopped = services_status(backend="launchd", job="turns", home_dir=fake_home)
    assert st_stopped[0].detail == "installed (stopped)"

    # Error propagation on failed install commands across backends.
    for backend in ("launchd", "systemd", "windows"):
        with pytest.raises(RuntimeError):
            install_services(backend=backend, explicit_bin=sys.executable, home_dir=fake_home)


# ---------------------------------------------------------------------------
# CLI integration
# ---------------------------------------------------------------------------


def test_cli_catchup_distill_and_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    state_root = tmp_path / "cli_state"
    monkeypatch.setattr(
        catchup_mod, "default_toas_config_path", lambda **_kw: tmp_path / "none.toml"
    )
    monkeypatch.delenv("TRANSCRIPT_TREE_TOAS_CONFIG", raising=False)
    monkeypatch.delenv("TRANSCRIPT_TREE_ALLOW_FALLBACK", raising=False)

    # service install --dry-run (text + --json) + error paths.
    rc = main(["service", "install", "--backend", "systemd", "--dry-run"])
    assert rc == 0
    assert "[nightly] systemd:" in capsys.readouterr().out

    rc = main(
        ["service", "install", "--backend", "windows", "--job", "turns", "--dry-run", "--json"]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload) == 1
    assert payload[0]["backend"] == "windows"

    assert (
        main(
            [
                "service",
                "install",
                "--backend",
                "launchd",
                "--job",
                "nightly",
                "--nightly-hours",
                "6,14,22",
                "--nightly-minute",
                "15",
                "--dry-run",
                "--json",
            ]
        )
        == 0
    )
    nightly_cli_payload = json.loads(capsys.readouterr().out)
    parsed_cli_plist = plistlib.loads(nightly_cli_payload[0]["rendered"].encode("utf-8"))
    assert parsed_cli_plist["StartCalendarInterval"] == [
        {"Hour": 6, "Minute": 15},
        {"Hour": 14, "Minute": 15},
        {"Hour": 22, "Minute": 15},
    ]

    # Real _run_cmd smoke check + real non-dry-run install/uninstall via CLI.
    assert service_mod._run_cmd([sys.executable, "-c", "pass"]).returncode == 0

    monkeypatch.setattr(
        service_mod,
        "_run_cmd",
        lambda _cmd: SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    monkeypatch.setenv("LAUNCHD_AGENTS_DIR", str(tmp_path / "cli_agents"))
    monkeypatch.setenv("LAUNCHD_LOGS_DIR", str(tmp_path / "cli_logs"))
    assert (
        main(
            [
                "service",
                "install",
                "--backend",
                "launchd",
                "--job",
                "turns",
                "--bin",
                sys.executable,
            ]
        )
        == 0
    )
    assert "[turns] launchd:" in capsys.readouterr().out
    assert main(["service", "uninstall", "--backend", "launchd", "--job", "turns"]) == 0
    assert "[turns] launchd:" in capsys.readouterr().out

    monkeypatch.setattr(
        service_mod,
        "_run_cmd",
        lambda _cmd: SimpleNamespace(returncode=1, stdout="", stderr="failed"),
    )
    assert main(["service", "status", "--backend", "launchd"]) == 0
    assert "[nightly] launchd:" in capsys.readouterr().out
    assert main(["service", "status", "--backend", "launchd", "--json"]) == 0
    capsys.readouterr()
    assert main(["service", "uninstall", "--backend", "launchd", "--dry-run"]) == 0
    capsys.readouterr()
    assert main(["service", "install", "--backend", "launchd"]) == 1
    capsys.readouterr()
    monkeypatch.setattr(
        "transcript_tree.cli.install_services",
        lambda **_kw: (_ for _ in ()).throw(ValueError("bad value")),
    )
    assert main(["service", "install"]) == 2
    capsys.readouterr()

    # catchup + distill CLI with mocked scan_sources.
    monkeypatch.setattr(
        catchup_mod,
        "scan_sources",
        lambda lgr, **_kw: lgr.record_scan([], {}),
    )
    assert main(["catchup", "--mode", "turns", "--state-root", str(state_root), "--json"]) == 0
    catchup_json = json.loads(capsys.readouterr().out)
    assert catchup_json["status"] == "idle"
    assert main(["catchup", "--mode", "turns", "--state-root", str(state_root)]) == 0
    capsys.readouterr()

    assert (
        main(
            [
                "catchup",
                "--state-root",
                str(state_root),
                "--toas-config-file",
                str(tmp_path / "missing.toml"),
            ]
        )
        == 2
    )
    capsys.readouterr()

    assert main(["distill", "--state-root", str(state_root), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "idle"
    assert main(["distill", "--state-root", str(state_root)]) == 0
    capsys.readouterr()
    assert (
        main(
            [
                "distill",
                "--state-root",
                str(state_root),
                "--toas-config-file",
                str(tmp_path / "missing.toml"),
            ]
        )
        == 2
    )
    capsys.readouterr()

    # RuntimeError mapping to rc 1 in catchup and distill.
    monkeypatch.setattr(
        "transcript_tree.cli.run_catchup",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    assert main(["catchup", "--state-root", str(state_root)]) == 1
    capsys.readouterr()
    monkeypatch.setattr(
        "transcript_tree.cli.distill_queue",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    assert main(["distill", "--state-root", str(state_root)]) == 1
    capsys.readouterr()

    # Verify __main__.py executes cleanly via python -m transcript_tree.
    proc = subprocess.run(
        [sys.executable, "-m", "transcript_tree", "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "catchup" in proc.stdout
    monkeypatch.setattr(sys, "argv", ["transcript-tree", "--help"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("transcript_tree", run_name="__main__")
    assert exc.value.code == 0
