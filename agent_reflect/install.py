"""The scheduled runs: the nightly reflect and the consolidate (launched nightly, weekly work).

macOS gets two launchd agents; Linux and WSL get two systemd user timers with the same times.
"""
from __future__ import annotations

import os
import plistlib
import re
import subprocess
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

from . import host
from .config import Config
from .ledger import load_state, run_lock, save_state, snapshot_baseline
from .transcript import list_transcripts

LABELS = {"reflect": "local.agent-reflect.reflect", "consolidate": "local.agent-reflect.consolidate"}
# consolidate is launched daily (and at login); is_due gates the real work to weekly, so
# neither a closed lid nor a reflect holding the lock pushes it back a week, and an aborted
# run retries the next night instead of every hour.
SCHEDULE = {"reflect": {"StartCalendarInterval": {"Hour": 3, "Minute": 30}},
            "consolidate": {"StartCalendarInterval": {"Hour": 4, "Minute": 30}}}
# Under systemd the scheduled run says so itself: its parent is the user manager, not pid 1 as under launchd.
SCHEDULED_ENV = "AGENT_REFLECT_TRIGGER"
# systemd refuses an executable whose path holds any of these, quoted or not ("Executable name contains special
# characters", systemd 255); a space, `%`, `$`, `#` or `;` it takes once quoted.
_UNSTARTABLE = re.compile(r"[\"'\\\x00-\x1f\x7f]")


class UnstartablePath(ValueError):
    """systemd cannot start agent-reflect from where it lives: the path to its executable."""


def plist_dict(cfg: Config, cmd: str) -> dict:
    return {
        "Label": LABELS[cmd],
        "ProgramArguments": [str(cfg.venv_bin), cmd],
        **SCHEDULE[cmd],
        "RunAtLoad": True,
        "StandardOutPath": str(cfg.logs_dir / f"{cmd}.out.log"),
        "StandardErrorPath": str(cfg.logs_dir / f"{cmd}.err.log"),
        "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
                                 "HOME": str(cfg.home)},
        "WorkingDirectory": str(cfg.repo_dir),
    }


def _unit(cmd: str) -> str:
    return f"agent-reflect-{cmd}"


# What `language = "auto"` reads off macOS. The user manager's locale is the system's, not the one the shell
# profile sets, so the units carry the shell's from install time.
LOCALE_VARS = ("LC_ALL", "LC_MESSAGES", "LANG")


def _literal(value: str) -> str:
    """A setting systemd takes whole (a path): only `%`, its specifier sign, needs doubling."""
    return value.replace("%", "%%")


def _word(value: str) -> str:
    """One word of a setting systemd splits on whitespace (ExecStart=, Environment=): quoted, `\\` and `"` escaped."""
    return '"' + _literal(value.replace("\\", "\\\\").replace('"', '\\"')) + '"'


