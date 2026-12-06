from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

try:
    import tomllib  # type: ignore[import-not-found]
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11 fallback
    tomllib = None


@dataclass(frozen=True)
class ResolvedToasTarget:
    target_id: str
    endpoint_id: str
    base_url: str
    model: str
    api_key_source: str = "env"
    api_key_ref: str = "TOAS_LLM_API_KEY"
    provider: str = ""


def _strip_comment(line: str) -> str:
    in_quote: str | None = None
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_quote == '"':
            escaped = True
            continue
        if ch in ('"', "'"):
            if in_quote is None:
                in_quote = ch
            elif in_quote == ch:
                in_quote = None
            continue
        if ch == "#" and in_quote is None:
            return line[:idx]
    return line


def _split_top_level(text: str, sep: str = ",") -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    in_quote: str | None = None
    escaped = False
    depth_bracket = 0
    depth_brace = 0
    for ch in text:
        if escaped:
            cur.append(ch)
            escaped = False
            continue
        if ch == "\\" and in_quote == '"':
            cur.append(ch)
            escaped = True
            continue
        if ch in ('"', "'"):
            if in_quote is None:
                in_quote = ch
            elif in_quote == ch:
                in_quote = None
            cur.append(ch)
            continue
        if in_quote is None:
            if ch == "[":
                depth_bracket += 1
            elif ch == "]":
                depth_bracket -= 1
            elif ch == "{":
                depth_brace += 1
            elif ch == "}":
                depth_brace -= 1
            elif ch == sep and depth_bracket == 0 and depth_brace == 0:
                part = "".join(cur).strip()
                if part:
                    parts.append(part)
                cur = []
                continue
        cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def _split_key_path(raw: str) -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    in_quote: str | None = None
    escaped = False
    for ch in raw.strip():
        if escaped:
            cur.append(ch)
            escaped = False
            continue
        if ch == "\\" and in_quote == '"':
            escaped = True
            continue
        if ch in ('"', "'"):
            if in_quote is None:
                in_quote = ch
            elif in_quote == ch:
                in_quote = None
            continue
        if ch == "." and in_quote is None:
            parts.append("".join(cur).strip())
            cur = []
            continue
        cur.append(ch)
    parts.append("".join(cur).strip())
    return [p for p in parts if p]


def _parse_toml_value(raw: str) -> Any:
    val = raw.strip()
    if not val:
        return ""
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        inner = val[1:-1]
        if val.startswith('"'):
            return bytes(inner, "utf-8").decode("unicode_escape")
        return inner
    if val == "true":
        return True
    if val == "false":
        return False
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_toml_value(item) for item in _split_top_level(inner, ",")]
    if val.startswith("{") and val.endswith("}"):
        inner = val[1:-1].strip()
        out: dict[str, Any] = {}
        if not inner:
            return out
        for item in _split_top_level(inner, ","):
            k, v = _split_kv(item)
            _set_nested(out, _split_key_path(k), _parse_toml_value(v))
        return out
    try:
        return int(val)
    except ValueError:
        pass
    try:
        return float(val)
    except ValueError:
        pass
    return val


def _split_kv(text: str) -> tuple[str, str]:
    in_quote: str | None = None
    escaped = False
    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_quote == '"':
            escaped = True
            continue
        if ch in ('"', "'"):
            if in_quote is None:
                in_quote = ch
            elif in_quote == ch:
                in_quote = None
            continue
        if ch == "=" and in_quote is None:
            return text[:idx].strip(), text[idx + 1 :].strip()
    raise ValueError(f"Invalid TOML key=value line: {text!r}")


def _set_nested(root: dict[str, Any], path: list[str], value: Any) -> None:
    cur = root
    for key in path[:-1]:
        nxt = cur.get(key)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[key] = nxt
        cur = nxt
    cur[path[-1]] = value


def _bracket_balance(text: str) -> tuple[int, int]:
    in_quote: str | None = None
    escaped = False
    brackets = 0
    braces = 0
    for ch in text:
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_quote == '"':
            escaped = True
            continue
        if ch in ('"', "'"):
            if in_quote is None:
                in_quote = ch
            elif in_quote == ch:
                in_quote = None
            continue
        if in_quote is None:
            if ch == "[":
                brackets += 1
            elif ch == "]":
                brackets -= 1
            elif ch == "{":
                braces += 1
            elif ch == "}":
                braces -= 1
    return brackets, braces


