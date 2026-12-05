"""The Bash hook that shows a lesson when a command matches its trigger, and what feeds it."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from agent_reflect import guard, guard_hook
from agent_reflect.cli import main
from agent_reflect.config import Config
from agent_reflect.ledger import Lesson, State, load_state, save_state
from agent_reflect.projects import sanitize

PROJECT = "/Users/u/git/app"
TRIGGER = r"\becho\s+=+"


def lesson(lesson_id="ab12cd34", status="live", trigger=TRIGGER, project=PROJECT, **over) -> Lesson:
    base = dict(id=lesson_id, project_root=project, memory_dir="/m", file=f"auto_{lesson_id}.md", title="echo =====",
                hook="h", cue="c", lesson="Пиши `echo \"=====\"` в кавычках.", why="w", confidence="medium",
                repeats=2, evidence=[], status=status, sha256="", created_at="2026-10-20T00:00:00Z",
                updated_at="2026-10-20T00:00:00Z", trigger=trigger)
    return Lesson(**{**base, **over})


@pytest.fixture
def cfg(tmp_path):
    return Config.under(tmp_path)


def test_rules_hold_the_trusted_lessons_with_a_trigger_that_compiles():
    state = State(lessons={l.id: l for l in (
        lesson("a1"), lesson("a2", status="staged"), lesson("a3", trigger=""), lesson("a4", trigger="("),
        lesson("a5", status="promoted"))})
    rules = guard.rules(state)
    assert [r["id"] for r in rules] == ["a1", "a5"]
    assert rules[0] == {"id": "a1", "file": "auto_a1.md", "project": PROJECT, "slug": "-Users-u-git-app",
                        "on": "command", "pattern": TRIGGER, "text": "Пиши `echo \"=====\"` в кавычках."}


def test_sync_writes_the_rules_once_and_again_only_when_they_change(cfg):
    state = State(lessons={"a1": lesson("a1")})
    assert guard.sync(cfg, state) is True and guard.sync(cfg, state) is False
    path = guard.guard_dir(cfg) / guard.RULES_NAME
    assert json.loads(path.read_text(encoding="utf-8"))["rules"][0]["id"] == "a1"
    state.lessons["a1"].trigger = ""
    assert guard.sync(cfg, state) is True and json.loads(path.read_text(encoding="utf-8")) == {"rules": []}


def _hook(tmp_path, payload, rules=None):
    """Run the hook as Claude Code does: JSON on stdin, its own process."""
    guard_dir = tmp_path / "guard"
    guard_dir.mkdir(exist_ok=True)
    if rules is not None:
        (guard_dir / guard.RULES_NAME).write_text(json.dumps({"rules": rules}), encoding="utf-8")
    proc = subprocess.run([sys.executable, guard_hook.__file__], input=json.dumps(payload), encoding="utf-8",
                          capture_output=True, env={"AGENT_REFLECT_GUARD_DIR": str(guard_dir), "PATH": "/usr/bin:/bin"})
    fires = guard_dir / guard.FIRES_NAME
    return proc, (fires.read_text(encoding="utf-8").splitlines() if fires.exists() else [])


def _payload(command, transcript=f"/h/.claude/projects/-Users-u-git-app/s1.jsonl", cwd="/elsewhere", tool="Bash"):
    return {"session_id": "s1", "transcript_path": transcript, "cwd": cwd, "hook_event_name": "PreToolUse",
            "tool_name": tool, "tool_input": {"command": command}}


RULES = guard.rules(State(lessons={"a1": lesson("a1")}))


def test_the_hook_shows_the_lesson_beside_a_matching_command_and_logs_the_fire(tmp_path):
    proc, fires = _hook(tmp_path, _payload("git status; echo =====; git log"), RULES)
    assert proc.returncode == 0 and proc.stderr == ""
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse" and "permissionDecision" not in out
    assert "Пиши `echo \"=====\"` в кавычках." in out["additionalContext"] and "auto_a1.md" in out["additionalContext"]
    assert [json.loads(line)["lesson_id"] for line in fires] == ["a1"]
    assert json.loads(fires[0])["session"] == "s1"


@pytest.mark.parametrize("payload", [
    _payload('echo "====="'),                                                   # the working form
    _payload("echo =====", transcript="/h/.claude/projects/-other/s1.jsonl"),  # another project
    _payload("echo =====", tool="Read"),                                        # not a shell command
    {"tool_name": "Bash", "tool_input": {}},                                     # no command at all
])
def test_the_hook_says_nothing_when_no_rule_of_the_project_matches(tmp_path, payload):
    proc, fires = _hook(tmp_path, payload, RULES)
    assert (proc.returncode, proc.stdout, fires) == (0, "", [])


def test_the_hook_shows_the_lesson_beside_a_matching_powershell_command(tmp_path):
    proc, fires = _hook(tmp_path, _payload("echo =====", tool="PowerShell"), RULES)
    assert "additionalContext" in proc.stdout and len(fires) == 1


def test_the_hook_reads_its_payload_as_utf8_with_or_without_a_byte_order_mark(tmp_path):
    # Claude Code sends UTF-8 whatever the locale (cp1251 on a Russian Windows); a pipe from PowerShell adds a BOM
    guard_dir = tmp_path / "guard"
    guard_dir.mkdir()
    rule = {"id": "user:hi", "file": "", "project": "", "slug": "", "all": True, "on": "command",
            "pattern": "привет", "text": "t"}
    (guard_dir / guard.RULES_NAME).write_text(json.dumps({"rules": [rule]}), encoding="utf-8")
    data = ("﻿" + json.dumps(_payload("echo привет"), ensure_ascii=False)).encode("utf-8")
    proc = subprocess.run([sys.executable, guard_hook.__file__], input=data, capture_output=True,
                          env={"AGENT_REFLECT_GUARD_DIR": str(guard_dir), "PATH": "/usr/bin:/bin"})
    assert proc.returncode == 0 and b"additionalContext" in proc.stdout


def test_the_hook_writes_its_answer_in_utf8_whatever_the_console_takes(tmp_path):
    # Claude Code reads UTF-8; Python's own stdout would be cp1252 on an English Windows, which has no Cyrillic
    guard_dir = tmp_path / "guard"
    guard_dir.mkdir()
    (guard_dir / guard.RULES_NAME).write_text(json.dumps({"rules": RULES}), encoding="utf-8")
    proc = subprocess.run([sys.executable, guard_hook.__file__], input=json.dumps(_payload("echo =====")).encode(),
                          capture_output=True, env={"AGENT_REFLECT_GUARD_DIR": str(guard_dir), "PATH": "/usr/bin:/bin",
                                                    "PYTHONIOENCODING": "ascii"})
    out = json.loads(proc.stdout.decode("utf-8"))["hookSpecificOutput"]
    assert "Пиши `echo \"=====\"` в кавычках." in out["additionalContext"]


def test_the_hook_knows_the_project_by_its_cwd_too(tmp_path):
    proc, _ = _hook(tmp_path, _payload("echo =====", transcript="", cwd=PROJECT + "/lib"), RULES)
    assert "additionalContext" in proc.stdout


def test_a_subagent_of_the_project_is_under_the_same_rules(tmp_path):
    sub = "/h/.claude/projects/-Users-u-git-app/s1/subagents/agent-a1.jsonl"
    proc, fires = _hook(tmp_path, _payload("echo =====", transcript=sub), RULES)
    assert "additionalContext" in proc.stdout and len(fires) == 1


@pytest.mark.parametrize("rules_text", [None, "мусор", '{"rules": [{"pattern": "("}, 7]}'])
def test_the_hook_never_fails_a_command_over_its_own_files(tmp_path, rules_text):
    guard_dir = tmp_path / "guard"
    guard_dir.mkdir()
    if rules_text is not None:
        (guard_dir / guard.RULES_NAME).write_text(rules_text, encoding="utf-8")
    proc, _ = _hook(tmp_path, _payload("echo ====="))
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")
    proc = subprocess.run([sys.executable, guard_hook.__file__], input="не json", encoding="utf-8", capture_output=True,
                          env={"AGENT_REFLECT_GUARD_DIR": str(guard_dir), "PATH": "/usr/bin:/bin"})
    assert (proc.returncode, proc.stdout) == (0, "")


def test_fires_are_counted_into_the_lessons_once(cfg):
    state = State(lessons={"a1": lesson("a1")})
    log = guard.guard_dir(cfg) / guard.FIRES_NAME
    log.parent.mkdir(parents=True)
    log.write_text('{"ts": "2026-11-01T10:00:00Z", "lesson_id": "a1"}\n{"ts": "2026-11-02T10:00:00Z", "lesson_id": "zz"}\n'
                   'мусор\n{"ts": "2026-11-03T10:00:00Z", "lesson_id": "a1"}\n{"ts": "2026-11-04', encoding="utf-8")
    assert guard.merge_fires(cfg, state) == 2
    assert (state.lessons["a1"].fires, state.lessons["a1"].last_fired_at) == (2, "2026-11-03T10:00:00Z")
    assert guard.merge_fires(cfg, state) == 0 and state.lessons["a1"].fires == 2
    with log.open("a", encoding="utf-8") as fh:
        fh.write('T10:00:00Z", "lesson_id": "a1"}\n')
    assert guard.merge_fires(cfg, state) == 1 and state.lessons["a1"].fires == 3
    log.write_text("", encoding="utf-8")  # the log was cleared: counting starts over, nothing is lost
    assert guard.merge_fires(cfg, state) == 0 and state.guard_offset == 0


def test_a_trigger_typed_by_hand_is_checked():
    assert guard.check_trigger(TRIGGER) == ""
    assert guard.check_trigger("") == "empty" and guard.check_trigger(".*") == "matches any command"
    assert guard.check_trigger("(").startswith("not a regex") and guard.check_trigger("x" * 201) == "too long"


def _settings(cfg):
    return json.loads(cfg.claude_settings.read_text(encoding="utf-8"))


def _hook_text(hook: dict) -> str:
    """What a hook runs, as one line: its command and, on Windows, its arguments."""
    return " ".join([hook.get("command", ""), *hook.get("args", [])])


def test_windows_hook_entry_runs_the_venv_python_with_args(cfg):
    # no shell between Claude Code and Python there: Git Bash may be missing, and PowerShell reads `\` and `"` its way
    assert guard.hook_entry(cfg, guard.HOOK_MARK, system="windows") == {
        "type": "command", "command": str(cfg.repo_dir / ".venv" / "Scripts" / "python.exe"),
        "args": ["-I", "-S", "-X", "utf8", "-c", guard.HOOK_LAUNCHER,
                 (cfg.repo_dir / "agent_reflect" / "guard_hook.py").as_posix()],
        "timeout": 5}
    start = guard.hook_entry(cfg, guard.SESSION_HOOK_MARK, system="windows")
    assert start["args"][-1] == (cfg.repo_dir / "agent_reflect" / "session_hook.py").as_posix()


def test_install_and_uninstall_find_our_args_entries(cfg):
    cfg.claude_settings.parent.mkdir(parents=True)
    mine = {"matcher": "^Bash$", "hooks": [{"type": "command", "command": "py", "args": ["-3", "mine.py"]}]}
    by_hand = {"matcher": "^Bash$", "hooks": [{"type": "command", "command": r"C:\Python\python.exe",
                                               "args": [r"D:\AI\agent-reflect\agent_reflect\guard_hook.py"]}]}
    cfg.claude_settings.write_text(json.dumps({"hooks": {"PreToolUse": [mine, by_hand]}}), encoding="utf-8")
    assert guard.install_hook(cfg, system="windows") is True and guard.install_hook(cfg, system="windows") is False
    hooks = _settings(cfg)["hooks"]
    assert hooks["PreToolUse"][0] == mine and len(hooks["PreToolUse"]) == 2  # the one by hand was ours: replaced
    for event in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
        # after a command too: no shell test in front, the script itself looks for the error-rules mark
        assert hooks[event][-1]["hooks"] == [guard.hook_entry(cfg, guard.HOOK_MARK, system="windows")]
    assert hooks["SessionStart"][0]["hooks"] == [guard.hook_entry(cfg, guard.SESSION_HOOK_MARK, system="windows")]
    assert guard.install_hook(cfg, system="macos") is True  # the other form is ours as well
    assert len(_settings(cfg)["hooks"]["PreToolUse"]) == 2
    assert guard.uninstall_hook(cfg) is True
    assert _settings(cfg) == {"hooks": {"PreToolUse": [mine]}}


@pytest.mark.parametrize("system", ["macos", "linux", "wsl"])
def test_other_systems_keep_the_shell_command(cfg, system):
    script = cfg.repo_dir / guard.HOOK_MARK
    assert guard.hook_entry(cfg, guard.HOOK_MARK, system=system) == {
        "type": "command", "command": f'/usr/bin/python3 "{script}" 2>/dev/null || true', "timeout": 5}
    guard.install_hook(cfg, system=system)
    after = _settings(cfg)["hooks"]["PostToolUse"][0]["hooks"][0]
    mark = guard.guard_dir(cfg) / guard.ERROR_RULES_MARK
    assert after["command"] == f'test -e "{mark}" && /usr/bin/python3 "{script}" 2>/dev/null || true'


def test_the_hook_goes_into_settings_beside_the_users_own_and_comes_out_alone(cfg):
    cfg.claude_settings.parent.mkdir(parents=True)
    mine = {"matcher": "^(AskUserQuestion)$", "hooks": [{"type": "command", "command": "python3 nani.py"}]}
    cfg.claude_settings.write_text(json.dumps({"env": {"A": "1"}, "hooks": {"PreToolUse": [mine], "Stop": []}}), encoding="utf-8")
    assert guard.install_hook(cfg) is True and guard.install_hook(cfg) is False
    entries = _settings(cfg)["hooks"]["PreToolUse"]
    assert entries[0] == mine and entries[1]["matcher"] == guard.HOOK_MATCHER
    assert guard.HOOK_MARK in _hook_text(entries[1]["hooks"][0]) and str(cfg.repo_dir) in _hook_text(entries[1]["hooks"][0])
    assert _settings(cfg)["env"] == {"A": "1"}
    assert guard.uninstall_hook(cfg) is True and guard.uninstall_hook(cfg) is False
    assert _settings(cfg) == {"env": {"A": "1"}, "hooks": {"PreToolUse": [mine], "Stop": []}}


def test_settings_without_hooks_get_them_and_lose_them_again(cfg):
    assert guard.install_hook(cfg) is True
    assert list(_settings(cfg)["hooks"]) == ["PreToolUse", "PostToolUse", "PostToolUseFailure", "SessionStart"]
    assert guard.uninstall_hook(cfg) is True and _settings(cfg) == {}


def test_the_session_start_hook_goes_in_beside_the_users_own_and_comes_out_alone(cfg):
    cfg.claude_settings.parent.mkdir(parents=True)
    mine = {"hooks": [{"type": "command", "command": "afplay start.aiff"}]}
    cfg.claude_settings.write_text(json.dumps({"hooks": {"SessionStart": [mine]}}), encoding="utf-8")
    assert guard.install_hook(cfg) is True and guard.install_hook(cfg) is False
    entries = _settings(cfg)["hooks"]["SessionStart"]
    assert entries[0] == mine and "matcher" not in entries[1]  # every start: a new session, a resume, a /clear
    (hook,) = entries[1]["hooks"]
    assert "agent_reflect/session_hook.py" in _hook_text(hook) and str(cfg.repo_dir) in _hook_text(hook)
    assert guard.uninstall_hook(cfg) is True
    assert _settings(cfg) == {"hooks": {"SessionStart": [mine]}}


def test_guard_on_and_off_say_that_they_add_and_remove_the_session_start_hook_too(cfg, monkeypatch, capsys):
    # turning the reminders off also stops noting where worktree sessions started: say so
    monkeypatch.setattr(Config, "default", classmethod(lambda cls: cfg))
    save_state(State(), cfg.state_file)
    assert main(["guard", "on"]) == 0
    assert "session-start hook" in capsys.readouterr().out
    assert main(["guard", "off"]) == 0
    assert "session-start hook" in capsys.readouterr().out
    assert main(["guard", "off"]) == 0
    assert "session-start hook" in capsys.readouterr().out


def test_a_moved_repository_replaces_its_old_hook_entry(cfg, tmp_path):
    guard.install_hook(cfg)
    moved = Config.under(tmp_path / "elsewhere")
    moved = type(moved)(**{**moved.__dict__, "claude_settings": cfg.claude_settings})
    assert guard.install_hook(moved) is True
    (entry,) = _settings(cfg)["hooks"]["PreToolUse"]
    assert str(moved.repo_dir) in _hook_text(entry["hooks"][0])


def test_guard_set_writes_the_trigger_and_the_rules_and_refuses_a_bad_one(cfg, monkeypatch, capsys):
    monkeypatch.setattr(Config, "default", classmethod(lambda cls: cfg))
    save_state(State(lessons={"a1": lesson("a1", trigger="")}), cfg.state_file)
    assert main(["guard", "set", "a1", TRIGGER]) == 0
    assert load_state(cfg.state_file).lessons["a1"].trigger == TRIGGER
    rules = json.loads((guard.guard_dir(cfg) / guard.RULES_NAME).read_text(encoding="utf-8"))["rules"]
    assert [r["id"] for r in rules] == ["a1"]
    assert main(["guard", "set", "a1", ".*"]) == 2 and main(["guard", "set", "nope", TRIGGER]) == 2
    assert load_state(cfg.state_file).lessons["a1"].trigger == TRIGGER
    capsys.readouterr()
    assert main(["guard", "test", "echo", "====="]) == 0 and capsys.readouterr().out.startswith("a1  ")
    assert main(["guard", "list"]) == 0 and "a1  показывается, сработал: 0" in capsys.readouterr().out
    assert main(["guard", "unset", "a1"]) == 0 and load_state(cfg.state_file).lessons["a1"].trigger == ""


def test_the_hook_knows_the_project_from_a_windows_transcript_path_in_any_drive_case():
    """Claude Code for Windows hands the hook backslashed paths, and the drive letter's case varies."""
    rules = guard.rules(State(lessons={"a1": lesson("a1", project=r"D:\AI")}))
    transcript = r"C:\Users\u\.claude\projects\d--AI\s1.jsonl"
    hits = guard_hook.matching(rules, "command", "echo =====", transcript, r"c:\elsewhere", windows=True)
    assert [r["id"] for r in hits] == ["a1"]
    by_cwd = guard_hook.matching(rules, "command", "echo =====", "", r"d:\ai\lib", windows=True)
    assert [r["id"] for r in by_cwd] == ["a1"]
    assert guard_hook.matching(rules, "command", "echo =====", transcript, r"c:\elsewhere", windows=False) == []


