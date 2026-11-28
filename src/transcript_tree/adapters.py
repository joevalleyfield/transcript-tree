"""Read-only source adapters for Antigravity and TOAS transcripts."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from transcript_tree.models import SessionRecord, TurnRecord, stable_hash

_TOAS_USER_RE = re.compile(r"^##\s+(?:TOAS:USER|User)\b.*$", re.MULTILINE)


def _clean_user_request(raw: str) -> str:
    match = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw, re.DOTALL)
    return match.group(1).strip() if match else raw.strip()


def parse_antigravity_transcript(path: Path) -> list[TurnRecord]:
    """Parse an Antigravity transcript.jsonl into logical TurnRecords."""
    turns: list[TurnRecord] = []
    current_user: str | None = None
    current_created = ""
    assistant_parts: list[str] = []
    tools: list[str] = []

    def flush() -> None:
        if current_user is None:
            return
        turns.append(
            TurnRecord(
                turn_index=len(turns),
                created_at=current_created,
                user_text=current_user,
                assistant_text="\n".join(p for p in assistant_parts if p).strip(),
                tool_names=tuple(dict.fromkeys(tools)),
            )
        )

    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        entry_type = entry.get("type", "")
        if entry_type == "USER_INPUT":
            flush()
            current_user = _clean_user_request(str(entry.get("content", "")))
            current_created = str(entry.get("created_at", ""))
            assistant_parts = []
            tools = []
        elif current_user is not None:
            for call in entry.get("tool_calls") or []:
                name = call.get("name")
                if name:
                    tools.append(str(name))
            if entry_type == "PLANNER_RESPONSE":
                text = str(entry.get("content", "")).strip()
                if text:
                    assistant_parts.append(text)

    flush()
    return turns


def discover_antigravity_sessions(
    brain_root: Path,
) -> tuple[list[SessionRecord], dict[str, list[TurnRecord]]]:
    """Discover Antigravity conversations under a brain directory."""
    sessions: list[SessionRecord] = []
    turns_by_session: dict[str, list[TurnRecord]] = {}
    if not brain_root.exists():
        return sessions, turns_by_session

    for transcript_path in sorted(brain_root.glob("*/.system_generated/logs/transcript.jsonl")):
        session_dir = transcript_path.parents[2]
        session_id = f"antigravity:{session_dir.name}"
        turns = parse_antigravity_transcript(transcript_path)
        if not turns:
            continue
        updated_at = turns[-1].created_at or _mtime_iso(transcript_path)
        group_key = updated_at[:10] if len(updated_at) >= 10 else "unknown-date"
        content_hash = stable_hash([t.content_hash for t in turns])
        sessions.append(
            SessionRecord(
                session_id=session_id,
                source_kind="antigravity",
                source_path=str(transcript_path),
                group_key=group_key,
                updated_at=updated_at,
                turn_count=len(turns),
                content_hash=content_hash,
            )
        )
        turns_by_session[session_id] = turns

    return sessions, turns_by_session


def parse_toas_markdown(path: Path) -> list[TurnRecord]:
    """Parse a TOAS session markdown file into TurnRecords."""
    text = path.read_text(encoding="utf-8", errors="replace")
    matches = list(_TOAS_USER_RE.finditer(text))
    updated_at = _mtime_iso(path)
    if not matches:
        stripped = text.strip()
        if not stripped:
            return []
        return [
            TurnRecord(
                turn_index=0,
                created_at=updated_at,
                user_text=stripped[:500],
            )
        ]

    turns: list[TurnRecord] = []
    for idx, match in enumerate(matches):
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        turns.append(
            TurnRecord(
                turn_index=idx,
                created_at=updated_at,
                user_text=body[:500],
            )
        )
    return turns


def discover_toas_sessions(
    toas_root: Path,
) -> tuple[list[SessionRecord], dict[str, list[TurnRecord]]]:
    """Discover TOAS session-*.md files under a .toas root."""
    sessions: list[SessionRecord] = []
    turns_by_session: dict[str, list[TurnRecord]] = {}
    if not toas_root.exists():
        return sessions, turns_by_session

    for session_path in sorted(toas_root.glob("session-*.md")):
        turns = parse_toas_markdown(session_path)
        if not turns:
            continue
        session_id = f"toas:{session_path.parent.parent.name}:{session_path.stem}"
        updated_at = _mtime_iso(session_path)
        group_key = updated_at[:10]
        content_hash = stable_hash([t.content_hash for t in turns])
        sessions.append(
            SessionRecord(
                session_id=session_id,
                source_kind="toas",
                source_path=str(session_path),
                group_key=group_key,
                updated_at=updated_at,
                turn_count=len(turns),
                content_hash=content_hash,
            )
        )
        turns_by_session[session_id] = turns

    return sessions, turns_by_session


def _mtime_iso(path: Path) -> str:
    ts = path.stat().st_mtime
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
