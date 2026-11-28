"""Tests for transcript-tree unified inventory and progressive refinement."""

import json
from pathlib import Path

from transcript_tree.adapters import (
    discover_antigravity_sessions,
    discover_claude_sessions,
    discover_codex_sessions,
    discover_toas_sessions,
)
from transcript_tree.cli import main
from transcript_tree.ledger import InventoryLedger
from transcript_tree.refinement import ExtractiveSummarizer, ProgressiveRefiner


def _write_antigravity_transcript(
    brain_root: Path, conv_id: str, turns: list[tuple[str, str]]
) -> Path:
    log_path = brain_root / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    step = 0
    for idx, (user_msg, model_msg) in enumerate(turns):
        lines.append(
            json.dumps(
                {
                    "step_index": step,
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "status": "DONE",
                    "created_at": f"2026-11-28T10:0{idx}:00Z",
                    "content": f"<USER_REQUEST>\n{user_msg}\n</USER_REQUEST>",
                }
            )
        )
        step += 1
        lines.append(
            json.dumps(
                {
                    "step_index": step,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "status": "DONE",
                    "created_at": f"2026-11-28T10:0{idx}:05Z",
                    "content": model_msg,
                    "tool_calls": [{"name": "read_file", "args": {}}],
                }
            )
        )
        step += 1
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return log_path


def test_incremental_scan_and_progressive_refinement(tmp_path: Path) -> None:
    brain = tmp_path / "brain"
    state = tmp_path / "state"
    _write_antigravity_transcript(
        brain,
        "conv-1",
        [("First question", "First answer"), ("Second question", "Second answer")],
    )

    ledger = InventoryLedger(state)
    ledger.init()

    sessions, turns = discover_antigravity_sessions(brain)
    diff1 = ledger.record_scan(sessions, turns)
    assert diff1.new_sessions == ["antigravity:conv-1"]
    assert diff1.updated_sessions == []

    # Second scan with no changes
    diff2 = ledger.record_scan(sessions, turns)
    assert diff2.unchanged_sessions == ["antigravity:conv-1"]

    # Bounded turn-by-turn refinement (1 bite at a time)
    refiner = ProgressiveRefiner(
        ledger, ExtractiveSummarizer(), window_context=1, session_batch_size=1
    )
    assert refiner.step_turns(limit=1) == 1
    assert ledger.entries()["antigravity:conv-1"].summarized_turn_count == 1
    assert refiner.step_turns(limit=1) == 1
    assert ledger.entries()["antigravity:conv-1"].summarized_turn_count == 2
    assert refiner.step_turns() == 0

    # Progressive session roll-up (batch size 1 -> 2 steps)
    assert refiner.step_sessions(limit=1) == 1
    assert refiner.step_sessions(limit=1) == 1
    assert ledger.entries()["antigravity:conv-1"].session_summary_turn_count == 2

    # Group roll-up
    assert refiner.step_groups() == 1
    assert refiner.step_groups() == 0  # idempotent

    # Append a 3rd turn and re-scan: only turn 2 is new!
    _write_antigravity_transcript(
        brain,
        "conv-1",
        [
            ("First question", "First answer"),
            ("Second question", "Second answer"),
            ("Third question", "Third answer"),
        ],
    )
    sessions2, turns2 = discover_antigravity_sessions(brain)
    diff3 = ledger.record_scan(sessions2, turns2)
    assert diff3.updated_sessions == ["antigravity:conv-1"]
    assert ledger.entries()["antigravity:conv-1"].summarized_turn_count == 2

    assert refiner.step_turns() == 1
    assert refiner.step_sessions() == 1
    assert refiner.step_groups() == 1

    group_nodes = ledger.load_nodes("group")
    assert len(group_nodes) == 1
    assert group_nodes[0].end_turn == 2


