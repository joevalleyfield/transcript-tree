"""Windowed, multi-resolution progressive refinement over the ledger."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Protocol

from transcript_tree.ledger import InventoryLedger
from transcript_tree.models import (
    Resolution,
    SessionRecord,
    SummaryNode,
    TurnRecord,
    normalize_resolution,
    period_key,
    stable_hash,
)
from transcript_tree.rules import classify_and_extract_tim_text, load_rules


class Summarizer(Protocol):
    """Backend interface for distilling turns, sessions, and days."""

    def summarize_turn(
        self,
        session: SessionRecord,
        turn: TurnRecord,
        context_turns: list[SummaryNode],
    ) -> str: ...

    def summarize_session(
        self,
        session: SessionRecord,
        turn_nodes: list[SummaryNode],
        prior_session_node: SummaryNode | None,
    ) -> str: ...

    def summarize_day(
        self,
        day_key: str,
        session_nodes: list[SummaryNode],
        prior_day_node: SummaryNode | None,
    ) -> str: ...


class ExtractiveSummarizer:
    """Deterministic zero-network summarizer for dry runs and tests."""

    def summarize_turn(
        self,
        session: SessionRecord,
        turn: TurnRecord,
        context_turns: list[SummaryNode],
    ) -> str:
        prompt_head = " ".join(turn.user_text.split())[:140]
        tools = f" [tools: {', '.join(turn.tool_names[:4])}]" if turn.tool_names else ""
        return f"T{turn.turn_index}: {prompt_head}{tools}"

    def summarize_session(
        self,
        session: SessionRecord,
        turn_nodes: list[SummaryNode],
        prior_session_node: SummaryNode | None,
    ) -> str:
        prior = f"{prior_session_node.text}\n" if prior_session_node else ""
        bullets = "\n".join(f"- {n.text}" for n in turn_nodes)
        return f"{prior}{bullets}".strip()

    def summarize_day(
        self,
        day_key: str,
        session_nodes: list[SummaryNode],
        prior_day_node: SummaryNode | None,
    ) -> str:
        lines = [f"Day {day_key} ({len(session_nodes)} session(s)):"]
        for node in session_nodes:
            first_line = node.text.splitlines()[0] if node.text else ""
            lines.append(f"* {node.target_id} (turns 0..{node.end_turn}): {first_line}")
        return "\n".join(lines)

    # Backward-compatible alias.
    summarize_group = summarize_day


class ProgressiveRefiner:
    """Drives bounded turn -> session -> day refinement with watermarks."""

    def __init__(
        self,
        ledger: InventoryLedger,
        summarizer: Summarizer | None = None,
        *,
        window_context: int = 1,
        session_batch_size: int = 8,
    ) -> None:
        self.ledger = ledger
        self.summarizer = summarizer or ExtractiveSummarizer()
        self.window_context = window_context
        self.session_batch_size = session_batch_size

    def step_turns(self, limit: int | None = None) -> int:
        processed = 0
        entries = self.ledger.entries()
        existing_by_session: dict[str, list[SummaryNode]] = {}
        for node in self.ledger.load_nodes("turn"):
            existing_by_session.setdefault(node.target_id, []).append(node)

        for sid in sorted(entries):
            entry = entries[sid]
            if (
                entry.session.session_kind != "work"
                or entry.summarized_turn_count >= entry.session.turn_count
            ):
                continue
            turns = self.ledger.load_turns(sid)
            session_turn_nodes = existing_by_session.setdefault(sid, [])
            for turn in turns[entry.summarized_turn_count :]:
                if limit is not None and processed >= limit:
                    return processed
                context = session_turn_nodes[-self.window_context :] if self.window_context else []
                text = self.summarizer.summarize_turn(entry.session, turn, context)
                kind, clean_user = classify_and_extract_tim_text(
                    turn.user_text, load_rules(self.ledger.state_root)
                )
                node = SummaryNode(
                    node_id=f"turn:{sid}:{turn.turn_index}",
                    resolution="turn",
                    target_id=sid,
                    start_turn=turn.turn_index,
                    end_turn=turn.turn_index,
                    text=text,
                    source_hashes=(turn.content_hash,),
                    created_at=_now_iso(),
                    source_timestamp=turn.created_at or entry.session.updated_at,
                    user_text=clean_user,
                    user_text_kind=kind,
                )
                self.ledger.save_node(node)
                session_turn_nodes.append(node)
                entry.summarized_turn_count = turn.turn_index + 1
                self.ledger.update_entry(entry)
                processed += 1
        return processed

    def step_sessions(self, limit: int | None = None) -> int:
        processed = 0
        entries = self.ledger.entries()
        turn_nodes_by_session: dict[str, list[SummaryNode]] = {}
        for node in self.ledger.load_nodes("turn"):
            turn_nodes_by_session.setdefault(node.target_id, []).append(node)
        session_nodes = {n.target_id: n for n in self.ledger.load_nodes("session")}

        for sid in sorted(entries):
            entry = entries[sid]
            if (
                entry.session.session_kind != "work"
                or entry.session_summary_turn_count >= entry.summarized_turn_count
            ):
                continue
            if limit is not None and processed >= limit:
                return processed
            all_turns = turn_nodes_by_session.get(sid, [])
            pending = [
                n
                for n in all_turns
                if entry.session_summary_turn_count <= n.start_turn < entry.summarized_turn_count
            ]
            while pending:
                if limit is not None and processed >= limit:
                    return processed
                batch = pending[: self.session_batch_size]
                pending = pending[self.session_batch_size :]
                prior = session_nodes.get(sid)
                text = self.summarizer.summarize_session(entry.session, batch, prior)
                end_turn = batch[-1].end_turn
                node = SummaryNode(
                    node_id=f"session:{sid}",
                    resolution="session",
                    target_id=sid,
                    start_turn=0,
                    end_turn=end_turn,
                    text=text,
                    source_hashes=tuple(h for n in batch for h in n.source_hashes),
                    created_at=_now_iso(),
                    source_timestamp=entry.session.updated_at,
                )
                self.ledger.save_node(node)
                session_nodes[sid] = node
                entry.session_summary_turn_count = end_turn + 1
                self.ledger.update_entry(entry)
                processed += 1
        return processed

    def step_days(self, limit: int | None = None) -> int:
        """Distill pending day-level summaries.  Alias: step_groups."""
        processed = 0
        pending_days = self.ledger.pending_work()["pending_days"]
        entries = self.ledger.entries()
        session_nodes = {n.target_id: n for n in self.ledger.load_nodes("session")}
        prior_days = {n.target_id: n for n in self.ledger.load_nodes("day")}

        day_cfg = self.ledger.day_boundary_config()
        by_day: dict[str, list[SummaryNode]] = {}
        for entry in entries.values():
            if entry.session.session_kind != "work":
                continue
            node = session_nodes.get(entry.session.session_id)
            if node is not None:
                by_day.setdefault(self.ledger.session_day_key(entry.session, day_cfg), []).append(
                    node
                )

        for day_key in pending_days:
            if limit is not None and processed >= limit:
                return processed
            nodes = sorted(by_day.get(day_key, []), key=lambda n: n.target_id)
            if not nodes:
                continue
            text = self.summarizer.summarize_day(day_key, nodes, prior_days.get(day_key))
            digest = stable_hash([n.source_hashes for n in nodes] + [n.end_turn for n in nodes])
            day_node = SummaryNode(
                node_id=f"day:{day_key}",
                resolution="day",
                target_id=day_key,
                start_turn=0,
                end_turn=sum(n.end_turn + 1 for n in nodes) - 1,
                text=text,
                source_hashes=(digest,),
                created_at=_now_iso(),
                source_timestamp=day_key,
            )
            self.ledger.save_node(day_node)
            self.ledger.set_day_watermark(day_key, digest)
            processed += 1
        return processed

    # Backward-compatible alias.
    step_groups = step_days


def next_windows(
    ledger: InventoryLedger,
    *,
    stage: str = "auto",
    context_size: int = 1,
    batch_size: int = 8,
    max_chars: int = 4000,
    limit: int = 1,
) -> list[dict[str, Any]]:
    """Return up to `limit` context-bounded work windows."""
    if limit <= 0:
        return []
    pending = ledger.pending_work()
    entries = ledger.entries()

    if stage in ("auto", "turn") and pending["pending_turns"]:
        windows: list[dict[str, Any]] = []
        day_cfg = ledger.day_boundary_config()
        session_nodes_cache: list[SummaryNode] | None = None
        day_nodes_cache: dict[str, SummaryNode] | None = None
        for item in pending["pending_turns"]:
            sid = item["session_id"]
            entry = entries.get(sid)
            group_key = ledger.session_day_key(entry.session, day_cfg) if entry is not None else ""
            source_kind = entry.session.source_kind if entry is not None else ""
            turns = ledger.load_turns(sid)
            turn_idx = item["from_turn"]
            ctx: list[str] = []
            if context_size and turn_idx > 0:
                for prev_idx in range(max(0, turn_idx - context_size), turn_idx):
                    prev_node = ledger.load_node("turn", f"turn:{sid}:{prev_idx}")
                    if prev_node is not None:
                        ctx.append(prev_node.text)
            elif context_size and turn_idx == 0 and group_key:
                if session_nodes_cache is None:
                    session_nodes_cache = ledger.load_nodes("session")
                neighbor_sessions = [
                    n
                    for n in session_nodes_cache
                    if n.target_id != sid
                    and n.target_id in entries
                    and ledger.session_day_key(entries[n.target_id].session, day_cfg) == group_key
                ]
                if neighbor_sessions:
                    neighbor_sessions.sort(
                        key=lambda n: (n.source_timestamp or n.created_at, n.target_id)
                    )
                    ctx.extend(
                        f"[prior session {n.target_id}] {n.text}"
                        for n in neighbor_sessions[-context_size:]
                    )
                else:
                    if day_nodes_cache is None:
                        day_nodes_cache = {n.target_id: n for n in ledger.load_nodes("day")}
                    if group_key in day_nodes_cache:
                        ctx.append(f"[day {group_key}] {day_nodes_cache[group_key].text}")
            turn = turns[turn_idx]
            windows.append(
                {
                    "status": "ok",
                    "resolution": "turn",
                    "target_id": sid,
                    "group_key": group_key,
                    "source_kind": source_kind,
                    "start_turn": turn_idx,
                    "end_turn": turn_idx,
                    "source_hashes": [turn.content_hash],
                    "context": ctx,
                    "payload": {
                        "user_text": turn.user_text[:max_chars],
                        "assistant_text": turn.assistant_text[:max_chars],
                        "tool_names": list(turn.tool_names),
                    },
                }
            )
            if len(windows) >= limit:
                return windows
        return windows

    single = _next_non_turn_window(
        ledger,
        pending=pending,
        entries=entries,
        stage=stage,
        batch_size=batch_size,
        max_chars=max_chars,
    )
    return [single] if single["status"] != "idle" else []


def next_window(
    ledger: InventoryLedger,
    *,
    stage: str = "auto",
    context_size: int = 1,
    batch_size: int = 8,
    max_chars: int = 4000,
) -> dict[str, Any]:
    """Return one context-bounded work window for a skill-driven summarizer."""
    windows = next_windows(
        ledger,
        stage=stage,
        context_size=context_size,
        batch_size=batch_size,
        max_chars=max_chars,
        limit=1,
    )
    return windows[0] if windows else {"status": "idle"}


def _next_non_turn_window(
    ledger: InventoryLedger,
    *,
    pending: dict[str, Any],
    entries: dict[str, Any],
    stage: str,
    batch_size: int,
    max_chars: int,
) -> dict[str, Any]:

    if stage in ("auto", "session") and pending["pending_sessions"]:
        sid = pending["pending_sessions"][0]
        entry = entries[sid]
        turn_nodes = [
            n
            for n in ledger.load_nodes("turn")
            if n.target_id == sid
            and entry.session_summary_turn_count <= n.start_turn < entry.summarized_turn_count
        ][:batch_size]
        prior = next((n for n in ledger.load_nodes("session") if n.target_id == sid), None)
        return {
            "status": "ok",
            "resolution": "session",
            "target_id": sid,
            "start_turn": 0,
            "end_turn": turn_nodes[-1].end_turn,
            "source_hashes": [h for n in turn_nodes for h in n.source_hashes],
            "context": [prior.text[:max_chars]] if prior else [],
            "payload": [{"turn": n.start_turn, "summary": n.text} for n in turn_nodes],
        }

    if stage in ("auto", "group", "day") and pending["pending_days"]:
        day_cfg = ledger.day_boundary_config()
        day_key = pending["pending_days"][0]
        session_nodes = [
            n
            for n in ledger.load_nodes("session")
            if n.target_id in entries
            and entries[n.target_id].session.session_kind == "work"
            and ledger.session_day_key(entries[n.target_id].session, day_cfg) == day_key
        ]
        digest = stable_hash(
            [n.source_hashes for n in session_nodes] + [n.end_turn for n in session_nodes]
        )
        prior = next((n for n in ledger.load_nodes("day") if n.target_id == day_key), None)
        return {
            "status": "ok",
            "resolution": "day",
            "target_id": day_key,
            "start_turn": 0,
            "end_turn": sum(n.end_turn + 1 for n in session_nodes) - 1,
            "source_hashes": [digest],
            "context": [prior.text[:max_chars]] if prior else [],
            "payload": [
                {"session_id": n.target_id, "end_turn": n.end_turn, "summary": n.text[:max_chars]}
                for n in session_nodes
            ],
        }

    if stage in ("weekly", "monthly"):
        day_nodes = ledger.load_nodes("day")
        buckets: dict[str, list[SummaryNode]] = {}
        for node in day_nodes:
            key = period_key(node.target_id, stage)
            if key:
                buckets.setdefault(key, []).append(node)
        watermarks = ledger.period_watermarks(stage)
        prior_nodes = {n.target_id: n for n in ledger.load_nodes(stage)}
        for p_key in sorted(buckets):
            days = sorted(buckets[p_key], key=lambda n: n.target_id)
            digest = stable_hash([(d.target_id, d.source_hashes) for d in days])
            if watermarks.get(p_key) == digest:
                continue
            prior = prior_nodes.get(p_key)
            return {
                "status": "ok",
                "resolution": stage,
                "target_id": p_key,
                "start_turn": 0,
                "end_turn": len(days) - 1,
                "source_hashes": [digest],
                "context": [prior.text[:max_chars]] if prior else [],
                "payload": [{"day": d.target_id, "summary": d.text[:max_chars]} for d in days],
            }

    return {"status": "idle"}


def record_node(
    ledger: InventoryLedger,
    *,
    resolution: Resolution,
    target_id: str,
    start_turn: int,
    end_turn: int,
    text: str,
    source_hashes: tuple[str, ...],
) -> SummaryNode:
    """Persist a distilled SummaryNode and advance the corresponding watermark."""
    resolution = normalize_resolution(resolution)
    node_id = (
        f"{resolution}:{target_id}:{start_turn}"
        if resolution == "turn"
        else f"{resolution}:{target_id}"
    )
    entries = ledger.entries()
    source_timestamp = ""
    user_text = ""
    user_text_kind = ""

    if resolution == "turn" and target_id in entries:
        turns = ledger.load_turns(target_id)
        if 0 <= start_turn < len(turns):
            turn = turns[start_turn]
            source_timestamp = turn.created_at or entries[target_id].session.updated_at
            user_text_kind, user_text = classify_and_extract_tim_text(
                turn.user_text, load_rules(ledger.state_root)
            )
    elif resolution == "session" and target_id in entries:
        source_timestamp = entries[target_id].session.updated_at
    elif resolution in ("day", "group"):
        day_cfg = ledger.day_boundary_config()
        day_sessions = [
            e.session.updated_at
            for e in entries.values()
            if ledger.session_day_key(e.session, day_cfg) == target_id and e.session.updated_at
        ]
        source_timestamp = max(day_sessions) if day_sessions else target_id
    elif resolution in ("weekly", "monthly"):
        source_timestamp = target_id

    node = SummaryNode(
        node_id=node_id,
        resolution=resolution,
        target_id=target_id,
        start_turn=start_turn,
        end_turn=end_turn,
        text=text.strip(),
        source_hashes=source_hashes,
        created_at=_now_iso(),
        source_timestamp=source_timestamp,
        user_text=user_text,
        user_text_kind=user_text_kind,
    )
    ledger.save_node(node)

    if resolution == "turn":
        entry = ledger.entries()[target_id]
        entry.summarized_turn_count = max(entry.summarized_turn_count, end_turn + 1)
        ledger.update_entry(entry)
    elif resolution == "session":
        entry = ledger.entries()[target_id]
        entry.session_summary_turn_count = max(entry.session_summary_turn_count, end_turn + 1)
        ledger.update_entry(entry)
    elif resolution in ("day", "group"):
        digest = source_hashes[0] if source_hashes else stable_hash(text)
        ledger.set_day_watermark(target_id, digest)
    elif resolution in ("weekly", "monthly"):
        digest = source_hashes[0] if source_hashes else stable_hash(text)
        ledger.set_period_watermark(resolution, target_id, digest)

    return node


def apply_rules_to_ledger(ledger: InventoryLedger) -> dict[str, Any]:
    """Retroactively classify existing turn SummaryNodes using noise_rules.json."""
    rules = load_rules(ledger.state_root)
    counts: dict[str, int] = {}
    updated = 0
    turns_cache: dict[str, list[TurnRecord]] = {}
    for node in ledger.load_nodes("turn"):
        if node.target_id not in turns_cache:
            turns_cache[node.target_id] = ledger.load_turns(node.target_id)
        turns = turns_cache[node.target_id]
        raw_user = (
            turns[node.start_turn].user_text
            if 0 <= node.start_turn < len(turns)
            else node.user_text
        )
        kind, clean_user = classify_and_extract_tim_text(raw_user, rules)
        counts[kind] = counts.get(kind, 0) + 1
        if node.user_text_kind != kind or node.user_text != clean_user:
            ledger.save_node(
                SummaryNode(
                    node_id=node.node_id,
                    resolution=node.resolution,
                    target_id=node.target_id,
                    start_turn=node.start_turn,
                    end_turn=node.end_turn,
                    text=node.text,
                    source_hashes=node.source_hashes,
                    created_at=node.created_at,
                    source_timestamp=node.source_timestamp,
                    user_text=clean_user,
                    user_text_kind=kind,
                )
            )
            updated += 1
    return {"updated_nodes": updated, "counts": counts}


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
