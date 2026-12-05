"""What Task Scheduler starts on Windows: one nightly command, its output kept, a crash shown.

pythonw.exe runs it, so no console window opens at night; it has no stdout or stderr either. This
wrapper gives the run the two logs launchd and systemd keep (logs/<cmd>.out.log and .err.log, in
UTF-8, appended to) and says it is the scheduler's run, as the systemd units do with SCHEDULED_ENV.
The CLI notifies about what it decides to (an unusable config, the third failure in a row); a run
that raises past it, a broken install say, would leave only a log nobody reads at night, so that
one gets a toast whose click opens the error log.
"""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

# install.TASKS' commands and install.SCHEDULED_ENV, written out: nothing of the package is imported before
# the logs are open, so a package broken at import still leaves its traceback (tests/test_scheduled.py)
COMMANDS = ("reflect", "consolidate")
SCHEDULED_ENV = "AGENT_REFLECT_TRIGGER"
LOGS_DIR = Path(__file__).resolve().parents[1] / "logs"  # Config.logs_dir of the real run


def _cli_main(argv: list[str]) -> int:
    from agent_reflect import cli  # inside the try below: a broken install still gets its toast

    return cli.main(argv)


def _notify(message: str, open_path: Path | None = None) -> None:
    from agent_reflect import digest

    digest.notify(message, open_path)


def main(argv: list[str] | None = None, *, cli_main=_cli_main, notify=_notify, logs_dir: Path | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or argv[0] not in COMMANDS:
        return 2
    cmd = argv[0]
    logs = logs_dir or LOGS_DIR
    logs.mkdir(parents=True, exist_ok=True)
    os.environ[SCHEDULED_ENV] = "schedule"
    err_path = logs / f"{cmd}.err.log"
    crashed = False
    with open(logs / f"{cmd}.out.log", "a", encoding="utf-8") as out, open(err_path, "a", encoding="utf-8") as err:
        saved = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = out, err
        try:
            code = cli_main([cmd])
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
        except BaseException:
            traceback.print_exc(file=err)
            code, crashed = 1, True
        finally:
            sys.stdout, sys.stderr = saved
    if crashed:
        try:
            from agent_reflect.i18n import t

            notify(t(f"agent-reflect: the night's {cmd} crashed, see {err_path}",
                     f"agent-reflect: ночной {cmd} упал, см. {err_path}"), open_path=err_path)
        except Exception:
            pass  # the traceback is in the log all the same
    return code


if __name__ == "__main__":
    sys.exit(main())
