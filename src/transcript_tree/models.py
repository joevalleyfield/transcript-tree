"""Canonical data models for transcript inventory and progressive summaries."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone, tzinfo
from hashlib import sha256
from typing import Any, Literal
from zoneinfo import ZoneInfo

Resolution = Literal["turn", "session", "day", "weekly", "monthly"]

#: Backward-compatible alias map: legacy name → canonical name.
_RESOLUTION_ALIASES: dict[str, Resolution] = {"group": "day"}


def normalize_resolution(name: str) -> Resolution:
    """Map a legacy resolution name (e.g. ``group``) to its canonical form."""
    return _RESOLUTION_ALIASES.get(name, name)  # type: ignore[return-value]


def stable_hash(payload: Any) -> str:
    """Return a deterministic short SHA-256 hex digest for JSON-serializable data."""
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return sha256(encoded).hexdigest()[:16]


def period_key(day_str: str, period: str) -> str:
    """Map a YYYY-MM-DD day key to its ISO week (YYYY-Www) or month (YYYY-MM)."""
    if len(day_str) < 10:
        return ""
    if period == "monthly":
        return day_str[:7]
    if period == "weekly":
        try:
            iso = date.fromisoformat(day_str[:10]).isocalendar()
            return f"{iso[0]:04d}-W{iso[1]:02d}"
        except ValueError:
            return ""
    return ""


@dataclass(frozen=True)
class DayBoundaryConfig:
    """Configuration for mapping UTC session timestamps to local working days."""

    timezone: str | None = None
    rollover_hour: int = 0

    def __post_init__(self) -> None:
        if not 0 <= self.rollover_hour <= 23:
            raise ValueError(f"rollover_hour must be between 0 and 23, got {self.rollover_hour}")
        if self.timezone and self.timezone != "local":
            ZoneInfo(self.timezone)

    def resolve_tzinfo(self) -> tzinfo:
        if not self.timezone or self.timezone == "local":
            return datetime.now().astimezone().tzinfo or timezone.utc
        return ZoneInfo(self.timezone)

    def to_dict(self) -> dict[str, Any]:
        return {"timezone": self.timezone, "rollover_hour": self.rollover_hour}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DayBoundaryConfig:
        raw_tz = data.get("timezone")
        tz_name = str(raw_tz) if raw_tz is not None and str(raw_tz).strip() else None
        return cls(
            timezone=tz_name,
            rollover_hour=int(data.get("rollover_hour", 0)),
        )


def day_key_for_timestamp(
    timestamp: str,
    *,
    config: DayBoundaryConfig | None = None,
) -> str:
    """Map an ISO-8601 timestamp to a YYYY-MM-DD day key using local tz and rollover hour."""
    raw = timestamp.strip()
    if not raw:
        return "unknown-date"
    cfg = config or DayBoundaryConfig()
    normalized = f"{raw[:-1]}+00:00" if raw.endswith("Z") else raw
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return raw[:10] if len(raw) >= 10 else "unknown-date"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    local_dt = dt.astimezone(cfg.resolve_tzinfo())
    if cfg.rollover_hour:
        local_dt -= timedelta(hours=cfg.rollover_hour)
    return local_dt.date().isoformat()


@dataclass(frozen=True)
class TurnRecord:
    """One logical user-assistant turn within a session."""

    turn_index: int
    created_at: str
    user_text: str
    assistant_text: str = ""
    tool_names: tuple[str, ...] = ()
    content_hash: str = ""

    def __post_init__(self) -> None:
        if not self.content_hash:
            digest = stable_hash(
                {
                    "turn_index": self.turn_index,
                    "user_text": self.user_text,
                    "assistant_text": self.assistant_text,
                    "tool_names": list(self.tool_names),
                }
            )
            object.__setattr__(self, "content_hash", digest)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["tool_names"] = list(self.tool_names)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TurnRecord:
        return cls(
            turn_index=int(data["turn_index"]),
            created_at=str(data.get("created_at", "")),
            user_text=str(data.get("user_text", "")),
            assistant_text=str(data.get("assistant_text", "")),
            tool_names=tuple(data.get("tool_names", ())),
            content_hash=str(data.get("content_hash", "")),
        )


@dataclass(frozen=True)
class SessionRecord:
    """Normalized metadata for one discovered conversation/session."""

    session_id: str
    source_kind: str
    source_path: str
    group_key: str
    updated_at: str
    turn_count: int
    content_hash: str
    session_kind: str = "work"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SessionRecord:
        return cls(
            session_id=str(data["session_id"]),
            source_kind=str(data["source_kind"]),
            source_path=str(data["source_path"]),
            group_key=str(data.get("group_key", "")),
            updated_at=str(data.get("updated_at", "")),
            turn_count=int(data["turn_count"]),
            content_hash=str(data["content_hash"]),
            session_kind=str(data.get("session_kind", "work")),
        )


@dataclass(frozen=True)
class SummaryNode:
    """A distilled summary at turn, session, day, weekly, or monthly resolution."""

    node_id: str
    resolution: Resolution
    target_id: str
    start_turn: int
    end_turn: int
    text: str
    source_hashes: tuple[str, ...] = field(default_factory=tuple)
    created_at: str = ""
    source_timestamp: str = ""
    user_text: str = ""
    user_text_kind: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["source_hashes"] = list(self.source_hashes)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SummaryNode:
        return cls(
            node_id=str(data["node_id"]),
            resolution=data["resolution"],
            target_id=str(data["target_id"]),
            start_turn=int(data.get("start_turn", 0)),
            end_turn=int(data.get("end_turn", 0)),
            text=str(data["text"]),
            source_hashes=tuple(data.get("source_hashes", ())),
            created_at=str(data.get("created_at", "")),
            source_timestamp=str(data.get("source_timestamp", "")),
            user_text=str(data.get("tim_text") or data.get("user_text", "")),
            user_text_kind=str(data.get("user_text_kind", "")),
        )
