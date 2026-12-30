"""Cross-platform catch-up orchestration, single-flight locking, and distillation loop."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Any, Literal

from transcript_tree.adapters import (
    discover_antigravity_sessions,
    discover_chatgpt_sessions,
    discover_claude_sessions,
    discover_codex_sessions,
    discover_opencode_sessions,
    discover_pi_sessions,
    discover_toas_sessions,
)
from transcript_tree.ledger import InventoryLedger, ScanDiff, file_lock
from transcript_tree.models import normalize_resolution
from transcript_tree.prompts import resolve_prompt_env
from transcript_tree.refinement import next_windows, record_node
from transcript_tree.search import rebuild_search_index
from transcript_tree.toas_config import (
    ResolvedToasTarget,
    select_live_target,
    write_effective_toas_config,
)

CatchupMode = Literal["nightly", "turns"]

DEFAULT_LOG_MAX_BYTES = 5_242_880
_SYSTEM_SEED_PROMPTS = (
    "session-start/backend-deconfliction/no-chatty-wrapper_v1",
    "session-start/backend-deconfliction/no-provider-tools_v1",
)


@dataclass(frozen=True)
class DistillResult:
    """Summary of a distillation run."""

    stage: str
    done_count: int
    status: Literal["ok", "idle", "no_targets"]
    target_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CatchupResult:
    """Summary of a scheduled or manual catch-up run."""

    mode: CatchupMode
    status: Literal["ok", "idle", "skipped_locked", "no_targets"]
    distilled_count: int = 0
    reindexed: bool = False
    scanned: dict[str, Any] | None = None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def default_source_roots(*, home_dir: Path | None = None) -> dict[str, list[Path]]:
    """Return default transcript discovery roots for the current user."""
    home = (home_dir or Path.home()).expanduser()
    return {
        "antigravity": [home / ".gemini" / "antigravity" / "brain"],
        "codex": [home / ".codex" / "sessions", home / ".codex" / "archived_sessions"],
        "claude": [home / ".claude" / "projects"],
        "toas": [home / "Documents"],
        "pi": [home / ".pi" / "agent" / "sessions"],
        "opencode": [home / ".local" / "share" / "opencode" / "opencode.db"],
    }


def scan_sources(
    ledger: InventoryLedger,
    *,
    antigravity_roots: Sequence[Path] = (),
    toas_roots: Sequence[Path] = (),
    codex_roots: Sequence[Path] = (),
    claude_roots: Sequence[Path] = (),
    pi_roots: Sequence[Path] = (),
    opencode_dbs: Sequence[Path] = (),
    chatgpt_roots: Sequence[Path] = (),
) -> ScanDiff:
    """Discover sessions across configured or default source roots and update the ledger."""
    any_explicit = any(
        (
            antigravity_roots,
            toas_roots,
            codex_roots,
            claude_roots,
            pi_roots,
            opencode_dbs,
            chatgpt_roots,
        )
    )
    defaults = default_source_roots() if not any_explicit else {}
    discoverers = (
        (antigravity_roots or defaults.get("antigravity", []), discover_antigravity_sessions),
        (toas_roots or defaults.get("toas", []), discover_toas_sessions),
        (codex_roots or defaults.get("codex", []), discover_codex_sessions),
        (claude_roots or defaults.get("claude", []), discover_claude_sessions),
        (pi_roots or defaults.get("pi", []), discover_pi_sessions),
        (opencode_dbs or defaults.get("opencode", []), discover_opencode_sessions),
        (chatgpt_roots, discover_chatgpt_sessions),
    )
    sessions = []
    turns_by_session = {}
    for roots, discover_fn in discoverers:
        for root in roots:
            found, turns = discover_fn(root)
            sessions.extend(found)
            turns_by_session.update(turns)
    return ledger.record_scan(sessions, turns_by_session)


def rotate_log_file(log_path: Path, *, max_bytes: int = DEFAULT_LOG_MAX_BYTES) -> bool:
    """Rotate ``log_path`` to ``log_path.1`` when its size meets ``max_bytes``."""
    if max_bytes <= 0 or not log_path.is_file():
        return False
    if log_path.stat().st_size < max_bytes:
        return False
    backup_path = log_path.with_name(f"{log_path.name}.1")
    shutil.copyfile(log_path, backup_path)
    log_path.write_bytes(b"")
    return True


class _TeeWriter:
    def __init__(self, *streams: IO[str]) -> None:
        self._streams = streams

    def write(self, data: str) -> int:
        for stream in self._streams:
            stream.write(data)
        return len(data)

    def flush(self) -> None:
        for stream in self._streams:
            stream.flush()


@contextmanager
def open_log_stream(
    log_file: Path | None,
    *,
    tee: bool = False,
    max_bytes: int = DEFAULT_LOG_MAX_BYTES,
    stdout: IO[str] | None = None,
) -> Iterator[IO[str]]:
    """Open an optional rotating log file, optionally teeing to stdout."""
    out = stdout if stdout is not None else sys.stdout
    if log_file is None:
        yield out
        return
    log_file.parent.mkdir(parents=True, exist_ok=True)
    rotate_log_file(log_file, max_bytes=max_bytes)
    with log_file.open("a", encoding="utf-8") as handle:
        if tee:
            yield _TeeWriter(out, handle)  # type: ignore[misc]
        else:
            yield handle


def default_toas_config_path(
    *,
    home_dir: Path | None = None,
    platform: str | None = None,
) -> Path:
    """Return the platform-appropriate default ``transcript-tree/toas.toml`` path."""
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if xdg:
        return Path(xdg).expanduser() / "transcript-tree" / "toas.toml"
    plat = (platform or sys.platform).lower()
    if plat.startswith("win"):
        appdata = os.environ.get("APPDATA", "").strip()
        if appdata:
            return Path(appdata).expanduser() / "transcript-tree" / "toas.toml"
    home = (home_dir or Path.home()).expanduser()
    return home / ".config" / "transcript-tree" / "toas.toml"


def resolve_toas_config_path(
    explicit: Path | None = None,
    *,
    home_dir: Path | None = None,
) -> Path | None:
    """Resolve an explicit, env-configured, or auto-discovered ``toas.toml`` path."""
    if explicit is not None:
        if not explicit.is_file():
            raise FileNotFoundError(f"toas config file not found: {explicit}")
        return explicit.resolve()
    env_cfg = os.environ.get("TRANSCRIPT_TREE_TOAS_CONFIG", "").strip()
    if env_cfg:
        cfg_path = Path(env_cfg).expanduser()
        if not cfg_path.is_file():
            raise FileNotFoundError(f"toas config file not found: {cfg_path}")
        return cfg_path.resolve()
    candidate = default_toas_config_path(home_dir=home_dir)
    if candidate.is_file():
        return candidate.resolve()
    return None


def pending_counts_for_catchup(pending_payload: Mapping[str, Any]) -> dict[str, int]:
    """Compute non-negative pending counts per stage from ``pending_work()`` output."""
    s = pending_payload.get("summary", {})
    turns = max(0, int(s.get("pending_turn_count", 0)))
    sessions = max(0, int(s.get("total_work_sessions", 0)) - int(s.get("done_sessions", 0)))
    days = max(0, int(s.get("pending_day_count", s.get("pending_group_count", 0))))
    weekly = max(0, int(s.get("pending_weekly_count", 0)))
    monthly = max(0, int(s.get("pending_monthly_count", 0)))
    return {
        "turn": turns,
        "session": sessions,
        "day": days,
        "auto": turns + sessions + days,
        "weekly": weekly,
        "monthly": monthly,
    }


def _pending_count_for_stage(pending_payload: Mapping[str, Any], stage: str) -> int:
    counts = pending_counts_for_catchup(pending_payload)
    if stage in ("group", "day"):
        return counts["day"]
    return counts.get(stage, counts["auto"])


def format_eta(seconds: float) -> str:
    """Format an estimated remaining duration concisely."""
    rounded = round(max(0.0, seconds))
    if rounded < 60:
        return f"{rounded}s"
    if rounded < 3600:
        m, s = divmod(rounded, 60)
        return f"{m}m {s}s"
    h, rem = divmod(rounded, 3600)
    return f"{h}h {rem // 60}m"


def build_toas_session_markdown(
    window: Mapping[str, Any],
    prompt_text: str,
    *,
    system_seed: str = "",
) -> str:
    """Render a TOAS session markdown payload with inert tool/TOAS markers."""
    payload_str = (
        json.dumps(window, indent=2)
        .replace("<tool_call>", "[tool_call]")
        .replace("</tool_call>", "[/tool_call]")
        .replace("## TOAS:", "## TOAS_DATA:")
    )
    parts: list[str] = []
    if system_seed.strip():
        parts.append(system_seed.rstrip())
    parts.append(
        f"## TOAS:USER\n[transcript-tree:distillation]\n{prompt_text.rstrip()}\n\n{payload_str}\n"
    )
    return "\n\n".join(parts)


def extract_assistant_summary(raw_output: str) -> str:
    """Extract the non-empty ``## TOAS:ASSISTANT`` section from ``toas step`` output."""
    found = False
    lines: list[str] = []
    for line in raw_output.splitlines():
        if not found:
            if line.startswith("## TOAS:ASSISTANT"):
                found = True
            continue
        if line != "":
            lines.append(line)
    return "\n".join(lines).strip()


