"""Machine-local incremental inventory and watermark ledger."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import IO, Any, ClassVar

try:
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - Windows
    _fcntl = None

try:
    import msvcrt as _msvcrt
except ImportError:  # pragma: no cover - POSIX
    _msvcrt = None

from transcript_tree.models import (
    DayBoundaryConfig,
    SessionRecord,
    SummaryNode,
    TurnRecord,
    day_key_for_timestamp,
    period_key,
    stable_hash,
)


@dataclass
class WatermarkEntry:
    """Tracks what has been observed and distilled for one session."""

    session: SessionRecord
    summarized_turn_count: int = 0
    session_summary_turn_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "session": self.session.to_dict(),
            "summarized_turn_count": self.summarized_turn_count,
            "session_summary_turn_count": self.session_summary_turn_count,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WatermarkEntry:
        return cls(
            session=SessionRecord.from_dict(data["session"]),
            summarized_turn_count=int(data.get("summarized_turn_count", 0)),
            session_summary_turn_count=int(data.get("session_summary_turn_count", 0)),
        )


@dataclass(frozen=True)
class ScanDiff:
    """Summary of what changed in a scan relative to prior watermarks."""

    new_sessions: list[str]
    updated_sessions: list[str]
    unchanged_sessions: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _acquire_fd_lock(fd: int, *, blocking: bool) -> None:
    if _fcntl is not None:
        flags = _fcntl.LOCK_EX if blocking else (_fcntl.LOCK_EX | _fcntl.LOCK_NB)
        _fcntl.flock(fd, flags)
        return
    if _msvcrt is not None:
        mode = _msvcrt.LK_LOCK if blocking else _msvcrt.LK_NBLCK
        _msvcrt.locking(fd, mode, 1)
        return
    raise RuntimeError("No supported file locking backend available on this platform")


def _release_fd_lock(fd: int, lock_file: IO[str]) -> None:
    if _fcntl is not None:
        _fcntl.flock(fd, _fcntl.LOCK_UN)
        return
    assert _msvcrt is not None
    lock_file.seek(0)
    _msvcrt.locking(fd, _msvcrt.LK_UNLCK, 1)


@contextmanager
def file_lock(
    lock_path: Path,
    *,
    blocking: bool = True,
    record_pid: bool = False,
) -> Iterator[None]:
    """Acquire an exclusive advisory lock on ``lock_path`` across POSIX and Windows."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        fd = lock_file.fileno()
        _acquire_fd_lock(fd, blocking=blocking)
        try:
            if record_pid:
                lock_file.seek(0)
                lock_file.truncate()
                lock_file.write(f"{os.getpid()}\n")
                lock_file.flush()
            yield
        finally:
            _release_fd_lock(fd, lock_file)


