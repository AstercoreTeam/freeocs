# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Download and locate the browser build used to load the llmFWL extension.

The default bundled browser is Thorium (a Chromium fork with H.264/AAC
proprietary codecs) from https://github.com/Alex313031/Thorium-Win.  Vanilla
Chromium snapshots are still supported as a fallback, but they cannot decode
common 学习通 MP4 videos.

Snapshots are fetched from the npmmirror mirror first, which is reachable from
mainland China; Google's storage bucket is kept as a fallback.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MIRRORS = (
    "https://registry.npmmirror.com/-/binary/chromium-browser-snapshots",
    "https://storage.googleapis.com/chromium-browser-snapshots",
)

# Thorium（https://github.com/Alex313031/Thorium-Win）是带 H.264/AAC 的
# Chromium 分支；Windows 便携包内部结构为 BIN/thorium.exe。
THORIUM_VERSION = "138.0.7204.303"
THORIUM_TAG = f"M{THORIUM_VERSION}"
THORIUM_ARCHIVE = f"thorium_AVX2_{THORIUM_VERSION}.zip"
THORIUM_RELEASE_PATH = (
    f"Alex313031/Thorium-Win/releases/download/{THORIUM_TAG}/{THORIUM_ARCHIVE}"
)
THORIUM_MIRRORS = (
    ("GitHub", f"https://github.com/{THORIUM_RELEASE_PATH}"),
    ("ghproxy.net", f"https://ghproxy.net/https://github.com/{THORIUM_RELEASE_PATH}"),
    ("gh-proxy.com", f"https://gh-proxy.com/https://github.com/{THORIUM_RELEASE_PATH}"),
    ("ghfast.top", f"https://ghfast.top/https://github.com/{THORIUM_RELEASE_PATH}"),
)

# platform -> (snapshot folder, archive name, executable inside the target dir)
_PLATFORM_SPECS: dict[str, tuple[str, str, str]] = {
    "win32": ("Win_x64", "chrome-win.zip", "chrome-win/chrome.exe"),
    "linux": ("Linux_x64", "chrome-linux.zip", "chrome-linux/chrome"),
    "darwin": ("Mac_Arm", "chrome-mac.zip", "chrome-mac/Chromium.app/Contents/MacOS/Chromium"),
}

Progress = Callable[[int, int], None]


class ChromiumError(RuntimeError):
    """Raised when a Chromium snapshot cannot be resolved or installed."""


def platform_spec(platform: str | None = None) -> tuple[str, str, str]:
    system = platform or sys.platform
    if system == "darwin":
        machine = os.uname().machine if hasattr(os, "uname") else ""
        folder = "Mac_Arm" if machine in {"arm64", "aarch64"} else "Mac"
        return (folder, "chrome-mac.zip", _PLATFORM_SPECS["darwin"][2])
    spec = _PLATFORM_SPECS.get(system)
    if spec is None:
        raise ChromiumError(f"暂不支持的平台：{system}")
    return spec


def list_revisions(mirror: str, platform: str | None = None, *, timeout: float = 20.0) -> list[int]:
    folder, _archive, _exe = platform_spec(platform)
    url = f"{mirror}/{folder}/"
    with urllib.request.urlopen(url, timeout=timeout) as response:
        raw = response.read()
    revisions: set[int] = set()
    try:
        entries = json.loads(raw)
    except json.JSONDecodeError:
        entries = None
    if isinstance(entries, list):
        for entry in entries:
            name = str((entry or {}).get("name", ""))
            match = re.fullmatch(r"(\d+)/?", name)
            if match:
                revisions.add(int(match.group(1)))
    else:
        for match in re.finditer(rb"<Key>(\d+)/</Key>", raw):
            revisions.add(int(match.group(1)))
    if not revisions:
        raise ChromiumError(f"镜像没有可用的 Chromium 版本：{url}")
    return sorted(revisions)


def latest_revision(platform: str | None = None) -> int:
    errors: list[str] = []
    for mirror in MIRRORS:
        try:
            return list_revisions(mirror, platform)[-1]
        except (OSError, ChromiumError) as exc:
            errors.append(f"{mirror}: {exc}")
    raise ChromiumError("无法获取 Chromium 版本列表：" + " | ".join(errors))


