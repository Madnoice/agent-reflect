"""How agent-reflect starts a program: text in UTF-8, and on Windows with no console window.

`subprocess.run(text=True)` reads and writes the locale's code page, which on Windows is not UTF-8:
a Russian prompt reached `claude` mangled, and its answer came back so. A night run under Task Scheduler
has no console, so every console program it starts (git, claude, powershell) would open a window of its
own. Every default `run` in the package is this one; tests still pass their own.
"""
from __future__ import annotations

import os
import subprocess

IS_WINDOWS = os.name == "nt"
# 0x08000000 is its value; subprocess names it on Windows only
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def popen_flags(windows: bool = IS_WINDOWS) -> dict:
    """What every start needs on this system: on Windows, no console window."""
    return {"creationflags": _CREATE_NO_WINDOW} if windows else {}


def run(args, **kwargs) -> subprocess.CompletedProcess:
    """subprocess.run, with UTF-8 for text the caller did not give an encoding, and no window on Windows."""
    if (kwargs.get("text") or kwargs.get("universal_newlines")) and kwargs.get("encoding") is None:
        kwargs["encoding"] = "utf-8"
        kwargs.setdefault("errors", "replace")
    for name, value in popen_flags().items():
        kwargs.setdefault(name, value)
    return subprocess.run(args, **kwargs)