def resolve_toas_executable() -> str | None:
    """Locate the ``toas`` CLI executable from ``TOAS_BIN`` or ``PATH``."""
    explicit = os.environ.get("TOAS_BIN", "").strip()
    if explicit:
        return explicit
    return shutil.which("toas")


def fetch_toas_system_seed(toas_bin: str | None) -> str:
    """Fetch optional deconfliction prompts from ``toas prompt``."""
    if not toas_bin:
        return ""
    fragments: list[str] = []
    for prompt_name in _SYSTEM_SEED_PROMPTS:
        proc = subprocess.run(
            [toas_bin, "prompt", prompt_name],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            fragments.append(proc.stdout.strip())
    if not fragments:
        return ""
    return "## TOAS:SYSTEM\n" + "\n".join(fragments) + "\n"


def _build_toas_env(
    target: ResolvedToasTarget | None,
    effective_config: Path | None,
) -> dict[str, str]:
    env = os.environ.copy()
    if target is None or effective_config is None:
        return env
    env["TOAS_CONFIG_OVERRIDE"] = str(effective_config)
    env["TOAS_LLM_BASE_URL"] = target.base_url
    env["TOAS_LLM_MODEL"] = target.model
    if target.provider:
        env["TOAS_LLM_PROVIDER"] = target.provider
    if target.api_key_source == "env" and target.api_key_ref:
        resolved_key = env.get(target.api_key_ref, "")
        if resolved_key:
            env["TOAS_LLM_API_KEY"] = resolved_key
    return env


def _run_toas_step(
    toas_bin: str,
    session_path: Path,
    *,
    target: ResolvedToasTarget | None,
    effective_config: Path | None,
) -> tuple[int, str]:
    proc = subprocess.run(
        [toas_bin, "step", "--session", str(session_path), "-n", "1"],
        env=_build_toas_env(target, effective_config),
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, proc.stdout


def _fallback_summary(window: Mapping[str, Any]) -> str:
    payload = window.get("payload", {})
    head = (payload.get("user_text") if isinstance(payload, Mapping) else str(payload)) or ""
    head = head[:160].replace("\n", " ")
    return (
        f"[fallback] {window['resolution']} {window['target_id']} "
        f"{window['start_turn']}..{window['end_turn']}: {head}"
    )


def _normalize_targets_arg(targets: Sequence[str] | None) -> list[str] | None:
    if targets is None:
        raw_env = os.environ.get("TRANSCRIPT_TREE_TOAS_TARGETS", "").strip()
        items = [raw_env] if raw_env else []
    else:
        items = list(targets)
    parsed: list[str] = []
    for raw in items:
        for part in raw.split(","):
            stripped = part.strip()
            if stripped:
                parsed.append(stripped)
    return parsed or None


def distill_queue(
    ledger: InventoryLedger,
    *,
    stage: str = "auto",
    count: int | None = None,
    scan_interval: int = 300,
    toas_config_file: Path | None = None,
    targets: Sequence[str] | None = None,
    prompts_dir: str | Path | None = None,
    allow_fallback: bool = False,
    window_batch: int | None = None,
    scan_fn: Callable[[InventoryLedger], Any] | None = None,
    output: IO[str] | None = None,
    err_output: IO[str] | None = None,
    monotonic_fn: Callable[[], float] = time.monotonic,
) -> DistillResult:
    """Drain pending distillation windows using ``toas step`` in bounded batches."""
    out = output if output is not None else sys.stdout
    err = err_output if err_output is not None else sys.stderr
    batch_size_cap = (
        window_batch
        if window_batch is not None
        else max(1, int(os.environ.get("TRANSCRIPT_TREE_WINDOW_BATCH", "20")))
    )
    resolved_cfg = resolve_toas_config_path(toas_config_file)
    targets_filter = _normalize_targets_arg(targets)
    toas_bin = resolve_toas_executable()

    with tempfile.TemporaryDirectory(prefix="transcript-tree-distill-") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        effective_cfg: Path | None = None
        active_target: ResolvedToasTarget | None = None
        if resolved_cfg is not None:
            effective_cfg = tmp_dir / "effective-toas.toml"
            active_target, diags = select_live_target(resolved_cfg, targets_filter=targets_filter)
            if active_target is None:
                for diag in diags:
                    print(f"[toas] {diag}", file=err)
                print("[toas] No configured targets are reachable; exiting cleanly.", file=out)
                return DistillResult(stage=stage, done_count=0, status="no_targets")
            write_effective_toas_config(resolved_cfg, effective_cfg, active_target)
            print(
                f"[toas] Using target '{active_target.target_id}' "
                f"({active_target.model} @ {active_target.base_url}).",
                file=out,
            )

        system_seed = fetch_toas_system_seed(toas_bin)
        remaining = _pending_count_for_stage(ledger.pending_work(), stage)
        target_total = min(count, remaining) if count is not None else remaining
        start_t = monotonic_fn()
        last_scan_t = start_t
        done_count = 0
        seq = 0
        sum_next = 0.0
        sum_prep = 0.0
        sum_toas = 0.0
        sum_rec = 0.0
        rescan = scan_fn or scan_sources

        while count is None or done_count < count:
            now_t = monotonic_fn()
            if scan_interval > 0 and (now_t - last_scan_t) >= scan_interval:
                print("[scan] Refreshing transcript inventory...", file=out)
                rescan(ledger)
                last_scan_t = monotonic_fn()
                remaining = _pending_count_for_stage(ledger.pending_work(), stage)
                possible = done_count + remaining
                target_total = min(count, possible) if count is not None else possible

            batch_limit = batch_size_cap
            if count is not None:
                rem_cap = count - done_count
                batch_limit = min(batch_limit, rem_cap)

            t0 = monotonic_fn()
            windows = next_windows(ledger, stage=stage, limit=batch_limit)
            t1 = monotonic_fn()
            if not windows:
                print(f"[{done_count}/{target_total}] Queue idle.", file=out)
                break

            for win in windows:
                if count is not None and done_count >= count:
                    break
                if scan_interval > 0 and (monotonic_fn() - last_scan_t) >= scan_interval:
                    break

                seq += 1
                sess_path = tmp_dir / f"session-{seq}.md"
                _, _, prompt_text = resolve_prompt_env(
                    str(win["resolution"]), prompts_dir=prompts_dir
                )
                sess_path.write_text(
                    build_toas_session_markdown(win, prompt_text, system_seed=system_seed),
                    encoding="utf-8",
                )
                t2 = monotonic_fn()

                if not toas_bin:
                    raise FileNotFoundError("toas executable not found on PATH (or set TOAS_BIN)")

                summary = ""
                for _attempt in range(2):
                    step_rc, step_out = _run_toas_step(
                        toas_bin,
                        sess_path,
                        target=active_target,
                        effective_config=effective_cfg,
                    )
                    summary = extract_assistant_summary(step_out)
                    if step_rc == 0 and summary:
                        break
                    if resolved_cfg is not None and effective_cfg is not None and step_rc != 0:
                        prev_id = active_target.target_id if active_target else ""
                        next_target, diags = select_live_target(
                            resolved_cfg, targets_filter=targets_filter
                        )
                        if next_target is None:
                            for diag in diags:
                                print(f"[toas] {diag}", file=err)
                            print(
                                f"[toas] Active target '{prev_id}' failed and no configured "
                                "targets are reachable; exiting cleanly.",
                                file=out,
                            )
                            return DistillResult(
                                stage=stage,
                                done_count=done_count,
                                status="no_targets",
                                target_id=prev_id or None,
                            )
                        active_target = next_target
                        write_effective_toas_config(resolved_cfg, effective_cfg, active_target)
                        if active_target.target_id != prev_id:
                            print(
                                f"[toas] Switched target '{prev_id}' -> "
                                f"'{active_target.target_id}' "
                                f"({active_target.model} @ {active_target.base_url}).",
                                file=out,
                            )

                if not summary:
                    if not allow_fallback:
                        raise RuntimeError(
                            f"[{done_count}/{target_total}] Empty summary from toas; "
                            "aborting without recording fallback (pass --allow-fallback to opt in)."
                        )
                    summary = _fallback_summary(win)
                    print(
                        f"[{done_count}/{target_total}] Empty summary from toas; "
                        "recorded fallback.",
                        file=err,
                    )
                t3 = monotonic_fn()

                record_node(
                    ledger,
                    resolution=normalize_resolution(str(win["resolution"])),
                    target_id=str(win["target_id"]),
                    start_turn=int(win["start_turn"]),
                    end_turn=int(win["end_turn"]),
                    text=summary,
                    source_hashes=tuple(str(h) for h in win["source_hashes"]),
                )
                t4 = monotonic_fn()
                sess_path.unlink(missing_ok=True)
                done_count += 1

                dn = max(0.0, t1 - t0)
                dp = max(0.0, t2 - t1)
                dt = max(0.0, t3 - t2)
                dr = max(0.0, t4 - t3)
                tot = max(0.0, t4 - t0)
                sum_next += dn
                sum_prep += dp
                sum_toas += dt
                sum_rec += dr
                elapsed = max(0.0, t4 - start_t)
                rate = elapsed / done_count
                rem_target = max(0, target_total - done_count)
                eta_str = format_eta(rate * rem_target)
                print(
                    f"[{done_count}/{target_total}] Recorded ({tot:.2f}s "
                    f"[next={dn:.2f}s prep={dp:.2f}s toas={dt:.2f}s rec={dr:.2f}s], "
                    f"avg {rate:.1f}s/win, ETA ~{eta_str}).",
                    file=out,
                )
                t0 = monotonic_fn()
                t1 = t0

        if done_count > 0:
            tot = max(1e-9, sum_next + sum_prep + sum_toas + sum_rec)
            n = done_count
            print(
                f"[profile] {n} win(s): avg next={sum_next / n:.2f}s ({100 * sum_next / tot:.0f}%) "
                f"prep={sum_prep / n:.2f}s ({100 * sum_prep / tot:.0f}%) "
                f"toas={sum_toas / n:.2f}s ({100 * sum_toas / tot:.0f}%) "
                f"rec={sum_rec / n:.2f}s ({100 * sum_rec / tot:.0f}%)",
                file=out,
            )

    return DistillResult(
        stage=stage,
        done_count=done_count,
        status="ok" if done_count > 0 else "idle",
        target_id=active_target.target_id if active_target else None,
    )


def _read_lock_pid(lock_path: Path) -> str:
    try:
        return lock_path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def run_catchup(
    ledger: InventoryLedger,
    *,
    mode: CatchupMode = "nightly",
    toas_config_file: Path | None = None,
    targets: Sequence[str] | None = None,
    prompts_dir: str | Path | None = None,
    allow_fallback: bool = False,
    scan_interval: int = 300,
    count: int | None = None,
    log_file: Path | None = None,
    tee_log: bool = False,
    log_max_bytes: int = DEFAULT_LOG_MAX_BYTES,
    scan_fn: Callable[[InventoryLedger], ScanDiff] | None = None,
    stdout: IO[str] | None = None,
    err_output: IO[str] | None = None,
) -> CatchupResult:
    """Run a single-flight scheduled or manual catch-up pass across scan -> distill -> reindex."""
    if mode not in ("nightly", "turns"):
        raise ValueError(f"Unsupported catchup mode: {mode!r} (expected 'nightly' or 'turns')")

    resolved_cfg = resolve_toas_config_path(toas_config_file)
    ledger.init()
    lock_path = ledger.state_root / ".catchup.lock"
    do_scan = scan_fn or scan_sources

    with open_log_stream(log_file, tee=tee_log, max_bytes=log_max_bytes, stdout=stdout) as log_out:
        try:
            lock_cm = file_lock(lock_path, blocking=False, record_pid=True)
            lock_cm.__enter__()
        except OSError:
            holder = _read_lock_pid(lock_path)
            pid_note = f" (pid {holder})" if holder else ""
            msg = (
                f"[{_utc_timestamp()}] Another transcript-tree catch-up{pid_note} "
                f"is already running; skipping ({mode})."
            )
            print(msg, file=log_out)
            return CatchupResult(mode=mode, status="skipped_locked", detail=msg)

        try:
            print(
                f"[{_utc_timestamp()}] Starting transcript-tree catch-up ({mode}): "
                f"state_root={ledger.state_root}",
                file=log_out,
            )
            diff = do_scan(ledger)
            counts = pending_counts_for_catchup(ledger.pending_work())
            distilled_total = 0

            if mode == "turns":
                if counts["turn"] == 0:
                    print(
                        f"[{_utc_timestamp()}] No pending turns; skipping distillation.",
                        file=log_out,
                    )
                    print(
                        f"[{_utc_timestamp()}] Completed transcript-tree catch-up (turns).",
                        file=log_out,
                    )
                    return CatchupResult(
                        mode="turns",
                        status="idle",
                        scanned=diff.to_dict(),
                    )
                print(
                    f"[{_utc_timestamp()}] Found {counts['turn']} pending turn(s); "
                    "running distillation (--stage turn).",
                    file=log_out,
                )
                res = distill_queue(
                    ledger,
                    stage="turn",
                    count=count,
                    scan_interval=scan_interval,
                    toas_config_file=resolved_cfg,
                    targets=targets,
                    prompts_dir=prompts_dir,
                    allow_fallback=allow_fallback,
                    scan_fn=do_scan,
                    output=log_out,
                    err_output=err_output,
                )
                distilled_total += res.done_count
                reindexed = False
                if res.done_count > 0:
                    print(
                        f"[{_utc_timestamp()}] Rebuilding search index: "
                        f"{ledger.state_root / 'search.sqlite'}",
                        file=log_out,
                    )
                    rebuild_search_index(ledger)
                    reindexed = True
                print(
                    f"[{_utc_timestamp()}] Completed transcript-tree catch-up (turns).",
                    file=log_out,
                )
                return CatchupResult(
                    mode="turns",
                    status="no_targets" if res.status == "no_targets" else "ok",
                    distilled_count=distilled_total,
                    reindexed=reindexed,
                    scanned=diff.to_dict(),
                )

            pending_total = counts["auto"] + counts["weekly"] + counts["monthly"]
            final_status: Literal["ok", "idle", "no_targets"] = "idle"
            if pending_total == 0:
                print(
                    f"[{_utc_timestamp()}] No pending work; skipping distillation.",
                    file=log_out,
                )
            else:
                final_status = "ok"
                if counts["auto"] > 0:
                    print(
                        f"[{_utc_timestamp()}] Found {counts['auto']} pending item(s); "
                        "running distillation (auto).",
                        file=log_out,
                    )
                    res_auto = distill_queue(
                        ledger,
                        stage="auto",
                        count=count,
                        scan_interval=scan_interval,
                        toas_config_file=resolved_cfg,
                        targets=targets,
                        prompts_dir=prompts_dir,
                        allow_fallback=allow_fallback,
                        scan_fn=do_scan,
                        output=log_out,
                        err_output=err_output,
                    )
                    distilled_total += res_auto.done_count
                    if res_auto.status == "no_targets":
                        final_status = "no_targets"
                    counts = pending_counts_for_catchup(ledger.pending_work())

                for rollup_stage in ("weekly", "monthly"):
                    if final_status == "no_targets" or counts[rollup_stage] <= 0:
                        continue
                    print(
                        f"[{_utc_timestamp()}] Found {counts[rollup_stage]} pending "
                        f"{rollup_stage} rollup(s); running distillation (--stage {rollup_stage}).",
                        file=log_out,
                    )
                    res_r = distill_queue(
                        ledger,
                        stage=rollup_stage,
                        count=count,
                        scan_interval=scan_interval,
                        toas_config_file=resolved_cfg,
                        targets=targets,
                        prompts_dir=prompts_dir,
                        allow_fallback=allow_fallback,
                        scan_fn=do_scan,
                        output=log_out,
                        err_output=err_output,
                    )
                    distilled_total += res_r.done_count
                    if res_r.status == "no_targets":
                        final_status = "no_targets"

            print(
                f"[{_utc_timestamp()}] Rebuilding search index: "
                f"{ledger.state_root / 'search.sqlite'}",
                file=log_out,
            )
            rebuild_search_index(ledger)
            print(
                f"[{_utc_timestamp()}] Completed transcript-tree catch-up (nightly).",
                file=log_out,
            )
            return CatchupResult(
                mode="nightly",
                status=final_status,
                distilled_count=distilled_total,
                reindexed=True,
                scanned=diff.to_dict(),
            )
        finally:
            lock_cm.__exit__(None, None, None)
