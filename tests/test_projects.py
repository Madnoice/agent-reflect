from __future__ import annotations

import subprocess
from pathlib import Path

from agent_reflect.projects import canonical_root, memory_dir_for, resolve_project_root, sanitize, slashed, slug_key, under


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def test_sanitize_matches_claude_slugs():
    assert sanitize("/Users/me/git/webapp") == "-Users-me-git-webapp"
    assert (
        sanitize("/Users/me/git/webapp/.claude/worktrees/competent-moser")
        == "-Users-me-git-webapp--claude-worktrees-competent-moser"
    )


def test_resolve_main_repo_from_worktree(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.com")
    (repo / "a.txt").write_text("a", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-q", "-m", "init")
    worktree = repo / ".claude" / "worktrees" / "wt"
    _git(repo, "worktree", "add", "-q", str(worktree), "-b", "wt")
    assert resolve_project_root(str(worktree)) == repo.resolve()
    assert resolve_project_root(str(repo)) == repo.resolve()


def test_resolve_deleted_worktree_by_path_rule():
    assert resolve_project_root("/x/repo/.claude/worktrees/gone") == Path("/x/repo")


def test_resolve_non_git_returns_none(tmp_path, monkeypatch):
    # git looks no higher than the test's folder: a home that is itself a repository is no answer
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert resolve_project_root(str(tmp_path)) is None
    assert resolve_project_root(None) is None


def test_resolve_survives_missing_git():
    def boom(*a, **k):
        raise FileNotFoundError("git")

    assert resolve_project_root("/x/repo/.claude/worktrees/gone", run=boom) == Path("/x/repo")
    assert resolve_project_root("/x/plain", run=boom) is None


def test_memory_dir_for():
    assert memory_dir_for(Path("/p"), Path("/Users/me/git/webapp")) == Path(
        "/p/-Users-me-git-webapp/memory"
    )


def test_resolve_git_call_times_out_and_a_timeout_falls_back():
    seen = []

    def hung(argv, **kw):
        seen.append(kw.get("timeout"))
        raise subprocess.TimeoutExpired(argv, kw.get("timeout"))

    assert resolve_project_root("/x/repo/.claude/worktrees/gone", run=hung) == Path("/x/repo")
    assert resolve_project_root("/x/plain", run=hung) is None
    assert seen == [30, 30]


def test_a_windows_root_has_one_form_whatever_the_drive_case_or_slashes():
    """Cursor says d:\\AI, git says D:/AI: one project must have one key in the ledger."""
    assert canonical_root("d:\\AI\\", windows=True) == r"D:\AI"
    assert canonical_root("D:/AI", windows=True) == r"D:\AI"
    assert canonical_root("d:/AI/openwebui/../x", windows=True) == r"D:\AI\x"
    assert canonical_root("/home/u/x/", windows=False) == "/home/u/x"


def test_windows_paths_compare_by_slash_and_without_case():
    assert slashed(r"D:\AI\x.py", windows=True) == "D:/AI/x.py"
    assert slashed(r"a\b", windows=False) == r"a\b"  # a POSIX file name may hold a backslash
    assert under(r"d:\ai\tools", "D:/AI", windows=True) and under(r"D:\AI", r"d:\ai", windows=True)
    assert not under(r"D:\AIx", r"D:\AI", windows=True)
    assert under("/a/b", "/a", windows=False) and not under("/A/b", "/a", windows=False)
    assert slug_key("d--AI", windows=True) == slug_key("D--ai", windows=True)
    assert slug_key("d--AI", windows=False) != slug_key("D--AI", windows=False)


def test_git_on_windows_gives_the_root_in_its_one_form():
    def git(*a, **k):
        return subprocess.CompletedProcess(a, 0, stdout="d:/AI/repo/.git\n", stderr="")

    assert str(resolve_project_root(r"d:\AI\repo\src", run=git, windows=True)) == r"D:\AI\repo"


def test_a_removed_worktree_under_a_windows_path_still_names_its_repository():
    def boom(*a, **k):
        raise FileNotFoundError("git")

    assert str(resolve_project_root(r"C:\r\.claude\worktrees\gone", run=boom, windows=True)) == r"C:\r"


def test_a_repository_at_a_drive_root_is_rooted_there():
    # git says D:/.git; "D:" alone is a relative path on that drive, and its slug is not Claude Code's D--
    class Done:
        returncode, stdout = 0, "D:/.git\n"

    root = resolve_project_root("D:/", run=lambda *a, **k: Done(), windows=True)
    assert str(root) == "D:\\" and sanitize(str(root)) == "D--"
