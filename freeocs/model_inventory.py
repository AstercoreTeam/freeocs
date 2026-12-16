# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Report which catalog models are already present on disk.

The model downloader stores files under a user-selected directory.  Packaged
builds may also ship models under ``_internal/models``.  This module inspects
both places (plus a running Ollama instance) so the UI and the
``--list-models`` command can show what is usable right now.
"""

from __future__ import annotations

import os
import sys
import unicodedata
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

import httpx

from .model_downloads import MODEL_CATALOG, ModelDefinition
from .paths import app_root

OLLAMA_DEFAULT_ENDPOINT = "http://127.0.0.1:11434"

SOURCE_LABELS = {
    "download": "用户下载",
    "bundled": "内置",
    "ollama": "Ollama",
}


def _positive_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def format_bytes(value: Any) -> str:
    size = float(_positive_int(value))
    if size < 1024:
        return f"{int(size)} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    if size < 1024 * 1024 * 1024:
        return f"{size / 1024 / 1024:.1f} MB"
    return f"{size / 1024 / 1024 / 1024:.2f} GB"


def ollama_endpoint() -> str:
    """Return the validated Ollama base URL (``OLLAMA_HOST`` aware)."""
    value = os.environ.get("OLLAMA_HOST", "").strip() or OLLAMA_DEFAULT_ENDPOINT
    if "://" not in value:
        value = "http://" + value
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("OLLAMA_HOST 必须是有效的 http(s) 地址")
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}"


def resolve_model_dir(value: str | os.PathLike[str] | None, default: Path) -> Path:
    """Resolve a user-supplied model directory the same way downloads do."""
    text = str(value or "").strip()
    if not text:
        return Path(default).expanduser()
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path(default).expanduser().parent / path
    return path.resolve()


def bundled_model_roots() -> list[Path]:
    """Directories that ship with the program (PyInstaller ``_internal``)."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "models")
    base = app_root()
    candidates.append(base / "_internal" / "models")
    candidates.append(base / "models")
    roots: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved in seen or not resolved.is_dir():
            continue
        seen.add(resolved)
        roots.append(resolved)
    return roots


def _relative_path(value: str) -> Path | None:
    relative = PurePosixPath(value)
    if relative.is_absolute() or ".." in relative.parts or "\\" in value:
        return None
    return Path(*relative.parts)


def _present_files(model: ModelDefinition, root: Path) -> tuple[list[str], list[str], int]:
    present: list[str] = []
    missing: list[str] = []
    size = 0
    for item in model.files:
        relative = _relative_path(item.destination)
        if relative is None:
            missing.append(item.destination)
            continue
        path = root.joinpath(*relative.parts)
        try:
            stat = path.stat()
        except OSError:
            missing.append(item.destination)
            continue
        if not path.is_file() or stat.st_size <= 0:
            missing.append(item.destination)
            continue
        present.append(item.destination)
        size += stat.st_size
    return present, missing, size


def _installation(model: ModelDefinition, root: Path, source: str) -> dict[str, Any] | None:
    present, missing, size = _present_files(model, root)
    if not present:
        return None
    return {
        "id": model.id,
        "name": model.name,
        "kind": "files",
        "source": source,
        "path": str(root),
        "complete": not missing,
        "size_bytes": size,
        "files_present": present,
        "files_missing": missing,
    }


def scan_root(root: Path, *, source: str = "download") -> list[dict[str, Any]]:
    """Return catalog entries with at least one non-empty file under *root*."""
    root = Path(root)
    if not root.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for model in MODEL_CATALOG:
        if model.ollama_tag:
            continue
        entry = _installation(model, root, source)
        if entry is not None:
            found.append(entry)
    return found


def fetch_ollama_models(*, timeout: float = 2.0) -> tuple[list[dict[str, Any]], str]:
    """Read ``/api/tags``; return ``(models, error)`` and never raise."""
    try:
        endpoint = ollama_endpoint()
    except ValueError as exc:
        return [], str(exc)
    try:
        response = httpx.get(f"{endpoint}/api/tags", timeout=timeout, trust_env=False)
        response.raise_for_status()
        payload = response.json()
    except httpx.HTTPStatusError as exc:
        return [], f"Ollama 返回 HTTP {exc.response.status_code}"
    except Exception as exc:  # noqa: BLE001 - unreachable Ollama is expected
        detail = str(exc)[:240]
        return [], f"无法连接本地 Ollama（{endpoint}）：{detail}"
    items = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return [], "Ollama 返回了无效的模型列表"
    models: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("model") or "").strip()
        if not name:
            continue
        models.append(
            {
                "id": f"ollama:{name}",
                "name": name,
                "kind": "ollama",
                "source": "ollama",
                "path": endpoint,
                "complete": True,
                "size_bytes": _positive_int(item.get("size")),
                "files_present": [],
                "files_missing": [],
            }
        )
    return models, ""


