"""Cross-platform scheduled catch-up service installer across launchd, systemd, and Windows."""

from __future__ import annotations

import getpass
import os
import plistlib
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal
from xml.sax.saxutils import escape as xml_escape

ServiceBackend = Literal["launchd", "systemd", "windows"]
JobKind = Literal["nightly", "turns"]

DEFAULT_TURNS_MINUTE = 5
DEFAULT_NIGHTLY_HOUR = 23
DEFAULT_NIGHTLY_HOURS: tuple[int, ...] = (7, 15, 23)
DEFAULT_NIGHTLY_MINUTE = 20

_VALID_BACKENDS = {"auto", "launchd", "systemd", "windows"}
_SYSTEMD_NAMES: dict[JobKind, str] = {
    "nightly": "transcript-tree-catchup",
    "turns": "transcript-tree-turns",
}
_WINDOWS_TASKS: dict[JobKind, str] = {
    "nightly": "TranscriptTreeCatchup",
    "turns": "TranscriptTreeTurns",
}
_LAUNCHD_SUFFIXES: dict[JobKind, str] = {
    "nightly": "catchup",
    "turns": "turns",
}


@dataclass(frozen=True)
class ServiceActionResult:
    """Structured result of a service install, uninstall, or status check."""

    job: JobKind
    action: str
    backend: ServiceBackend
    name: str
    target: str
    installed: bool
    active: bool | None = None
    dry_run: bool = False
    rendered: str = ""
    commands: tuple[str, ...] = ()
    detail: str = ""

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable representation."""
        data = asdict(self)
        data["commands"] = list(self.commands)
        return data


def detect_service_backend(platform: str | None = None) -> ServiceBackend:
    """Detect the native user-service backend for the current OS."""
    plat = (platform or sys.platform).lower()
    if plat == "darwin":
        return "launchd"
    if plat.startswith("win"):
        return "windows"
    return "systemd"


def resolve_backend(backend: str = "auto", *, platform: str | None = None) -> ServiceBackend:
    """Validate and resolve a requested service backend name."""
    norm = backend.strip().lower()
    if norm not in _VALID_BACKENDS:
        raise ValueError(f"Unsupported service backend: {backend!r}")
    if norm == "auto":
        return detect_service_backend(platform=platform)
    return norm  # type: ignore[return-value]


def resolve_jobs(job: str = "all") -> tuple[JobKind, ...]:
    """Resolve a job selector (``all``, ``nightly``, ``catchup``, or ``turns``)."""
    norm = job.strip().lower()
    if norm == "all":
        return ("nightly", "turns")
    if norm in ("nightly", "catchup"):
        return ("nightly",)
    if norm == "turns":
        return ("turns",)
    raise ValueError(f"Unsupported service job selector: {job!r}")


def validate_minute(minute: int) -> int:
    """Validate a schedule minute offset (0-59)."""
    if minute < 0 or minute > 59:
        raise ValueError(f"Minute must be between 0 and 59, got {minute}")
    return minute


def validate_hour(hour: int) -> int:
    """Validate a schedule hour (0-23)."""
    if hour < 0 or hour > 23:
        raise ValueError(f"Hour must be between 0 and 23, got {hour}")
    return hour


def validate_hours(hours: Sequence[int]) -> tuple[int, ...]:
    """Validate a non-empty sequence of schedule hours (0-23), sorted and deduplicated."""
    if not hours:
        raise ValueError("At least one schedule hour is required")
    return tuple(sorted({validate_hour(h) for h in hours}))


def parse_hours(raw: str) -> tuple[int, ...]:
    """Parse a comma-separated list of schedule hours (0-23)."""
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if not parts:
        raise ValueError(f"Invalid hours list: {raw!r}")
    parsed: list[int] = []
    for part in parts:
        try:
            parsed.append(int(part))
        except ValueError as exc:
            raise ValueError(f"Invalid hour value: {part!r}") from exc
    return validate_hours(parsed)


def _resolve_nightly_hours(
    nightly_hours: Sequence[int] | None,
    nightly_hour: int | None,
) -> tuple[int, ...]:
    if nightly_hours is not None:
        return validate_hours(nightly_hours)
    if nightly_hour is not None:
        return (validate_hour(nightly_hour),)
    return DEFAULT_NIGHTLY_HOURS


def sanitize_label_part(raw: str) -> str:
    """Normalize a host or user name into a reverse-DNS-safe launchd label segment."""
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", raw.strip().lower()).strip("-")
    return cleaned or "local"


def default_launchd_label(
    job: JobKind,
    *,
    host: str | None = None,
    user: str | None = None,
) -> str:
    """Build a deterministic per-host, per-user launchd label for ``job``."""
    raw_host = host or os.environ.get("LAUNCHD_HOSTNAME") or socket.gethostname().split(".", 1)[0]
    raw_user = user or os.environ.get("LAUNCHD_USER") or os.environ.get("USER") or getpass.getuser()
    suffix = _LAUNCHD_SUFFIXES[job]
    return (
        f"local.{sanitize_label_part(raw_host)}.{sanitize_label_part(raw_user)}"
        f".transcript-tree.{suffix}"
    )


def resolve_transcript_tree_command(explicit_bin: str | None = None) -> list[str]:
    """Resolve the executable invocation used by scheduled catch-up jobs."""
    if explicit_bin:
        return [str(Path(explicit_bin).expanduser().resolve())]
    env_bin = os.environ.get("TRANSCRIPT_TREE_BIN", "").strip()
    if env_bin:
        return [str(Path(env_bin).expanduser().resolve())]
    argv0 = Path(sys.argv[0]) if sys.argv and sys.argv[0] else None
    if argv0 and argv0.name in {"transcript-tree", "transcript-tree.exe"} and argv0.is_file():
        return [str(argv0.resolve())]
    which_bin = shutil.which("transcript-tree")
    if which_bin:
        return [str(Path(which_bin).resolve())]
    exe_dir = Path(sys.executable).resolve().parent
    for candidate_name in ("transcript-tree", "transcript-tree.exe"):
        candidate = exe_dir / candidate_name
        if candidate.is_file():
            return [str(candidate)]
    return [str(Path(sys.executable).resolve()), "-m", "transcript_tree"]


def _systemd_quote(arg: str) -> str:
    if arg and re.fullmatch(r"[A-Za-z0-9_./:@=+-]+", arg):
        return arg
    escaped = arg.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'"{escaped}"'


def _windows_quote(arg: str) -> str:
    if arg and not any(ch in arg for ch in ' \t"'):
        return arg
    return '"' + arg.replace('"', '\\"') + '"'


def _catchup_cli_args(
    *,
    job: JobKind,
    state_root: Path,
    log_path: Path | None = None,
    tee_log: bool = False,
) -> list[str]:
    args = ["catchup", "--mode", job, "--state-root", str(state_root)]
    if log_path is not None:
        args.extend(["--log-file", str(log_path)])
        if tee_log:
            args.append("--tee-log")
    return args


def render_launchd_plist(
    *,
    job: JobKind,
    label: str,
    command: list[str],
    state_root: Path,
    working_dir: Path,
    home_dir: Path,
    log_path: Path,
    turns_minute: int = DEFAULT_TURNS_MINUTE,
    nightly_hour: int | None = None,
    nightly_hours: Sequence[int] | None = None,
    nightly_minute: int = DEFAULT_NIGHTLY_MINUTE,
) -> str:
    """Render a macOS launchd user-agent plist for ``transcript-tree catchup``."""
    full_args = [
        *command,
        *_catchup_cli_args(job=job, state_root=state_root, log_path=log_path),
    ]
    arg_lines = "\n".join(f"        <string>{xml_escape(part)}</string>" for part in full_args)
    path_env = (
        f"{home_dir}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    )
    if job == "turns":
        minute_val = validate_minute(turns_minute)
        calendar_block = (
            "    <key>StartCalendarInterval</key>\n"
            "    <dict>\n"
            "        <key>Minute</key>\n"
            f"        <integer>{minute_val}</integer>\n"
            "    </dict>\n\n"
        )
    else:
        hours_val = _resolve_nightly_hours(nightly_hours, nightly_hour)
        minute_val = validate_minute(nightly_minute)
        if len(hours_val) == 1:
            calendar_block = (
                "    <key>StartCalendarInterval</key>\n"
                "    <dict>\n"
                "        <key>Hour</key>\n"
                f"        <integer>{hours_val[0]}</integer>\n"
                "        <key>Minute</key>\n"
                f"        <integer>{minute_val}</integer>\n"
                "    </dict>\n\n"
            )
        else:
            entries = "\n".join(
                "        <dict>\n"
                "            <key>Hour</key>\n"
                f"            <integer>{h}</integer>\n"
                "            <key>Minute</key>\n"
                f"            <integer>{minute_val}</integer>\n"
                "        </dict>"
                for h in hours_val
            )
            calendar_block = (
                f"    <key>StartCalendarInterval</key>\n    <array>\n{entries}\n    </array>\n\n"
            )

    rendered = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n'
        "<dict>\n"
        "    <key>Label</key>\n"
        f"    <string>{xml_escape(label)}</string>\n\n"
        "    <key>ProgramArguments</key>\n"
        "    <array>\n"
        f"{arg_lines}\n"
        "    </array>\n\n"
        "    <key>WorkingDirectory</key>\n"
        f"    <string>{xml_escape(str(working_dir))}</string>\n\n"
        "    <key>EnvironmentVariables</key>\n"
        "    <dict>\n"
        "        <key>HOME</key>\n"
        f"        <string>{xml_escape(str(home_dir))}</string>\n"
        "        <key>PATH</key>\n"
        f"        <string>{xml_escape(path_env)}</string>\n"
        "    </dict>\n\n"
        f"{calendar_block}"
        "    <key>StandardOutPath</key>\n"
        f"    <string>{xml_escape(str(log_path))}</string>\n\n"
        "    <key>StandardErrorPath</key>\n"
        f"    <string>{xml_escape(str(log_path))}</string>\n"
        "</dict>\n"
        "</plist>\n"
    )
    plistlib.loads(rendered.encode("utf-8"))
    return rendered


def render_systemd_service(
    *,
    job: JobKind,
    command: list[str],
    state_root: Path,
    working_dir: Path,
) -> str:
    """Render a Linux systemd user oneshot service unit for ``transcript-tree catchup``."""
    full_args = [*command, *_catchup_cli_args(job=job, state_root=state_root)]
    exec_start = " ".join(_systemd_quote(part) for part in full_args)
    return (
        "[Unit]\n"
        f"Description=transcript-tree scheduled catch-up ({job})\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"WorkingDirectory={_systemd_quote(str(working_dir))}\n"
        f"ExecStart={exec_start}\n"
    )


def render_systemd_timer(
    *,
    job: JobKind,
    service_unit: str,
    turns_minute: int = DEFAULT_TURNS_MINUTE,
    nightly_hour: int | None = None,
    nightly_hours: Sequence[int] | None = None,
    nightly_minute: int = DEFAULT_NIGHTLY_MINUTE,
) -> str:
    """Render a Linux systemd user timer unit triggering ``service_unit``."""
    if job == "turns":
        minute_val = validate_minute(turns_minute)
        on_calendar = f"*-*-* *:{minute_val:02d}:00"
        desc = "Hourly transcript-tree turns catch-up timer"
    else:
        hours_val = _resolve_nightly_hours(nightly_hours, nightly_hour)
        minute_val = validate_minute(nightly_minute)
        hours_spec = ",".join(f"{h:02d}" for h in hours_val)
        on_calendar = f"*-*-* {hours_spec}:{minute_val:02d}:00"
        desc = "Scheduled transcript-tree catch-up timer"
    return (
        "[Unit]\n"
        f"Description={desc}\n\n"
        "[Timer]\n"
        f"OnCalendar={on_calendar}\n"
        "Persistent=true\n"
        f"Unit={service_unit}\n\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )


def render_windows_task_xml(
    *,
    job: JobKind,
    command: list[str],
    state_root: Path,
    working_dir: Path,
    log_path: Path,
    turns_minute: int = DEFAULT_TURNS_MINUTE,
    nightly_hour: int | None = None,
    nightly_hours: Sequence[int] | None = None,
    nightly_minute: int = DEFAULT_NIGHTLY_MINUTE,
    encoding: str = "UTF-8",
) -> str:
    """Render a Windows Task Scheduler XML definition for ``transcript-tree catchup``."""
    executable = command[0]
    extra_args = [
        *command[1:],
        *_catchup_cli_args(job=job, state_root=state_root, log_path=log_path, tee_log=True),
    ]
    arguments = " ".join(_windows_quote(part) for part in extra_args)
    if job == "turns":
        minute_val = validate_minute(turns_minute)
        triggers_xml = (
            "    <CalendarTrigger>\n"
            "      <Repetition>\n"
            "        <Interval>PT1H</Interval>\n"
            "        <StopAtDurationEnd>false</StopAtDurationEnd>\n"
            "      </Repetition>\n"
            f"      <StartBoundary>2026-01-01T00:{minute_val:02d}:00</StartBoundary>\n"
            "      <Enabled>true</Enabled>\n"
            "      <ScheduleByDay>\n"
            "        <DaysInterval>1</DaysInterval>\n"
            "      </ScheduleByDay>\n"
            "    </CalendarTrigger>"
        )
    else:
        hours_val = _resolve_nightly_hours(nightly_hours, nightly_hour)
        minute_val = validate_minute(nightly_minute)
        triggers_xml = "\n".join(
            "    <CalendarTrigger>\n"
            f"      <StartBoundary>2026-01-01T{h:02d}:{minute_val:02d}:00</StartBoundary>\n"
            "      <Enabled>true</Enabled>\n"
            "      <ScheduleByDay>\n"
            "        <DaysInterval>1</DaysInterval>\n"
            "      </ScheduleByDay>\n"
            "    </CalendarTrigger>"
            for h in hours_val
        )

    return (
        f'<?xml version="1.0" encoding="{xml_escape(encoding)}"?>\n'
        '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
        "  <Triggers>\n"
        f"{triggers_xml}\n"
        "  </Triggers>\n"
        "  <Principals>\n"
        '    <Principal id="Author">\n'
        "      <LogonType>InteractiveToken</LogonType>\n"
        "      <RunLevel>LeastPrivilege</RunLevel>\n"
        "    </Principal>\n"
        "  </Principals>\n"
        "  <Settings>\n"
        "    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\n"
        "    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n"
        "    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n"
        "    <StartWhenAvailable>true</StartWhenAvailable>\n"
        "    <Enabled>true</Enabled>\n"
        "  </Settings>\n"
        '  <Actions Context="Author">\n'
        "    <Exec>\n"
        f"      <Command>{xml_escape(executable)}</Command>\n"
        f"      <Arguments>{xml_escape(arguments)}</Arguments>\n"
        f"      <WorkingDirectory>{xml_escape(str(working_dir))}</WorkingDirectory>\n"
        "    </Exec>\n"
        "  </Actions>\n"
        "</Task>\n"
    )


def _systemd_user_dir(home_dir: Path) -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else (home_dir / ".config")
    return base / "systemd" / "user"


def _run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=15.0,
        check=False,
    )


def _service_target_and_name(
    resolved_backend: ServiceBackend,
    *,
    job: JobKind,
    home_dir: Path,
) -> tuple[str, Path]:
    if resolved_backend == "launchd":
        label = default_launchd_label(job)
        agents_dir = Path(
            os.environ.get("LAUNCHD_AGENTS_DIR") or (home_dir / "Library" / "LaunchAgents")
        ).expanduser()
        return label, agents_dir / f"{label}.plist"
    if resolved_backend == "systemd":
        base_name = _SYSTEMD_NAMES[job]
        return f"{base_name}.timer", _systemd_user_dir(home_dir) / f"{base_name}.timer"
    task_name = _WINDOWS_TASKS[job]
    return task_name, Path(task_name)


def _install_one(
    *,
    job: JobKind,
    resolved_backend: ServiceBackend,
    command: list[str],
    resolved_state: Path,
    work_dir: Path,
    home: Path,
    turns_minute: int,
    nightly_hours: tuple[int, ...],
    nightly_minute: int,
    dry_run: bool,
) -> ServiceActionResult:
    svc_name, target_path = _service_target_and_name(
        resolved_backend,
        job=job,
        home_dir=home,
    )
    log_stem = "transcript-tree-turns.log" if job == "turns" else "transcript-tree-catchup.log"

    if resolved_backend == "launchd":
        logs_dir = Path(
            os.environ.get("LAUNCHD_LOGS_DIR") or (home / "Library" / "Logs")
        ).expanduser()
        log_path = logs_dir / log_stem
        rendered = render_launchd_plist(
            job=job,
            label=svc_name,
            command=command,
            state_root=resolved_state,
            working_dir=work_dir,
            home_dir=home,
            log_path=log_path,
            turns_minute=turns_minute,
            nightly_hours=nightly_hours,
            nightly_minute=nightly_minute,
        )
        uid = os.getuid() if hasattr(os, "getuid") else 0
        cmds = [
            ["launchctl", "bootout", f"gui/{uid}/{svc_name}"],
            ["launchctl", "bootstrap", f"gui/{uid}", str(target_path)],
        ]
        cmd_strs = tuple(shlex.join(c) for c in cmds)
        if dry_run:
            return ServiceActionResult(
                job=job,
                action="install",
                backend="launchd",
                name=svc_name,
                target=str(target_path),
                installed=target_path.is_file(),
                dry_run=True,
                rendered=rendered,
                commands=cmd_strs,
            )
        target_path.parent.mkdir(parents=True, exist_ok=True)
        logs_dir.mkdir(parents=True, exist_ok=True)
        target_path.write_text(rendered, encoding="utf-8")
        target_path.chmod(0o644)
        _run_cmd(cmds[0])
        proc = _run_cmd(cmds[1])
        if proc.returncode != 0:
            err = proc.stderr.strip() or f"launchctl bootstrap failed ({proc.returncode})"
            raise RuntimeError(err)
        return ServiceActionResult(
            job=job,
            action="install",
            backend="launchd",
            name=svc_name,
            target=str(target_path),
            installed=True,
            active=True,
            rendered=rendered,
            commands=cmd_strs,
            detail=f"Installed and bootstrapped {svc_name}",
        )

    if resolved_backend == "systemd":
        base_name = _SYSTEMD_NAMES[job]
        service_name = f"{base_name}.service"
        service_path = target_path.with_name(service_name)
        service_text = render_systemd_service(
            job=job,
            command=command,
            state_root=resolved_state,
            working_dir=work_dir,
        )
        timer_text = render_systemd_timer(
            job=job,
            service_unit=service_name,
            turns_minute=turns_minute,
            nightly_hours=nightly_hours,
            nightly_minute=nightly_minute,
        )
        rendered = f"# {service_name}\n{service_text}\n# {svc_name}\n{timer_text}"
        cmds = [
            ["systemctl", "--user", "daemon-reload"],
            ["systemctl", "--user", "enable", "--now", svc_name],
        ]
        cmd_strs = tuple(shlex.join(c) for c in cmds)
        if dry_run:
            return ServiceActionResult(
                job=job,
                action="install",
                backend="systemd",
                name=svc_name,
                target=str(target_path),
                installed=target_path.is_file() and service_path.is_file(),
                dry_run=True,
                rendered=rendered,
                commands=cmd_strs,
            )
        target_path.parent.mkdir(parents=True, exist_ok=True)
        service_path.write_text(service_text, encoding="utf-8")
        service_path.chmod(0o644)
        target_path.write_text(timer_text, encoding="utf-8")
        target_path.chmod(0o644)
        for cmd in cmds:
            proc = _run_cmd(cmd)
            if proc.returncode != 0:
                raise RuntimeError(
                    proc.stderr.strip() or f"{' '.join(cmd)} failed ({proc.returncode})"
                )
        return ServiceActionResult(
            job=job,
            action="install",
            backend="systemd",
            name=svc_name,
            target=str(target_path),
            installed=True,
            active=True,
            rendered=rendered,
            commands=cmd_strs,
            detail=f"Installed and enabled {svc_name}",
        )

    log_path = resolved_state / log_stem
    rendered_preview = render_windows_task_xml(
        job=job,
        command=command,
        state_root=resolved_state,
        working_dir=work_dir,
        log_path=log_path,
        turns_minute=turns_minute,
        nightly_hours=nightly_hours,
        nightly_minute=nightly_minute,
        encoding="UTF-16",
    )
    xml_tmp = home / f".{log_stem[:-4]}-task.xml"
    cmds = [["schtasks", "/Create", "/TN", svc_name, "/XML", str(xml_tmp), "/F"]]
    cmd_strs = tuple(" ".join(c) for c in cmds)
    if dry_run:
        return ServiceActionResult(
            job=job,
            action="install",
            backend="windows",
            name=svc_name,
            target=svc_name,
            installed=False,
            dry_run=True,
            rendered=rendered_preview,
            commands=cmd_strs,
        )

    with tempfile.NamedTemporaryFile(
        mode="wb",
        suffix=".xml",
        prefix="transcript-tree-task-",
        delete=False,
    ) as handle:
        temp_xml_path = Path(handle.name)
        handle.write(rendered_preview.encode("utf-16"))
    try:
        create_cmd = ["schtasks", "/Create", "/TN", svc_name, "/XML", str(temp_xml_path), "/F"]
        proc = _run_cmd(create_cmd)
        if proc.returncode != 0:
            err = (
                proc.stderr.strip()
                or proc.stdout.strip()
                or f"schtasks /Create failed ({proc.returncode})"
            )
            raise RuntimeError(err)
        return ServiceActionResult(
            job=job,
            action="install",
            backend="windows",
            name=svc_name,
            target=svc_name,
            installed=True,
            active=True,
            rendered=rendered_preview,
            commands=(" ".join(create_cmd),),
            detail=f"Registered Windows scheduled task {svc_name}",
        )
    finally:
        temp_xml_path.unlink(missing_ok=True)


def install_services(
    *,
    backend: str = "auto",
    job: str = "all",
    explicit_bin: str | None = None,
    state_root: Path | None = None,
    working_dir: Path | None = None,
    home_dir: Path | None = None,
    turns_minute: int = DEFAULT_TURNS_MINUTE,
    nightly_hour: int | None = None,
    nightly_hours: Sequence[int] | None = None,
    nightly_minute: int = DEFAULT_NIGHTLY_MINUTE,
    dry_run: bool = False,
    platform: str | None = None,
) -> list[ServiceActionResult]:
    """Install or preview scheduled ``transcript-tree`` catch-up jobs for the active OS."""
    resolved_backend = resolve_backend(backend, platform=platform)
    jobs = resolve_jobs(job)
    validate_minute(turns_minute)
    resolved_hours = _resolve_nightly_hours(nightly_hours, nightly_hour)
    validate_minute(nightly_minute)
    home = (home_dir or Path.home()).expanduser().resolve()
    resolved_state = (
        state_root
        or Path(
            os.environ.get("TRANSCRIPT_TREE_STATE_ROOT")
            or (home / ".local" / "state" / "transcript-tree")
        )
    ).expanduser()
    work_dir = (
        working_dir or Path(os.environ.get("TRANSCRIPT_TREE_WORKING_DIR") or (home / "Documents"))
    ).expanduser()
    command = resolve_transcript_tree_command(explicit_bin)

    return [
        _install_one(
            job=job_kind,
            resolved_backend=resolved_backend,
            command=command,
            resolved_state=resolved_state,
            work_dir=work_dir,
            home=home,
            turns_minute=turns_minute,
            nightly_hours=resolved_hours,
            nightly_minute=nightly_minute,
            dry_run=dry_run,
        )
        for job_kind in jobs
    ]


def _uninstall_one(
    *,
    job: JobKind,
    resolved_backend: ServiceBackend,
    home: Path,
    dry_run: bool,
) -> ServiceActionResult:
    svc_name, target_path = _service_target_and_name(
        resolved_backend,
        job=job,
        home_dir=home,
    )

    if resolved_backend == "launchd":
        uid = os.getuid() if hasattr(os, "getuid") else 0
        cmds = [["launchctl", "bootout", f"gui/{uid}/{svc_name}"]]
        cmd_strs = tuple(shlex.join(c) for c in cmds)
        if dry_run:
            return ServiceActionResult(
                job=job,
                action="uninstall",
                backend="launchd",
                name=svc_name,
                target=str(target_path),
                installed=target_path.is_file(),
                dry_run=True,
                commands=cmd_strs,
            )
        _run_cmd(cmds[0])
        target_path.unlink(missing_ok=True)
        return ServiceActionResult(
            job=job,
            action="uninstall",
            backend="launchd",
            name=svc_name,
            target=str(target_path),
            installed=False,
            active=False,
            commands=cmd_strs,
            detail=f"Uninstalled {svc_name}",
        )

    if resolved_backend == "systemd":
        base_name = _SYSTEMD_NAMES[job]
        service_path = target_path.with_name(f"{base_name}.service")
        cmds = [
            ["systemctl", "--user", "disable", "--now", svc_name],
            ["systemctl", "--user", "daemon-reload"],
        ]
        cmd_strs = tuple(shlex.join(c) for c in cmds)
        if dry_run:
            return ServiceActionResult(
                job=job,
                action="uninstall",
                backend="systemd",
                name=svc_name,
                target=str(target_path),
                installed=target_path.is_file() and service_path.is_file(),
                dry_run=True,
                commands=cmd_strs,
            )
        _run_cmd(cmds[0])
        target_path.unlink(missing_ok=True)
        service_path.unlink(missing_ok=True)
        _run_cmd(cmds[1])
        return ServiceActionResult(
            job=job,
            action="uninstall",
            backend="systemd",
            name=svc_name,
            target=str(target_path),
            installed=False,
            active=False,
            commands=cmd_strs,
            detail=f"Uninstalled {svc_name}",
        )

    cmds = [
        ["schtasks", "/End", "/TN", svc_name],
        ["schtasks", "/Delete", "/TN", svc_name, "/F"],
    ]
    cmd_strs = tuple(" ".join(c) for c in cmds)
    if dry_run:
        return ServiceActionResult(
            job=job,
            action="uninstall",
            backend="windows",
            name=svc_name,
            target=svc_name,
            installed=False,
            dry_run=True,
            commands=cmd_strs,
        )
    _run_cmd(cmds[0])
    _run_cmd(cmds[1])
    return ServiceActionResult(
        job=job,
        action="uninstall",
        backend="windows",
        name=svc_name,
        target=svc_name,
        installed=False,
        active=False,
        commands=cmd_strs,
        detail=f"Deleted Windows scheduled task {svc_name}",
    )


def uninstall_services(
    *,
    backend: str = "auto",
    job: str = "all",
    home_dir: Path | None = None,
    dry_run: bool = False,
    platform: str | None = None,
) -> list[ServiceActionResult]:
    """Stop and remove installed ``transcript-tree`` scheduled catch-up jobs."""
    resolved_backend = resolve_backend(backend, platform=platform)
    jobs = resolve_jobs(job)
    home = (home_dir or Path.home()).expanduser().resolve()
    return [
        _uninstall_one(
            job=job_kind,
            resolved_backend=resolved_backend,
            home=home,
            dry_run=dry_run,
        )
        for job_kind in jobs
    ]


def _status_one(
    *,
    job: JobKind,
    resolved_backend: ServiceBackend,
    home: Path,
) -> ServiceActionResult:
    svc_name, target_path = _service_target_and_name(
        resolved_backend,
        job=job,
        home_dir=home,
    )

    if resolved_backend == "launchd":
        uid = os.getuid() if hasattr(os, "getuid") else 0
        installed = target_path.is_file()
        proc = _run_cmd(["launchctl", "print", f"gui/{uid}/{svc_name}"])
        active = proc.returncode == 0
        detail = "active" if active else ("installed (stopped)" if installed else "not installed")
        return ServiceActionResult(
            job=job,
            action="status",
            backend="launchd",
            name=svc_name,
            target=str(target_path),
            installed=installed,
            active=active,
            detail=detail,
        )

    if resolved_backend == "systemd":
        base_name = _SYSTEMD_NAMES[job]
        service_path = target_path.with_name(f"{base_name}.service")
        installed = target_path.is_file() and service_path.is_file()
        proc = _run_cmd(["systemctl", "--user", "is-active", svc_name])
        active = proc.returncode == 0 and proc.stdout.strip() == "active"
        return ServiceActionResult(
            job=job,
            action="status",
            backend="systemd",
            name=svc_name,
            target=str(target_path),
            installed=installed,
            active=active,
            detail=proc.stdout.strip() or ("installed" if installed else "not installed"),
        )

    proc = _run_cmd(["schtasks", "/Query", "/TN", svc_name, "/FO", "CSV", "/NH"])
    installed = proc.returncode == 0 and bool(proc.stdout.strip())
    active = (
        ("ready" in proc.stdout.lower() or "running" in proc.stdout.lower()) if installed else False
    )
    return ServiceActionResult(
        job=job,
        action="status",
        backend="windows",
        name=svc_name,
        target=svc_name,
        installed=installed,
        active=active,
        detail=proc.stdout.strip() or "not installed",
    )


def services_status(
    *,
    backend: str = "auto",
    job: str = "all",
    home_dir: Path | None = None,
    platform: str | None = None,
) -> list[ServiceActionResult]:
    """Check whether ``transcript-tree`` scheduled catch-up jobs are installed and active."""
    resolved_backend = resolve_backend(backend, platform=platform)
    jobs = resolve_jobs(job)
    home = (home_dir or Path.home()).expanduser().resolve()
    return [
        _status_one(
            job=job_kind,
            resolved_backend=resolved_backend,
            home=home,
        )
        for job_kind in jobs
    ]