def test_a_path_trigger_with_slashes_matches_a_backslashed_windows_path():
    rules = guard.rules(State(lessons={"a1": lesson("a1", project=r"D:\AI", trigger="",
                                                    path_trigger=r"openwebui/tools/[^/]+\.py$")}))
    text = guard_hook.path_text(r"D:\AI\OpenWebUI\tools\x.py", windows=True)
    hits = guard_hook.matching(rules, "path", text, "", r"D:\AI", windows=True)
    assert text == "D:/AI/OpenWebUI/tools/x.py" and [r["id"] for r in hits] == ["a1"]


def test_folder_lessons_fire_only_in_their_own_transcripts(cfg, tmp_path):
    # a folder project's lesson goes by its transcripts' folder alone: by the session's cwd it would fire
    # in every repository and every folder project below it too
    from dataclasses import replace

    folder = tmp_path / "work"
    (folder / "repo" / ".git").mkdir(parents=True)
    cfg = replace(cfg, folders=(folder,))
    guard.sync(cfg, State(lessons={"f1": lesson("f1", project=str(folder)),
                                   "r1": lesson("r1", project=str(folder / "repo"))}))
    rules = json.loads((guard.guard_dir(cfg) / guard.RULES_NAME).read_text(encoding="utf-8"))["rules"]
    by_id = {r["id"]: r for r in rules}
    assert (by_id["f1"]["project"], by_id["f1"]["slug"]) == ("", sanitize(str(folder)))
    assert by_id["r1"]["project"] == str(folder / "repo")

    def fired(cwd):
        transcript = str(cfg.projects_dir / sanitize(str(cwd)) / "s1.jsonl")
        return [r["id"] for r in guard_hook.matching(rules, "command", "echo =====", transcript, str(cwd))]

    assert fired(folder) == ["f1"]
    assert fired(folder / "repo") == ["r1"]  # a repository inside the folder
    assert fired(folder / "notes") == []  # a folder project of its own


