from __future__ import annotations

import os
import subprocess
import sys
import textwrap

from agent_reflect import lock


def _open(path):
    return os.open(path, os.O_RDWR | os.O_CREAT, 0o644)


def test_a_held_lock_refuses_a_second_holder_that_will_not_wait(tmp_path):
    path = tmp_path / "x.lock"
    first, second = _open(path), _open(path)
    try:
        assert lock.acquire(first, blocking=False) is True
        assert lock.acquire(second, blocking=False) is False
        os.close(first)
        first = None
        assert lock.acquire(second, blocking=False) is True  # closing the file let it go
    finally:
        for fd in (first, second):
            if fd is not None:
                os.close(fd)


def test_the_package_imports_where_fcntl_does_not_exist():
    """Windows has no fcntl: no module may import it before it locks something."""
    code = textwrap.dedent("""
        import sys
        sys.modules["fcntl"] = None  # `import fcntl` now raises ImportError, as on Windows
        import agent_reflect.cli, agent_reflect.session_hook, agent_reflect.session_roots, agent_reflect.ledger
        print("imported")
    """)
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "imported"
