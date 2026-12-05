from __future__ import annotations

from pathlib import Path

from agent_reflect import host


def test_darwin_is_macos_whatever_proc_says(tmp_path: Path):
    version = tmp_path / "version"
    version.write_text("Linux version 6.6.87.2-microsoft-standard-WSL2", encoding="utf-8")
    assert host.system("darwin", version) == "macos"


def test_a_microsoft_kernel_is_wsl(tmp_path: Path):
    version = tmp_path / "version"
    version.write_text("Linux version 6.6.87.2-microsoft-standard-WSL2 (root@...) #1 SMP", encoding="utf-8")
    assert host.system("linux", version) == "wsl"


def test_any_other_kernel_is_linux(tmp_path: Path):
    version = tmp_path / "version"
    version.write_text("Linux version 6.8.0-49-generic (buildd@lcy02-amd64-103)", encoding="utf-8")
    assert host.system("linux", version) == "linux"
    assert host.system("linux", tmp_path / "missing") == "linux"


def test_win32_is_windows_whatever_proc_says(tmp_path: Path):
    version = tmp_path / "version"
    version.write_text("Linux version 6.6.87.2-microsoft-standard-WSL2", encoding="utf-8")
    assert host.system("win32", version) == "windows"
    assert host.system("win32", tmp_path / "missing") == "windows"
