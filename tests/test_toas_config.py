from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from transcript_tree.toas_config import (
    load_toml_file,
    probe_target,
    resolve_toas_targets,
    select_live_target,
)

REPO_ROOT = Path(__file__).parents[1]
DISTILL_SCRIPT = REPO_ROOT / "scripts" / "distill-toas"


def _write_executable(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class _FakeResponse:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._buf = io.BytesIO(body)

    def read(self) -> bytes:
        return self._buf.read()

    def __enter__(self):
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_resolve_targets_supports_inline_list_and_subtable_endpoints(tmp_path: Path) -> None:
    cfg_inline = tmp_path / "inline.toml"
    cfg_inline.write_text(
        """
[llm]
target = "qwen38"
api_key_source = "env"
api_key_ref = "TOAS_LLM_API_KEY"
endpoints = [
  { id = "qwen4", base_url = "http://localhost:8081/v1", default_model = "qwen4-35b-a3b", models = [] },
  { id = "local", base_url = "http://localhost:8080/v1", default_model = "", models = ["Qwen3.8-27B-Q8_0.gguf"] }
]

[llm.targets.qwen4]
endpoint = "qwen4"
model = "qwen4-35b-a3b"

[llm.targets."local-Qwen3.8-27B-Q8_0.gguf"]
endpoint = "local"
model = "/models/Qwen3.8-27B-Q8_0.gguf"

[llm.targets.qwen38]
endpoint = "local"
model = "Qwen3.8-27B-Q8_0.gguf"
""",
        encoding="utf-8",
    )

    targets = resolve_toas_targets(load_toml_file(cfg_inline))
    assert [t.target_id for t in targets] == [
        "qwen38",
        "qwen4",
        "local-Qwen3.8-27B-Q8_0.gguf",
    ]
    assert targets[0].base_url == "http://localhost:8080/v1"
    assert targets[0].model == "Qwen3.8-27B-Q8_0.gguf"

    filtered = resolve_toas_targets(load_toml_file(cfg_inline), targets_filter=["qwen4", "qwen38"])
    assert [t.target_id for t in filtered] == ["qwen4", "qwen38"]

    cfg_subtables = tmp_path / "subtables.toml"
    cfg_subtables.write_text(
        """
[llm]
target = "primary"

[llm.endpoints.ep1]
base_url = "http://127.0.0.1:9001/v1"
default_model = "model-a"
api_key_ref = "CUSTOM_KEY"

[llm.targets.primary]
endpoint = "ep1"
""",
        encoding="utf-8",
    )
    sub_targets = resolve_toas_targets(load_toml_file(cfg_subtables))
    assert len(sub_targets) == 1
    assert sub_targets[0].model == "model-a"
    assert sub_targets[0].api_key_ref == "CUSTOM_KEY"


def test_select_live_target_probes_models_and_checks_auth(tmp_path: Path, monkeypatch: Any) -> None:
    seen_auth: list[str] = []

    class _FakeOpener:
        def open(self, req: urllib.request.Request, timeout: float = 2.0) -> _FakeResponse:
            url = req.full_url
            auth = req.get_header("Authorization") or ""
            if url == "http://127.0.0.1:1/v1/models":
                raise urllib.error.URLError("Connection refused")
            if url == "http://127.0.0.1:8081/v1/models":
                return _FakeResponse(
                    200,
                    json.dumps(
                        {"object": "list", "data": [{"id": "other-a"}, {"id": "other-b"}]}
                    ).encode("utf-8"),
                )
            if url == "http://127.0.0.1:8082/v1/models":
                seen_auth.append(auth)
                if auth != "Bearer secret-tok":
                    raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, None)  # type: ignore[arg-type]
                return _FakeResponse(
                    200,
                    json.dumps({"object": "list", "data": [{"id": "qwen4-35b-a3b"}]}).encode(
                        "utf-8"
                    ),
                )
            raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **kw: _FakeOpener())

    cfg = tmp_path / "toas.toml"
    cfg.write_text(
        """
[llm]
target = "dead"

[llm.endpoints.dead_ep]
base_url = "http://127.0.0.1:1/v1"
default_model = "dead-model"

[llm.endpoints.wrong_ep]
base_url = "http://127.0.0.1:8081/v1"
default_model = "expected-model"

[llm.endpoints.right_ep]
base_url = "http://127.0.0.1:8082/v1"
default_model = "qwen4-35b-a3b"
api_key_source = "env"
api_key_ref = "CUSTOM_TOAS_KEY"

[llm.targets.dead]
endpoint = "dead_ep"

[llm.targets.wrong]
endpoint = "wrong_ep"

[llm.targets.right]
endpoint = "right_ep"
""",
        encoding="utf-8",
    )

    selected, diags = select_live_target(
        cfg,
        timeout_s=1.0,
        env={"CUSTOM_TOAS_KEY": "secret-tok"},
    )
    assert selected is not None
    assert selected.target_id == "right"
    assert seen_auth == ["Bearer secret-tok"]
    assert len(diags) == 2

    ok, detail = probe_target(selected, timeout_s=1.0, env={"CUSTOM_TOAS_KEY": "wrong"})
    assert not ok
    assert "401" in detail