class InventoryLedger:
    """Persists seen sessions, turn caches, watermarks, and distilled nodes."""

    def __init__(self, state_root: Path) -> None:
        self.state_root = state_root
        self.inventory_path = state_root / "inventory.json"
        self.lock_path = state_root / ".inventory.lock"
        self.turns_dir = state_root / "turns"
        self.nodes_dir = state_root / "nodes"

    @contextmanager
    def _locked(self) -> Iterator[None]:
        with file_lock(self.lock_path, blocking=True):
            yield

    def init(self) -> None:
        self.state_root.mkdir(parents=True, exist_ok=True)
        self.turns_dir.mkdir(exist_ok=True)
        for res in ("turn", "session", "day", "weekly", "monthly"):
            (self.nodes_dir / res).mkdir(parents=True, exist_ok=True)
        with self._locked():
            if not self.inventory_path.exists():
                self._write_inventory({"entries": {}, "day_watermarks": {}})

    def _read_inventory(self) -> dict[str, Any]:
        if not self.inventory_path.exists():
            raise FileNotFoundError(
                f"Inventory ledger not initialized at {self.state_root}. Run `init` first."
            )
        return json.loads(self.inventory_path.read_text(encoding="utf-8"))

    def _write_inventory(self, data: dict[str, Any]) -> None:
        tmp_path = self.state_root / f".inventory.{os.getpid()}.tmp"
        tmp_path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp_path, self.inventory_path)

    def entries(self) -> dict[str, WatermarkEntry]:
        raw = self._read_inventory()
        return {k: WatermarkEntry.from_dict(v) for k, v in raw.get("entries", {}).items()}

    def day_watermarks(self) -> dict[str, str]:
        """Return day-level watermarks, merging legacy ``group_watermarks``."""
        raw = self._read_inventory()
        merged: dict[str, str] = dict(raw.get("group_watermarks", {}))
        merged.update(raw.get("day_watermarks", {}))
        return merged

    # Keep old name as a compatibility shim.
    group_watermarks = day_watermarks

    def set_day_watermark(self, day_key: str, digest: str) -> None:
        with self._locked():
            raw = self._read_inventory()
            raw.setdefault("day_watermarks", {})[day_key] = digest
            self._write_inventory(raw)

    # Keep old name as a compatibility shim.
    set_group_watermark = set_day_watermark

    def day_boundary_config(self) -> DayBoundaryConfig:
        """Return configured day-boundary settings from inventory.json."""
        raw = self._read_inventory()
        data = raw.get("day_boundary")
        if isinstance(data, dict):
            return DayBoundaryConfig.from_dict(data)
        return DayBoundaryConfig()

    def set_day_boundary_config(self, config: DayBoundaryConfig) -> None:
        """Persist day-boundary settings without invalidating turn or session nodes."""
        with self._locked():
            raw = self._read_inventory()
            raw["day_boundary"] = config.to_dict()
            self._write_inventory(raw)

    def session_day_key(
        self,
        session: SessionRecord,
        config: DayBoundaryConfig | None = None,
    ) -> str:
        """Compute a session's YYYY-MM-DD day key using configured day boundaries."""
        if not session.updated_at:
            return session.group_key or "unknown-date"
        cfg = config if config is not None else self.day_boundary_config()
        return day_key_for_timestamp(session.updated_at, config=cfg)

    def period_watermarks(self, period: str) -> dict[str, str]:
        return dict(self._read_inventory().get(f"{period}_watermarks", {}))

    def set_period_watermark(self, period: str, key: str, digest: str) -> None:
        with self._locked():
            raw = self._read_inventory()
            raw.setdefault(f"{period}_watermarks", {})[key] = digest
            self._write_inventory(raw)

    def update_entry(self, entry: WatermarkEntry) -> None:
        with self._locked():
            raw = self._read_inventory()
            raw.setdefault("entries", {})[entry.session.session_id] = entry.to_dict()
            self._write_inventory(raw)

    def record_scan(
        self,
        sessions: list[SessionRecord],
        turns_by_session: dict[str, list[TurnRecord]],
    ) -> ScanDiff:
        with self._locked():
            return self._record_scan_unlocked(sessions, turns_by_session)

    def _record_scan_unlocked(
        self,
        sessions: list[SessionRecord],
        turns_by_session: dict[str, list[TurnRecord]],
    ) -> ScanDiff:
        raw = self._read_inventory()
        entries_raw = raw.setdefault("entries", {})
        new_sessions: list[str] = []
        updated_sessions: list[str] = []
        unchanged_sessions: list[str] = []

        for session in sessions:
            sid = session.session_id
            turns = turns_by_session.get(sid, [])
            if sid not in entries_raw:
                new_sessions.append(sid)
                entry = WatermarkEntry(session=session)
            else:
                entry = WatermarkEntry.from_dict(entries_raw[sid])
                if entry.session.content_hash != session.content_hash:
                    updated_sessions.append(sid)
                    # If earlier turns were rewritten, reset watermarks conservatively.
                    if session.turn_count < entry.summarized_turn_count:
                        entry.summarized_turn_count = 0
                        entry.session_summary_turn_count = 0
                    entry.session = session
                else:
                    unchanged_sessions.append(sid)
                    if entry.session.session_kind != session.session_kind:
                        entry.session = session
            if session.session_kind == "distillation":
                entry.summarized_turn_count = session.turn_count
                entry.session_summary_turn_count = session.turn_count
                first_line = turns[0].user_text.splitlines()[0][:140] if turns else ""
                self.save_node(
                    SummaryNode(
                        node_id=f"meta:{sid}",
                        resolution="session",
                        target_id=sid,
                        start_turn=0,
                        end_turn=max(0, session.turn_count - 1),
                        text=f"Meta distillation run (not recursively summarized): {first_line}",
                        source_hashes=(session.content_hash,),
                        created_at=session.updated_at,
                    )
                )
            elif session.session_kind == "auto_approval":
                entry.summarized_turn_count = session.turn_count
                entry.session_summary_turn_count = session.turn_count
            entries_raw[sid] = entry.to_dict()
            self._save_turns(sid, turns)

        self._write_inventory(raw)
        return ScanDiff(
            new_sessions=new_sessions,
            updated_sessions=updated_sessions,
            unchanged_sessions=unchanged_sessions,
        )

    def _session_file(self, session_id: str) -> str:
        return f"{stable_hash(session_id)}.json"

    def _save_turns(self, session_id: str, turns: list[TurnRecord]) -> None:
        path = self.turns_dir / self._session_file(session_id)
        path.write_text(json.dumps([t.to_dict() for t in turns], indent=2) + "\n", encoding="utf-8")

    def load_turns(self, session_id: str) -> list[TurnRecord]:
        path = self.turns_dir / self._session_file(session_id)
        if not path.exists():
            return []
        return [TurnRecord.from_dict(item) for item in json.loads(path.read_text("utf-8"))]

    #: Maps canonical resolution to legacy directory names for fallback reads.
    _LEGACY_NODE_DIRS: ClassVar[dict[str, str]] = {"day": "group"}

    def save_node(self, node: SummaryNode) -> None:
        target_dir = self.nodes_dir / node.resolution
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / f"{stable_hash(node.node_id)}.json"
        path.write_text(json.dumps(node.to_dict(), indent=2) + "\n", encoding="utf-8")

    def load_node(self, resolution: str, node_id: str) -> SummaryNode | None:
        canonical = "day" if resolution == "group" else resolution
        legacy_dir = self._LEGACY_NODE_DIRS.get(canonical, "")
        candidates: list[tuple[str, str]] = [(canonical, node_id)]
        if canonical == "day" and node_id.startswith("group:"):
            candidates[0] = ("day", f"day:{node_id[len('group:') :]}")
        if legacy_dir:
            legacy_id = (
                f"group:{node_id[len('day:') :]}"
                if canonical == "day" and node_id.startswith("day:")
                else node_id
            )
            candidates.append((legacy_dir, legacy_id))
        for res, cand_id in candidates:
            path = self.nodes_dir / res / f"{stable_hash(cand_id)}.json"
            if path.exists():
                return SummaryNode.from_dict(json.loads(path.read_text("utf-8")))
        return None

    def load_nodes(self, resolution: str) -> list[SummaryNode]:
        canonical = "day" if resolution == "group" else resolution
        dedup_by_target = canonical == "day"
        seen_keys: set[str] = set()
        nodes: list[SummaryNode] = []
        for res in (canonical, self._LEGACY_NODE_DIRS.get(canonical, "")):
            if not res:
                continue
            target_dir = self.nodes_dir / res
            if not target_dir.exists():
                continue
            for p in sorted(target_dir.glob("*.json")):
                node = SummaryNode.from_dict(json.loads(p.read_text("utf-8")))
                dedup_key = node.target_id if dedup_by_target else node.node_id
                if dedup_key not in seen_keys:
                    seen_keys.add(dedup_key)
                    nodes.append(node)
        return sorted(nodes, key=lambda n: (n.target_id, n.start_turn, n.node_id))

    def pending_work(self) -> dict[str, Any]:
        entries = self.entries()
        day_cfg = self.day_boundary_config()
        pending_turns: list[dict[str, Any]] = []
        pending_sessions: list[str] = []
        sessions_by_day: dict[str, list[WatermarkEntry]] = {}

        for sid in sorted(entries):
            entry = entries[sid]
            if entry.session.session_kind != "work":
                continue
            day_key = self.session_day_key(entry.session, day_cfg)
            sessions_by_day.setdefault(day_key, []).append(entry)
            if entry.summarized_turn_count < entry.session.turn_count:
                pending_turns.append(
                    {
                        "session_id": sid,
                        "from_turn": entry.summarized_turn_count,
                        "to_turn": entry.session.turn_count - 1,
                    }
                )
            elif entry.session_summary_turn_count < entry.summarized_turn_count:
                pending_sessions.append(sid)

        session_nodes = {n.target_id: n for n in self.load_nodes("session")}
        day_wmarks = self.day_watermarks()
        pending_days: list[str] = []
        for day_key in sorted(sessions_by_day):
            day_nodes = [
                session_nodes[e.session.session_id]
                for e in sessions_by_day[day_key]
                if e.session.session_id in session_nodes
            ]
            if not day_nodes:
                continue
            digest = stable_hash(
                [n.source_hashes for n in day_nodes] + [n.end_turn for n in day_nodes]
            )
            if day_wmarks.get(day_key) != digest:
                pending_days.append(day_key)

        work_entries = [e for e in entries.values() if e.session.session_kind == "work"]
        done_turns = sum(min(e.summarized_turn_count, e.session.turn_count) for e in work_entries)
        total_turns = sum(e.session.turn_count for e in work_entries)
        turn_complete_sessions = sum(
            1 for e in work_entries if e.summarized_turn_count >= e.session.turn_count
        )
        done_sessions = sum(
            1 for e in work_entries if e.session_summary_turn_count >= e.session.turn_count
        )
        skipped: dict[str, int] = {}
        for e in entries.values():
            if e.session.session_kind != "work":
                skipped[e.session.session_kind] = skipped.get(e.session.session_kind, 0) + 1

        day_nodes = self.load_nodes("day")
        weekly_counts = self._pending_period_counts(day_nodes, "weekly")
        monthly_counts = self._pending_period_counts(day_nodes, "monthly")

        return {
            "pending_turns": pending_turns,
            "pending_sessions": pending_sessions,
            "pending_days": pending_days,
            # Legacy key kept for backward compatibility.
            "pending_groups": pending_days,
            "summary": {
                "done_turns": done_turns,
                "total_turns": total_turns,
                "pending_turn_count": max(0, total_turns - done_turns),
                "turn_complete_sessions": turn_complete_sessions,
                "done_sessions": done_sessions,
                "total_work_sessions": len(work_entries),
                "total_days": len(sessions_by_day),
                "pending_day_count": len(pending_days),
                # Legacy keys kept for backward compatibility.
                "total_groups": len(sessions_by_day),
                "pending_group_count": len(pending_days),
                "total_weekly": weekly_counts[0],
                "pending_weekly_count": weekly_counts[1],
                "total_monthly": monthly_counts[0],
                "pending_monthly_count": monthly_counts[1],
                "skipped": skipped,
            },
        }

    def _pending_period_counts(self, day_nodes: list[SummaryNode], period: str) -> tuple[int, int]:
        buckets: dict[str, list[SummaryNode]] = {}
        for node in day_nodes:
            key = period_key(node.target_id, period)
            if key:
                buckets.setdefault(key, []).append(node)
        watermarks = self.period_watermarks(period)
        pending = 0
        for key, days in buckets.items():
            ordered = sorted(days, key=lambda n: n.target_id)
            digest = stable_hash([(d.target_id, d.source_hashes) for d in ordered])
            if watermarks.get(key) != digest:
                pending += 1
        return len(buckets), pending

    def reset_watermarks(
        self, *, extractive_only: bool = True, fallback_only: bool = False
    ) -> dict[str, int]:
        """Reset watermarks so sessions can be re-distilled."""
        with self._locked():
            return self._reset_watermarks_unlocked(
                extractive_only=extractive_only,
                fallback_only=fallback_only,
            )

    def _reset_watermarks_unlocked(
        self, *, extractive_only: bool = True, fallback_only: bool = False
    ) -> dict[str, int]:
        raw = self._read_inventory()
        entries_raw = raw.get("entries", {})
        reset_sessions = 0
        removed_nodes = 0

        selective = extractive_only or fallback_only
        selective_turn_ids: dict[str, set[int]] = {}
        if selective:
            for node in self.load_nodes("turn"):
                is_extractive = extractive_only and node.text.startswith(f"T{node.start_turn}: ")
                is_fallback = fallback_only and node.text.startswith("[fallback] ")
                if is_extractive or is_fallback:
                    selective_turn_ids.setdefault(node.target_id, set()).add(node.start_turn)

        for sid, entry_dict in entries_raw.items():
            entry = WatermarkEntry.from_dict(entry_dict)
            if entry.session.session_kind != "work":
                continue
            if not selective:
                entry.summarized_turn_count = 0
                entry.session_summary_turn_count = 0
                entries_raw[sid] = entry.to_dict()
                reset_sessions += 1
            else:
                sel_turns = selective_turn_ids.get(sid, set())
                if sel_turns:
                    first_sel = min(sel_turns)
                    entry.summarized_turn_count = min(entry.summarized_turn_count, first_sel)
                    entry.session_summary_turn_count = min(
                        entry.session_summary_turn_count, first_sel
                    )
                    entries_raw[sid] = entry.to_dict()
                    reset_sessions += 1

        raw["day_watermarks"] = {}
        raw.pop("group_watermarks", None)
        self._write_inventory(raw)

        for res in ("turn", "session", "day", "group"):
            target_dir = self.nodes_dir / res
            if not target_dir.exists():
                continue
            for path in target_dir.glob("*.json"):
                if not selective or res in ("day", "group"):
                    path.unlink()
                    removed_nodes += 1
                else:
                    node = SummaryNode.from_dict(json.loads(path.read_text("utf-8")))
                    is_extractive_node = extractive_only and (
                        (res == "turn" and node.text.startswith(f"T{node.start_turn}: "))
                        or (res == "session" and node.text.startswith("- T"))
                    )
                    is_fallback_node = fallback_only and (
                        (res == "turn" and node.text.startswith("[fallback] "))
                        or (res == "session" and node.target_id in selective_turn_ids)
                    )
                    if is_extractive_node or is_fallback_node:
                        path.unlink()
                        removed_nodes += 1

        return {"reset_sessions": reset_sessions, "removed_nodes": removed_nodes}
