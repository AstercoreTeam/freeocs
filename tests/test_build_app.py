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

_ORIGINAL_RELEASE = build_app.release_build_dir


@pytest.fixture(autouse=True)
def _skip_release_build_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep build() tests hermetic: never touch real dist/ processes."""
    monkeypatch.setattr(build_app, "release_build_dir", lambda _target: None)


def test_release_build_dir_missing_is_noop(tmp_path: Path) -> None:
    build_app.release_build_dir(tmp_path / "missing")


def test_locked_build_files_ignores_writable_files(tmp_path: Path) -> None:
    (tmp_path / "llmFWL.exe").write_bytes(b"x")
    assert build_app._locked_build_files(tmp_path) == []


def test_release_build_dir_aborts_on_locked_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "llmFWL"
    target.mkdir()
    monkeypatch.setattr(build_app, "_stop_processes_under", lambda _root: [])
    monkeypatch.setattr(
        build_app, "_locked_build_files", lambda _root: [target / "chromium" / "chrome.dll"]
    )
    monkeypatch.setattr(build_app, "release_build_dir", _ORIGINAL_RELEASE)

    with pytest.raises(SystemExit) as exc_info:
        build_app.release_build_dir(target)
    assert "仍被占用" in str(exc_info.value)


def test_windows_build_does_not_collect_gtk(monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[list[str]] = []

    def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(build_app.sys, "platform", "win32")
    monkeypatch.setattr(build_app.subprocess, "run", fake_run)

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

    monkeypatch.setattr(build_app.sys, "platform", "linux")
    monkeypatch.setattr(build_app.subprocess, "run", fake_run)

    build_app.build(onefile=False, clean=False, name="llmFWL")

    assert "--hidden-import=webview.platforms.gtk" in commands[0]
    assert "--hidden-import=gi.repository.WebKit2" in commands[0]


def test_build_collects_core_submodules(monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[list[str]] = []

    def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(build_app.sys, "platform", "win32")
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


def test_windows_target_option_is_supported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_app.sys, "platform", "win32")
    monkeypatch.setattr(build_app, "build", lambda **_: Path("llmFWL.exe"))

    assert build_app.main(["--windows"]) == 0


def test_cross_platform_target_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_app.sys, "platform", "linux")

    with pytest.raises(SystemExit) as exc_info:
        build_app.main(["--windows"])
    assert exc_info.value.code == 2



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


def test_prune_duplicate_sources_removes_pyz_members(tmp_path: Path) -> None:
    internal = tmp_path / "_internal"
    package = internal / "torch" / "pkg"
    package.mkdir(parents=True)
    (internal / "torch" / "__init__.py").write_text("x", encoding="utf-8")
    (package / "mod.py").write_text("x", encoding="utf-8")
    (internal / "torch" / "only_data.py").write_text("x", encoding="utf-8")
    (internal / "torch" / "config.py").write_text(
        "install_config_module(sys.modules[__name__])", encoding="utf-8"
    )

    removed = build_app.prune_duplicate_sources(
        internal, {"torch", "torch.pkg.mod", "torch.config"}
    )

    assert removed == 2
    assert (internal / "torch" / "only_data.py").is_file()
    # Modules that read their own source must keep the .py file.
    assert (internal / "torch" / "config.py").is_file()
    assert not (internal / "torch" / "__init__.py").exists()


def test_prune_package_archives_keeps_newest_per_id(tmp_path: Path) -> None:
    for name in (
        "ucampus-0.9.0.focpkg",
        "ucampus-0.13.16.focpkg",
        "tts_kokoclone-0.3.2.focpkg",
        "not-a-package.focpkg",
    ):
        (tmp_path / name).write_bytes(b"x")

    removed = build_app.prune_package_archives(tmp_path)

    assert removed == 1
    assert (tmp_path / "ucampus-0.13.16.focpkg").is_file()
    assert not (tmp_path / "ucampus-0.9.0.focpkg").exists()
    assert (tmp_path / "tts_kokoclone-0.3.2.focpkg").is_file()


def test_prune_espeak_languages_keeps_supported(tmp_path: Path) -> None:
    internal = tmp_path / "_internal"
    data = internal / "espeakng_loader" / "espeak-ng-data"
    data.mkdir(parents=True)
    for name in ("en_dict", "cmn_dict", "ru_dict", "lb_dict"):
        (data / name).write_bytes(b"x")

    removed = build_app.prune_espeak_languages(internal)

    assert removed == 2
    assert (data / "en_dict").is_file()
    assert (data / "cmn_dict").is_file()
    assert not (data / "ru_dict").exists()


def test_trim_runtime_drops_unused_assets(tmp_path: Path) -> None:
    output = tmp_path / "dist" / "llmFWL"
    internal = output / "_internal"
    files = [
        "cv2/opencv_videoio_ffmpeg510_64.dll",
        "jieba/lac_small/model_baseline/word_emb",
        "jieba/analyse/idf.txt",
        "jieba/dict.txt",
        "PIL/_avif.cp312-win_amd64.pyd",
        "PIL/_imaging.cp312-win_amd64.pyd",
        "numpy/_core/tests/test_x.py",
        "numpy/__init__.py",
        "foo.pyi",
        "tools/adb.exe",
        "scipy/__init__.py",
        "hf_xet/hf_xet.pyd",
        "tcl8/init.tcl",
        "tcl86t.dll",
        "_tkinter.pyd",
        "espeakng_loader/espeak-ng-data/en_dict",
        "espeakng_loader/espeak-ng-data/ru_dict",
    ]
    for relative in files:
        target = internal / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"x")

    build_app.trim_runtime(output, work_dir=tmp_path / "work")

    for relative in (
        "cv2/opencv_videoio_ffmpeg510_64.dll",
        "jieba/lac_small",
        "jieba/analyse/idf.txt",
        "PIL/_avif.cp312-win_amd64.pyd",
        "numpy/_core/tests",
        "foo.pyi",
        "tools",
        "scipy",
        "hf_xet",
        "tcl8",
        "tcl86t.dll",
        "_tkinter.pyd",
        "espeakng_loader/espeak-ng-data/ru_dict",
    ):
        assert not (internal / relative).exists(), relative
    for relative in ("jieba/dict.txt", "PIL/_imaging.cp312-win_amd64.pyd", "numpy/__init__.py"):
        assert (internal / relative).is_file(), relative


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