def test_select_live_target_accepts_single_model_alias(tmp_path: Path, monkeypatch: Any) -> None:
    class _SingleModelOpener:
        def open(self, req: urllib.request.Request, timeout: float = 2.0) -> _FakeResponse:
            return _FakeResponse(
                200,
                json.dumps({"object": "list", "data": [{"id": "Qwen 4 A3B Q8_K_XL"}]}).encode(
                    "utf-8"
                ),
            )

    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **kw: _SingleModelOpener())

    cfg = tmp_path / "toas.toml"
    cfg.write_text(
        """
[llm]
target = "qwen4"

[llm.endpoints.qwen4]
base_url = "http://127.0.0.1:8081/v1"
default_model = "qwen4-35b-a3b"

[llm.targets.qwen4]
endpoint = "qwen4"
""",
        encoding="utf-8",
    )

    selected, diags = select_live_target(cfg, timeout_s=1.0)
    assert selected is not None
    assert selected.target_id == "qwen4"
    assert selected.model == "Qwen 4 A3B Q8_K_XL"
    assert diags == []


def test_distill_toas_exits_cleanly_when_no_targets_are_up(tmp_path: Path) -> None:
    call_log = tmp_path / "calls.log"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    _write_executable(
        bin_dir / "transcript-tree",
        f"""#!/usr/bin/env bash
echo "tt:$*" >> "{call_log}"
""",
    )
    _write_executable(
        bin_dir / "toas",
        f"""#!/usr/bin/env bash
echo "toas:$*" >> "{call_log}"
""",
    )

    cfg = tmp_path / "catchup.toml"
    cfg.write_text(
        """
[llm]
target = "down"

[llm.endpoints.down_ep]
base_url = "http://127.0.0.1:1/v1"
default_model = "qwen-down"

[llm.targets.down]
endpoint = "down_ep"
""",
        encoding="utf-8",
    )

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    proc = subprocess.run(
        [
            str(DISTILL_SCRIPT),
            "--state-root",
            str(tmp_path / "state"),
            "--toas-config-file",
            str(cfg),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "No configured targets are reachable; exiting cleanly." in proc.stdout
    assert not call_log.exists()


def test_distill_toas_selects_fallback_and_fails_over_mid_run(tmp_path: Path) -> None:
    cfg = tmp_path / "catchup.toml"
    cfg.write_text(
        """
[generation]
max_tokens = 512

[llm]
target = "a"

[llm.endpoints.ep_a]
base_url = "http://127.0.0.1:8080/v1"
default_model = "model-a"
api_key_ref = "KEY_A"

[llm.endpoints.ep_b]
base_url = "http://127.0.0.1:8081/v1"
default_model = "model-b"
api_key_ref = "KEY_B"

[llm.targets.a]
endpoint = "ep_a"

[llm.targets.b]
endpoint = "ep_b"
""",
        encoding="utf-8",
    )

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    primary_down_flag = tmp_path / "primary_down"
    state_file = tmp_path / "step_count.txt"
    recorded_log = tmp_path / "recorded.log"
    toas_env_log = tmp_path / "toas_env.log"

    # Hermetic HTTP probe handler via sitecustomize so no real sockets are opened.
    (site_dir / "sitecustomize.py").write_text(
        f"""
import io, json, os, urllib.error, urllib.request
from pathlib import Path

class _Resp:
    def __init__(self, body):
        self.status = 200
        self._b = io.BytesIO(body)
    def read(self):
        return self._b.read()
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return None

class _Opener:
    def open(self, req, timeout=2.0):
        url = req.full_url
        if url == "http://127.0.0.1:8080/v1/models":
            if Path({str(primary_down_flag)!r}).exists():
                raise urllib.error.URLError("Connection refused")
            return _Resp(json.dumps({{"data": [{{"id": "model-a"}}]}}).encode())
        if url == "http://127.0.0.1:8081/v1/models":
            return _Resp(json.dumps({{"data": [{{"id": "model-b"}}]}}).encode())
        raise urllib.error.URLError("unexpected")

urllib.request.build_opener = lambda *a, **kw: _Opener()
""",
        encoding="utf-8",
    )

    pending_json = json.dumps(
        {
            "summary": {
                "pending_turn_count": 1,
                "total_work_sessions": 1,
                "done_sessions": 1,
                "pending_group_count": 0,
            }
        }
    )
    win_json = json.dumps(
        {
            "status": "ready",
            "resolution": "turn",
            "target_id": "sess-1",
            "start_turn": 0,
            "end_turn": 0,
            "source_hashes": ["h1"],
            "payload": {"user_text": "hello"},
        }
    )

    _write_executable(
        bin_dir / "transcript-tree",
        f"""#!/usr/bin/env bash
case "$1" in
  pending)
    printf '%s\\n' '{pending_json}'
    ;;
  next-window)
    if [ -f "{state_file}" ]; then
      printf '%s\\n' '{{"status": "idle"}}'
    else
      printf '%s\\n' '{win_json}'
    fi
    ;;
  record-node)
    echo "$*" >> "{recorded_log}"
    touch "{state_file}"
    ;;
esac
""",
    )

    effective_cfg_snapshot = tmp_path / "effective_cfg.toml"

    # First call hits model-a, which marks primary down and exits 1 (ConnectError);
    # distill-toas re-probes, switches to model-b, and succeeds on retry.
    _write_executable(
        bin_dir / "toas",
        f"""#!/usr/bin/env bash
if [ "$1" = "prompt" ]; then
  exit 0
fi
cp "${{TOAS_CONFIG_OVERRIDE}}" "{effective_cfg_snapshot}"
echo "OVR=${{TOAS_CONFIG_OVERRIDE:-}}|URL=${{TOAS_LLM_BASE_URL:-}}|MODEL=${{TOAS_LLM_MODEL:-}}|KEY=${{TOAS_LLM_API_KEY:-}}" >> "{toas_env_log}"
if [ "${{TOAS_LLM_MODEL:-}}" = "model-a" ]; then
  touch "{primary_down_flag}"
  exit 1
fi
printf '## TOAS:ASSISTANT\\nDistilled summary on fallback.\\n'
""",
    )

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    env["PYTHONPATH"] = f"{site_dir}:{env.get('PYTHONPATH', '')}"
    env["KEY_A"] = "tok-a"
    env["KEY_B"] = "tok-b"

    proc = subprocess.run(
        [
            str(DISTILL_SCRIPT),
            "--state-root",
            str(tmp_path / "state"),
            "--toas-config-file",
            str(cfg),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    assert "Using target 'a' (model-a @ http://127.0.0.1:8080/v1)" in proc.stdout
    assert "Switched target 'a' -> 'b' (model-b @ http://127.0.0.1:8081/v1)" in proc.stdout
    assert "[next=" in proc.stdout
    assert "[profile] 1 win(s):" in proc.stdout
    assert "Distilled summary on fallback." in recorded_log.read_text(encoding="utf-8")
    env_lines = toas_env_log.read_text(encoding="utf-8").splitlines()
    assert len(env_lines) == 2
    assert env_lines[0].endswith("|URL=http://127.0.0.1:8080/v1|MODEL=model-a|KEY=tok-a")
    assert env_lines[1].endswith("|URL=http://127.0.0.1:8081/v1|MODEL=model-b|KEY=tok-b")
    assert not env_lines[0].startswith(f"OVR={cfg.resolve()}|")

    effective_data = load_toml_file(effective_cfg_snapshot)
    assert effective_data["generation"]["max_tokens"] == 512
    assert effective_data["llm"]["target"] == ""
    assert effective_data["llm"]["base_url"] == "http://127.0.0.1:8081/v1"
    assert effective_data["llm"]["model"] == "model-b"
    assert load_toml_file(cfg)["llm"]["target"] == "a"


def test_distill_toas_fallback_requires_opt_in(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    recorded_log = tmp_path / "recorded.log"
    state_file = tmp_path / "done.txt"

    pending_json = json.dumps(
        {
            "summary": {
                "pending_turn_count": 1,
                "total_work_sessions": 1,
                "done_sessions": 1,
                "pending_group_count": 0,
            }
        }
    )
    win_json = json.dumps(
        {
            "status": "ready",
            "resolution": "turn",
            "target_id": "sess-1",
            "start_turn": 0,
            "end_turn": 0,
            "source_hashes": ["h1"],
            "payload": {"user_text": "hello world"},
        }
    )

    _write_executable(
        bin_dir / "transcript-tree",
        f"""#!/usr/bin/env bash
case "$1" in
  pending)
    printf '%s\\n' '{pending_json}'
    ;;
  next-window)
    if [ -f "{state_file}" ]; then
      printf '%s\\n' '{{"status": "idle"}}'
    else
      printf '%s\\n' '{win_json}'
    fi
    ;;
  record-node)
    echo "$*" >> "{recorded_log}"
    touch "{state_file}"
    ;;
esac
""",
    )
    _write_executable(
        bin_dir / "toas",
        """#!/usr/bin/env bash
exit 0
""",
    )

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    env["HOME"] = str(tmp_path / "home")
    env["XDG_CONFIG_HOME"] = str(tmp_path / "xdg")

    # Without --allow-fallback, empty summary aborts and records nothing.
    no_fb = subprocess.run(
        [str(DISTILL_SCRIPT), "--state-root", str(tmp_path / "state")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert no_fb.returncode == 1
    assert "aborting without recording fallback" in no_fb.stderr
    assert not recorded_log.exists()

    # With --allow-fallback, it records [fallback] ...
    with_fb = subprocess.run(
        [str(DISTILL_SCRIPT), "--state-root", str(tmp_path / "state"), "--allow-fallback"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "recorded fallback." in with_fb.stderr
    assert "[fallback] turn sess-1 0..0: hello world" in recorded_log.read_text(encoding="utf-8")


def test_distill_toas_consumes_batched_next_window_output(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    recorded_log = tmp_path / "recorded.log"
    next_calls = tmp_path / "next_calls.log"

    pending_json = json.dumps(
        {
            "summary": {
                "pending_turn_count": 2,
                "total_work_sessions": 1,
                "done_sessions": 1,
                "pending_group_count": 0,
            }
        }
    )
    batch_json = json.dumps(
        {
            "status": "ok",
            "windows": [
                {
                    "status": "ok",
                    "resolution": "turn",
                    "target_id": "sess-1",
                    "start_turn": 0,
                    "end_turn": 0,
                    "source_hashes": ["h0"],
                    "payload": {"user_text": "turn 0"},
                },
                {
                    "status": "ok",
                    "resolution": "turn",
                    "target_id": "sess-1",
                    "start_turn": 1,
                    "end_turn": 1,
                    "source_hashes": ["h1"],
                    "payload": {"user_text": "turn 1"},
                },
            ],
        }
    )

    _write_executable(
        bin_dir / "transcript-tree",
        f"""#!/usr/bin/env bash
case "$1" in
  pending)
    printf '%s\\n' '{pending_json}'
    ;;
  next-window)
    echo "$*" >> "{next_calls}"
    if [ "$(wc -l < "{next_calls}")" -eq 1 ]; then
      printf '%s\\n' '{batch_json}'
    else
      printf '%s\\n' '{{"status": "idle", "windows": []}}'
    fi
    ;;
  record-node)
    echo "$*" >> "{recorded_log}"
    ;;
esac
""",
    )
    _write_executable(
        bin_dir / "toas",
        """#!/usr/bin/env bash
if [ "$1" = "prompt" ]; then
  exit 0
fi
printf '## TOAS:ASSISTANT\\nSummary.\\n'
""",
    )

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    env["HOME"] = str(tmp_path / "home")
    env["XDG_CONFIG_HOME"] = str(tmp_path / "xdg")

    proc = subprocess.run(
        [str(DISTILL_SCRIPT), "--state-root", str(tmp_path / "state"), "--count", "2"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "[profile] 2 win(s):" in proc.stdout
    assert len(next_calls.read_text(encoding="utf-8").splitlines()) == 1
    assert "--limit 2" in next_calls.read_text(encoding="utf-8")
    assert len(recorded_log.read_text(encoding="utf-8").splitlines()) == 2


def test_toas_config_cli_main_paths(tmp_path: Path, monkeypatch: Any, capsys: Any) -> None:
    from transcript_tree.toas_config import main as toas_main

    missing = tmp_path / "missing.toml"
    assert toas_main(["--config", str(missing)]) == 2
    assert "not found" in capsys.readouterr().err

    assert toas_main(["--config", str(missing), "--json"]) == 2
    err_payload = json.loads(capsys.readouterr().out)
    assert err_payload["status"] == "error"

    cfg = tmp_path / "toas.toml"
    cfg.write_text(
        """
[llm]
target = "t1"

[llm.endpoints.ep1]
base_url = "http://127.0.0.1:8088/v1"
default_model = "model-1"

[llm.targets.t1]
endpoint = "ep1"
model = "model-1"
""",
        encoding="utf-8",
    )

    class _DownOpener:
        def open(self, req: urllib.request.Request, timeout: float = 2.0) -> _FakeResponse:
            raise urllib.error.URLError("down")

    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: _DownOpener())
    assert toas_main(["--config", str(cfg), "--targets", "t1"]) == 1
    assert "t1" in capsys.readouterr().err

    assert toas_main(["--config", str(cfg), "--targets", "t1", "--json"]) == 0
    down_payload = json.loads(capsys.readouterr().out)
    assert down_payload["status"] == "none_up"

    class _UpOpener:
        def open(self, req: urllib.request.Request, timeout: float = 2.0) -> _FakeResponse:
            return _FakeResponse(
                200,
                json.dumps({"object": "list", "data": [{"id": "model-1"}]}).encode("utf-8"),
            )

    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: _UpOpener())
    eff = tmp_path / "effective.toml"
    assert (
        toas_main(
            [
                "--config",
                str(cfg),
                "--targets",
                "t1",
                "--write-effective-config",
                str(eff),
                "--json",
            ]
        )
        == 0
    )
    ok_payload = json.loads(capsys.readouterr().out)
    assert ok_payload["status"] == "ok"
    assert ok_payload["target"]["target_id"] == "t1"
    assert eff.is_file()

    assert toas_main(["--config", str(cfg)]) == 0
    plain_payload = json.loads(capsys.readouterr().out)
    assert plain_payload["target_id"] == "t1"
