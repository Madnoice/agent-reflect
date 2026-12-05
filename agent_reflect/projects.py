from __future__ import annotations

import ntpath
import os
import re
import subprocess
from pathlib import Path, PurePosixPath

from agent_reflect import proc

_WORKTREE_MARKER = "/.claude/worktrees/"
GIT_TIMEOUT_S = 30
# Windows paths come with `\` or `/` (Claude Code gives `\`, git gives `/`) and with the drive letter in
# either case (Cursor says d:\AI, git D:/AI): compared there by slash and without case.
IS_WINDOWS = os.name == "nt"


def _on_windows(windows: bool | None) -> bool:
    return IS_WINDOWS if windows is None else windows


def sanitize(path: str) -> str:
    """Claude Code's project-folder slug for an absolute path."""
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def slashed(path: str, windows: bool | None = None) -> str:
    """`path` with `/` between its parts on Windows; elsewhere as it is (a file name there may hold `\\`)."""
    return path.replace("\\", "/") if _on_windows(windows) else path


def canonical_root(path: str, windows: bool | None = None) -> str:
    """A project root in the one form the ledger keys it by: on Windows backslashed, the drive letter upper case."""
    if not _on_windows(windows):
        return str(PurePosixPath(path))
    drive, rest = ntpath.splitdrive(ntpath.normpath(path))
    return drive.upper() + rest


def slug_key(slug: str, windows: bool | None = None) -> str:
    """A project-folder name as it compares: without case on Windows, whose file system ignores it."""
    return slug.casefold() if _on_windows(windows) else slug


def under(child: str, parent: str, windows: bool | None = None) -> bool:
    """True when `child` is `parent` or inside it, compared by slash and, on Windows, without case."""
    c, p = slashed(child, windows).rstrip("/"), slashed(parent, windows).rstrip("/")
    if _on_windows(windows):
        c, p = c.casefold(), p.casefold()
    return c == p or c.startswith(p + "/")


def _git_main_root(cwd: str, run) -> str | None:
    try:
        done = run(
            ["git", "-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True,
            text=True,
            check=False,
            timeout=GIT_TIMEOUT_S,
        )
    except (OSError, subprocess.SubprocessError):  # TimeoutExpired is a SubprocessError
        return None
    if getattr(done, "returncode", 1) != 0:
        return None
    out = (getattr(done, "stdout", "") or "").strip()
    if not out.endswith("/.git"):
        return None
    root = out[: -len("/.git")] if len(out) > len("/.git") else None
    # a repository at a drive's root: git says D:/.git, and "D:" alone is a relative path on that drive
    return root + "/" if root and re.fullmatch(r"[A-Za-z]:", root) else root


def resolve_project_root(cwd: str | None, run=proc.run, windows: bool | None = None) -> Path | None:
    """Main repository root for a session's cwd, in its one form (canonical_root), or None. Never raises."""
    if not cwd:
        return None
    root = _git_main_root(cwd, run)
    if root is None:
        head, marker, _ = slashed(cwd, windows).partition(_WORKTREE_MARKER)
        if not (marker and head):
            return None
        root = head
    return Path(canonical_root(root, windows))


def memory_dir_for(projects_dir: Path, root: Path) -> Path:
    return projects_dir / sanitize(str(root)) / "memory"
