from __future__ import annotations

import subprocess
import sys

from agent_reflect import proc

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def test_text_runs_read_and_write_utf8_whatever_the_locale():
    """A model's answer and a Russian prompt cross the pipe intact: the locale's code page would mangle them."""
    out = proc.run([sys.executable, "-c", "import sys; sys.stdout.buffer.write('урок'.encode('utf-8'))"],
                   capture_output=True, text=True, check=True)
    assert out.stdout == "урок"
    echoed = proc.run([sys.executable, "-c",
                       "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read().decode('utf-8')[::-1].encode('utf-8'))"],
                      input="Ёжик", capture_output=True, text=True, check=True)
    assert echoed.stdout == "кижЁ"


def test_an_encoding_the_caller_names_is_kept():
    out = proc.run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'\\xff')"],
                   capture_output=True, encoding="latin-1", check=True)
    assert out.stdout == "\xff"


def test_bytes_runs_stay_bytes():
    out = proc.run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'ok')"], capture_output=True,
                   check=True)
    assert out.stdout == b"ok"


def test_windows_runs_open_no_console_window():
    assert proc.popen_flags(windows=True) == {"creationflags": CREATE_NO_WINDOW}
    assert proc.popen_flags(windows=False) == {}
