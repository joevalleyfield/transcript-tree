"""CLI entrypoint for transcript-tree."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from transcript_tree.adapters import discover_antigravity_sessions, discover_toas_sessions
from transcript_tree.ledger import InventoryLedger
from transcript_tree.refinement import ExtractiveSummarizer, ProgressiveRefiner


def _default_state_root() -> Path:
    return Path.home() / ".local" / "state" / "transcript-tree"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="transcript-tree",
        description="Unified incremental transcript inventory and progressive refinement.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize machine-local inventory ledger")
    p_init.add_argument("--state-root", type=Path, default=_default_state_root())

    p_scan = sub.add_parser("scan", help="Discover sessions and update watermarks")
    p_scan.add_argument("--state-root", type=Path, default=_default_state_root())
    p_scan.add_argument("--antigravity-root", type=Path, action="append", default=[])
    p_scan.add_argument("--toas-root", type=Path, action="append", default=[])

    p_pending = sub.add_parser("pending", help="Show pending turn/session/group work")
    p_pending.add_argument("--state-root", type=Path, default=_default_state_root())
    p_pending.add_argument("--json", action="store_true")

    p_refine = sub.add_parser("refine", help="Run windowed progressive refinement")
    p_refine.add_argument("--state-root", type=Path, default=_default_state_root())
    p_refine.add_argument("--stage", choices=["all", "turn", "session", "group"], default="all")
    p_refine.add_argument("--limit", type=int, default=None)
    p_refine.add_argument("--dry-run", action="store_true")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    ledger = InventoryLedger(args.state_root)

    if args.command == "init":
        ledger.init()
        print(f"Initialized transcript-tree ledger at {args.state_root}")
        return 0

    if args.command == "scan":
        sessions = []
        turns_by_session = {}
        for root in args.antigravity_root:
            found, turns = discover_antigravity_sessions(root)
            sessions.extend(found)
            turns_by_session.update(turns)
        for root in args.toas_root:
            found, turns = discover_toas_sessions(root)
            sessions.extend(found)
            turns_by_session.update(turns)
        diff = ledger.record_scan(sessions, turns_by_session)
        print(json.dumps(diff.to_dict(), indent=2))
        return 0

    if args.command == "pending":
        pending = ledger.pending_work()
        if args.json:
            print(json.dumps(pending, indent=2))
        else:
            print(
                f"pending: {len(pending['pending_turns'])} session(s) with turns, "
                f"{len(pending['pending_sessions'])} session roll-up(s), "
                f"{len(pending['pending_groups'])} group roll-up(s)"
            )
        return 0

    if args.command == "refine":
        refiner = ProgressiveRefiner(ledger, ExtractiveSummarizer())
        counts = {"turn": 0, "session": 0, "group": 0}
        if args.stage in ("all", "turn"):
            counts["turn"] = refiner.step_turns(limit=args.limit)
        if args.stage in ("all", "session"):
            counts["session"] = refiner.step_sessions(limit=args.limit)
        if args.stage in ("all", "group"):
            counts["group"] = refiner.step_groups(limit=args.limit)
        print(json.dumps(counts, indent=2))
        return 0

    return 2
