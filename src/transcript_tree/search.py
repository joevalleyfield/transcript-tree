"""Derived SQLite FTS5 search index over distilled SummaryNodes."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from transcript_tree.ledger import InventoryLedger
from transcript_tree.models import normalize_resolution

_RESOLUTIONS = ("turn", "session", "day", "weekly", "monthly")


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

    clauses = ["nodes_fts MATCH ?"]
    params: list[Any] = [query]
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

    clauses = ["nodes_fts MATCH ?"]
    params: list[Any] = [query]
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
