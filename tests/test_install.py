from __future__ import annotations

import os
import plistlib
from types import SimpleNamespace

import pytest
from conftest import write_jsonl

from agent_reflect import install as inst
from agent_reflect.config import Config
from agent_reflect.ledger import load_state


class FakeRun:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        return SimpleNamespace(returncode=0, stdout="", stderr="")


def test_plist_contents(tmp_path):
    cfg = Config.under(tmp_path)
    for cmd in ("reflect", "consolidate"):
        d = inst.plist_dict(cfg, cmd)
        assert d["Label"] == inst.LABELS[cmd]
        assert d["ProgramArguments"] == [str(cfg.venv_bin), cmd]
        assert d["RunAtLoad"] is True
        assert d["EnvironmentVariables"]["PATH"].startswith("/opt/homebrew/bin")
        assert d["EnvironmentVariables"]["HOME"] == str(cfg.home)
        assert d["WorkingDirectory"] == str(cfg.repo_dir)
        assert d["StandardOutPath"].startswith(str(cfg.logs_dir))
        assert d["StandardErrorPath"].startswith(str(cfg.logs_dir))


def test_install_bootstraps_both_and_snapshots(tmp_path):
    cfg = Config.under(tmp_path)
    t = cfg.projects_dir / "-proj" / "s1.jsonl"
    write_jsonl(t, [{"type": "user"}])
    run = FakeRun()
    paths = inst.install(cfg, run=run, system="macos")
    assert [p.name for p in paths] == [f"{l}.plist" for l in inst.LABELS.values()]
    for cmd, p in zip(inst.LABELS, paths):
        assert p.parent == cfg.launch_agents_dir
        assert plistlib.loads(p.read_bytes())["Label"] == inst.LABELS[cmd]
    uid = os.getuid()
    for label, p in zip(inst.LABELS.values(), paths):
        assert ["launchctl", "bootout", f"gui/{uid}/{label}"] in run.calls
        assert ["launchctl", "bootstrap", f"gui/{uid}", str(p)] in run.calls
    assert cfg.logs_dir.is_dir()
    state = load_state(cfg.state_file)
    assert state.installed_at
    assert state.sessions[str(t)]["offset"] == t.stat().st_size


def test_uninstall_boots_out_and_removes(tmp_path):
    cfg = Config.under(tmp_path)
    run = FakeRun()
    paths = inst.install(cfg, run=run, system="macos")
    run.calls.clear()
    inst.uninstall(cfg, run=run, system="macos")
    assert not any(p.exists() for p in paths)
    assert len([c for c in run.calls if c[1] == "bootout"]) == 2
    inst.uninstall(cfg, run=run, system="macos")  # idempotent


def test_reflect_runs_nightly_and_consolidate_daily_at_0430(tmp_path):
    cfg = Config.under(tmp_path)
    reflect = inst.plist_dict(cfg, "reflect")
    assert reflect["StartCalendarInterval"] == {"Hour": 3, "Minute": 30} and "StartInterval" not in reflect
    consolidate = inst.plist_dict(cfg, "consolidate")
    assert consolidate["StartCalendarInterval"] == {"Hour": 4, "Minute": 30}
    assert "StartInterval" not in consolidate
    assert consolidate["RunAtLoad"] is True


# Linux and WSL: systemd user units instead of launchd agents.

def test_units_run_the_venv_command_on_the_same_schedule(tmp_path):
    cfg = Config.under(tmp_path)
    for cmd, at in (("reflect", "03:30"), ("consolidate", "04:30")):
        units = inst.unit_files(cfg, cmd, environ={})
        assert sorted(units) == [f"agent-reflect-{cmd}.service", f"agent-reflect-{cmd}.timer"]
        service, timer = units[f"agent-reflect-{cmd}.service"], units[f"agent-reflect-{cmd}.timer"]
        assert f'ExecStart="{cfg.venv_bin}" {cmd}\n' in service
        assert f"WorkingDirectory={cfg.repo_dir}\n" in service
        assert f'Environment="HOME={cfg.home}"\n' in service
        assert 'Environment="AGENT_REFLECT_TRIGGER=schedule"\n' in service
        assert "LANG" not in service and "LC_" not in service
        assert f"StandardOutput=append:{cfg.logs_dir / (cmd + '.out.log')}\n" in service
        assert f"StandardError=append:{cfg.logs_dir / (cmd + '.err.log')}\n" in service
        assert f"OnCalendar=*-*-* {at}:00\n" in timer
        assert "Persistent=true\n" in timer  # a night the machine slept through runs at the next start
        # not at every start of the user manager: under WSL that is every WSL boot, many a day
        assert "OnStartupSec=" not in timer
        assert "WantedBy=timers.target" in timer