def archive_url(mirror: str, revision: int, platform: str | None = None) -> str:
    folder, archive, _exe = platform_spec(platform)
    return f"{mirror}/{folder}/{revision}/{archive}"


def executable_relative(platform: str | None = None) -> str:
    return platform_spec(platform)[2]


def bundled_chromium_dirs(
    extra_dirs: Sequence[Path] | None = None,
    environ: dict[str, str] | os._Environ[str] | None = None,
) -> list[Path]:
    """Return candidate directories for bundled/downloaded Chromium in priority order."""
    from .paths import app_root

    root = app_root()
    exe_dir = Path(sys.executable).resolve().parent
    candidates: list[Path] = [
        root / "chromium",
        root / "tools" / "chromium",
        root / "_internal" / "chromium",
        root / "_internal" / "tools" / "chromium",
        exe_dir / "chromium",
        exe_dir / "tools" / "chromium",
    ]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "chromium")
        candidates.append(Path(meipass) / "tools" / "chromium")
    candidates.extend(extra_dirs or [])
    env = os.environ if environ is None else environ
    configured = str(env.get("FREEOCS_CHROMIUM_DIR", "") or "").strip()
    if configured:
        candidates.append(Path(configured))
    candidates.extend([Path.cwd() / "chromium", Path.cwd() / "tools" / "chromium"])

    unique: list[Path] = []
    seen: set[Path] = set()
    for item in candidates:
        try:
            resolved = item.resolve()
        except OSError:
            resolved = item
        if resolved not in seen:
            seen.add(resolved)
            unique.append(item)
    return unique


def find_chromium(directory: Path) -> Path | None:
    """Return the browser executable inside a downloaded snapshot directory."""
    directory = Path(directory)
    for relative in (
        executable_relative(),
        "chrome.exe",
        "thorium.exe",
        "supermium.exe",
        "BIN/thorium.exe",
        "BIN/chrome.exe",
        "chrome",
        "chrome-win/chrome.exe",
        "chrome-win64/chrome.exe",
        "chrome-win32/chrome.exe",
        "chrome-linux/chrome",
        "Chromium.app/Contents/MacOS/Chromium",
    ):
        candidate = directory / relative
        if candidate.is_file():
            return candidate
    return None


def _download(url: str, target: Path, progress: Progress | None, *, timeout: float) -> None:
    """Download with HTTP Range resume; restart when the server ignores Range."""
    target.parent.mkdir(parents=True, exist_ok=True)
    existing = target.stat().st_size if target.is_file() else 0
    headers = {"User-Agent": "llmFWL/1.0"}
    if existing:
        headers["Range"] = f"bytes={existing}-"
    request = urllib.request.Request(url, headers=headers)
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and existing:
            return
        raise
    with response:
        status = getattr(response, "status", 200)
        length = int(response.headers.get("Content-Length") or 0)
        total = length + existing if status == 206 else length
        mode = "ab" if status == 206 and existing else "wb"
        if mode == "wb":
            existing = 0
        done = existing
        with target.open(mode) as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)
    if total and target.stat().st_size != total:
        raise ChromiumError(f"下载不完整：{target.stat().st_size}/{total} 字节")


def _chunk_spans(total: int, chunk_size: int = 8 * 1024 * 1024) -> list[tuple[int, int]]:
    """Fixed-size byte ranges so a later resume keeps the same layout."""
    return [
        (start, min(start + chunk_size - 1, total - 1))
        for start in range(0, total, chunk_size)
    ]


