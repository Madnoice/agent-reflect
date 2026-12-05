from __future__ import annotations

import os

import pytest

from agent_reflect import fsutil


def _flaky(monkeypatch, failures: int) -> list:
    """os.replace refusing the first `failures` calls, as Windows does while another process holds the target."""
    calls, real = [], os.replace

    def replace(src, dst):
        calls.append(src)
        if len(calls) <= failures:
            raise PermissionError(13, "Access is denied")
        real(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    return calls


def test_replace_retries_a_locked_target(tmp_path, monkeypatch):
    src, dst = tmp_path / "new", tmp_path / "state.json"
    src.write_text("new", encoding="utf-8")
    dst.write_text("old", encoding="utf-8")
    calls = _flaky(monkeypatch, 2)
    fsutil.replace(src, dst, windows=True, delay=0)
    assert len(calls) == 3 and dst.read_text(encoding="utf-8") == "new" and not src.exists()


def test_replace_gives_up_after_its_attempts_and_elsewhere_at_once(tmp_path, monkeypatch):
    src, dst = tmp_path / "new", tmp_path / "state.json"
    src.write_text("new", encoding="utf-8")
    calls = _flaky(monkeypatch, 100)
    with pytest.raises(PermissionError):
        fsutil.replace(src, dst, windows=True, attempts=4, delay=0)
    assert len(calls) == 4
    calls.clear()
    with pytest.raises(PermissionError):
        fsutil.replace(src, dst, windows=False, delay=0)  # a refusal off Windows is a real one
    assert len(calls) == 1