def test_toas_discovery_and_cli_workflow(tmp_path: Path, capsys) -> None:
    toas_dir = tmp_path / "proj" / ".toas"
    toas_dir.mkdir(parents=True)
    (toas_dir / "session-261128.md").write_text(
        "## TOAS:USER\nCheck status\n## TOAS:USER\nCommit changes\n",
        encoding="utf-8",
    )
    sessions, turns = discover_toas_sessions(toas_dir)
    assert len(sessions) == 1
    assert len(turns[sessions[0].session_id]) == 2

    state = tmp_path / "state"
    assert main(["init", "--state-root", str(state)]) == 0
    assert main(["scan", "--state-root", str(state), "--toas-root", str(toas_dir)]) == 0
    assert main(["pending", "--state-root", str(state)]) == 0
    assert main(["refine", "--state-root", str(state), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert '"group": 1' in out


def test_codex_claude_meta_guard_and_window_protocol(tmp_path: Path, capsys) -> None:
    codex_dir = tmp_path / "codex"
    codex_dir.mkdir()
    (codex_dir / "rollout-1.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "timestamp": "2026-11-28T09:00:00Z",
                        "type": "event_msg",
                        "payload": {"type": "user_message", "message": "Check codex parser"},
                    }
                ),
                json.dumps(
                    {
                        "timestamp": "2026-11-28T09:00:01Z",
                        "type": "response_item",
                        "payload": {"type": "function_call", "name": "exec_command"},
                    }
                ),
                json.dumps(
                    {
                        "timestamp": "2026-11-28T09:00:02Z",
                        "type": "response_item",
                        "payload": {
                            "type": "message",
                            "role": "assistant",
                            "content": [{"type": "output_text", "text": "Codex parser ok."}],
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    claude_dir = tmp_path / "claude" / "proj-a"
    claude_dir.mkdir(parents=True)
    # Normal work session
    (claude_dir / "sess-work.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "user",
                        "timestamp": "2026-11-28T10:00:00Z",
                        "message": {"role": "user", "content": "Inspect claude logs"},
                    }
                ),
                json.dumps(
                    {
                        "type": "assistant",
                        "timestamp": "2026-11-28T10:00:02Z",
                        "message": {
                            "role": "assistant",
                            "content": [
                                {"type": "tool_use", "name": "Read"},
                                {"type": "text", "text": "Done inspecting."},
                            ],
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    # Meta distillation session (should NOT be recursively queued)
    (claude_dir / "sess-meta.jsonl").write_text(
        json.dumps(
            {
                "type": "user",
                "timestamp": "2026-11-28T11:00:00Z",
                "message": {
                    "role": "user",
                    "content": "[transcript-tree:distillation] Summarize turn 0 of codex:rollout-1",
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )

    codex_sessions, _ = discover_codex_sessions(codex_dir)
    claude_sessions, _ = discover_claude_sessions(tmp_path / "claude")
    assert len(codex_sessions) == 1
    assert {s.session_id: s.session_kind for s in claude_sessions} == {
        "claude:proj-a:sess-work": "work",
        "claude:proj-a:sess-meta": "distillation",
    }

    state = tmp_path / "state"
    assert main(["init", "--state-root", str(state)]) == 0
    assert (
        main(
            [
                "scan",
                "--state-root",
                str(state),
                "--codex-root",
                str(codex_dir),
                "--claude-root",
                str(tmp_path / "claude"),
            ]
        )
        == 0
    )
    capsys.readouterr()

    # Skill-driven next-window / record-node loop: meta session is skipped!
    assert main(["next-window", "--state-root", str(state)]) == 0
    w1 = json.loads(capsys.readouterr().out)
    assert w1["resolution"] == "turn"
    assert w1["target_id"] == "claude:proj-a:sess-work"
    assert (
        main(
            [
                "record-node",
                "--state-root",
                str(state),
                "--resolution",
                "turn",
                "--target-id",
                w1["target_id"],
                "--start-turn",
                str(w1["start_turn"]),
                "--end-turn",
                str(w1["end_turn"]),
                "--source-hashes",
                ",".join(w1["source_hashes"]),
                "--text",
                "Inspected claude logs.",
            ]
        )
        == 0
    )
    capsys.readouterr()

    # Next window is codex turn, then sessions, then group, then idle
    assert main(["next-window", "--state-root", str(state)]) == 0
    w2 = json.loads(capsys.readouterr().out)
    assert w2["target_id"] == "codex:rollout-1"

    ledger = InventoryLedger(state)
    meta_nodes = [n for n in ledger.load_nodes("session") if n.node_id.startswith("meta:")]
    assert len(meta_nodes) == 1
    assert "Meta distillation run" in meta_nodes[0].text

    assert main(["show", "--state-root", str(state), "--resolution", "session"]) == 0
    shown = capsys.readouterr().out
    assert "meta:claude:proj-a:sess-meta" in shown

    assert main(["show", "--state-root", str(state), "--resolution", "group", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []
