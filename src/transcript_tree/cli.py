"""CLI entrypoint for transcript-tree."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path

from transcript_tree.adapters import (
    discover_antigravity_sessions,
    discover_chatgpt_sessions,
    discover_claude_sessions,
    discover_codex_sessions,
    discover_opencode_sessions,
    discover_pi_sessions,
    discover_toas_sessions,
)
from transcript_tree.ledger import InventoryLedger
from transcript_tree.models import DayBoundaryConfig, normalize_resolution
from transcript_tree.prompts import resolve_prompt_env
from transcript_tree.refinement import (
    ExtractiveSummarizer,
    ProgressiveRefiner,
    apply_rules_to_ledger,
    next_window,
    next_windows,
    record_node,
)
from transcript_tree.rules import NoiseRule, add_rule, load_rules
from transcript_tree.search import (
    CLAIM_STATUSES,
    discover_nodes,
    export_harness_activity,
    extract_claims,
    rebuild_search_index,
    search_nodes,
)


def _default_state_root() -> Path:
    return Path.home() / ".local" / "state" / "transcript-tree"


def _default_source_roots() -> dict[str, list[Path]]:
    home = Path.home()
    return {
        "antigravity": [home / ".gemini" / "antigravity" / "brain"],
        "codex": [home / ".codex" / "sessions", home / ".codex" / "archived_sessions"],
        "claude": [home / ".claude" / "projects"],
        "toas": [home / "Documents"],
        "pi": [home / ".pi" / "agent" / "sessions"],
        "opencode": [home / ".local" / "share" / "opencode" / "opencode.db"],
    }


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
    p_scan.add_argument("--codex-root", type=Path, action="append", default=[])
    p_scan.add_argument("--claude-root", type=Path, action="append", default=[])
    p_scan.add_argument("--pi-root", type=Path, action="append", default=[])
    p_scan.add_argument("--opencode-db", type=Path, action="append", default=[])
    p_scan.add_argument("--chatgpt-root", type=Path, action="append", default=[])

    p_pending = sub.add_parser("pending", help="Show pending turn/session/day work")
    p_pending.add_argument("--state-root", type=Path, default=_default_state_root())
    p_pending.add_argument("--json", action="store_true")

    p_refine = sub.add_parser("refine", help="Run windowed progressive refinement")
    p_refine.add_argument("--state-root", type=Path, default=_default_state_root())
    p_refine.add_argument(
        "--stage", choices=["all", "turn", "session", "day", "group"], default="all"
    )
    p_refine.add_argument("--limit", type=int, default=None)
    p_refine.add_argument("--dry-run", action="store_true")

    p_next = sub.add_parser("next-window", help="Emit one bounded work window as JSON")
    p_next.add_argument("--state-root", type=Path, default=_default_state_root())
    p_next.add_argument(
        "--stage",
        choices=["auto", "turn", "session", "day", "group", "weekly", "monthly"],
        default="auto",
    )
    p_next.add_argument("--context", type=int, default=1)
    p_next.add_argument("--batch-size", type=int, default=8)
    p_next.add_argument("--max-chars", type=int, default=4000)
    p_next.add_argument("--limit", type=int, default=1)

    p_render = sub.add_parser(
        "render-prompt",
        help="Render the effective distillation prompt for a resolution (offline)",
    )
    p_render.add_argument("--state-root", type=Path, default=_default_state_root())
    p_render.add_argument("--resolution", required=True)
    p_render.add_argument(
        "--prompts-dir",
        default=None,
        help="Directory of override prompt files (highest-precedence tier)",
    )
    p_render.add_argument("--json", action="store_true")

    p_rec = sub.add_parser("record-node", help="Persist a distilled node and advance watermark")
    p_rec.add_argument("--state-root", type=Path, default=_default_state_root())
    p_rec.add_argument(
        "--resolution",
        choices=["turn", "session", "day", "group", "weekly", "monthly"],
        required=True,
    )
    p_rec.add_argument("--target-id", required=True)
    p_rec.add_argument("--start-turn", type=int, required=True)
    p_rec.add_argument("--end-turn", type=int, required=True)
    p_rec.add_argument("--text", required=True)
    p_rec.add_argument("--source-hashes", default="")

    p_show = sub.add_parser("show", help="Display distilled summary nodes")
    p_show.add_argument("--state-root", type=Path, default=_default_state_root())
    p_show.add_argument(
        "--resolution",
        choices=["day", "group", "session", "turn", "weekly", "monthly"],
        default="day",
    )
    p_show.add_argument("--target-id", default=None)
    p_show.add_argument(
        "--node-id",
        default=None,
        help="Open a specific distilled node by ID",
    )
    p_show.add_argument(
        "--window",
        type=int,
        default=0,
        help="With --node-id on turn nodes, include up to N neighboring turns on each side",
    )
    p_show.add_argument("--json", action="store_true")

    p_reindex = sub.add_parser("reindex", help="Rebuild the derived SQLite FTS5 search index")
    p_reindex.add_argument("--state-root", type=Path, default=_default_state_root())

    p_search = sub.add_parser("search", help="Search distilled nodes via SQLite FTS5")
    p_search.add_argument("query", help="FTS5 search query")
    p_search.add_argument("--state-root", type=Path, default=_default_state_root())
    p_search.add_argument(
        "--resolution",
        choices=["turn", "session", "day", "group", "weekly", "monthly"],
        default=None,
    )
    p_search.add_argument("--source-kind", default=None)
    p_search.add_argument("--since", default=None, help="Filter source_timestamp >= YYYY-MM-DD")
    p_search.add_argument("--until", default=None, help="Filter source_timestamp <= YYYY-MM-DD")
    p_search.add_argument("--limit", type=int, default=20)
    p_search.add_argument(
        "--discover",
        action="store_true",
        help="Group results to one representative hit per target with a bounded snippet",
    )
    p_search.add_argument(
        "--snippet-tokens",
        type=int,
        default=16,
        help="Approximate token count for --discover match snippets",
    )
    p_search.add_argument("--json", action="store_true")

    p_claims = sub.add_parser(
        "claims",
        help="List extracted epistemic Claim lines from distilled nodes",
    )
    p_claims.add_argument("--state-root", type=Path, default=_default_state_root())
    p_claims.add_argument(
        "--resolution",
        default="day,weekly,monthly",
        help="Comma-separated resolutions (default: day,weekly,monthly)",
    )
    p_claims.add_argument(
        "--status",
        default=None,
        help="Comma-separated claim statuses (e.g. open,rejected,tentative)",
    )
    p_claims.add_argument("--since", default=None, help="Filter source_timestamp >= YYYY-MM-DD")
    p_claims.add_argument("--until", default=None, help="Filter source_timestamp <= YYYY-MM-DD")
    p_claims.add_argument("--limit", type=int, default=50)
    p_claims.add_argument("--json", action="store_true")

    p_activity = sub.add_parser(
        "harness-activity",
        help="Export read-only per-session harness activity and human-presence classification",
    )
    p_activity.add_argument("--state-root", type=Path, default=_default_state_root())
    p_activity.add_argument("--since", default=None, help="Filter source_timestamp >= YYYY-MM-DD")
    p_activity.add_argument("--until", default=None, help="Filter source_timestamp <= YYYY-MM-DD")
    p_activity.add_argument("--limit", type=int, default=None)
    p_activity.add_argument("--json", action="store_true")

    p_rules = sub.add_parser("rules", help="Manage declarative noise/tim-text rules")
    rules_sub = p_rules.add_subparsers(dest="rules_command", required=True)

    p_rlist = rules_sub.add_parser("list", help="List active noise rules")
    p_rlist.add_argument("--state-root", type=Path, default=_default_state_root())
    p_rlist.add_argument("--json", action="store_true")

    p_radd = rules_sub.add_parser("add", help="Add or update a noise rule")
    p_radd.add_argument("--state-root", type=Path, default=_default_state_root())
    p_radd.add_argument("--id", required=True)
    p_radd.add_argument(
        "--kind", choices=["curated_bundle", "mechanical_prose", "tool_result"], required=True
    )
    p_radd.add_argument(
        "--match-type",
        choices=["prefix", "xml_tag", "substring", "regex", "result_section", "bundle_section"],
        required=True,
    )
    p_radd.add_argument("--pattern", required=True)
    p_radd.add_argument("--notes", default="")

    p_rapply = rules_sub.add_parser(
        "apply", help="Retroactively reclassify existing turn nodes using active rules"
    )
    p_rapply.add_argument("--state-root", type=Path, default=_default_state_root())

    p_db = sub.add_parser(
        "day-boundary",
        help="Show or configure timezone and rollover hour for daily rollups",
    )
    db_sub = p_db.add_subparsers(dest="day_boundary_command", required=True)
    p_db_show = db_sub.add_parser("show", help="Show active day-boundary configuration")
    p_db_show.add_argument("--state-root", type=Path, default=_default_state_root())
    p_db_set = db_sub.add_parser("set", help="Set day-boundary configuration")
    p_db_set.add_argument("--state-root", type=Path, default=_default_state_root())
    p_db_set.add_argument(
        "--timezone",
        default=None,
        help="IANA timezone name (e.g. America/New_York) or 'local' for host timezone",
    )
    p_db_set.add_argument(
        "--rollover-hour",
        type=int,
        default=None,
        help="Local hour (0-23) when a new working day starts",
    )

    p_reset = sub.add_parser(
        "reset-watermarks",
        help="Reset watermarks so sessions are re-queued for distillation",
    )
    p_reset.add_argument("--state-root", type=Path, default=_default_state_root())
    mode_group = p_reset.add_mutually_exclusive_group(required=True)
    mode_group.add_argument(
        "--extractive-only",
        action="store_true",
        help="Reset only extractive dry-run nodes/watermarks, keeping LLM summaries",
    )
    mode_group.add_argument(
        "--fallback-only",
        action="store_true",
        help="Reset only [fallback] nodes/watermarks, keeping real LLM summaries",
    )
    mode_group.add_argument(
        "--all",
        action="store_true",
        help="Reset all work session watermarks and distilled nodes",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    ledger = InventoryLedger(args.state_root)

    if args.command == "init":
        ledger.init()
        print(f"Initialized transcript-tree ledger at {args.state_root}")
        return 0

    if args.command == "scan":
        any_explicit = any(
            (
                args.antigravity_root,
                args.toas_root,
                args.codex_root,
                args.claude_root,
                args.pi_root,
                args.opencode_db,
                args.chatgpt_root,
            )
        )
        defaults = _default_source_roots() if not any_explicit else {}
        antigravity_roots = args.antigravity_root or defaults.get("antigravity", [])
        toas_roots = args.toas_root or defaults.get("toas", [])
        codex_roots = args.codex_root or defaults.get("codex", [])
        claude_roots = args.claude_root or defaults.get("claude", [])
        pi_roots = args.pi_root or defaults.get("pi", [])
        opencode_dbs = args.opencode_db or defaults.get("opencode", [])
        chatgpt_roots = args.chatgpt_root

        sessions = []
        turns_by_session = {}
        for root in antigravity_roots:
            found, turns = discover_antigravity_sessions(root)
            sessions.extend(found)
            turns_by_session.update(turns)
        for root in toas_roots:
            found, turns = discover_toas_sessions(root)
            sessions.extend(found)
            turns_by_session.update(turns)
        for root in codex_roots:
            found, turns = discover_codex_sessions(root)
            sessions.extend(found)
            turns_by_session.update(turns)
        for root in claude_roots:
            found, turns = discover_claude_sessions(root)
            sessions.extend(found)
            turns_by_session.update(turns)
        for root in pi_roots:
            found, turns = discover_pi_sessions(root)
            sessions.extend(found)
            turns_by_session.update(turns)
        for db_path in opencode_dbs:
            found, turns = discover_opencode_sessions(db_path)
            sessions.extend(found)
            turns_by_session.update(turns)
        for root in chatgpt_roots:
            found, turns = discover_chatgpt_sessions(root)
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
            s = pending["summary"]
            pct = (100.0 * s["done_turns"] / s["total_turns"]) if s["total_turns"] else 100.0
            print(
                f"turns: {s['done_turns']} / {s['total_turns']} ({pct:.1f}%, "
                f"{s['pending_turn_count']} pending) | "
                f"sessions: {s['done_sessions']} / {s['total_work_sessions']} "
                f"({s['turn_complete_sessions']} turn-complete) | "
                f"days: {s['total_days'] - s['pending_day_count']} / {s['total_days']} | "
                f"weekly: {s['total_weekly'] - s['pending_weekly_count']} / {s['total_weekly']} | "
                f"monthly: {s['total_monthly'] - s['pending_monthly_count']} / {s['total_monthly']}"
            )
            if s["skipped"]:
                skipped_str = ", ".join(f"{v} {k}" for k, v in sorted(s["skipped"].items()))
                print(f"skipped: {skipped_str}")
        return 0

    if args.command == "refine":
        if args.dry_run:
            pending = ledger.pending_work()
            turn_count = sum(
                item["to_turn"] - item["from_turn"] + 1 for item in pending["pending_turns"]
            )
            counts = {
                "dry_run": True,
                "would_process": {
                    "turn": turn_count if args.stage in ("all", "turn") else 0,
                    "session": len(pending["pending_sessions"])
                    if args.stage in ("all", "session")
                    else 0,
                    "day": len(pending["pending_days"])
                    if args.stage in ("all", "group", "day")
                    else 0,
                },
            }
            print(json.dumps(counts, indent=2))
            return 0
        refiner = ProgressiveRefiner(ledger, ExtractiveSummarizer())
        counts = {"turn": 0, "session": 0, "day": 0}
        if args.stage in ("all", "turn"):
            counts["turn"] = refiner.step_turns(limit=args.limit)
        if args.stage in ("all", "session"):
            counts["session"] = refiner.step_sessions(limit=args.limit)
        if args.stage in ("all", "group", "day"):
            counts["day"] = refiner.step_days(limit=args.limit)
        print(json.dumps(counts, indent=2))
        return 0

    if args.command == "next-window":
        if args.limit > 1:
            windows = next_windows(
                ledger,
                stage=args.stage,
                context_size=args.context,
                batch_size=args.batch_size,
                max_chars=args.max_chars,
                limit=args.limit,
            )
            payload = {
                "status": "ok" if windows else "idle",
                "windows": windows,
            }
            print(json.dumps(payload, indent=2))
            return 0
        window = next_window(
            ledger,
            stage=args.stage,
            context_size=args.context,
            batch_size=args.batch_size,
            max_chars=args.max_chars,
        )
        print(json.dumps(window, indent=2))
        return 0

    if args.command == "render-prompt":
        try:
            canon, tier, text = resolve_prompt_env(args.resolution, prompts_dir=args.prompts_dir)
        except (FileNotFoundError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps({"resolution": canon, "tier": tier, "text": text}, indent=2))
        else:
            print(text, end="")
        return 0

    if args.command == "record-node":
        hashes = tuple(h for h in args.source_hashes.split(",") if h)
        node = record_node(
            ledger,
            resolution=normalize_resolution(args.resolution),
            target_id=args.target_id,
            start_turn=args.start_turn,
            end_turn=args.end_turn,
            text=args.text,
            source_hashes=hashes,
        )
        print(json.dumps(node.to_dict(), indent=2))
        return 0

    if args.command == "show":
        res = normalize_resolution(args.resolution)
        if args.node_id:
            anchor = ledger.load_node(res, args.node_id)
            if anchor is None:
                print(
                    f"Node not found: {args.node_id} (resolution={res}). "
                    "Run `transcript-tree reindex` if this came from a stale search index.",
                    file=sys.stderr,
                )
                return 1
            if res == "turn" and args.window > 0:
                target_nodes = sorted(
                    (n for n in ledger.load_nodes("turn") if n.target_id == anchor.target_id),
                    key=lambda n: (n.start_turn, n.end_turn, n.node_id),
                )
                idx = next(
                    (i for i, n in enumerate(target_nodes) if n.node_id == anchor.node_id),
                    None,
                )
                if idx is None:
                    nodes = [anchor]
                else:
                    lo = max(0, idx - args.window)
                    hi = min(len(target_nodes), idx + args.window + 1)
                    nodes = target_nodes[lo:hi]
            else:
                nodes = [anchor]
        else:
            nodes = ledger.load_nodes(res)
            if args.target_id:
                nodes = [n for n in nodes if n.target_id == args.target_id]
        if args.json:
            print(json.dumps([n.to_dict() for n in nodes], indent=2))
        elif not nodes:
            print(f"No {res} nodes recorded yet.")
        else:
            for node in nodes:
                ts = f" | {node.source_timestamp}" if node.source_timestamp else ""
                print(f"## {node.node_id}{ts} (turns {node.start_turn}..{node.end_turn})\n")
                if node.user_text:
                    print(f"**User (verbatim):** {node.user_text}\n")
                elif node.user_text_kind:
                    print(f"**[{node.user_text_kind}]**\n")
                print(node.text)
                print()
        return 0

    if args.command == "reset-watermarks":
        result = ledger.reset_watermarks(
            extractive_only=args.extractive_only,
            fallback_only=args.fallback_only,
        )
        print(json.dumps(result, indent=2))
        return 0

    if args.command == "reindex":
        counts = rebuild_search_index(ledger)
        print(json.dumps(counts, indent=2))
        return 0

    if args.command == "search":
        resolved_res = normalize_resolution(args.resolution) if args.resolution else None
        try:
            if args.discover:
                hits = discover_nodes(
                    ledger,
                    args.query,
                    resolution=resolved_res,
                    source_kind=args.source_kind,
                    since=args.since,
                    until=args.until,
                    limit=args.limit,
                    snippet_tokens=args.snippet_tokens,
                )
            else:
                hits = search_nodes(
                    ledger,
                    args.query,
                    resolution=resolved_res,
                    source_kind=args.source_kind,
                    since=args.since,
                    until=args.until,
                    limit=args.limit,
                )
        except sqlite3.OperationalError as exc:
            print(
                f"error: search query rejected by the FTS5 index: {exc}. "
                "Simplify the query to plain terms or a quoted phrase, e.g. "
                f'`search "{args.query}"` or `search --discover <term>`.',
                file=sys.stderr,
            )
            return 1
        if args.discover:
            if args.json:
                print(json.dumps(hits, indent=2))
            elif not hits:
                print("No matching distilled nodes.")
            else:
                for hit in hits:
                    ts = hit["source_timestamp"] or "unknown-time"
                    print(
                        f"### [{hit['resolution']}] {hit['target_id']} "
                        f"({hit['source_kind']} | {ts}) "
                        f"| node={hit['node_id']} | turns {hit['start_turn']}..{hit['end_turn']}"
                    )
                    print(f"**[{hit['match_field']}]** {hit['snippet']}")
                    print()
            return 0
        if args.json:
            print(json.dumps(hits, indent=2))
        elif not hits:
            print("No matching distilled nodes.")
        else:
            for hit in hits:
                ts = hit["source_timestamp"] or "unknown-time"
                print(f"### [{hit['resolution']}] {hit['target_id']} ({hit['source_kind']} | {ts})")
                if hit["user_text"]:
                    print(f"**User:** {hit['user_text'][:200]}")
                print(hit["text"])
                print()
        return 0

    if args.command == "claims":
        resolutions = [r.strip() for r in args.resolution.split(",") if r.strip()]
        statuses = [s.strip() for s in args.status.split(",") if s.strip()] if args.status else None
        claims = extract_claims(
            ledger,
            resolutions=resolutions,
            statuses=statuses,
            since=args.since,
            until=args.until,
            limit=args.limit,
        )
        if args.json:
            print(json.dumps(claims, indent=2))
        elif not claims:
            print("No matching claims.")
        else:
            grouped: dict[str, list[dict[str, str]]] = {}
            for item in claims:
                grouped.setdefault(item["status"], []).append(item)
            for status in CLAIM_STATUSES:
                items = grouped.get(status)
                if not items:
                    continue
                print(f"## {status}")
                for item in items:
                    print(f"- {item['claim']}  [{item['node_id']}]")
                print()
        return 0

    if args.command == "harness-activity":
        records = export_harness_activity(
            ledger,
            since=args.since,
            until=args.until,
            limit=args.limit,
        )
        if args.json:
            print(json.dumps(records, indent=2))
        elif not records:
            print("No matching harness activity.")
        else:
            for rec in records:
                print(
                    f"{rec['last_seen_at']}  {rec['harness']:12s}  "
                    f"{rec['human']:11s}  {rec['session_id']}  ({rec['turns']}t)"
                )
        return 0

    if args.command == "rules":
        if args.rules_command == "list":
            rules = load_rules(args.state_root)
            if args.json:
                print(json.dumps([r.to_dict() for r in rules], indent=2))
            else:
                for r in rules:
                    print(f"{r.id:24s} [{r.kind:16s}] {r.match_type}: {r.pattern}")
            return 0
        if args.rules_command == "add":
            rule = NoiseRule(
                id=args.id,
                kind=args.kind,
                match_type=args.match_type,
                pattern=args.pattern,
                notes=args.notes,
            )
            add_rule(args.state_root, rule)
            print(json.dumps(rule.to_dict(), indent=2))
            return 0
        if args.rules_command == "apply":
            result = apply_rules_to_ledger(ledger)
            print(json.dumps(result, indent=2))
            return 0

    if args.command == "day-boundary":
        if args.day_boundary_command == "show":
            print(json.dumps(ledger.day_boundary_config().to_dict(), indent=2))
            return 0
        if args.day_boundary_command == "set":
            current = ledger.day_boundary_config()
            tz = args.timezone if args.timezone is not None else current.timezone
            rollover = (
                args.rollover_hour if args.rollover_hour is not None else current.rollover_hour
            )
            cfg = DayBoundaryConfig(timezone=tz, rollover_hour=rollover)
            ledger.set_day_boundary_config(cfg)
            print(json.dumps(cfg.to_dict(), indent=2))
            return 0

    return 2