def test_units_quote_and_escape_paths_with_spaces_percent_and_dollar(tmp_path):
    cfg = Config.under(tmp_path / 'Ivan Petrov 100% "a\\b" $x')
    service = inst.unit_files(cfg, "reflect", environ={})["agent-reflect-reflect.service"]
    lines = dict(line.split("=", 1) for line in service.splitlines() if "=" in line and not line.startswith("Env"))

    def word(text):  # one quoted word as systemd reads it back
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'

    # checked against systemd 255 (systemd-analyze verify and a real start): `$` stays as is in the executable
    assert lines["ExecStart"] == word(str(cfg.venv_bin)) + " reflect"
    assert lines["WorkingDirectory"] == str(cfg.repo_dir).replace("%", "%%")
    assert lines["StandardOutput"] == "append:" + str(cfg.logs_dir / "reflect.out.log").replace("%", "%%")
    assert f"Environment={word(f'HOME={cfg.home}')}\n" in service
    assert "100%%" in lines["ExecStart"] and " $x/" in lines["ExecStart"] and '\\"a\\\\b\\"' in lines["ExecStart"]


@pytest.mark.parametrize("folder", ["o'brien", 'say "hi"', "back\\slash"])
def test_install_refuses_a_path_systemd_cannot_start_before_writing_anything(tmp_path, folder):
    cfg = Config.under(tmp_path / folder)
    run = FakeRun()
    with pytest.raises(inst.UnstartablePath):
        inst.install(cfg, run=run, system="wsl")
    assert not cfg.systemd_user_dir.exists() and run.calls == []


def test_units_carry_the_locale_of_the_shell_that_installed_them(tmp_path):
    cfg = Config.under(tmp_path)
    service = inst.unit_files(cfg, "reflect", environ={"LANG": "ru_RU.UTF-8", "LC_ALL": "", "TERM": "xterm"})[
        "agent-reflect-reflect.service"]
    assert 'Environment="LANG=ru_RU.UTF-8"\n' in service
    assert "LC_ALL" not in service and "TERM" not in service  # an empty variable or any other stays out


def test_install_on_linux_writes_units_and_enables_the_timers(tmp_path):
    cfg = Config.under(tmp_path)
    t = cfg.projects_dir / "-proj" / "s1.jsonl"
    write_jsonl(t, [{"type": "user"}])
    run = FakeRun()
    paths = inst.install(cfg, run=run, system="wsl")
    assert sorted(p.name for p in paths) == sorted(
        f"agent-reflect-{c}.{k}" for c in inst.LABELS for k in ("service", "timer"))
    assert all(p.parent == cfg.systemd_user_dir and p.is_file() for p in paths)
    assert ["systemctl", "--user", "daemon-reload"] in run.calls
    for cmd in inst.LABELS:
        assert ["systemctl", "--user", "enable", "--now", f"agent-reflect-{cmd}.timer"] in run.calls
    assert not any(c[0] == "launchctl" for c in run.calls)
    assert not cfg.launch_agents_dir.exists()
    assert load_state(cfg.state_file).installed_at


def test_uninstall_on_linux_disables_and_removes(tmp_path):
    cfg = Config.under(tmp_path)
    run = FakeRun()
    paths = inst.install(cfg, run=run, system="linux")
    run.calls.clear()
    inst.uninstall(cfg, run=run, system="linux")
    assert not any(p.exists() for p in paths)
    for cmd in inst.LABELS:
        assert ["systemctl", "--user", "disable", "--now", f"agent-reflect-{cmd}.timer"] in run.calls
        # a run under way stops too, as launchctl bootout stops it on macOS
        assert ["systemctl", "--user", "stop", f"agent-reflect-{cmd}.service"] in run.calls
    inst.uninstall(cfg, run=run, system="linux")  # idempotent


def test_uninstall_on_linux_without_systemctl_still_removes_the_files(tmp_path):
    cfg = Config.under(tmp_path)
    paths = inst.install(cfg, run=FakeRun(), system="linux")

    def missing(argv, **kw):
        raise FileNotFoundError(2, "No such file or directory", argv[0])

    inst.uninstall(cfg, run=missing, system="linux")
    assert not any(p.exists() for p in paths)


def test_macos_still_gets_launchd(tmp_path):
    cfg = Config.under(tmp_path)
    run = FakeRun()
    paths = inst.install(cfg, run=run, system="macos")
    assert [p.suffix for p in paths] == [".plist", ".plist"]
    assert not any(c[0] == "systemctl" for c in run.calls)