def _fallback_parse_toml(text: str) -> dict[str, Any]:
    root: dict[str, Any] = {}
    current_table: dict[str, Any] = root
    pending = ""

    for raw_line in text.splitlines():
        cleaned = _strip_comment(raw_line).strip()
        if not cleaned:
            continue
        if pending:
            pending = f"{pending} {cleaned}"
        else:
            pending = cleaned

        brackets, braces = _bracket_balance(pending)
        if brackets > 0 or braces > 0:
            continue

        stmt = pending
        pending = ""

        if stmt.startswith("[[") and stmt.endswith("]]"):
            path = _split_key_path(stmt[2:-2])
            cur = root
            for key in path[:-1]:
                nxt = cur.get(key)
                if not isinstance(nxt, dict):
                    nxt = {}
                    cur[key] = nxt
                cur = nxt
            arr = cur.get(path[-1])
            if not isinstance(arr, list):
                arr = []
                cur[path[-1]] = arr
            entry: dict[str, Any] = {}
            arr.append(entry)
            current_table = entry
            continue

        if stmt.startswith("[") and stmt.endswith("]"):
            path = _split_key_path(stmt[1:-1])
            cur = root
            for key in path:
                nxt = cur.get(key)
                if not isinstance(nxt, dict):
                    nxt = {}
                    cur[key] = nxt
                cur = nxt
            current_table = cur
            continue

        k, v = _split_kv(stmt)
        _set_nested(current_table, _split_key_path(k), _parse_toml_value(v))

    return root


def load_toml_file(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    if tomllib is not None:
        data = tomllib.loads(raw)
        return dict(data) if isinstance(data, dict) else {}
    return _fallback_parse_toml(raw)


def _format_toml_key(key: str) -> str:
    if key and all(ch.isalnum() or ch in ("_", "-") for ch in key):
        return key
    return json.dumps(key)


def _format_toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, list):
        return "[" + ", ".join(_format_toml_value(item) for item in value) + "]"
    if isinstance(value, dict):
        pairs = [f"{_format_toml_key(str(k))} = {_format_toml_value(v)}" for k, v in value.items()]
        return "{ " + ", ".join(pairs) + " }"
    return json.dumps(str(value))


def dump_toml(data: Mapping[str, Any]) -> str:
    lines: list[str] = []

    def _emit_table(table: Mapping[str, Any], prefix: list[str]) -> None:
        scalar_items: list[tuple[str, Any]] = []
        subtable_items: list[tuple[str, Mapping[str, Any]]] = []
        for k, v in table.items():
            if isinstance(v, Mapping):
                subtable_items.append((str(k), v))
            else:
                scalar_items.append((str(k), v))

        if prefix and (scalar_items or not subtable_items):
            lines.append("[" + ".".join(_format_toml_key(p) for p in prefix) + "]")
        for k, v in scalar_items:
            lines.append(f"{_format_toml_key(k)} = {_format_toml_value(v)}")
        if prefix and scalar_items:
            lines.append("")
        for k, sub in subtable_items:
            _emit_table(sub, [*prefix, k])

    _emit_table(data, [])
    return "\n".join(lines).rstrip() + "\n"


def write_effective_toas_config(
    source_path: Path,
    dest_path: Path,
    target: ResolvedToasTarget,
) -> None:
    data = load_toml_file(source_path)
    llm = dict(data.get("llm") or {}) if isinstance(data.get("llm"), Mapping) else {}
    # Clear llm.target so toas does not override TOAS_LLM_BASE_URL / TOAS_LLM_MODEL.
    llm["target"] = ""
    llm["base_url"] = target.base_url
    llm["model"] = target.model
    llm["api_key_source"] = target.api_key_source
    llm["api_key_ref"] = target.api_key_ref
    if target.provider:
        llm["provider"] = target.provider
    data["llm"] = llm
    dest_path.write_text(dump_toml(data), encoding="utf-8")


