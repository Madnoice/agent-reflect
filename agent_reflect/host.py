"""Which kind of machine runs agent-reflect: what schedules its runs and how it notifies."""
from __future__ import annotations

import sys
from pathlib import Path


def system(platform: str = sys.platform, proc_version: Path = Path("/proc/version")) -> str:
    """"macos" (launchd, osascript), "windows" (Task Scheduler, a toast), "wsl" (systemd, a Windows toast)
    or "linux" (systemd, notify-send)."""
    if platform == "darwin":
        return "macos"
    if platform == "win32":
        return "windows"
    try:
        if "microsoft" in proc_version.read_text(encoding="utf-8", errors="replace").lower():
            return "wsl"
    except OSError:
        pass
    return "linux"
