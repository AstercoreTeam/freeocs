# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

from types import SimpleNamespace

import pytest

from freeocs import browser_launcher
from freeocs.browser_launcher import (
    BrowserInstall,
    BrowserLaunchError,
    find_browsers,
    launch_supported_website,
    supported_websites,
)


def test_find_browsers_on_linux_path(monkeypatch: pytest.MonkeyPatch) -> None:
    executables = {
        "google-chrome": "/usr/bin/google-chrome",
        "microsoft-edge": "/usr/bin/microsoft-edge",
        "brave-browser": "/usr/bin/brave-browser",
        "chromium": "/usr/bin/chromium",
    }
    monkeypatch.setattr(
        browser_launcher.shutil,
        "which",
        lambda name: executables.get(name),
    )

    browsers = find_browsers(platform="linux", environ={})

    assert [(browser.name, browser.executable) for browser in browsers] == [
        ("Chrome", "/usr/bin/google-chrome"),
        ("Edge", "/usr/bin/microsoft-edge"),
        ("Brave", "/usr/bin/brave-browser"),
        ("Chromium", "/usr/bin/chromium"),
    ]


def test_find_browsers_in_windows_install_directory(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chrome = tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch()
    monkeypatch.setattr(browser_launcher.shutil, "which", lambda _name: None)

    browsers = find_browsers(
        platform="win32",
        environ={"ProgramFiles": str(tmp_path)},
    )

    assert browsers == [BrowserInstall("Chrome", str(chrome))]


def test_find_browsers_prefers_explicit_bundled_directory(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chromium = tmp_path / "download" / "chromium"
    executable = chromium / "chrome-win" / "chrome.exe"
    executable.parent.mkdir(parents=True)
    executable.touch()
    monkeypatch.setattr(browser_launcher.shutil, "which", lambda _name: "/usr/bin/edge")

    browsers = find_browsers(
        platform="win32",
        environ={},
        extra_dirs=[chromium],
    )

    assert browsers[0] == BrowserInstall("Chromium (bundled)", str(executable))


def test_windows_prefers_edge_before_chrome(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = tmp_path / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    chrome = tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe"
    for path in (edge, chrome):
        path.parent.mkdir(parents=True)
        path.touch()
    monkeypatch.setattr(browser_launcher.shutil, "which", lambda _name: None)

    browsers = find_browsers(
        platform="win32",
        environ={"ProgramFiles": str(tmp_path)},
    )

    assert [browser.name for browser in browsers] == ["Edge", "Chrome"]


def test_supported_websites_cover_builtin_modules() -> None:
    sites = {site["id"]: site for site in supported_websites()}

    assert set(sites) == {"ucampus", "welearn", "zhihuishu", "chaoxing"}
    assert sites["welearn"]["url"] == "https://welearn.sflep.com/"
    assert sites["welearn"]["module_id"] == "welearn"
    assert sites["zhihuishu"]["url"] == "https://www.zhihuishu.com/"
    assert sites["zhihuishu"]["module_id"] == "wisdomtree"
    assert sites["chaoxing"]["url"] == "https://i.chaoxing.com/"
    assert sites["chaoxing"]["module_id"] == "chaoxing"
    assert sites["ucampus"]["module_id"] == "ucampus"
    assert all(site["description"] for site in sites.values())


def test_launch_rejects_site_outside_allowlist(tmp_path) -> None:
    with pytest.raises(BrowserLaunchError, match="不支持的网页"):
        launch_supported_website(
            "https://example.com",
            extension_dir=tmp_path / "extension",
            profile_dir=tmp_path / "profile",
        )


def test_launch_requires_built_chromium_extension(tmp_path) -> None:
    with pytest.raises(BrowserLaunchError, match="manifest"):
        launch_supported_website(
            "ucampus",
            extension_dir=tmp_path / "extension",
            profile_dir=tmp_path / "profile",
        )


def test_launch_passes_bundled_chromium_directory(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extension = tmp_path / "extension"
    extension.mkdir()
    (extension / "manifest.json").write_text("{}", encoding="utf-8")
    chromium = tmp_path / "data" / "chromium"
    captured: dict[str, object] = {}

    def fake_find(**kwargs):
        captured.update(kwargs)
        return [BrowserInstall("Chromium (bundled)", "chrome.exe")]

    monkeypatch.setattr(browser_launcher, "find_browsers", fake_find)
    monkeypatch.setattr(
        browser_launcher.subprocess,
        "Popen",
        lambda _command: SimpleNamespace(pid=1),
    )

    launch_supported_website(
        "ucampus",
        extension_dir=extension,
        profile_dir=tmp_path / "profile",
        chromium_dir=chromium,
    )

    assert captured["extra_dirs"] == [chromium]


def test_launch_uses_new_window_and_extension(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    extension = tmp_path / "extension"
    extension.mkdir()
    (extension / "manifest.json").write_text("{}", encoding="utf-8")
    profile = tmp_path / "profile"
    monkeypatch.setattr(
        browser_launcher,
        "find_browsers",
        lambda **_kwargs: [BrowserInstall("Edge", "msedge.exe")],
    )
    commands: list[list[str]] = []

    def fake_popen(command: list[str]) -> SimpleNamespace:
        commands.append(command)
        return SimpleNamespace(pid=123)

    monkeypatch.setattr(browser_launcher.subprocess, "Popen", fake_popen)

    result = launch_supported_website(
        "ucampus",
        extension_dir=extension,
        profile_dir=profile,
    )

    assert commands == [
        [
            "msedge.exe",
            f"--user-data-dir={profile.resolve()}",
            f"--load-extension={extension.resolve()}",
            "--no-first-run",
            "--no-default-browser-check",
            "--new-window",
            "https://ucloud.unipus.cn/",
        ]
    ]
    assert result["browser"] == "Edge"
    assert result["site"] == "U校园"
    assert result["pid"] == "123"
    assert profile.is_dir()


def test_launch_thorium_uses_own_profile_and_crashpad_flags(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extension = tmp_path / "extension"
    extension.mkdir()
    (extension / "manifest.json").write_text("{}", encoding="utf-8")
    profile = tmp_path / "profile"
    monkeypatch.setattr(
        browser_launcher,
        "find_browsers",
        lambda **_kwargs: [BrowserInstall("Chromium (bundled)", "thorium.exe")],
    )
    commands: list[list[str]] = []

    def fake_popen(command: list[str]) -> SimpleNamespace:
        commands.append(command)
        return SimpleNamespace(pid=123)

    monkeypatch.setattr(browser_launcher.subprocess, "Popen", fake_popen)

    launch_supported_website(
        "chaoxing",
        extension_dir=extension,
        profile_dir=profile,
        chromium_dir=tmp_path / "chromium",
    )

    command = commands[0]
    assert f"--user-data-dir={(tmp_path / 'thorium').resolve()}" in command
    assert "--disable-breakpad" in command
    assert "--disable-crash-reporter" in command
    assert f"--load-extension={extension.resolve()}" in command


def test_launch_falls_back_when_bundled_chromium_crashes(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extension = tmp_path / "extension"
    extension.mkdir()
    (extension / "manifest.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        browser_launcher,
        "find_browsers",
        lambda **_kwargs: [
            BrowserInstall("Chromium (bundled)", "chrome.exe"),
            BrowserInstall("Edge", "msedge.exe"),
        ],
    )
    calls: list[list[str]] = []

    class FakeProcess:
        def __init__(self, pid: int, returncode) -> None:
            self.pid = pid
            self.returncode = returncode

        def poll(self):
            return self.returncode

    def fake_popen(command: list[str]) -> FakeProcess:
        calls.append(command)
        if len(calls) <= 2:  # bundled default + no-sandbox attempt both crash
            return FakeProcess(1, 1)
        return FakeProcess(2, None)

    monkeypatch.setattr(browser_launcher.subprocess, "Popen", fake_popen)

    result = launch_supported_website(
        "ucampus",
        extension_dir=extension,
        profile_dir=tmp_path / "profile",
    )

    assert result["browser"] == "Edge"
    assert len(calls) == 3
    assert calls[0][0] == "chrome.exe"
    assert "--no-sandbox" in calls[0]
    assert "--disable-gpu" in calls[0]
    assert "--no-sandbox" not in calls[1]
    assert calls[2][0] == "msedge.exe"
    assert f"--user-data-dir={tmp_path / 'profile' / 'Edge'}" in calls[2]
