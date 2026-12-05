"""File moves that survive Windows: a file another process holds open cannot be replaced there for a moment."""
from __future__ import annotations

import os
import time

IS_WINDOWS = os.name == "nt"


def replace(src, dst, windows: bool = IS_WINDOWS, attempts: int = 10, delay: float = 0.1) -> None:
    """os.replace. On Windows a target held open (an antivirus scan, an editor, a reader of the state) refuses
    with PermissionError until it is let go: tried again, `attempts` times in all, `delay` s apart."""
    tries = attempts if windows else 1
    for attempt in range(1, tries + 1):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == tries:
                raise
            time.sleep(delay)
