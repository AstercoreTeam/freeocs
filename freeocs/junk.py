# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""垃圾清理：扫描并删除缓存与临时文件。

这里只处理「删了不影响使用」的东西：WebView 缓存、浏览器配置里的缓存目录、
崩溃转储、临时目录、Python 编译缓存和旧版浏览器备份。登录状态（Cookies）、
书签、设置、模型和下载的插件都不在清理范围内。
"""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .paths import AppPaths, app_root

#: Chromium 配置文件里可以安全删除的缓存目录（登录态在 Cookies / Login Data，不在这些目录）。
BROWSER_CACHE_DIRS: tuple[str, ...] = (
    "Cache",
    "Code Cache",
    "GPUCache",
    "GrShaderCache",
    "ShaderCache",
    "DawnCache",
    "DawnGraphiteCache",
    "DawnWebGPUCache",
    "GraphiteDawnCache",
    "blob_storage",
    "component_crx_cache",
    "extensions_crx_cache",
    "segmentation_platform",
    "safe_browsing",
    "Safe Browsing",
    "Crashpad",
    "Service Worker",
    "Temporary",
)

#: 浏览器配置根目录下允许扫描的层级（含 ``Default/`` 子目录）。
PROFILE_SUBDIRS: tuple[str, ...] = ("", "Default")


@dataclass(frozen=True, slots=True)
class JunkItem:
    id: str
    label: str
    description: str
    default_checked: bool = True


JUNK_ITEMS: tuple[JunkItem, ...] = (
    JunkItem(
        id="webview_cache",
        label="WebView 缓存",
        description="程序内置浏览器（WebView）产生的网页缓存，删除后下次加载会重新下载。",
    ),
    JunkItem(
        id="browser_cache",
        label="浏览器缓存",
        description="专用浏览器配置里的 Cache / Code Cache / GPUCache 等目录，不影响登录状态。",
    ),
    JunkItem(
        id="browser_crashpad",
        label="浏览器崩溃转储",
        description="浏览器崩溃时写下的 dump 文件，只用于排查问题。",
    ),
    JunkItem(
        id="temp_files",
        label="临时文件",
        description="运行过程中产生的临时目录（下载中转、OCR/音频中间文件等）。",
    ),
    JunkItem(
        id="python_cache",
        label="Python 编译缓存",
        description="源码目录里的 __pycache__ 与 .pyc，删除后会自动重新生成。",
    ),
    JunkItem(
        id="old_browser",
        label="旧版浏览器备份",
        description="升级浏览器时留下的 chromium-*-backup 备份目录，确认新版本正常后可删除。",
        default_checked=False,
    ),
)


@dataclass(frozen=True, slots=True)
class JunkTarget:
    """A concrete path belonging to one :class:`JunkItem`."""

    item_id: str
    path: Path
    mode: str = "contents"  # contents: 清空目录但保留目录本身；path: 直接删除文件/目录


def _unique_paths(candidates: Iterable[Path]) -> list[Path]:
    result: list[Path] = []
    seen: set[Path] = set()
    for path in candidates:
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved in seen:
            continue
        seen.add(resolved)
        result.append(path)
    return result


def _profile_roots(paths: AppPaths) -> list[Path]:
    root = paths.data_dir / "browser-profiles"
    if not root.is_dir():
        return []
    try:
        return sorted(
            (entry for entry in root.iterdir() if entry.is_dir() and not entry.is_symlink()),
            key=lambda item: item.name.lower(),
        )
    except OSError:
        return []


def _browser_cache_targets(paths: AppPaths, *, crashpad: bool) -> list[Path]:
    found: list[Path] = []
    for profile in _profile_roots(paths):
        for sub in PROFILE_SUBDIRS:
            base = profile / sub if sub else profile
            if not base.is_dir():
                continue
            for name in BROWSER_CACHE_DIRS:
                if (name == "Crashpad") is not crashpad:
                    continue
                candidate = base / name
                if candidate.exists() and not candidate.is_symlink():
                    found.append(candidate)
    return _unique_paths(found)


def _python_cache_targets(install_root: Path, *, limit: int = 400) -> list[Path]:
    """``__pycache__`` 目录（只存在于源码运行模式）。"""
    found: list[Path] = []
    stack = [install_root]
    visited = 0
    while stack and visited < limit:
        current = stack.pop()
        visited += 1
        try:
            children = list(current.iterdir())
        except OSError:
            continue
        for child in children:
            if child.is_symlink():
                continue
            name = child.name
            if not child.is_dir():
                continue
            if name in {"__pycache__", ".git", ".venv", "node_modules", "pytest-of-execution"}:
                if name == "__pycache__":
                    found.append(child)
                continue
            stack.append(child)
    return _unique_paths(found)


def junk_targets(
    paths: AppPaths,
    install_root: Path | None = None,
) -> dict[str, list[JunkTarget]]:
    """Map item id -> concrete targets that exist right now."""
    root = (install_root or app_root()).resolve()
    result: dict[str, list[JunkTarget]] = {}

    webview = [paths.cache_dir]
    result["webview_cache"] = [
        JunkTarget("webview_cache", item)
        for item in _unique_paths(webview)
        if item.exists()
    ]

    result["browser_cache"] = [
        JunkTarget("browser_cache", item)
        for item in _browser_cache_targets(paths, crashpad=False)
    ]
    result["browser_crashpad"] = [
        JunkTarget("browser_crashpad", item)
        for item in _browser_cache_targets(paths, crashpad=True)
    ]

    temp_candidates = [paths.data_dir / "tmp"]
    result["temp_files"] = [
        JunkTarget("temp_files", item)
        for item in _unique_paths(temp_candidates)
        if item.exists()
    ]

    result["python_cache"] = [
        JunkTarget("python_cache", item, mode="path")
        for item in _python_cache_targets(root)
    ]

    backups: list[Path] = []
    try:
        backups = [
            item
            for item in paths.data_dir.glob("chromium-*-backup")
            if item.is_dir() and not item.is_symlink()
        ]
    except OSError:
        backups = []
    result["old_browser"] = [
        JunkTarget("old_browser", item) for item in _unique_paths(backups)
    ]
    return result


def _measure(path: Path) -> tuple[int, int]:
    if not path.exists():
        return 0, 0
    if path.is_file():
        try:
            return path.stat().st_size, 1
        except OSError:
            return 0, 0
    total = 0
    files = 0
    for current, _dirs, names in path.walk(on_error=lambda _e: None):
        for name in names:
            try:
                total += (current / name).stat().st_size
                files += 1
            except OSError:
                pass
    return total, files


def scan_junk(paths: AppPaths, install_root: Path | None = None) -> dict[str, Any]:
    """扫描垃圾文件，返回每一项的大小与涉及路径。"""
    targets = junk_targets(paths, install_root=install_root)
    items: list[dict[str, Any]] = []
    total_bytes = 0
    total_files = 0

    for spec in JUNK_ITEMS:
        entries: list[dict[str, Any]] = []
        item_bytes = 0
        item_files = 0
        for target in targets.get(spec.id, []):
            size, files = _measure(target.path)
            item_bytes += size
            item_files += files
            entries.append({
                "path": str(target.path),
                "size_bytes": size,
                "file_count": files,
            })
        total_bytes += item_bytes
        total_files += item_files
        items.append({
            "id": spec.id,
            "label": spec.label,
            "description": spec.description,
            "default_checked": spec.default_checked,
            "size_bytes": item_bytes,
            "file_count": item_files,
            "paths": [entry["path"] for entry in entries],
            "entries": entries,
            "available": bool(entries),
        })

    return {
        "scanned_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total_bytes": total_bytes,
        "total_files": total_files,
        "items": items,
    }


def _clear_contents(directory: Path) -> tuple[int, int, int]:
    """Delete everything inside *directory*, keeping the directory itself."""
    freed = 0
    deleted = 0
    skipped = 0
    try:
        entries = list(directory.iterdir())
    except OSError:
        return 0, 0, 1
    for entry in entries:
        if entry.is_symlink():
            skipped += 1
            continue
        if entry.is_dir():
            sub_freed, sub_deleted, sub_skipped = _clear_contents(entry)
            freed += sub_freed
            deleted += sub_deleted
            skipped += sub_skipped
            try:
                entry.rmdir()
            except OSError:
                pass
            continue
        try:
            size = entry.stat().st_size
        except OSError:
            size = 0
        try:
            entry.unlink()
            freed += size
            deleted += 1
        except OSError:
            # 正在被浏览器占用的缓存文件：跳过，下次再清。
            skipped += 1
    return freed, deleted, skipped


def _remove_path(path: Path) -> tuple[int, int, int]:
    if path.is_symlink() or path.is_file():
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        try:
            path.unlink()
            return size, 1, 0
        except OSError:
            return 0, 0, 1
    if path.is_dir():
        freed, deleted, skipped = _clear_contents(path)
        try:
            path.rmdir()
        except OSError:
            pass
        return freed, deleted, skipped
    return 0, 0, 0


def clean_junk(
    paths: AppPaths,
    items: list[str] | None = None,
    install_root: Path | None = None,
) -> dict[str, Any]:
    """清理选中的垃圾项；``items`` 为空时清理所有默认勾选项。"""
    valid = {spec.id for spec in JUNK_ITEMS}
    if items is None:
        selected = sorted(spec.id for spec in JUNK_ITEMS if spec.default_checked)
    else:
        selected = [item for item in dict.fromkeys(items) if item in valid]

    targets = junk_targets(paths, install_root=install_root)
    freed_bytes = 0
    deleted_files = 0
    skipped_files = 0
    cleaned: list[str] = []
    details: list[dict[str, Any]] = []

    for item_id in selected:
        item_freed = 0
        item_deleted = 0
        item_skipped = 0
        for target in targets.get(item_id, []):
            if target.mode == "path":
                freed, deleted, skipped = _remove_path(target.path)
            else:
                freed, deleted, skipped = _clear_contents(target.path)
            item_freed += freed
            item_deleted += deleted
            item_skipped += skipped
        if not targets.get(item_id):
            continue
        cleaned.append(item_id)
        freed_bytes += item_freed
        deleted_files += item_deleted
        skipped_files += item_skipped
        details.append({
            "id": item_id,
            "freed_bytes": item_freed,
            "deleted_files": item_deleted,
            "skipped_files": item_skipped,
        })

    return {
        "cleaned": cleaned,
        "freed_bytes": freed_bytes,
        "deleted_files": deleted_files,
        "skipped_files": skipped_files,
        "details": details,
    }
