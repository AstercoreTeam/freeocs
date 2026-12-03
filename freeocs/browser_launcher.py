# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Launch supported websites in a Chromium browser with the local bridge loaded."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from .chromium import find_chromium
from .paths import app_root


@dataclass(frozen=True, slots=True)
class BrowserInstall:
    name: str
    executable: str


@dataclass(frozen=True, slots=True)
class SupportedWebsite:
    id: str
    name: str
    description: str
    url: str
    module_id: str = ""


SUPPORTED_WEBSITES = (
    SupportedWebsite(
        "ucampus",
        "U校园",
        "课程、听力与口语练习；会使用语音转写、语音合成和回填答案。",
        "https://ucloud.unipus.cn/",
    ),
    SupportedWebsite(
        "welearn",
        "WE Learn",
        "随行课堂练习与测试；按课件答案数据回填，默认停在提交页等待人工确认。",
        "https://welearn.sflep.com/",
    ),
    SupportedWebsite(
        "zhihuishu",
        "智慧树",
        "课程目录、章节测验与练习；默认停在提交页等待人工确认。",
        "https://www.zhihuishu.com/",
        "wisdomtree",
    ),
    SupportedWebsite(
        "chaoxing",
        "学习通",
        "课程视频自动播放、视频弹题与章节测验/作业；默认停在提交页等待人工确认。",
        "https://i.chaoxing.com/",
        "chaoxing",
    ),
)


class BrowserLaunchError(RuntimeError):
    """Raised when a supported site cannot be opened with the bridge enabled."""


def supported_websites() -> list[dict[str, str]]:
    return [
        {
            "id": site.id,
            "name": site.name,
            "description": site.description,
            "url": site.url,
            "module_id": site.module_id or site.id,
        }
        for site in SUPPORTED_WEBSITES
    ]


def find_browsers(
    *,
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
    extra_dirs: Sequence[Path] | None = None,
) -> list[BrowserInstall]:
    system = platform or sys.platform
    env = os.environ if environ is None else environ
    found: list[BrowserInstall] = []
    seen: set[str] = set()

    def add(name: str, executable: str | None) -> None:
        if not executable:
            return
        key = os.path.normcase(os.path.abspath(executable))
        if key not in seen:
            found.append(BrowserInstall(name, executable))
            seen.add(key)

    # A bundled/downloaded Chromium is tried first: it is the most reliable
    # backend for --load-extension and does not depend on the user installing
    # Chrome/Edge.
    candidates: list[Path] = []
    configured = str(env.get("FREEOCS_CHROMIUM_DIR", "") or "").strip()
    if configured:
        candidates.append(Path(configured))
    candidates.extend(extra_dirs or [])
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "tools" / "chromium")
        candidates.append(Path(meipass) / "chromium")
    candidates.extend(
        [
            Path(sys.executable).resolve().parent / "tools" / "chromium",
            Path(sys.executable).resolve().parent / "chromium",
            app_root() / "tools" / "chromium",
            app_root() / "_internal" / "chromium",
            app_root() / "chromium",
            Path.cwd() / "tools" / "chromium",
            Path.cwd() / "chromium",
        ]
    )
    for directory in candidates:
        executable = find_chromium(directory)
        if executable is not None:
            add("Chromium (bundled)", str(executable))
            break

    if system == "win32":
        specs = (
            (
                "Edge",
                "msedge.exe",
                (("Microsoft", "Edge", "Application", "msedge.exe"),),
            ),
            (
                "Chrome",
                "chrome.exe",
                (("Google", "Chrome", "Application", "chrome.exe"),),
            ),
            (
                "Brave",
                "brave.exe",
                (("BraveSoftware", "Brave-Browser", "Application", "brave.exe"),),
            ),
            ("Chromium", "chromium.exe", ()),
        )
        roots = (
            env.get("ProgramFiles", ""),
            env.get("ProgramFiles(x86)", ""),
            env.get("LOCALAPPDATA", ""),
        )
        for name, binary, suffixes in specs:
            path = shutil.which(binary)
            if not path:
                for root in roots:
                    if not root:
                        continue
                    for suffix in suffixes:
                        candidate = Path(root).joinpath(*suffix)
                        if candidate.is_file():
                            path = str(candidate)
                            break
                    if path:
                        break
            add(name, path)
        return found

    specs = (
        ("Chrome", ("google-chrome", "google-chrome-stable")),
        ("Edge", ("microsoft-edge", "microsoft-edge-stable")),
        ("Brave", ("brave-browser", "brave")),
        ("Chromium", ("chromium", "chromium-browser")),
    )
    for name, binaries in specs:
        for binary in binaries:
            path = shutil.which(binary)
            if path:
                add(name, path)
                break
    return found