def unit_files(cfg: Config, cmd: str, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The service and timer of one scheduled command, by file name.

    Paths may hold spaces or `%` (a repository under /mnt/c/Users/<name with a space> on WSL), so each value is
    quoted or escaped the way its setting reads it.
    """
    environ = os.environ if environ is None else environ
    at = SCHEDULE[cmd]["StartCalendarInterval"]
    path = ":".join([str(cfg.home / ".local/bin"), "/home/linuxbrew/.linuxbrew/bin", "/usr/local/bin",
                     "/usr/bin", "/bin", "/usr/sbin", "/sbin"])
    env = {"HOME": str(cfg.home), "PATH": path, SCHEDULED_ENV: "schedule",
           **{var: environ[var] for var in LOCALE_VARS if environ.get(var)}}
    # no `$$` for a `$` here: systemd expands $VAR in the arguments of ExecStart=, never in the executable's path
    exec_start = _word(str(cfg.venv_bin))
    service = (
        "[Unit]\n"
        f"Description=agent-reflect {cmd}\n"
        "\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"WorkingDirectory={_literal(str(cfg.repo_dir))}\n"
        + "".join(f"Environment={_word(f'{name}={value}')}\n" for name, value in env.items())
        + f"ExecStart={exec_start} {cmd}\n"
        f"StandardOutput=append:{_literal(str(cfg.logs_dir / f'{cmd}.out.log'))}\n"
        f"StandardError=append:{_literal(str(cfg.logs_dir / f'{cmd}.err.log'))}\n"
    )
    timer = (
        "[Unit]\n"
        f"Description=agent-reflect {cmd}, nightly\n"
        "\n"
        "[Timer]\n"
        f"OnCalendar=*-*-* {at['Hour']:02d}:{at['Minute']:02d}:00\n"
        # A night the machine slept through, or WSL was not running, runs at the next start. No OnStartupSec=:
        # the user manager starts with every WSL boot, many times a day, unlike a login under launchd.
        "Persistent=true\n"
        "\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )
    return {f"{_unit(cmd)}.service": service, f"{_unit(cmd)}.timer": timer}


def _plist_path(cfg: Config, cmd: str) -> Path:
    return cfg.launch_agents_dir / f"{LABELS[cmd]}.plist"


def _snapshot_if_new(cfg: Config) -> None:
    with run_lock(cfg.lock_file) as acquired:
        if not acquired:
            return
        state = load_state(cfg.state_file)
        if state.installed_at:
            return
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        transcripts = list_transcripts(cfg.projects_dir, cfg.own_project_prefixes)
        snapshot_baseline(state, transcripts, now_iso)
        save_state(state, cfg.state_file)


def install(cfg: Config, run=subprocess.run, system: str | None = None) -> list[Path]:
    cfg.logs_dir.mkdir(parents=True, exist_ok=True)
    _snapshot_if_new(cfg)  # before bootstrap: RunAtLoad starts a run at once
    if (system or host.system()) != "macos":
        return _install_systemd(cfg, run)
    cfg.launch_agents_dir.mkdir(parents=True, exist_ok=True)
    domain = f"gui/{os.getuid()}"
    paths: list[Path] = []
    for cmd, label in LABELS.items():
        path = _plist_path(cfg, cmd)
        path.write_bytes(plistlib.dumps(plist_dict(cfg, cmd)))
        run(["launchctl", "bootout", f"{domain}/{label}"], check=False, capture_output=True, text=True)
        run(["launchctl", "bootstrap", domain, str(path)], check=True, capture_output=True, text=True)
        paths.append(path)
    return paths


def _install_systemd(cfg: Config, run) -> list[Path]:
    if _UNSTARTABLE.search(str(cfg.venv_bin)):  # before any file: a unit systemd refuses would only fail at night
        raise UnstartablePath(str(cfg.venv_bin))
    cfg.systemd_user_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for cmd in LABELS:
        for name, text in unit_files(cfg, cmd).items():
            path = cfg.systemd_user_dir / name
            path.write_text(text, encoding="utf-8")
            paths.append(path)
    run(["systemctl", "--user", "daemon-reload"], check=True, capture_output=True, text=True)
    for cmd in LABELS:
        run(["systemctl", "--user", "enable", "--now", f"{_unit(cmd)}.timer"], check=True, capture_output=True,
            text=True)
    return paths


def _systemctl_quietly(run, *args: str) -> None:
    """Best effort for uninstall: a machine without systemctl has no timer of ours to stop."""
    try:
        run(["systemctl", "--user", *args], check=False, capture_output=True, text=True)
    except FileNotFoundError:
        pass


def uninstall(cfg: Config, run=subprocess.run, system: str | None = None) -> None:
    if (system or host.system()) != "macos":
        for cmd in LABELS:
            _systemctl_quietly(run, "disable", "--now", f"{_unit(cmd)}.timer")
            # a run under way stops too, as `launchctl bootout` stops it on macOS
            _systemctl_quietly(run, "stop", f"{_unit(cmd)}.service")
            for name in unit_files(cfg, cmd):
                (cfg.systemd_user_dir / name).unlink(missing_ok=True)
        _systemctl_quietly(run, "daemon-reload")
        return
    domain = f"gui/{os.getuid()}"
    for cmd, label in LABELS.items():
        run(["launchctl", "bootout", f"{domain}/{label}"], check=False, capture_output=True, text=True)
        _plist_path(cfg, cmd).unlink(missing_ok=True)
