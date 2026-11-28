"""Tests for transcript-tree unified inventory and progressive refinement."""

import json
from pathlib import Path

from transcript_tree.adapters import discover_antigravity_sessions, discover_toas_sessions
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