def _spawn(command: list[str]) -> subprocess.Popen:
    return subprocess.Popen(command)


def _launch_healthy(process: subprocess.Popen, wait_seconds: float = 1.0) -> bool:
    """A browser that exits immediately crashed; a running window is healthy."""
    time.sleep(wait_seconds)
    poll = getattr(process, "poll", None)
    if poll is None:
        return True
    return poll() in (None, 0)


def launch_supported_website(
    site_id: str,
    *,
    extension_dir: Path,
    profile_dir: Path,
    chromium_dir: Path | None = None,
) -> dict[str, str]:
    site = next((item for item in SUPPORTED_WEBSITES if item.id == site_id), None)
    if site is None:
        raise BrowserLaunchError(f"不支持的网页：{site_id}")

    extension = extension_dir.expanduser().resolve()
    if not (extension / "manifest.json").is_file():
        raise BrowserLaunchError(f"浏览器扩展不存在或缺少 manifest：{extension}")

    # The downloader installs Chromium under <data>/chromium, which is not
    # one of the source-tree default locations.  Pass it explicitly so the
    # bundled browser wins over an installed Edge/Chrome.
    extra_dirs = [chromium_dir] if chromium_dir is not None else None
    browsers = find_browsers(extra_dirs=extra_dirs)
    if not browsers:
        raise BrowserLaunchError(
            "未找到支持自动加载扩展的 Chromium 浏览器，请安装 Chrome、Edge、Brave 或 Chromium。"
        )
    profile = profile_dir.expanduser().resolve()
    profile.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    for index, browser in enumerate(browsers):
        # Keep the bundled Chromium profile stable, but give fallback browsers
        # their own profile.  Otherwise Edge can hold Chromium's profile lock
        # and a later Chromium launch exits into the "already running" path.
        browser_profile = (
            profile
            if index == 0 or "Chromium (bundled)" in browser.name
            else profile / browser.name.replace(" ", "_")
        )
        if "Chromium (bundled)" in browser.name:
            # Thorium/Chrome-for-Testing 与旧 Chromium 的 profile 版本不兼容，
            # 按可执行文件名使用独立 profile，避免降级损坏。
            stem = Path(browser.executable).stem.lower()
            if stem not in {"chrome", "chromium"}:
                browser_profile = profile.parent / stem
        browser_profile.mkdir(parents=True, exist_ok=True)
        is_chromium = "Chromium" in browser.name or "chrome" in Path(
            browser.executable
        ).name.lower()
        is_thorium = Path(browser.executable).stem.lower() == "thorium"
        attempts: list[tuple[list[str], str]] = [([], "默认")]
        if "Chromium (bundled)" in browser.name:
            # Snapshot builds fail inside the Windows sandbox before the
            # window appears, but often survive the first health check.  Use
            # these flags on the first attempt instead of waiting for a crash.
            no_sandbox = ["--no-sandbox", "--disable-gpu"]
            if is_thorium:
                # Thorium's crashpad handler is blocked by the sandbox too.
                no_sandbox.extend(["--disable-breakpad", "--disable-crash-reporter", "--disable-logging"])
            attempts = [
                (no_sandbox, "no-sandbox"),
                ([], "默认"),
            ]
        elif is_chromium:
            attempts.append((["--no-sandbox", "--disable-gpu"], "no-sandbox"))
        for extra, label in attempts:
            command = [
                browser.executable,
                *extra,
                f"--user-data-dir={browser_profile}",
                f"--load-extension={extension}",
                "--no-first-run",
                "--no-default-browser-check",
                "--new-window",
                site.url,
            ]
            try:
                process = _spawn(command)
            except OSError as exc:
                errors.append(f"{browser.name}（{label}）无法执行：{exc}")
                continue
            if _launch_healthy(process):
                return {
                    "site": site.name,
                    "browser": browser.name,
                    "profile_dir": str(browser_profile),
                    "pid": str(process.pid),
                }
            errors.append(
                f"{browser.name}（{label}）启动后立即退出，退出码 {process.returncode}"
            )
    raise BrowserLaunchError(
        "浏览器无法启动，已尝试："
        + "；".join(errors)
        + "。可改用系统 Edge/Chrome，或查看 Chromium 的 chrome-win\\debug.log。"
    )
