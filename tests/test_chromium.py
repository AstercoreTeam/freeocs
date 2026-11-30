# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from freeocs import chromium
from freeocs.browser_launcher import find_browsers


class FakeResponse:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self, size: int = -1) -> bytes:
        return self._data if size < 0 else self._data[:size]

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *args) -> None:
        return None


def test_platform_specs() -> None:
    assert chromium.platform_spec("win32") == ("Win_x64", "chrome-win.zip", "chrome-win/chrome.exe")
    assert chromium.platform_spec("linux") == ("Linux_x64", "chrome-linux.zip", "chrome-linux/chrome")


def test_archive_url() -> None:
    assert chromium.archive_url("https://mirror", 123, "win32") == (
        "https://mirror/Win_x64/123/chrome-win.zip"
    )


def test_list_revisions_from_json(monkeypatch) -> None:
    payload = json.dumps(
        [{"name": "100/"}, {"name": "120/"}, {"name": "110/"}, {"name": "not-a-rev/"}]
    ).encode()

    def fake_urlopen(url, timeout=20):
        return FakeResponse(payload)

    monkeypatch.setattr(chromium.urllib.request, "urlopen", fake_urlopen)
    assert chromium.list_revisions("https://mirror", "win32") == [100, 110, 120]


def test_install_from_zip(tmp_path: Path) -> None:
    archive = tmp_path / "chrome-win.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("chrome-win/chrome.exe", b"binary")

    executable = chromium.install_from_zip(archive, tmp_path / "chromium", revision="123")

    assert executable == tmp_path / "chromium" / "chrome-win" / "chrome.exe"
    assert (tmp_path / "chromium" / ".revision").read_text(encoding="utf-8") == "123"


def test_install_rejects_path_traversal(tmp_path: Path) -> None:
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../evil.txt", b"x")

    try:
        chromium.install_from_zip(archive, tmp_path / "chromium")
    except chromium.ChromiumError as exc:
        assert "非法路径" in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("path traversal was not rejected")


def test_bundled_chromium_is_preferred(tmp_path: Path) -> None:
    executable = tmp_path / "chrome-win" / "chrome.exe"
    executable.parent.mkdir()
    executable.write_bytes(b"")

    browsers = find_browsers(platform="win32", environ={}, extra_dirs=[tmp_path])

    assert browsers[0].name == "Chromium (bundled)"
    assert browsers[0].executable == str(executable)


def test_download_manager_reports_completion(monkeypatch, tmp_path: Path) -> None:
    executable = tmp_path / "chrome-win" / "chrome.exe"
    executable.parent.mkdir()
    executable.write_bytes(b"")

    def fake_download(target, **kwargs):
        progress = kwargs.get("progress")
        if progress is not None:
            progress(50, 100)
        return executable

    monkeypatch.setattr(chromium, "download_chromium", fake_download)
    manager = chromium.ChromiumDownloadManager(tmp_path / "chromium")
    manager.start()
    manager._thread.join(timeout=5)

    status = manager.status()
    assert status["state"] == "completed"
    assert status["percent"] == 100
    assert status["path"] == str(executable)


def test_chunk_spans_are_fixed() -> None:
    assert chromium._chunk_spans(20, 8) == [(0, 7), (8, 15), (16, 19)]


class RangeResponse:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self.status = 206
        self.headers: dict[str, str] = {}

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            data, self._data = self._data, b""
            return data
        data, self._data = self._data[:size], self._data[size:]
        return data

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        return None


def test_find_chromium_supports_thorium_and_chrome_for_testing_layouts(
    tmp_path: Path,
) -> None:
    for index, relative in enumerate(
        ("thorium.exe", "BIN/thorium.exe", "chrome-win64/chrome.exe")
    ):
        root = tmp_path / f"browser-{index}"
        executable = root / relative
        executable.parent.mkdir(parents=True)
        executable.touch()
        assert chromium.find_chromium(root) == executable


def test_thorium_mirrors_are_github_and_proxies() -> None:
    names = [name for name, _url in chromium.THORIUM_MIRRORS]
    assert names[0] == "GitHub"
    assert "ghproxy.net" in names
    for _name, url in chromium.THORIUM_MIRRORS:
        assert url.endswith(chromium.THORIUM_ARCHIVE)
        assert chromium.THORIUM_VERSION in url


def test_rank_thorium_mirrors_prefers_fastest() -> None:
    def fake_probe(url: str, **_kwargs) -> dict:
        return {"bytes_per_second": 3000 if "fast" in url else 100, "seconds": 1, "bytes": 1, "error": ""}

    ranked = chromium.rank_thorium_mirrors(
        mirrors=(("slow", "https://slow.example/file.zip"), ("fast", "https://fast.example/file.zip")),
        probe=fake_probe,
    )
    assert [item["name"] for item in ranked] == ["fast", "slow"]


def test_install_thorium_from_zip_replaces_old_browser(tmp_path: Path) -> None:
    archive = tmp_path / "thorium.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("BIN/thorium.exe", b"new")
        zf.writestr("BIN/138.0.7204.303/chrome.dll", b"dll")
    target = tmp_path / "chromium"
    (target / "chrome-win").mkdir(parents=True)
    (target / "chrome-win" / "chrome.exe").write_bytes(b"old")

    executable = chromium.install_thorium_from_zip(archive, target)

    assert executable == target / "BIN" / "thorium.exe"
    assert (target / "BIN" / "thorium.exe").read_bytes() == b"new"
    assert not (target / "chrome-win" / "chrome.exe").exists()


def test_multipart_download_and_resume(monkeypatch, tmp_path: Path) -> None:
    content = bytes(range(256)) * 4  # 1024 bytes
    requests: list[str] = []

    def fake_probe(url, timeout=60):
        return len(content), True

    def fake_urlopen(request, timeout=60):
        header = request.get_header("Range") or ""
        requests.append(header)
        start, end = header.split("=")[1].split("-")
        return RangeResponse(content[int(start) : int(end) + 1])

    monkeypatch.setattr(chromium, "_probe", fake_probe)
    monkeypatch.setattr(chromium.urllib.request, "urlopen", fake_urlopen)

    target = tmp_path / "chromium.zip"
    # Simulate a previous interrupted run: first 3 bytes of each chunk exist.
    for index, (start, _end) in enumerate(chromium._chunk_spans(len(content), 64)):
        part = target.with_name(f"{target.name}.part{index:04d}")
        part.write_bytes(content[start : start + 3])
    downloaded = {"value": 0}
    chromium._download_multipart(
        "https://mirror/file.zip",
        target,
        lambda done, total: downloaded.update(value=done),
        workers=4,
        timeout=5,
        chunk_size=64,
    )

    assert target.read_bytes() == content
    assert downloaded["value"] == len(content)
    assert not list(tmp_path.glob("*.part*"))
    assert any(header.startswith("bytes=") for header in requests)