def describe_installations(
    user_root: Path | str,
    *,
    include_ollama: bool = True,
    ollama_timeout: float = 2.0,
) -> dict[str, Any]:
    """Scan the download directory, bundled models, and Ollama."""
    root = Path(user_root)
    roots: list[tuple[str, Path]] = [("download", root)]
    seen = {_safe_resolve(root)}
    for bundled in bundled_model_roots():
        resolved = _safe_resolve(bundled)
        if resolved in seen:
            continue
        seen.add(resolved)
        roots.append(("bundled", bundled))

    selected: dict[str, dict[str, Any]] = {}
    directories: list[dict[str, Any]] = []
    for source, directory in roots:
        found = scan_root(directory, source=source)
        directories.append(
            {
                "path": str(directory),
                "source": source,
                "exists": directory.is_dir(),
                "model_count": len(found),
                "complete_count": sum(1 for item in found if item["complete"]),
            }
        )
        for entry in found:
            current = selected.get(entry["id"])
            if current is not None and (current["complete"] or not entry["complete"]):
                continue
            selected[entry["id"]] = entry

    ollama_info: dict[str, Any] = {"enabled": include_ollama, "ok": False, "endpoint": "", "error": ""}
    if include_ollama:
        try:
            ollama_info["endpoint"] = ollama_endpoint()
        except ValueError as exc:
            ollama_info["error"] = str(exc)
        ollama_models, error = fetch_ollama_models(timeout=ollama_timeout)
        ollama_info["ok"] = not error
        ollama_info["error"] = error
        for entry in ollama_models:
            selected.setdefault(entry["id"], entry)

    models = sorted(
        selected.values(),
        key=lambda item: (not item["complete"], item["kind"] != "files", item["name"]),
    )
    return {
        "models": models,
        "dirs": directories,
        "ollama": ollama_info,
        "total_bytes": sum(int(item["size_bytes"]) for item in models),
        "installed_count": sum(1 for item in models if item["complete"]),
    }


def _safe_resolve(path: Path) -> Path:
    try:
        return Path(path).resolve()
    except OSError:
        return Path(path).absolute()


def _display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1 for char in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _display_width(text))


def format_report(report: dict[str, Any]) -> str:
    """Human-readable table for the ``--list-models`` command."""
    lines = ["llmFWL 已安装模型", ""]
    directories = report.get("dirs") or []
    if directories:
        lines.append("扫描目录：")
        for item in directories:
            label = SOURCE_LABELS.get(str(item.get("source")), str(item.get("source", "")))
            if item.get("exists"):
                detail = f"{item.get('model_count', 0)} 个模型"
            else:
                detail = "目录不存在"
            lines.append(f"  - {item.get('path', '')}（{label}） {detail}")
        lines.append("")

    models = report.get("models") or []
    if not models:
        lines.append("未发现已安装的模型。")
    else:
        headers = ("名称", "状态", "大小", "来源", "位置")
        rows: list[tuple[str, ...]] = []
        for model in models:
            missing = len(model.get("files_missing") or [])
            status = "已安装" if model.get("complete") else f"不完整（缺 {missing} 个文件）"
            source = SOURCE_LABELS.get(str(model.get("source")), str(model.get("source", "")))
            location = "Ollama 管理" if model.get("kind") == "ollama" else str(model.get("path", ""))
            rows.append(
                (
                    str(model.get("name", "")),
                    status,
                    format_bytes(model.get("size_bytes")),
                    source,
                    location,
                )
            )
        widths = [max(_display_width(row[index]) for row in (headers, *rows)) for index in range(5)]
        lines.append("  ".join(_pad(header, widths[index]) for index, header in enumerate(headers)))
        lines.append("  ".join("-" * width for width in widths))
        for row in rows:
            lines.append("  ".join(_pad(cell, widths[index]) for index, cell in enumerate(row)))
        lines.append("")
        lines.append(
            f"合计：{report.get('installed_count', 0)} 个可用模型，"
            f"{len(models)} 个条目，{format_bytes(report.get('total_bytes'))}"
        )

    ollama = report.get("ollama") or {}
    if ollama.get("enabled"):
        endpoint = ollama.get("endpoint") or OLLAMA_DEFAULT_ENDPOINT
        if ollama.get("ok"):
            count = sum(1 for item in models if item.get("source") == "ollama")
            lines.extend(["", f"Ollama：已连接（{endpoint}），本地模型 {count} 个。"])
        else:
            lines.extend(
                [
                    "",
                    f"Ollama：未连接（{endpoint}）。{ollama.get('error', '')}".rstrip(),
                ]
            )
    return "\n".join(lines)
