"""What Task Scheduler starts on Windows: the nightly command, its two logs, a toast when it crashes."""
from __future__ import annotations

import os

from agent_reflect import install, scheduled


def _main(tmp_path, cli_main):
    toasts = []
    code = scheduled.main(["reflect"], cli_main=cli_main, logs_dir=tmp_path / "logs",
                          notify=lambda message, open_path=None: toasts.append((message, open_path)))
    return code, toasts


def test_scheduled_run_says_schedule(tmp_path, monkeypatch):
    monkeypatch.setenv(install.SCHEDULED_ENV, "manual")
    seen = []
    code, toasts = _main(tmp_path, lambda argv: seen.append((argv, os.environ[install.SCHEDULED_ENV])) or 0)
    assert (code, seen, toasts) == (0, [(["reflect"], "schedule")], [])


def test_scheduled_run_logs_and_toasts_a_failure(tmp_path):
    def crash(argv):
        print("начало")
        raise RuntimeError("сломалось")

    code, toasts = _main(tmp_path, crash)
    err = tmp_path / "logs" / "reflect.err.log"
    assert code == 1
    assert (tmp_path / "logs" / "reflect.out.log").read_text(encoding="utf-8") == "начало\n"
    assert "RuntimeError: сломалось" in err.read_text(encoding="utf-8")
    [(message, path)] = toasts
    assert "reflect" in message and path == err


def test_a_run_that_reports_its_own_failure_gets_no_second_toast(tmp_path):
    # the CLI already says what it decides to say (an unusable config, the third crash in a row)
    code, toasts = _main(tmp_path, lambda argv: 2)
    assert (code, toasts) == (2, [])


def test_the_logs_are_appended_to(tmp_path):
    _main(tmp_path, lambda argv: print("one") or 0)
    _main(tmp_path, lambda argv: print("two") or 0)
    assert (tmp_path / "logs" / "reflect.out.log").read_text(encoding="utf-8") == "one\ntwo\n"


def test_an_unknown_command_is_refused(tmp_path):
    assert scheduled.main(["backfill"], cli_main=lambda argv: 0, logs_dir=tmp_path) == 2