def _normalize_endpoints(llm: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    raw_endpoints = llm.get("endpoints")
    endpoints: dict[str, dict[str, Any]] = {}
    if isinstance(raw_endpoints, list):
        for item in raw_endpoints:
            if not isinstance(item, dict):
                continue
            eid = str(item.get("id", "")).strip()
            if eid:
                endpoints[eid] = item
    elif isinstance(raw_endpoints, dict):
        for key, item in raw_endpoints.items():
            if not isinstance(item, dict):
                continue
            eid = str(item.get("id", key)).strip()
            if eid:
                endpoints[eid] = item
    return endpoints


def _normalize_targets(llm: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    raw_targets = llm.get("targets")
    targets: dict[str, dict[str, Any]] = {}
    if isinstance(raw_targets, dict):
        for key, item in raw_targets.items():
            if not isinstance(item, dict):
                continue
            tid = str(key).strip()
            if tid:
                targets[tid] = item
    elif isinstance(raw_targets, list):
        for item in raw_targets:
            if not isinstance(item, dict):
                continue
            tid = str(item.get("id", "")).strip()
            if tid:
                targets[tid] = item
    return targets


def resolve_toas_targets(
    config_data: Mapping[str, Any],
    *,
    targets_filter: Sequence[str] | None = None,
) -> list[ResolvedToasTarget]:
    llm = config_data.get("llm")
    if not isinstance(llm, Mapping):
        return []

    endpoints = _normalize_endpoints(llm)
    targets = _normalize_targets(llm)

    default_api_key_source = str(llm.get("api_key_source", "env")).strip().lower() or "env"
    default_api_key_ref = (
        str(llm.get("api_key_ref", "TOAS_LLM_API_KEY")).strip() or "TOAS_LLM_API_KEY"
    )
    default_provider = str(llm.get("provider", "")).strip().lower()

    resolved_by_id: dict[str, ResolvedToasTarget] = {}
    for tid, tdata in targets.items():
        endpoint_id = str(tdata.get("endpoint", "")).strip()
        ep = endpoints.get(endpoint_id, {})
        base_url = str(tdata.get("base_url") or ep.get("base_url") or "").strip()
        if not base_url:
            continue

        ep_models = ep.get("models")
        first_ep_model = ""
        if isinstance(ep_models, list) and ep_models:
            first_ep_model = str(ep_models[0]).strip()
        model = str(
            tdata.get("model") or ep.get("default_model") or ep.get("model") or first_ep_model or ""
        ).strip()

        api_key_source = (
            str(tdata.get("api_key_source") or ep.get("api_key_source") or default_api_key_source)
            .strip()
            .lower()
            or "env"
        )
        api_key_ref = (
            str(tdata.get("api_key_ref") or ep.get("api_key_ref") or default_api_key_ref).strip()
            or "TOAS_LLM_API_KEY"
        )
        provider = (
            str(tdata.get("provider") or ep.get("provider") or default_provider).strip().lower()
        )

        resolved_by_id[tid] = ResolvedToasTarget(
            target_id=tid,
            endpoint_id=endpoint_id,
            base_url=base_url,
            model=model,
            api_key_source=api_key_source,
            api_key_ref=api_key_ref,
            provider=provider,
        )

    if not resolved_by_id:
        direct_base_url = str(llm.get("base_url", "")).strip()
        if direct_base_url:
            resolved_by_id["default"] = ResolvedToasTarget(
                target_id="default",
                endpoint_id="default",
                base_url=direct_base_url,
                model=str(llm.get("model", "")).strip(),
                api_key_source=default_api_key_source,
                api_key_ref=default_api_key_ref,
                provider=default_provider,
            )

    if targets_filter:
        ordered: list[ResolvedToasTarget] = []
        seen: set[str] = set()
        for name in targets_filter:
            key = name.strip()
            if key and key not in seen and key in resolved_by_id:
                ordered.append(resolved_by_id[key])
                seen.add(key)
        return ordered

    ordered_default: list[ResolvedToasTarget] = []
    seen_default: set[str] = set()
    primary = str(llm.get("target", "")).strip()
    if primary and primary in resolved_by_id:
        ordered_default.append(resolved_by_id[primary])
        seen_default.add(primary)
    for tid, target in resolved_by_id.items():
        if tid not in seen_default:
            ordered_default.append(target)
            seen_default.add(tid)
    return ordered_default


def _extract_served_model_ids(payload: Any) -> list[str]:
    if not isinstance(payload, dict):
        return []
    raw_items = payload.get("data")
    if not isinstance(raw_items, list):
        raw_items = payload.get("models")
    if not isinstance(raw_items, list):
        return []
    ids: list[str] = []
    for item in raw_items:
        if isinstance(item, dict):
            mid = str(item.get("id", "")).strip()
            if mid:
                ids.append(mid)
        elif isinstance(item, str) and item.strip():
            ids.append(item.strip())
    return ids


def _match_served_model(requested_model: str, served_ids: list[str]) -> str | None:
    if not served_ids:
        return None
    if not requested_model:
        return served_ids[0]
    if requested_model in served_ids:
        return requested_model
    basename = Path(requested_model).name
    if basename in served_ids:
        return basename
    if len(served_ids) == 1:
        return served_ids[0]
    return None


def probe_target(
    target: ResolvedToasTarget,
    *,
    timeout_s: float = 2.0,
    env: Mapping[str, str] | None = None,
) -> tuple[bool, str]:
    ok, detail, _ = _probe_target_with_model(target, timeout_s=timeout_s, env=env)
    return ok, detail


def _probe_target_with_model(
    target: ResolvedToasTarget,
    *,
    timeout_s: float = 2.0,
    env: Mapping[str, str] | None = None,
) -> tuple[bool, str, str | None]:
    env_map = env if env is not None else os.environ
    models_url = target.base_url.rstrip("/") + "/models"
    headers = {"Accept": "application/json"}
    if target.api_key_source == "env" and target.api_key_ref:
        token = env_map.get(target.api_key_ref, "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(models_url, headers=headers, method="GET")
    parsed = urllib.parse.urlparse(models_url)
    try:
        if parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            cm = opener.open(req, timeout=timeout_s)
        else:
            cm = urllib.request.urlopen(req, timeout=timeout_s)
        with cm as resp:
            status = getattr(resp, "status", 200)
            if status < 200 or status >= 300:
                return False, f"HTTP {status} from {models_url}", None
            body = resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError, TimeoutError, ValueError) as exc:
        return False, f"{models_url}: {exc}", None

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        return False, f"{models_url}: invalid JSON ({exc})", None

    served_ids = _extract_served_model_ids(payload)
    if not served_ids:
        return False, f"{models_url}: no models advertised", None

    matched_model = _match_served_model(target.model, served_ids)
    if matched_model is None:
        return False, f"{models_url}: model {target.model!r} not in served {served_ids}", None

    return True, "ok", matched_model


def select_live_target(
    config_path: Path,
    *,
    targets_filter: Sequence[str] | None = None,
    timeout_s: float = 2.0,
    env: Mapping[str, str] | None = None,
) -> tuple[ResolvedToasTarget | None, list[str]]:
    config_data = load_toml_file(config_path)
    candidates = resolve_toas_targets(config_data, targets_filter=targets_filter)
    diagnostics: list[str] = []
    if not candidates:
        diagnostics.append(f"No matching targets found in {config_path}")
        return None, diagnostics

    for candidate in candidates:
        ok, detail, matched_model = _probe_target_with_model(
            candidate, timeout_s=timeout_s, env=env
        )
        if ok:
            if matched_model and matched_model != candidate.model:
                candidate = ResolvedToasTarget(
                    target_id=candidate.target_id,
                    endpoint_id=candidate.endpoint_id,
                    base_url=candidate.base_url,
                    model=matched_model,
                    api_key_source=candidate.api_key_source,
                    api_key_ref=candidate.api_key_ref,
                    provider=candidate.provider,
                )
            return candidate, diagnostics
        diagnostics.append(f"target {candidate.target_id!r} ({candidate.base_url}): {detail}")

    return None, diagnostics


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="transcript_tree.toas_config",
        description="Resolve and probe toas config.toml targets",
    )
    parser.add_argument("--config", type=Path, required=True, help="Path to toas config.toml")
    parser.add_argument(
        "--targets",
        action="append",
        default=[],
        help="Optional comma-separated target IDs in priority order",
    )
    parser.add_argument("--timeout", type=float, default=2.0, help="Probe timeout in seconds")
    parser.add_argument(
        "--write-effective-config",
        type=Path,
        default=None,
        help="Write a non-mutating effective toas config with llm.target cleared",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON result")
    args = parser.parse_args(argv)

    if not args.config.is_file():
        msg = f"toas config file not found: {args.config}"
        if args.json:
            print(json.dumps({"status": "error", "target": None, "diagnostics": [msg]}))
        else:
            print(msg, file=sys.stderr)
        return 2

    targets_filter: list[str] = []
    for raw in args.targets:
        for part in raw.split(","):
            stripped = part.strip()
            if stripped:
                targets_filter.append(stripped)

    target, diagnostics = select_live_target(
        args.config,
        targets_filter=targets_filter or None,
        timeout_s=args.timeout,
    )

    if target is not None and args.write_effective_config is not None:
        write_effective_toas_config(args.config, args.write_effective_config, target)

    if args.json:
        payload = {
            "status": "ok" if target is not None else "none_up",
            "target": asdict(target) if target is not None else None,
            "diagnostics": diagnostics,
        }
        print(json.dumps(payload))
        return 0

    if target is None:
        for diag in diagnostics:
            print(diag, file=sys.stderr)
        return 1

    print(json.dumps(asdict(target)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
