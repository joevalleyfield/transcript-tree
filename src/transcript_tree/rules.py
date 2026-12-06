"""Declarative noise-classification rules and tim_text span extraction."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

TextKind = Literal["real_prose", "curated_bundle", "mechanical_prose", "tool_result", "mixed"]
MatchType = Literal["prefix", "xml_tag", "substring", "regex", "result_section", "bundle_section"]


@dataclass(frozen=True)
class NoiseRule:
    """One declarative rule for classifying or stripping non-Tim text."""

    id: str
    kind: Literal["curated_bundle", "mechanical_prose", "tool_result"]
    match_type: MatchType
    pattern: str
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NoiseRule:
        return cls(
            id=str(data["id"]),
            kind=data["kind"],
            match_type=data["match_type"],
            pattern=str(data["pattern"]),
            notes=str(data.get("notes", "")),
        )


DEFAULT_RULES: tuple[NoiseRule, ...] = (
    NoiseRule("toas-result", "tool_result", "result_section", r"^#{2,3}\s+RESULT\b"),
    NoiseRule("file-bundle", "curated_bundle", "bundle_section", r"^#{4,6}\s+FILE BUNDLE\b"),
    NoiseRule("codex-shell-cmd", "tool_result", "xml_tag", "user_shell_command"),
    NoiseRule("codex-turn-aborted", "tool_result", "xml_tag", "turn_aborted"),
    NoiseRule("claude-local-stdout", "tool_result", "xml_tag", "local-command-stdout"),
    NoiseRule("claude-task-notif", "tool_result", "xml_tag", "task-notification"),
    NoiseRule(
        "opencode-tool-exec", "tool_result", "prefix", "The following tool was executed by the user"
    ),
    NoiseRule("codex-env-ctx", "mechanical_prose", "xml_tag", "environment_context"),
    NoiseRule("codex-user-inst", "mechanical_prose", "xml_tag", "user_instructions"),
    NoiseRule("codex-rec-plugins", "mechanical_prose", "xml_tag", "recommended_plugins"),
    NoiseRule("codex-delegation", "mechanical_prose", "xml_tag", "codex_delegation"),
    NoiseRule("codex-rt-delegation", "mechanical_prose", "xml_tag", "realtime_delegation"),
    NoiseRule("claude-sys-reminder", "mechanical_prose", "xml_tag", "system-reminder"),
    NoiseRule("claude-sched-task", "mechanical_prose", "xml_tag", "scheduled-task"),
    NoiseRule("codex-agents-md", "mechanical_prose", "prefix", "# AGENTS.md instructions"),
    NoiseRule(
        "codex-approval-since",
        "mechanical_prose",
        "prefix",
        "The following is the Codex agent history added since your last approval assessment",
    ),
    NoiseRule(
        "codex-approval-whose",
        "mechanical_prose",
        "prefix",
        "The following is the Codex agent history whose request",
    ),
    NoiseRule(
        "claude-compaction",
        "mechanical_prose",
        "prefix",
        "This session is being continued from a previous conversation",
    ),
    NoiseRule("toas-role-stance", "mechanical_prose", "prefix", "## TOAS ROLE & WORKING STANCE"),
    NoiseRule("toas-retry-op", "mechanical_prose", "prefix", "Retry failed operation ("),
    NoiseRule(
        "toas-yaml-ops",
        "mechanical_prose",
        "regex",
        r"^```yaml\s*\n-\s+operation:\s",
        notes="TOAS YAML operation-plan blocks",
    ),
    NoiseRule(
        "claude-omega-eng",
        "mechanical_prose",
        "prefix",
        "You are the engineer for one cycle on omega",
    ),
    NoiseRule(
        "subagent-role-opening",
        "mechanical_prose",
        "regex",
        r"^You are (?:the )?(?:[a-z-]+\s+){0,3}(?:sub)?agent\b",
        notes="Orchestrator role-assignment openings",
    ),
    NoiseRule(
        "subagent-brief-headers",
        "mechanical_prose",
        "regex",
        r"(?:SELECTED ISSUE|YOUR JOB|WRITE SCOPE|RETURN):\s",
        notes="Structured subagent delegation brief headers",
    ),
    NoiseRule(
        "subagent-provenance-trailers",
        "mechanical_prose",
        "regex",
        r"(?:LLM-Model|LLM-Provider|LLM-Agent):\s+\S+",
        notes="Automated provenance trailer instructions",
    ),
    NoiseRule(
        "third-person-tim-brief",
        "mechanical_prose",
        "regex",
        r"\b(?:for Tim|needing Tim)\b.*(?:Unattended run|WRITE SCOPE|SELECTED ISSUE|YOUR JOB)",
        notes="Third-person references to Tim in unattended briefs",
    ),
)


def rules_path(state_root: Path) -> Path:
    return state_root / "noise_rules.json"


def load_rules(state_root: Path) -> list[NoiseRule]:
    """Load rules from noise_rules.json, seeding defaults if absent."""
    path = rules_path(state_root)
    if not path.exists():
        rules = list(DEFAULT_RULES)
        if state_root.exists():
            save_rules(state_root, rules)
        return rules
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [NoiseRule.from_dict(item) for item in raw.get("rules", [])]


def save_rules(state_root: Path, rules: list[NoiseRule]) -> None:
    state_root.mkdir(parents=True, exist_ok=True)
    rules_path(state_root).write_text(
        json.dumps({"rules": [r.to_dict() for r in rules]}, indent=2) + "\n",
        encoding="utf-8",
    )


def add_rule(state_root: Path, rule: NoiseRule) -> list[NoiseRule]:
    rules = load_rules(state_root)
    rules = [r for r in rules if r.id != rule.id]
    rules.append(rule)
    save_rules(state_root, rules)
    return rules


def classify_and_extract_tim_text(
    raw_text: str, rules: list[NoiseRule] | None = None
) -> tuple[TextKind, str]:
    """Strip known tool-result, bundle, and mechanical spans; return (kind, tim_text)."""
    active = list(DEFAULT_RULES) if rules is None else rules
    text = raw_text.strip()
    if not text:
        return "mechanical_prose", ""

    matched_kinds: set[str] = set()
    working = text

    for rule in active:
        if rule.match_type == "xml_tag":
            tag = re.escape(rule.pattern)
            pat = re.compile(rf"<{tag}\b[^>]*>.*?</{tag}>", re.DOTALL | re.IGNORECASE)
            if pat.search(working):
                matched_kinds.add(rule.kind)
                working = pat.sub("", working)
        elif rule.match_type == "result_section" or rule.match_type == "bundle_section":
            working, hit = _strip_markdown_section(working, rule.pattern)
            if hit:
                matched_kinds.add(rule.kind)

    working = working.strip()
    if not working:
        if len(matched_kinds) == 1:
            kind = next(iter(matched_kinds))
            return kind, ""  # type: ignore[return-value]
        return "tool_result" if "tool_result" in matched_kinds else "mechanical_prose", ""

    lowered = working.lower()
    for rule in active:
        if rule.match_type == "prefix" and lowered.startswith(rule.pattern.lower()):
            return rule.kind, ""
        if rule.match_type == "substring" and rule.pattern.lower() in lowered:
            return rule.kind, ""
        if rule.match_type == "regex" and re.search(rule.pattern, working, re.DOTALL):
            return rule.kind, ""

    if matched_kinds:
        return "mixed", working
    return "real_prose", working


def _strip_markdown_section(text: str, header_regex: str) -> tuple[str, bool]:
    lines = text.splitlines()
    out: list[str] = []
    skipping = False
    hit = False
    header_pat = re.compile(header_regex)
    next_heading_pat = re.compile(r"^#{1,3}\s+(?!RESULT\b)")

    for line in lines:
        if header_pat.match(line):
            skipping = True
            hit = True
            continue
        if skipping:
            if next_heading_pat.match(line):
                skipping = False
                out.append(line)
            continue
        out.append(line)

    return "\n".join(out).strip(), hit