def test_the_windows_hook_never_exits_with_the_code_that_denies(tmp_path):
    # no shell means no `|| true`: python.exe exits 2 when the script is missing (a checkout of a commit
    # without it), and Claude Code reads 2 from a PreToolUse hook as "deny" for every tool call
    entry = guard.hook_entry(Config.under(tmp_path), system="windows")
    launcher = entry["args"][:-1]
    assert entry["args"][-1].endswith("agent_reflect/guard_hook.py")
    broken = tmp_path / "broken.py"
    broken.write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    for script in (tmp_path / "gone.py", broken):
        proc = subprocess.run([sys.executable, *launcher, str(script)], input=b"{}", capture_output=True, timeout=30)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b""), script
    # and the real hook still speaks through it
    guard_dir = tmp_path / "guard"
    guard_dir.mkdir()
    (guard_dir / guard.RULES_NAME).write_text(json.dumps({"rules": RULES}), encoding="utf-8")
    proc = subprocess.run([sys.executable, *launcher, guard_hook.__file__],
                          input=json.dumps(_payload("echo =====")).encode("utf-8"), capture_output=True,
                          env={"AGENT_REFLECT_GUARD_DIR": str(guard_dir), "PATH": "/usr/bin:/bin"}, timeout=30)
    assert proc.returncode == 0 and "Пиши" in json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]


