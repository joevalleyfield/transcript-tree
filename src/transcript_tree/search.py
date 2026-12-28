"""Derived SQLite FTS5 search index over distilled SummaryNodes."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from transcript_tree.ledger import InventoryLedger
from transcript_tree.models import normalize_resolution

_RESOLUTIONS = ("turn", "session", "day", "weekly", "monthly")

CLAIM_STATUSES = (
    "open",
    "tentative",
    "rejected",
    "superseded",
    "decided",
    "inferred",
    "observed",
)

# Matches both `Claim decided: ...` and legacy `Claim [decided]: ...`.
_CLAIM_LINE_RE = re.compile(r"(?m)^Claim\s+(?:\[([a-z]+)\]|([a-z]+)):\s*(.+?)\s*$")
_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_AUTO_PROMPT_PREFIXES = (
    "automation:",
    "run one ",
    "review tonight's",
    "scheduled ",
    "you are the engineer for one unattended",
    "[transcript-tree:",
)

# Matches a user-supplied quoted phrase ("...") or a single whitespace-free
# token. Everything else (operators, column filters, NEAR, prefixes, ...)
# is neutralized rather than forwarded to the FTS5 parser.
_QUERY_TOKEN_RE = re.compile(r'"([^"]*)"|(\S+)')


def _quote_fts5_phrase(token: str) -> str:
    """Quote *token* as an FTS5 phrase, stripping any stray double quotes."""
    return f'"{token.replace(chr(34), "")}"'


def _sanitize_fts5_query(query: str) -> str | None:
    """Convert a user query into a safe FTS5 MATCH expression.

    Each whitespace-separated token (and each user-supplied quoted phrase)
    becomes a quoted phrase, so hyphens and dots inside terms such as
    ``inventory.json`` or ``zzz-no-such-term`` tokenize through the
    ``unicode61`` tokenizer instead of being parsed as FTS5 operators.
    Tokens with no alphanumeric characters (``-``, ``.``, ``"``) are
    dropped. Returns ``None`` when nothing searchable remains.
    """
    phrases = []
    for quoted, bare in _QUERY_TOKEN_RE.findall(query):
        token = quoted or bare
        if not any(ch.isalnum() for ch in token):
            continue
        phrases.append(_quote_fts5_phrase(token))
    if not phrases:
        return None
    return " AND ".join(phrases)


def _index_path(ledger: InventoryLedger) -> Path:
    return ledger.state_root / "search.sqlite"


def rebuild_search_index(ledger: InventoryLedger) -> dict[str, int]:
    """Rebuild the derived SQLite FTS5 index from nodes/ and inventory.json."""
    entries = ledger.entries()
    source_kind_by_target = {sid: e.session.source_kind for sid, e in entries.items()}

    db_path = _index_path(ledger)
    tmp_path = ledger.state_root / ".search.sqlite.tmp"
    if tmp_path.exists():
        tmp_path.unlink()

    conn = sqlite3.connect(tmp_path)
    counts: dict[str, int] = {}
    try:
        conn.execute(
            """
            CREATE VIRTUAL TABLE nodes_fts USING fts5(
                node_id UNINDEXED,
                resolution,
                target_id,
                source_kind,
                source_timestamp,
                start_turn UNINDEXED,
                end_turn UNINDEXED,
                user_text,
                text,
                tokenize = 'porter unicode61'
            )
            """
        )
        rows: list[tuple[str, str, str, str, str, int, int, str, str]] = []
        for res in _RESOLUTIONS:
            nodes = ledger.load_nodes(res)
            counts[res] = len(nodes)
            for node in nodes:
                sk = source_kind_by_target.get(node.target_id, res)
                rows.append(
                    (
                        node.node_id,
                        normalize_resolution(node.resolution),
                        node.target_id,
                        sk,
                        node.source_timestamp,
                        node.start_turn,
                        node.end_turn,
                        node.user_text,
                        node.text,
                    )
                )
        conn.executemany(
            "INSERT INTO nodes_fts "
            "(node_id, resolution, target_id, source_kind, source_timestamp, "
            "start_turn, end_turn, user_text, text) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        conn.commit()
    finally:
        conn.close()

    tmp_path.replace(db_path)
    return {"total": sum(counts.values()), **counts}


def search_nodes(
    ledger: InventoryLedger,
    query: str,
    *,
    resolution: str | None = None,
    source_kind: str | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Query the derived FTS5 index (building it automatically if missing)."""
    db_path = _index_path(ledger)
    if not db_path.exists():
        rebuild_search_index(ledger)

    safe_query = _sanitize_fts5_query(query)
    if safe_query is None:
        return []

    clauses = ["nodes_fts MATCH ?"]
    params: list[Any] = [safe_query]

    if resolution:
        canonical = normalize_resolution(resolution)
        if canonical == "day":
            clauses.append("resolution IN ('day', 'group')")
        else:
            clauses.append("resolution = ?")
            params.append(canonical)
    if source_kind:
        clauses.append("source_kind = ?")
        params.append(source_kind)
    if since:
        clauses.append("substr(source_timestamp, 1, 10) >= ?")
        params.append(since)
    if until:
        clauses.append("substr(source_timestamp, 1, 10) <= ?")
        params.append(until)

    sql = (
        "SELECT node_id, resolution, target_id, source_kind, source_timestamp, "
        "user_text, text, bm25(nodes_fts) AS rank "
        f"FROM nodes_fts WHERE {' AND '.join(clauses)} "
        "ORDER BY rank ASC LIMIT ?"
    )
    params.append(limit)

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    return [
        {
            "node_id": r[0],
            "resolution": r[1],
            "target_id": r[2],
            "source_kind": r[3],
            "source_timestamp": r[4],
            "user_text": r[5],
            "text": r[6],
            "rank": r[7],
        }
        for r in rows
    ]


def discover_nodes(
    ledger: InventoryLedger,
    query: str,
    *,
    resolution: str | None = None,
    source_kind: str | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = 20,
    snippet_tokens: int = 16,
) -> list[dict[str, Any]]:
    """Return one representative hit per target with a bounded match snippet."""
    db_path = _index_path(ledger)
    if not db_path.exists():
        rebuild_search_index(ledger)

    safe_query = _sanitize_fts5_query(query)
    if safe_query is None:
        return []

    clauses = ["nodes_fts MATCH ?"]
    params: list[Any] = [safe_query]

    if resolution:
        canonical = normalize_resolution(resolution)
        if canonical == "day":
            clauses.append("resolution IN ('day', 'group')")
        else:
            clauses.append("resolution = ?")
            params.append(canonical)
    if source_kind:
        clauses.append("source_kind = ?")
        params.append(source_kind)
    if since:
        clauses.append("substr(source_timestamp, 1, 10) >= ?")
        params.append(since)
    if until:
        clauses.append("substr(source_timestamp, 1, 10) <= ?")
        params.append(until)

    sql = (
        "SELECT node_id, resolution, target_id, source_kind, source_timestamp, "
        "start_turn, end_turn, "
        "snippet(nodes_fts, 7, '[', ']', '...', ?) AS user_snippet, "
        "snippet(nodes_fts, 8, '[', ']', '...', ?) AS text_snippet, "
        "bm25(nodes_fts) AS rank "
        f"FROM nodes_fts WHERE {' AND '.join(clauses)} "
        "ORDER BY rank ASC"
    )
    query_params: list[Any] = [snippet_tokens, snippet_tokens, *params]

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(sql, query_params).fetchall()
    finally:
        conn.close()

    results: list[dict[str, Any]] = []
    seen_targets: set[str] = set()
    for r in rows:
        target_id = r[2]
        if target_id in seen_targets:
            continue
        seen_targets.add(target_id)
        user_snippet = r[7] or ""
        text_snippet = r[8] or ""
        if "[" in user_snippet and "]" in user_snippet:
            match_field = "user_text"
            snippet = user_snippet
        else:
            match_field = "text"
            snippet = text_snippet
        results.append(
            {
                "node_id": r[0],
                "resolution": r[1],
                "target_id": target_id,
                "source_kind": r[3],
                "source_timestamp": r[4],
                "start_turn": int(r[5]),
                "end_turn": int(r[6]),
                "match_field": match_field,
                "snippet": snippet,
                "rank": r[9],
            }
        )
        if len(results) >= limit:
            break
    return results


def extract_claims(
    ledger: InventoryLedger,
    *,
    resolutions: Sequence[str] | None = None,
    statuses: Sequence[str] | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = 50,
) -> list[dict[str, str]]:
    """Extract structured ``Claim <status>:`` lines from distilled nodes."""
    db_path = _index_path(ledger)
    if not db_path.exists():
        rebuild_search_index(ledger)

    target_res = (
        [normalize_resolution(r) for r in resolutions]
        if resolutions
        else ["day", "weekly", "monthly"]
    )
    expanded_res: list[str] = []
    for res in target_res:
        expanded_res.append(res)
        if res == "day":
            expanded_res.append("group")

    allowed_statuses = {s.lower() for s in statuses} if statuses else set(CLAIM_STATUSES)
    placeholders = ", ".join("?" for _ in expanded_res)
    clauses = [f"resolution IN ({placeholders})"]
    params: list[Any] = list(expanded_res)

    if since:
        clauses.append("substr(source_timestamp, 1, 10) >= ?")
        params.append(since)
    if until:
        clauses.append("substr(source_timestamp, 1, 10) <= ?")
        params.append(until)

    sql = (
        "SELECT node_id, resolution, target_id, source_timestamp, text "
        f"FROM nodes_fts WHERE {' AND '.join(clauses)} "
        "ORDER BY source_timestamp DESC, node_id DESC"
    )
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    results: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for node_id, resolution, target_id, source_timestamp, text in rows:
        for bracketed, bare, body in _CLAIM_LINE_RE.findall(text):
            status = bracketed or bare
            if status not in allowed_statuses or status not in CLAIM_STATUSES:
                continue
            key = (status, body.lower())
            if key in seen:
                continue
            seen.add(key)
            results.append(
                {
                    "status": status,
                    "claim": body,
                    "node_id": node_id,
                    "resolution": resolution,
                    "target_id": target_id,
                    "source_timestamp": source_timestamp,
                }
            )
            if len(results) >= limit:
                return results
    return results


def _extract_session_id(target_id: str) -> str:
    matches = _UUID_RE.findall(target_id)
    if matches:
        return matches[-1].lower()
    if ":" in target_id:
        return target_id.rsplit(":", 1)[-1].strip().lower()
    return target_id.strip().lower()


def _classify_presence(
    target_id: str, turns: int, first_prompt: str, first_text: str
) -> tuple[str, str]:
    low_target = target_id.lower()
    low_prompt = first_prompt.strip().lower()
    low_text = first_text.strip().lower()
    if ":subagents:" in low_target or any(
        low_prompt.startswith(prefix) for prefix in _AUTO_PROMPT_PREFIXES
    ):
        return ("unattended", "autonomous")
    if turns == 1 and (
        "unattended" in low_prompt
        or "unattended" in low_text[:200]
        or "scheduled " in low_text[:120]
        or "pm-engineering cycle" in low_text[:200]
    ):
        return ("unattended", "autonomous")
    if turns >= 2 or low_prompt:
        return ("interactive", "human")
    return ("unknown", "unknown")


def export_harness_activity(
    ledger: InventoryLedger,
    *,
    since: str | None = None,
    until: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Read-only export of normalized per-session harness activity from search.sqlite."""
    db_path = _index_path(ledger)
    if not db_path.exists():
        return []

    clauses = ["resolution = 'turn'"]
    params: list[Any] = []
    if since:
        clauses.append("substr(source_timestamp, 1, 10) >= ?")
        params.append(since)
    if until:
        clauses.append("substr(source_timestamp, 1, 10) <= ?")
        params.append(until)

    sql = (
        "SELECT target_id, source_kind, source_timestamp, user_text, text "
        f"FROM nodes_fts WHERE {' AND '.join(clauses)} "
        "ORDER BY target_id ASC, CAST(start_turn AS INTEGER) ASC, source_timestamp ASC"
    )
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    by_target: dict[str, dict[str, Any]] = {}
    for target_id, source_kind, source_ts, user_text, text in rows:
        entry = by_target.get(target_id)
        if entry is None:
            by_target[target_id] = {
                "target_id": target_id,
                "harness": source_kind,
                "turns": 1,
                "first_prompt": user_text,
                "first_text": text,
                "last_seen_at": source_ts,
            }
        else:
            entry["turns"] += 1
            entry["last_seen_at"] = max(entry["last_seen_at"], source_ts)

    records: list[dict[str, Any]] = []
    for entry in by_target.values():
        human, actor = _classify_presence(
            entry["target_id"],
            entry["turns"],
            entry["first_prompt"],
            entry["first_text"],
        )
        lead_line = (
            entry["first_text"].strip().splitlines()[0] if entry["first_text"].strip() else ""
        )
        records.append(
            {
                "session_id": _extract_session_id(entry["target_id"]),
                "target_id": entry["target_id"],
                "harness": entry["harness"],
                "human": human,
                "actor": actor,
                "turns": entry["turns"],
                "last_seen_at": entry["last_seen_at"],
                "summary": lead_line[:240],
            }
        )

    records.sort(key=lambda r: (r["last_seen_at"], r["session_id"]), reverse=True)
    if limit is not None:
        return records[:limit]
    return records
