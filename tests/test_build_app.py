# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

import pytest

# Import before platform monkeypatching: PyInstaller initializes platform
# helpers at import time, which the build tests intentionally override.
pytest.importorskip("PyInstaller")

from scripts import build_app  # noqa: E402


def test_windows_build_does_not_collect_gtk(monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[list[str]] = []

    def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(build_app, "_platform", lambda: "win32")
    monkeypatch.setattr(build_app.subprocess, "run", fake_run)
    monkeypatch.setattr(build_app, "resolve_platform_tools", lambda _explicit=None: None)

    output = build_app.build(onefile=False, clean=False, name="llmFWL")

    assert output == build_app.ROOT / "dist" / "llmFWL"
    assert "--hidden-import=webview.platforms.gtk" not in commands[0]
    assert "--hidden-import=gi" not in commands[0]
    assert "--collect-submodules=webview" in commands[0]


def test_linux_build_collects_gtk(monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[list[str]] = []

    def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(build_app, "_platform", lambda: "linux")
    monkeypatch.setattr(build_app.subprocess, "run", fake_run)
    monkeypatch.setattr(build_app, "resolve_platform_tools", lambda _explicit=None: None)

    build_app.build(onefile=False, clean=False, name="llmFWL")

    assert "--hidden-import=webview.platforms.gtk" in commands[0]
    assert "--hidden-import=gi.repository.WebKit2" in commands[0]


def test_windows_target_option_is_supported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_app, "_platform", lambda: "win32")
    monkeypatch.setattr(build_app, "build", lambda **_: Path("llmFWL.exe"))

    assert build_app.main(["--windows"]) == 0


def test_cross_platform_target_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_app, "_platform", lambda: "linux")

    with pytest.raises(SystemExit) as exc_info:
        build_app.main(["--windows"])
    assert exc_info.value.code == 2


def test_stage_platform_tools_copies_windows_runtime(tmp_path: Path) -> None:
    source = tmp_path / "platform-tools"
    source.mkdir()
    for name in ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"):
        (source / name).write_bytes(b"binary")
    (source / "NOTICE.txt").write_text("notice", encoding="utf-8")

    target = build_app.stage_platform_tools(source, tmp_path / "stage", platform="win32")

    assert target == tmp_path / "stage"
    assert {path.name for path in target.iterdir()} == {
        "adb.exe",
        "AdbWinApi.dll",
        "AdbWinUsbApi.dll",
        "NOTICE.txt",
    }


def test_stage_platform_tools_is_idempotent_in_place(tmp_path: Path) -> None:
    source = tmp_path / "tools"
    source.mkdir()
    for name in ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"):
        (source / name).write_bytes(b"binary")

    target = build_app.stage_platform_tools(source, source, platform="win32")

    assert target == source
    assert (source / "adb.exe").is_file()


def test_stage_platform_tools_rejects_missing_adb(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        build_app.stage_platform_tools(tmp_path, tmp_path / "stage", platform="win32")


def test_build_adds_bundled_platform_tools(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    commands: list[list[str]] = []
    source = tmp_path / "platform-tools"
    source.mkdir()
    (source / "adb.exe").write_bytes(b"binary")

    def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(build_app, "_platform", lambda: "win32")
    monkeypatch.setattr(build_app.subprocess, "run", fake_run)
    monkeypatch.setattr(build_app, "TOOLS_STAGE", tmp_path / "stage")

    build_app.build(onefile=False, clean=False, name="llmFWL", platform_tools=source)

    add_data = [command for command in commands[0] if "stage" in command]
    assert any(value.endswith(";tools") for value in add_data)
    assert (tmp_path / "stage" / "adb.exe").is_file()


def test_build_can_skip_platform_tools(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    commands: list[list[str]] = []
    source = tmp_path / "platform-tools"
    source.mkdir()
    (source / "adb.exe").write_bytes(b"binary")

    def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(build_app, "_platform", lambda: "win32")
    monkeypatch.setattr(build_app.subprocess, "run", fake_run)

    build_app.build(
        onefile=False,
        clean=False,
        name="llmFWL",
        platform_tools=source,
        bundle_platform_tools=False,
    )

    assert not any(value.endswith(";tools") for value in commands[0])


def test_package_onedir_creates_zip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(build_app, "ROOT", tmp_path)
    build = tmp_path / "dist" / "llmFWL"
    build.mkdir(parents=True)
    (build / "llmFWL.exe").write_bytes(b"exe")

    archive = build_app.package_onedir("llmFWL", "zip")

    assert archive == tmp_path / "dist" / "llmFWL.zip"
    assert archive.is_file()
    output = capsys.readouterr().out
    assert "ZIP 链接" in output
    assert archive.as_uri() in output


def test_cleanup_residual_dirs_removes_packaging_junk(tmp_path: Path) -> None:
    for name in ("pip-install-abc", "tmpabc123", "torchinductor_execution"):
        (tmp_path / name).mkdir()
    (tmp_path / "build" / "freeocs-models-stale").mkdir(parents=True)
    keep = tmp_path / "models"
    keep.mkdir()

    removed = build_app.cleanup_residual_dirs(tmp_path)

    assert not (tmp_path / "pip-install-abc").exists()
    assert not (tmp_path / "tmpabc123").exists()
    assert not (tmp_path / "torchinductor_execution").exists()
    assert not (tmp_path / "build" / "freeocs-models-stale").exists()
    assert keep.is_dir()
    assert {path.name for path in removed} == {
        "pip-install-abc", "tmpabc123", "torchinductor_execution", "freeocs-models-stale"
    }


def test_build_collects_core_submodules(monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[list[str]] = []

    def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(build_app, "_platform", lambda: "win32")
    monkeypatch.setattr(build_app.subprocess, "run", fake_run)

    build_app.build(onefile=False, clean=False, name="llmFWL")

    # Packages are loaded from .focpkg at runtime, so PyInstaller cannot see
    # the core helpers they import (freeocs.agent_state broke 0.2.0 builds).
    assert "--collect-submodules=freeocs" in commands[0]


def test_packages_only_import_existing_core_modules() -> None:
    imported: set[str] = set()
    for path in (build_app.ROOT / "packages" / "src").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith("freeocs."):
                    imported.add(node.module)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("freeocs."):
                        imported.add(alias.name)

    assert "freeocs.agent_state" in imported
    for name in imported:
        target = build_app.ROOT.joinpath(*name.split("."))
        assert target.with_suffix(".py").is_file() or target.is_dir(), name