def _probe(url: str, *, timeout: float) -> tuple[int, bool]:
    """Return (content length, supports byte ranges)."""
    headers = {"User-Agent": "llmFWL/1.0"}
    request = urllib.request.Request(url, method="HEAD", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            length = int(response.headers.get("Content-Length") or 0)
            ranges = (response.headers.get("Accept-Ranges") or "").lower() == "bytes"
        if length:
            return length, ranges
    except (OSError, urllib.error.URLError):
        pass
    request = urllib.request.Request(url, headers={**headers, "Range": "bytes=0-0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if getattr(response, "status", 200) == 206:
            match = re.search(r"/(\d+)$", response.headers.get("Content-Range") or "")
            return (int(match.group(1)) if match else 0), True
        return int(response.headers.get("Content-Length") or 0), False


def _fetch_chunk(
    url: str,
    part: Path,
    start: int,
    end: int,
    *,
    timeout: float,
    on_bytes: Callable[[int], None],
    retries: int = 3,
) -> None:
    expected = end - start + 1
    for attempt in range(retries):
        have = part.stat().st_size if part.is_file() else 0
        if have > expected:
            part.unlink(missing_ok=True)
            have = 0
        if have == expected:
            return
        pos = start + have
        try:
            request = urllib.request.Request(
                url,
                headers={"Range": f"bytes={pos}-{end}", "User-Agent": "llmFWL/1.0"},
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if getattr(response, "status", 200) != 206:
                    raise ChromiumError("服务器未按 Range 返回分块")
                with part.open("ab" if have else "wb") as output:
                    while True:
                        data = response.read(1024 * 1024)
                        if not data:
                            break
                        output.write(data)
                        on_bytes(len(data))
            if part.stat().st_size != expected:
                raise ChromiumError(f"分块不完整：{part.stat().st_size}/{expected}")
            return
        except (OSError, urllib.error.URLError, ChromiumError):
            if attempt == retries - 1:
                raise
            time.sleep(0.5 * (attempt + 1))


def _download_multipart(
    url: str,
    target: Path,
    progress: Progress | None,
    *,
    workers: int,
    timeout: float,
    chunk_size: int = 8 * 1024 * 1024,
) -> None:
    """Parallel, resumable download; falls back to single-stream when needed."""
    target.parent.mkdir(parents=True, exist_ok=True)
    total, ranges = _probe(url, timeout=timeout)
    if total <= 0 or not ranges or total < chunk_size * 2 or workers <= 1:
        _download(url, target, progress, timeout=timeout)
        return
    if target.is_file() and target.stat().st_size == total:
        if progress is not None:
            progress(total, total)
        return
    spans = _chunk_spans(total, chunk_size)
    parts = [target.with_name(f"{target.name}.part{i:04d}") for i in range(len(spans))]
    downloaded = [
        min(part.stat().st_size, end - start + 1) if part.is_file() else 0
        for part, (start, end) in zip(parts, spans, strict=True)
    ]
    lock = threading.Lock()

    def report(delta: int, index: int) -> None:
        with lock:
            downloaded[index] += delta
            done = sum(downloaded)
        if progress is not None:
            progress(done, total)

    if progress is not None:
        progress(sum(downloaded), total)

    def run(index: int) -> None:
        start, end = spans[index]
        _fetch_chunk(
            url,
            parts[index],
            start,
            end,
            timeout=timeout,
            on_bytes=lambda count: report(count, index),
        )

    try:
        with ThreadPoolExecutor(max_workers=min(workers, len(spans))) as pool:
            list(pool.map(run, range(len(spans))))
        with target.open("wb") as output:
            for part in parts:
                with part.open("rb") as source:
                    shutil.copyfileobj(source, output, 1024 * 1024)
        if target.stat().st_size != total:
            raise ChromiumError(f"下载不完整：{target.stat().st_size}/{total} 字节")
    finally:
        if target.is_file() and target.stat().st_size == total:
            for part in parts:
                part.unlink(missing_ok=True)


def install_from_zip(
    zip_path: Path,
    target: Path,
    *,
    revision: str = "",
    progress: Progress | None = None,
) -> Path:
    """Extract a Chromium snapshot zip into *target* and return its executable."""
    zip_path = Path(zip_path)
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        members = archive.infolist()
        for index, member in enumerate(members):
            name = member.filename.replace("\\", "/")
            if name.startswith("/") or ".." in name.split("/"):
                raise ChromiumError(f"压缩包包含非法路径：{member.filename}")
            archive.extract(member, target)
            if progress is not None:
                progress(index + 1, len(members))
    executable = find_chromium(target)
    if executable is None:
        raise ChromiumError(f"压缩包内没有找到 Chromium 可执行文件：{zip_path}")
    if revision:
        (target / ".revision").write_text(str(revision), encoding="utf-8")
    if sys.platform != "win32":
        try:
            executable.chmod(0o755)
        except OSError:
            pass
    return executable


def probe_mirror_speed(
    url: str,
    *,
    sample_bytes: int = 2 * 1024 * 1024,
    timeout: float = 15.0,
) -> dict:
    """Measure a mirror with a small Range request; return bytes/second."""
    started = time.perf_counter()
    try:
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "llmFWL/1.0",
                "Range": f"bytes=0-{max(0, sample_bytes - 1)}",
            },
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200) or 200)
            data = response.read(sample_bytes)
        seconds = max(0.001, time.perf_counter() - started)
        return {
            "bytes": len(data),
            "seconds": round(seconds, 3),
            "bytes_per_second": int(len(data) / seconds),
            "status": status,
            "error": "",
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "bytes": 0,
            "seconds": 0.0,
            "bytes_per_second": 0,
            "status": 0,
            "error": str(exc),
        }


def rank_thorium_mirrors(
    *,
    mirrors: tuple[tuple[str, str], ...] | None = None,
    probe: Callable[..., dict] = probe_mirror_speed,
    sample_bytes: int = 2 * 1024 * 1024,
    timeout: float = 15.0,
) -> list[dict]:
    """Probe all Thorium mirrors and return fastest first."""
    items: list[dict] = []
    for name, url in mirrors or THORIUM_MIRRORS:
        try:
            result = probe(url, sample_bytes=sample_bytes, timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            result = {"bytes": 0, "seconds": 0.0, "bytes_per_second": 0, "error": str(exc)}
        items.append({"name": name, "url": url, **result})
    items.sort(
        key=lambda item: (int(item.get("bytes_per_second", 0)), -float(item.get("seconds", 999))),
        reverse=True,
    )
    return items


def install_thorium_from_zip(
    zip_path: Path,
    target: Path,
    *,
    progress: Progress | None = None,
) -> Path:
    """Install a Thorium zip while keeping the old browser as a rollback."""
    zip_path = Path(zip_path)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.parent / f".{target.name}.thorium-{os.getpid()}"
    backup = target.parent / f".{target.name}.old-{os.getpid()}"
    for path in (staging, backup):
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    try:
        executable = install_from_zip(
            zip_path,
            staging,
            revision=THORIUM_VERSION,
            progress=progress,
        )
        if "thorium" not in executable.name.lower() and find_chromium(staging) is None:
            raise ChromiumError(f"Thorium 包内没有可执行文件：{zip_path}")
        if target.exists():
            target.rename(backup)
        staging.rename(target)
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        installed = find_chromium(target)
        if installed is None:
            raise ChromiumError("Thorium 安装后找不到 thorium.exe")
        return installed
    except Exception:
        if backup.exists() and not target.exists():
            backup.rename(target)
        shutil.rmtree(staging, ignore_errors=True)
        raise


def download_thorium(
    target: Path,
    *,
    mirror: str | None = None,
    progress: Progress | None = None,
    extract_progress: Progress | None = None,
    workers: int = 4,
    timeout: float = 60.0,
    probe: Callable[..., dict] = probe_mirror_speed,
) -> Path:
    """Download Thorium from the fastest mirror and install it into target."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if mirror:
        candidates = [("custom", mirror)]
    else:
        ranked = rank_thorium_mirrors(probe=probe)
        for item in ranked:
            speed = int(item.get("bytes_per_second", 0) or 0)
            suffix = f" ({item['error']})" if item.get("error") else ""
            print(f"[browser] {item['name']}: {speed / 1024:.0f} KB/s{suffix}")
        candidates = [
            (item["name"], item["url"])
            for item in ranked
            if int(item.get("bytes_per_second", 0) or 0) > 0
        ] or list(THORIUM_MIRRORS)
    zip_path = target.parent / f"thorium-{THORIUM_VERSION}.zip"
    workers = max(1, min(8, int(workers)))
    errors: list[str] = []
    for name, url in candidates:
        print(f"[browser] 使用镜像：{name}")
        try:
            _download_multipart(
                url,
                zip_path,
                progress,
                workers=workers,
                timeout=timeout,
            )
            return install_thorium_from_zip(zip_path, target, progress=extract_progress)
        except (OSError, urllib.error.URLError, ChromiumError, zipfile.BadZipFile) as exc:
            errors.append(f"{name}: {exc}")
            zip_path.unlink(missing_ok=True)
    raise ChromiumError("Thorium 下载失败：" + " | ".join(errors))


def download_chromium(
    target: Path,
    *,
    revision: int | None = None,
    mirror: str | None = None,
    progress: Progress | None = None,
    extract_progress: Progress | None = None,
    workers: int | None = None,
    timeout: float = 60.0,
) -> Path:
    """Download and extract a Chromium snapshot into *target*."""
    target = Path(target)
    chosen_revision = revision or latest_revision()
    mirrors = [mirror] if mirror else list(MIRRORS)
    zip_path = target.parent / f"chromium-{chosen_revision}.zip"
    if workers is None:
        try:
            workers = int(os.environ.get("FREEOCS_CHROMIUM_WORKERS", "4"))
        except ValueError:
            workers = 4
    workers = max(1, min(8, workers))
    errors: list[str] = []
    for base in mirrors:
        url = archive_url(base, chosen_revision)
        try:
            _download_multipart(
                url,
                zip_path,
                progress,
                workers=workers,
                timeout=timeout,
            )
            return install_from_zip(
                zip_path,
                target,
                revision=str(chosen_revision),
                progress=extract_progress,
            )
        except (OSError, urllib.error.URLError, ChromiumError, zipfile.BadZipFile) as exc:
            errors.append(f"{url}: {exc}")
            zip_path.unlink(missing_ok=True)
    raise ChromiumError("Chromium 下载失败：" + " | ".join(errors))


def default_dir(portable: bool = False) -> Path:
    """Preferred install directory: data dir, then ``tools/chromium``."""
    try:
        from .paths import build_paths, ensure_writable

        paths = build_paths(portable=portable).ensure()
        if ensure_writable(paths):
            return paths.data_dir / "chromium"
    except OSError:
        pass
    return Path.cwd() / "tools" / "chromium"


class ChromiumDownloadManager:
    """Background Chromium download used by the UI console."""

    def __init__(self, target: Path | None = None) -> None:
        self.target = Path(target) if target is not None else default_dir()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._state: dict[str, object] = {
            "state": "idle",
            "percent": 0,
            "downloaded": 0,
            "total": 0,
            "path": "",
            "error": "",
            "revision": None,
        }

    def start(
        self, revision: int | None = None, workers: int | None = None
    ) -> dict[str, object]:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return dict(self._state)
            self._state = {
                "state": "downloading",
                "percent": 0,
                "downloaded": 0,
                "total": 0,
                "path": "",
                "error": "",
                "revision": revision,
            }
            self._thread = threading.Thread(
                target=self._run,
                args=(revision, workers),
                name="freeocs-chromium",
                daemon=True,
            )
            self._thread.start()
            return dict(self._state)

    def _run(self, revision: int | None, workers: int | None) -> None:
        try:
            executable = download_chromium(
                self.target,
                revision=revision,
                workers=workers,
                progress=self._progress,
            )
        except Exception as exc:  # noqa: BLE001 - report to the UI
            with self._lock:
                self._state.update(
                    state="failed",
                    error=str(exc) or exc.__class__.__name__,
                )
            return
        with self._lock:
            self._state.update(
                state="completed",
                percent=100,
                path=str(executable),
                error="",
            )

    def _progress(self, done: int, total: int) -> None:
        with self._lock:
            self._state.update(
                downloaded=done,
                total=total,
                percent=int(done * 100 / total) if total else 0,
            )

    def status(self) -> dict[str, object]:
        with self._lock:
            return dict(self._state)

    def installed(self) -> Path | None:
        for directory in bundled_chromium_dirs(extra_dirs=[self.target]):
            executable = find_chromium(directory)
            if executable is not None:
                return executable
        return None
