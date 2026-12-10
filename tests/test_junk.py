# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""垃圾清理：只删缓存，不碰登录状态。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from freeocs import junk
from freeocs.api import UiApi
from freeocs.paths import AppPaths, build_paths

ROOT = Path(__file__).resolve().parent.parent


def make_paths(tmp_path: Path) -> AppPaths:
    """Portable layout so every cache lives under ``tmp_path``."""
    return build_paths(
        portable=True,
        repo=tmp_path / "repo",
        portable_root=tmp_path / "app",
    ).ensure()


def _write(path: Path, payload: bytes = b"x" * 1024) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def _build_layout(tmp_path: Path) -> tuple[object, Path]:
    paths = make_paths(tmp_path)
    profile = paths.data_dir / "browser-profiles" / "thorium"
    _write(profile / "Default" / "Cache" / "f_000001")
    _write(profile / "Default" / "Code Cache" / "js" / "index")
    _write(profile / "Default" / "Cookies", b"login-state")
    _write(profile / "Default" / "Preferences", b"{}")
    _write(profile / "Crashpad" / "reports" / "dump.dmp")
    _write(paths.cache_dir / "webview" / "Cache" / "data_0")
    _write(paths.data_dir / "tmp" / "download.part")
    _write(paths.data_dir / "chromium-157-backup" / "chrome.dll")
    return paths, profile


def test_scan_reports_caches_and_ignores_nothing_else(tmp_path: Path) -> None:
    paths, profile = _build_layout(tmp_path)
    report = junk.scan_junk(paths)

    items = {item["id"]: item for item in report["items"]}
    assert items["browser_cache"]["size_bytes"] > 0
    assert items["browser_crashpad"]["size_bytes"] > 0
    assert items["webview_cache"]["size_bytes"] > 0
    assert items["temp_files"]["size_bytes"] > 0
    assert items["old_browser"]["size_bytes"] > 0
    assert report["total_bytes"] > 0

    # Cookies / Preferences 不在任何清理项里。
    listed = "\n".join(
        path for item in report["items"] for path in item["paths"]
    )
    assert "Cookies" not in listed
    assert "Preferences" not in listed
    assert str(profile / "Default" / "Cache") in listed


def test_clean_junk_only_removes_selected_items(tmp_path: Path) -> None:
    paths, profile = _build_layout(tmp_path)
    result = junk.clean_junk(paths, ["browser_cache"])

    assert result["cleaned"] == ["browser_cache"]
    assert result["freed_bytes"] > 0
    assert not (profile / "Default" / "Cache").exists() or not any(
        (profile / "Default" / "Cache").iterdir()
    )
    # 其它项还在，登录状态也还在。
    assert (profile / "Default" / "Cookies").read_bytes() == b"login-state"
    assert (profile / "Crashpad" / "reports" / "dump.dmp").is_file()
    assert (paths.cache_dir / "webview" / "Cache" / "data_0").is_file()


def test_clean_junk_defaults_skip_the_browser_backup(tmp_path: Path) -> None:
    paths, profile = _build_layout(tmp_path)
    result = junk.clean_junk(paths, None)

    cleaned = set(result["cleaned"])
    assert "webview_cache" in cleaned
    assert "browser_cache" in cleaned
    assert "browser_crashpad" in cleaned
    assert "temp_files" in cleaned
    assert "old_browser" not in cleaned
    assert (paths.data_dir / "chromium-157-backup" / "chrome.dll").is_file()
    assert (profile / "Default" / "Cookies").is_file()
    assert not (profile / "Crashpad" / "reports" / "dump.dmp").exists()


def test_python_cache_scan_finds_dunder_pycache(tmp_path: Path) -> None:
    paths, _profile = _build_layout(tmp_path)
    cache = tmp_path / "src" / "__pycache__" / "mod.cpython-312.pyc"
    _write(cache)
    report = junk.scan_junk(paths, install_root=tmp_path)
    items = {item["id"]: item for item in report["items"]}
    assert items["python_cache"]["file_count"] >= 1

    result = junk.clean_junk(paths, ["python_cache"], install_root=tmp_path)
    assert "python_cache" in result["cleaned"]
    assert not cache.exists()


def test_unknown_items_are_ignored(tmp_path: Path) -> None:
    paths, profile = _build_layout(tmp_path)
    result = junk.clean_junk(paths, ["nope", "also-nope"])
    assert result["cleaned"] == []
    assert (profile / "Default" / "Cache" / "f_000001").is_file()


def test_api_exposes_junk_scan_and_clean(tmp_path: Path) -> None:
    paths, profile = _build_layout(tmp_path)
    api = UiApi(SimpleNamespace(paths=paths))

    scanned = api.scan_junk_files()
    assert scanned["ok"] is True
    assert scanned["total_bytes"] > 0

    cleaned = api.clean_junk_files(["browser_crashpad"])
    assert cleaned["ok"] is True
    assert cleaned["deleted_files"] >= 1
    assert not (profile / "Crashpad" / "reports" / "dump.dmp").exists()