def test_a_powershell_here_string_is_text_not_command():
    # the PowerShell tool passes a commit message as @'...'@, as Bash does with a heredoc
    command = "git commit -m @'\nRevert: stop using git push --force\n'@"
    assert "push" not in guard_hook.shell_text(command, powershell=True)
    assert "--force" not in guard_hook.shell_text('git commit -m @"\r\nno git push --force\r\n"@', powershell=True)
    assert guard_hook.shell_text(command) == command  # Bash knows no here-strings
    rules = guard.rules(State(lessons={"b1": lesson("b1", trigger=r"git push --force", block=True)}))
    text = guard_hook.shell_text(command, powershell=True)
    assert guard_hook.matching(rules, "command", text, "/h/.claude/projects/-Users-u-git-app/s1.jsonl", "/x") == []


@pytest.mark.parametrize("trigger, on", [
    ("CommandNotFoundException", "error"), ("FullyQualifiedErrorId", "error"), ("is not recognized as", "error"),
    (r"^[a-z]:/", "path"), ("AppData/", "path"),
])
def test_a_trigger_that_matches_any_windows_failure_or_file_is_refused(trigger, on):
    assert guard.check_trigger(trigger, on) != ""


@pytest.mark.parametrize("trigger, on", [
    (r"openwebui/tools/[^/]+\.py$", "path"), (r"rejected.*non-fast-forward", "error"),
    (r"Cannot find path '.*\.env'", "error"),
])
def test_a_windows_trigger_about_one_thing_is_kept(trigger, on):
    assert guard.check_trigger(trigger, on) == ""
