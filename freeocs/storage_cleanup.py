# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Inspect and clean user data across %LOCALAPPDATA%\\llmFWL and install dir."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .paths import AppPaths, app_root


@dataclass(frozen=True, slots=True)
class CleanupCategory:
    id: str
    label: str
    description: str
    default_checked: bool = False


CATEGORIES: tuple[CleanupCategory, ...] = (
    CleanupCategory(
        id="logs",
        label="运行日志",
        description="清理应用与模块的运行日志文件（含安装目录与数据目录中的 logs）。",
        default_checked=True,
    ),
    CleanupCategory(
        id="models",
        label="模型文件",
        description="清理已下载的本地模型文件（含数据目录与安装目录中的 models）。",
        default_checked=False,
    ),
    CleanupCategory(
        id="browser",
        label="浏览器与缓存",
        description="清理缓存目录、浏览器用户配置及下载的 Chromium；会清掉登录状态，默认不勾选。",
        default_checked=False,
    ),
    CleanupCategory(
        id="user_data",
        label="音频与模块数据",
        description="清理合成音频、模块运行数据及内置解压缓存。",
        default_checked=False,
    ),
    CleanupCategory(
        id="config",
        label="配置文件（settings.json）",
        description="重置应用与插件配置（包含 API Key 等本地设置，请谨慎勾选）。",
        default_checked=False,
    ),
)


def _unique_paths(candidates: list[Path]) -> list[Path]:
    result: list[Path] = []
    seen: set[Path] = set()
    for path in candidates:
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved not in seen:
            seen.add(resolved)
            result.append(path)
    return result


def _is_ancestor(parent: Path, child: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False


def category_targets(
    paths: AppPaths,
    category_id: str,
    install_root: Path | None = None,
) -> list[Path]:
    root = (install_root or app_root()).resolve()
    if category_id == "logs":
        return _unique_paths([paths.log_dir, root / "logs"])
    if category_id == "models":
        return _unique_paths([paths.models_dir, root / "models"])
    if category_id == "browser":
        return _unique_paths([
            paths.cache_dir,
            paths.data_dir / "browser-profiles",
            paths.data_dir / "chromium",
            root / "chromium",
            root / "tools" / "chromium",
        ])
    if category_id == "user_data":
        targets = [
            paths.audio_dir,
            paths.package_data_dir,
            paths.builtin_cache_dir,
        ]
        legacy_data = root / "data"
        if not _is_ancestor(legacy_data, paths.data_dir):
            targets.append(legacy_data)
        return _unique_paths(targets)
    if category_id == "config":
        return _unique_paths([paths.config_dir])
    return []


def _measure_dir(directory: Path) -> tuple[int, int]:
    if not directory.exists():
        return 0, 0
    if directory.is_file():
        try:
            return directory.stat().st_size, 1
        except OSError:
            return 0, 0
    total_bytes = 0
    file_count = 0
    for root, _dirs, files in directory.walk(on_error=lambda _e: None):
        for name in files:
            try:
                total_bytes += (root / name).stat().st_size
                file_count += 1
            except OSError:
                pass
    return total_bytes, file_count


def _clear_directory_contents(directory: Path) -> tuple[int, int, int]:
    """Delete files/subdirs inside *directory* without removing *directory* itself."""
    if not directory.exists():
        return 0, 0, 0
    freed = 0
    deleted = 0
    skipped = 0

    for entry in list(directory.iterdir()):
        if entry.is_dir() and not entry.is_symlink():
            sub_freed, sub_del, sub_skip = _clear_directory_contents(entry)
            freed += sub_freed
            deleted += sub_del
            skipped += sub_skip
            try:
                entry.rmdir()
            except OSError:
                pass
            continue

        try:
            size = entry.stat().st_size if entry.is_file() else 0
        except OSError:
            size = 0
        try:
            entry.unlink()
            freed += size
            deleted += 1
        except OSError:
            # Active log file on Windows may be held open by FileHandler; try truncating.
            if entry.is_file():
                try:
                    with entry.open("w", encoding="utf-8"):
                        pass
                    freed += size
                    deleted += 1
                    continue
                except OSError:
                    pass
            skipped += 1
    return freed, deleted, skipped


def inspect_storage(
    paths: AppPaths,
    install_root: Path | None = None,
) -> dict[str, Any]:
    root = (install_root or app_root()).resolve()
    items: list[dict[str, Any]] = []
    total_bytes = 0
    for cat in CATEGORIES:
        targets = category_targets(paths, cat.id, install_root=root)
        cat_bytes = 0
        cat_files = 0
        existing: list[str] = []
        for target in targets:
            b, f = _measure_dir(target)
            cat_bytes += b
            cat_files += f
            if target.exists():
                existing.append(str(target))
        total_bytes += cat_bytes
        items.append({
            "id": cat.id,
            "label": cat.label,
            "description": cat.description,
            "default_checked": cat.default_checked,
            "size_bytes": cat_bytes,
            "file_count": cat_files,
            "paths": existing or [str(t) for t in targets[:2]],
        })
    return {
        "data_dir": str(paths.data_dir),
        "install_dir": str(root),
        "total_bytes": total_bytes,
        "categories": items,
    }


def clean_storage(
    paths: AppPaths,
    categories: list[str],
    install_root: Path | None = None,
) -> dict[str, Any]:
    root = (install_root or app_root()).resolve()
    valid = {cat.id for cat in CATEGORIES}
    selected = [cid for cid in categories if cid in valid]

    freed_bytes = 0
    deleted_files = 0
    skipped_files = 0
    cleaned: list[str] = []

    for cid in selected:
        for target in category_targets(paths, cid, install_root=root):
            f_bytes, d_files, s_files = _clear_directory_contents(target)
            freed_bytes += f_bytes
            deleted_files += d_files
            skipped_files += s_files
        cleaned.append(cid)

    # Keep required base directories intact if config/data folders were cleared.
    paths.ensure()
    return {
        "cleaned": cleaned,
        "freed_bytes": freed_bytes,
        "deleted_files": deleted_files,
        "skipped_files": skipped_files,
    }
