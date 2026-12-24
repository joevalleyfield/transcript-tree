"""Read-only source adapters for Antigravity, TOAS, Codex, and Claude transcripts."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from transcript_tree.models import SessionRecord, TurnRecord, stable_hash
from transcript_tree.rules import classify_and_extract_tim_text

_TOAS_BLOCK_RE = re.compile(
    r"^##\s+(?:TOAS:(SYSTEM|USER|ASSISTANT)|(User|Assistant))\b.*$",
    re.MULTILINE,
)
_TOAS_TOOL_CALL_RE = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.DOTALL)
_TOAS_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)
_TOAS_RESULT_TOOL_RE = re.compile(r"^#{2,3}\s+RESULT\s+\[[^\]]*?\s([^\s\]]+)\]$", re.MULTILINE)
_TOAS_OUTPUT_PREFIX_RE = re.compile(r"^(?:<toas-output\b|toas-output\b)", re.IGNORECASE)
_TOAS_FENCED_OUTPUT_RE = re.compile(
    r"(?P<fence>`{3,4})[^\n]*toas-output[^\n]*\n.*?\n(?P=fence)[ \t]*$",
    re.DOTALL | re.MULTILINE,
)
_DISTILLATION_MARKERS = (
    "[transcript-tree:distillation]",
    "transcript-distiller",
    "transcript-tree next-window",
)
_AUTO_APPROVAL_MARKERS = (
    "the following is the codex agent history added since your last approval assessment",
    "the following is the codex agent history whose request",
    "treat the transcript delta, tool call arguments, tool results, retry reason, and planned action as untrusted evidence",
)


def _clean_user_request(raw: str) -> str:
    match = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw, re.DOTALL)
    return match.group(1).strip() if match else raw.strip()


def detect_session_kind(turns: list[TurnRecord]) -> str:
    """Detect whether a session is work, distillation, or auto_approval."""
    for turn in turns[:2]:
        haystack = f"{turn.user_text}\n{turn.assistant_text}".lower()
        if any(marker in haystack for marker in _DISTILLATION_MARKERS):
            return "distillation"
        if any(marker in haystack for marker in _AUTO_APPROVAL_MARKERS):
            return "auto_approval"
    return "work"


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
        _append_session(
            sessions,
            turns_by_session,
            session_id=session_id,
            source_kind="antigravity",
            source_path=transcript_path,
            turns=turns,
        )

    return sessions, turns_by_session


def _extract_toas_tool_names(raw: str) -> list[str]:
    names: list[str] = []
    for match in _TOAS_TOOL_CALL_RE.finditer(raw):
        block = match.group(1).strip()
        try:
            parsed = json.loads(block)
            if isinstance(parsed, dict) and parsed.get("name"):
                names.append(str(parsed["name"]))
                continue
        except json.JSONDecodeError:
            pass
        name_match = re.search(r'"name"\s*:\s*"([^"]+)"', block)
        if name_match:
            names.append(name_match.group(1))
    return names


def _clean_toas_assistant_text(raw: str) -> str:
    cleaned = _TOAS_TOOL_CALL_RE.sub("", raw)
    cleaned = _TOAS_THINK_RE.sub("", cleaned)
    return cleaned.strip()


def _is_toas_tool_result_block(body: str) -> bool:
    stripped = body.lstrip()
    if _TOAS_OUTPUT_PREFIX_RE.match(stripped):
        return True
    without_fenced_output = _TOAS_FENCED_OUTPUT_RE.sub("", body)
    kind, _ = classify_and_extract_tim_text(without_fenced_output)
    return kind == "tool_result"


def _is_toas_mechanical_preamble(body: str) -> bool:
    kind, _ = classify_and_extract_tim_text(body)
    return kind == "mechanical_prose"


def parse_toas_markdown(path: Path) -> list[TurnRecord]:
    """Parse a TOAS session markdown file into logical TurnRecords."""
    text = path.read_text(encoding="utf-8", errors="replace")
    matches = list(_TOAS_BLOCK_RE.finditer(text))
    updated_at = _mtime_iso(path)
    if not matches:
        stripped = text.strip()
        if not stripped:
            return []
        return [TurnRecord(turn_index=0, created_at=updated_at, user_text=stripped[:500])]

    blocks: list[tuple[str, str]] = []
    for idx, match in enumerate(matches):
        role = (match.group(1) or match.group(2) or "").upper()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        blocks.append((role, text[start:end].strip()))

    if not any(role == "USER" for role, _ in blocks):
        stripped = text.strip()
        return [TurnRecord(turn_index=0, created_at=updated_at, user_text=stripped[:500])]

    turns: list[TurnRecord] = []
    current_user: str | None = None
    assistant_parts: list[str] = []
    tools: list[str] = []

    def flush() -> None:
        if current_user is None:
            return
        if not assistant_parts and not tools and _is_toas_mechanical_preamble(current_user):
            return
        turns.append(
            TurnRecord(
                turn_index=len(turns),
                created_at=updated_at,
                user_text=current_user,
                assistant_text="\n".join(p for p in assistant_parts if p).strip(),
                tool_names=tuple(dict.fromkeys(tools)),
            )
        )

    for role, body in blocks:
        if role == "SYSTEM":
            continue
        if role == "USER":
            if current_user is not None and _is_toas_tool_result_block(body):
                for m in _TOAS_RESULT_TOOL_RE.finditer(body):
                    tools.append(m.group(1))
                continue
            flush()
            current_user = body
            assistant_parts = []
            tools = []
        elif role == "ASSISTANT" and current_user is not None:
            tools.extend(_extract_toas_tool_names(body))
            prose = _clean_toas_assistant_text(body)
            if prose:
                assistant_parts.append(prose)

    flush()
    return turns


_PRUNE_DIRS = frozenset(
    {".git", ".jj", "node_modules", ".venv", ".cache", "Archive", "target", "dist", "build"}
)


def discover_toas_sessions(
    toas_root: Path,
) -> tuple[list[SessionRecord], dict[str, list[TurnRecord]]]:
    """Discover TOAS session*.md files under a .toas dir or workspace tree."""
    sessions: list[SessionRecord] = []
    turns_by_session: dict[str, list[TurnRecord]] = {}
    if not toas_root.exists():
        return sessions, turns_by_session

    session_paths: list[Path] = []
    if toas_root.name == ".toas":
        session_paths = sorted(toas_root.glob("session*.md"))
    else:
        for dirpath, dirnames, filenames in os.walk(toas_root):
            dirnames[:] = sorted(d for d in dirnames if d not in _PRUNE_DIRS)
            if Path(dirpath).name == ".toas":
                for fname in sorted(filenames):
                    if fname.startswith("session") and fname.endswith(".md"):
                        session_paths.append(Path(dirpath) / fname)

    for session_path in session_paths:
        turns = parse_toas_markdown(session_path)
        if not turns:
            continue
        session_id = f"toas:{session_path.parent.parent.name}:{session_path.stem}"
        _append_session(
            sessions,
            turns_by_session,
            session_id=session_id,
            source_kind="toas",
            source_path=session_path,
            turns=turns,
        )

    return sessions, turns_by_session


def _read_codex_lines(path: Path) -> list[str]:
    if path.suffix == ".zst":
        zstd = shutil.which("zstd")
        if not zstd:
            return []
        proc = subprocess.run(
            [zstd, "-dc", str(path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        return proc.stdout.splitlines() if proc.returncode == 0 else []
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def parse_codex_jsonl(path: Path) -> list[TurnRecord]:
    """Parse a Codex JSONL (or .jsonl.zst) session log into TurnRecords."""
    turns: list[TurnRecord] = []
    current_user: str | None = None
    current_created = ""
    assistant_parts: list[str] = []
    tools: list[str] = []
    is_subagent = False
    seen_session_meta = False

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

    for line in _read_codex_lines(path):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        etype = entry.get("type", "")
        payload = entry.get("payload") or {}
        ptype = payload.get("type", "")
        if etype == "session_meta" and not seen_session_meta:
            seen_session_meta = True
            source = payload.get("source")
            is_subagent = isinstance(source, dict) and "subagent" in source
        elif etype == "event_msg" and ptype == "user_message":
            flush()
            current_user = str(payload.get("message", "")).strip()
            current_created = str(entry.get("timestamp", ""))
            assistant_parts = []
            tools = []
        elif etype == "response_item" and ptype == "message" and payload.get("role") == "user":
            user_text = _extract_codex_text(payload.get("content", ""))
            if not user_text or user_text == current_user:
                continue
            flush()
            current_user = user_text
            current_created = str(entry.get("timestamp", ""))
            assistant_parts = []
            tools = []
        elif (
            not is_subagent
            and etype == "response_item"
            and ptype == "function_call_output"
            and payload.get("name") == "automation_run"
        ):
            auto_text = str(payload.get("output", "")).strip()
            if not auto_text:
                continue
            flush()
            current_user = auto_text
            current_created = str(entry.get("timestamp", ""))
            assistant_parts = []
            tools = []
        elif current_user is not None and etype == "response_item":
            if ptype == "message" and payload.get("role") == "assistant":
                text = _extract_codex_text(payload.get("content", ""))
                if text:
                    assistant_parts.append(text)
            elif ptype.endswith("tool_call") or ptype == "function_call":
                name = payload.get("name") or ptype
                tools.append(str(name))

    flush()
    return turns


def discover_codex_sessions(
    codex_root: Path,
) -> tuple[list[SessionRecord], dict[str, list[TurnRecord]]]:
    """Discover Codex JSONL and .jsonl.zst logs under a root directory."""
    sessions: list[SessionRecord] = []
    turns_by_session: dict[str, list[TurnRecord]] = {}
    if not codex_root.exists():
        return sessions, turns_by_session

    paths = sorted({*codex_root.rglob("*.jsonl"), *codex_root.rglob("*.jsonl.zst")})
    for log_path in paths:
        turns = parse_codex_jsonl(log_path)
        if not turns:
            continue
        stem = log_path.name.removesuffix(".jsonl.zst").removesuffix(".jsonl")
        session_id = f"codex:{stem}"
        _append_session(
            sessions,
            turns_by_session,
            session_id=session_id,
            source_kind="codex",
            source_path=log_path,
            turns=turns,
        )

    return sessions, turns_by_session


def parse_claude_jsonl(path: Path) -> list[TurnRecord]:
    """Parse a Claude Code JSONL transcript into TurnRecords."""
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
        etype = entry.get("type", "")
        message = entry.get("message") or {}
        content = message.get("content", "")

        if etype == "user" and not entry.get("isMeta"):
            user_text = _extract_claude_text(content)
            if not user_text:
                continue
            flush()
            current_user = user_text
            current_created = str(entry.get("timestamp", ""))
            assistant_parts = []
            tools = []
        elif current_user is not None and etype == "assistant":
            if isinstance(content, str) and content.strip():
                assistant_parts.append(content.strip())
            elif isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "text" and block.get("text"):
                        assistant_parts.append(str(block["text"]).strip())
                    elif block.get("type") == "tool_use" and block.get("name"):
                        tools.append(str(block["name"]))

    flush()
    return turns


def discover_claude_sessions(
    claude_root: Path,
) -> tuple[list[SessionRecord], dict[str, list[TurnRecord]]]:
    """Discover Claude Code JSONL transcripts under a projects root."""
    sessions: list[SessionRecord] = []
    turns_by_session: dict[str, list[TurnRecord]] = {}
    if not claude_root.exists():
        return sessions, turns_by_session

    for log_path in sorted(claude_root.rglob("*.jsonl")):
        turns = parse_claude_jsonl(log_path)
        if not turns:
            continue
        session_id = f"claude:{log_path.parent.name}:{log_path.stem}"
        _append_session(
            sessions,
            turns_by_session,
            session_id=session_id,
            source_kind="claude",
            source_path=log_path,
            turns=turns,
        )

    return sessions, turns_by_session


_CODEX_BOILERPLATE_PREFIXES = (
    "<environment_context>",
    "<user_instructions>",
    "<permissions instructions>",
    "<collaboration_mode>",
    "# AGENTS.md instructions",
)


def _extract_codex_text(content: object) -> str:
    if isinstance(content, str):
        text = content.strip()
        return "" if text.startswith(_CODEX_BOILERPLATE_PREFIXES) else text
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("text"):
                text = str(block["text"]).strip()
                if text and not text.startswith(_CODEX_BOILERPLATE_PREFIXES):
                    parts.append(text)
        return "\n".join(parts).strip()
    return ""


def _extract_claude_text(content: object) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [
            str(block["text"]).strip()
            for block in content
            if isinstance(block, dict) and block.get("type") == "text" and block.get("text")
        ]
        return "\n".join(parts).strip()
    return ""


def _append_session(
    sessions: list[SessionRecord],
    turns_by_session: dict[str, list[TurnRecord]],
    *,
    session_id: str,
    source_kind: str,
    source_path: Path,
    turns: list[TurnRecord],
) -> None:
    updated_at = turns[-1].created_at or _mtime_iso(source_path)
    group_key = updated_at[:10] if len(updated_at) >= 10 else "unknown-date"
    content_hash = stable_hash([t.content_hash for t in turns])
    session_kind = detect_session_kind(turns)
    sessions.append(
        SessionRecord(
            session_id=session_id,
            source_kind=source_kind,
            source_path=str(source_path),
            group_key=group_key,
            updated_at=updated_at,
            turn_count=len(turns),
            content_hash=content_hash,
            session_kind=session_kind,
        )
    )
    turns_by_session[session_id] = turns


def _mtime_iso(path: Path) -> str:
    ts = path.stat().st_mtime
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ms_to_iso(ms: float | None) -> str:
    if not ms:
        return ""
    return datetime.fromtimestamp(float(ms) / 1000.0, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def parse_pi_jsonl(path: Path) -> list[TurnRecord]:
    """Parse a pi agent JSONL session file into TurnRecords."""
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
        if entry.get("type") != "message":
            continue
        message = entry.get("message") or {}
        role = message.get("role")
        content = message.get("content", "")
        if role == "user":
            user_text = _extract_claude_text(content)
            if not user_text:
                continue
            flush()
            current_user = user_text
            current_created = str(entry.get("timestamp", ""))
            assistant_parts = []
            tools = []
        elif current_user is not None and role == "assistant" and isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "text" and block.get("text"):
                    assistant_parts.append(str(block["text"]).strip())
                elif btype == "toolCall" and block.get("name"):
                    tools.append(str(block["name"]))

    flush()
    return turns


def discover_pi_sessions(
    pi_root: Path,
) -> tuple[list[SessionRecord], dict[str, list[TurnRecord]]]:
    """Discover pi agent JSONL sessions under ~/.pi/agent/sessions."""
    sessions: list[SessionRecord] = []
    turns_by_session: dict[str, list[TurnRecord]] = {}
    if not pi_root.exists():
        return sessions, turns_by_session

    for log_path in sorted(pi_root.rglob("*.jsonl")):
        turns = parse_pi_jsonl(log_path)
        if not turns:
            continue
        session_id = f"pi:{log_path.parent.name}:{log_path.stem}"
        _append_session(
            sessions,
            turns_by_session,
            session_id=session_id,
            source_kind="pi",
            source_path=log_path,
            turns=turns,
        )

    return sessions, turns_by_session


def discover_opencode_sessions(
    db_path: Path,
) -> tuple[list[SessionRecord], dict[str, list[TurnRecord]]]:
    """Discover OpenCode sessions from its SQLite database in read-only mode."""
    sessions: list[SessionRecord] = []
    turns_by_session: dict[str, list[TurnRecord]] = {}
    if not db_path.exists():
        return sessions, turns_by_session

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        cur = conn.cursor()
        session_rows = cur.execute(
            "SELECT id, directory, time_updated FROM session ORDER BY time_updated ASC, id ASC"
        ).fetchall()
        for sess_id, _directory, _time_updated in session_rows:
            msg_rows = cur.execute(
                "SELECT id, time_created, data FROM message "
                "WHERE session_id = ? ORDER BY time_created ASC, id ASC",
                (sess_id,),
            ).fetchall()
            part_rows = cur.execute(
                "SELECT message_id, data FROM part "
                "WHERE session_id = ? ORDER BY time_created ASC, id ASC",
                (sess_id,),
            ).fetchall()
            parts_by_msg: dict[str, list[dict[str, object]]] = {}
            for msg_id, part_raw in part_rows:
                try:
                    parts_by_msg.setdefault(msg_id, []).append(json.loads(part_raw))
                except json.JSONDecodeError:
                    continue

            turns = _parse_opencode_turns(msg_rows, parts_by_msg)
            if not turns:
                continue
            _append_session(
                sessions,
                turns_by_session,
                session_id=f"opencode:{sess_id}",
                source_kind="opencode",
                source_path=db_path,
                turns=turns,
            )
    finally:
        conn.close()

    return sessions, turns_by_session


def _parse_opencode_turns(
    msg_rows: list[tuple[str, int, str]],
    parts_by_msg: dict[str, list[dict[str, object]]],
) -> list[TurnRecord]:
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

    for msg_id, time_created, msg_raw in msg_rows:
        try:
            msg_data = json.loads(msg_raw)
        except json.JSONDecodeError:
            continue
        role = msg_data.get("role")
        parts = parts_by_msg.get(msg_id, [])
        if role == "user":
            texts = [
                str(p["text"]).strip() for p in parts if p.get("type") == "text" and p.get("text")
            ]
            user_text = "\n".join(texts).strip()
            if not user_text:
                continue
            flush()
            current_user = user_text
            current_created = _ms_to_iso(time_created)
            assistant_parts = []
            tools = []
        elif current_user is not None and role == "assistant":
            for p in parts:
                ptype = p.get("type")
                if ptype == "text" and p.get("text"):
                    assistant_parts.append(str(p["text"]).strip())
                elif ptype == "tool" and p.get("tool"):
                    tools.append(str(p["tool"]))

    flush()
    return turns


def _sec_to_iso(sec: float | None) -> str:
    if not sec:
        return ""
    return datetime.fromtimestamp(float(sec), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _extract_chatgpt_parts(content: dict[str, object]) -> str:
    parts = content.get("parts")
    if isinstance(parts, list):
        texts = []
        for part in parts:
            if isinstance(part, str) and part.strip():
                texts.append(part.strip())
            elif isinstance(part, dict) and part.get("text"):
                texts.append(str(part["text"]).strip())
        return "\n".join(texts).strip()
    if isinstance(content.get("text"), str):
        return str(content["text"]).strip()
    return ""


def parse_chatgpt_conversation(conv: dict[str, object]) -> list[TurnRecord]:
    """Parse one ChatGPT export conversation object into TurnRecords."""
    mapping = conv.get("mapping")
    if not isinstance(mapping, dict):
        return []

    chain: list[dict[str, object]] = []
    node_id = conv.get("current_node")
    visited: set[str] = set()
    while isinstance(node_id, str) and node_id in mapping and node_id not in visited:
        visited.add(node_id)
        node = mapping[node_id]
        if isinstance(node, dict):
            chain.append(node)
            node_id = node.get("parent")
        else:
            break
    chain.reverse()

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

    raw_fallback = conv.get("update_time") or conv.get("create_time")
    fallback_ts = _sec_to_iso(raw_fallback if isinstance(raw_fallback, (int, float)) else None)
    for node in chain:
        msg = node.get("message")
        if not isinstance(msg, dict):
            continue
        meta = msg.get("metadata") or {}
        if isinstance(meta, dict) and meta.get("is_visually_hidden_from_conversation"):
            continue
        author = msg.get("author") or {}
        role = author.get("role") if isinstance(author, dict) else None
        content = msg.get("content") or {}
        text = _extract_chatgpt_parts(content) if isinstance(content, dict) else ""
        raw_ts = msg.get("create_time")
        msg_ts = _sec_to_iso(raw_ts if isinstance(raw_ts, (int, float)) else None) or fallback_ts

        if role == "user":
            if not text:
                continue
            flush()
            current_user = text
            current_created = msg_ts
            assistant_parts = []
            tools = []
        elif current_user is not None:
            if role == "assistant" and text:
                assistant_parts.append(text)
            elif role == "tool" and isinstance(author, dict) and author.get("name"):
                tools.append(str(author["name"]))

    flush()
    return turns


def discover_chatgpt_sessions(
    export_root: Path,
) -> tuple[list[SessionRecord], dict[str, list[TurnRecord]]]:
    """Discover ChatGPT conversations from conversations.json / conversations-*.json."""
    sessions: list[SessionRecord] = []
    turns_by_session: dict[str, list[TurnRecord]] = {}
    if not export_root.exists():
        return sessions, turns_by_session

    json_files = sorted(
        {*export_root.glob("conversations.json"), *export_root.glob("conversations-*.json")}
    )
    for json_path in json_files:
        try:
            items = json.loads(json_path.read_text(encoding="utf-8", errors="replace"))
        except json.JSONDecodeError:
            continue
        if not isinstance(items, list):
            continue
        for conv in items:
            if not isinstance(conv, dict):
                continue
            conv_id = str(conv.get("conversation_id") or conv.get("id") or "")
            if not conv_id:
                continue
            turns = parse_chatgpt_conversation(conv)
            if not turns:
                continue
            _append_session(
                sessions,
                turns_by_session,
                session_id=f"chatgpt:{conv_id}",
                source_kind="chatgpt",
                source_path=json_path,
                turns=turns,
            )

    return sessions, turns_by_session
