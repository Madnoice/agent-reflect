"""An exclusive lock on an open file: `flock` on macOS and Linux, a byte-range lock on Windows.

The lock goes when the file is closed. Neither `fcntl` nor `msvcrt` is imported until a lock is
taken: each exists on one side only, and the package must import on both.
"""
from __future__ import annotations

import os
import time

# how long a waiting Windows lock tries before it gives up (flock waits as long as it takes)
WAIT_MAX_S = 10.0
_WAIT_STEP_S = 0.05


def acquire(fd: int, *, blocking: bool) -> bool:
    """Lock the file `fd` is open on. False when another holder has it and `blocking` is off.

    On Windows a waiting lock raises OSError after WAIT_MAX_S.
    """
    if os.name == "nt":
        return _acquire_windows(fd, blocking)
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
    except BlockingIOError:
        return False
    return True


def _acquire_windows(fd: int, blocking: bool) -> bool:
    import msvcrt

    deadline = time.monotonic() + WAIT_MAX_S
    while True:
        os.lseek(fd, 0, os.SEEK_SET)  # the lock covers the file's first byte, from where the file stands
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            if not blocking:
                return False
            if time.monotonic() >= deadline:
                raise
            time.sleep(_WAIT_STEP_S)
