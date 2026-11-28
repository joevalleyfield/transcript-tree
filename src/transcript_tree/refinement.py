"""Windowed, multi-resolution progressive refinement over the ledger."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol

from transcript_tree.ledger import InventoryLedger
from transcript_tree.models import SessionRecord, SummaryNode, TurnRecord, stable_hash


class Summarizer(Protocol):
    """Backend interface for distilling turns, sessions, and groups."""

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

    def summarize_group(
        self,
        group_key: str,
        session_nodes: list[SummaryNode],
        prior_group_node: SummaryNode | None,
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

    def summarize_group(
        self,
        group_key: str,
        session_nodes: list[SummaryNode],
        prior_group_node: SummaryNode | None,
    ) -> str:
        lines = [f"Group {group_key} ({len(session_nodes)} session(s)):"]
        for node in session_nodes:
            first_line = node.text.splitlines()[0] if node.text else ""
            lines.append(f"* {node.target_id} (turns 0..{node.end_turn}): {first_line}")
        return "\n".join(lines)


class ProgressiveRefiner:
    """Drives bounded turn -> session -> group refinement with watermarks."""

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
            if entry.summarized_turn_count >= entry.session.turn_count:
                continue
            turns = self.ledger.load_turns(sid)
            session_turn_nodes = existing_by_session.setdefault(sid, [])
            for turn in turns[entry.summarized_turn_count :]:
                if limit is not None and processed >= limit:
                    return processed
                context = session_turn_nodes[-self.window_context :] if self.window_context else []
                text = self.summarizer.summarize_turn(entry.session, turn, context)
                node = SummaryNode(
                    node_id=f"turn:{sid}:{turn.turn_index}",
                    resolution="turn",
                    target_id=sid,
                    start_turn=turn.turn_index,
                    end_turn=turn.turn_index,
                    text=text,
                    source_hashes=(turn.content_hash,),
                    created_at=_now_iso(),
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
            if entry.session_summary_turn_count >= entry.summarized_turn_count:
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
                )
                self.ledger.save_node(node)
                session_nodes[sid] = node
                entry.session_summary_turn_count = end_turn + 1
                self.ledger.update_entry(entry)
                processed += 1
        return processed

    def step_groups(self, limit: int | None = None) -> int:
        processed = 0
        pending_groups = self.ledger.pending_work()["pending_groups"]
        entries = self.ledger.entries()
        session_nodes = {n.target_id: n for n in self.ledger.load_nodes("session")}
        prior_groups = {n.target_id: n for n in self.ledger.load_nodes("group")}

        by_group: dict[str, list[SummaryNode]] = {}
        for entry in entries.values():
            node = session_nodes.get(entry.session.session_id)
            if node is not None:
                by_group.setdefault(entry.session.group_key, []).append(node)

        for group_key in pending_groups:
            if limit is not None and processed >= limit:
                return processed
            nodes = sorted(by_group.get(group_key, []), key=lambda n: n.target_id)
            if not nodes:
                continue
            text = self.summarizer.summarize_group(group_key, nodes, prior_groups.get(group_key))
            digest = stable_hash([n.source_hashes for n in nodes] + [n.end_turn for n in nodes])
            group_node = SummaryNode(
                node_id=f"group:{group_key}",
                resolution="group",
                target_id=group_key,
                start_turn=0,
                end_turn=sum(n.end_turn + 1 for n in nodes) - 1,
                text=text,
                source_hashes=(digest,),
                created_at=_now_iso(),
            )
            self.ledger.save_node(group_node)
            self.ledger.set_group_watermark(group_key, digest)
            processed += 1
        return processed


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
