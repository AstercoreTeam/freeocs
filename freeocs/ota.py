# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Minimal OTA update packages.

An OTA package is a zip with an ``ota.json`` manifest and the files it
replaces.  It is deliberately small: frontend assets, module bundles and the
browser extension — never models, Chromium or the frozen runtime.  The
application applies it in place, keeps a backup and reloads what it can.

Package layout::

    ota.json
    web/...
    packages/dist/*.focpkg
    extension/dist/...
    (source runs only) freeocs/...  main.py

``ota.json``::

    {
      "format": 1,
      "kind": "llmFWL-ota",
      "version": "1.0.0",
      "created_at": "2026-12-06T20:00:00+08:00",
      "min_app_version": "0.2.0",
      "notes": "可选说明",
      "files": [{"path": "web/index.html", "sha256": "...", "size": 123}]
    }
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

OTA_FORMAT = 1
OTA_KIND = "llmFWL-ota"
MANIFEST_NAME = "ota.json"

# Content that can be replaced in any installation.
CONTENT_PREFIXES = (
    "web/",
    "packages/dist/",
    "packages/src/",
    "extension/dist/",
    "assets/",
)
# Python code: only meaningful when running from a source checkout.
CORE_PREFIXES = ("freeocs/", "main.py")

MAX_FILE_BYTES = 128 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
MAX_FILES = 5000
KEEP_BACKUPS = 3


class OtaError(Exception):
    """Raised when an update package is invalid or cannot be applied."""


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _dir_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".ota-write-{uuid.uuid4().hex[:8]}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def ota_overlay_root(data_dir: Path) -> Path:
    return Path(data_dir) / "ota-root"


def resolve_install_root(repo: Path, data_dir: Path, *, seed: bool = True) -> Path:
    """Return ``repo`` when writable, otherwise a seeded overlay under ``data_dir``."""
    repo_path = Path(repo).resolve()
    if _dir_writable(repo_path):
        return repo_path
    overlay = ota_overlay_root(data_dir).resolve()
    overlay.mkdir(parents=True, exist_ok=True)
    if seed:
        for rel in ("web", "packages/dist", "extension/dist", "assets"):
            src = repo_path.joinpath(*rel.split("/"))
            dst = overlay.joinpath(*rel.split("/"))
            if src.is_dir() and not dst.exists():
                shutil.copytree(src, dst, dirs_exist_ok=True)
    return overlay


def updates_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "updates"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version)) or (0,)


def version_key(version: str) -> tuple[int, ...]:
    """Public numeric version key, for callers comparing app/package versions."""
    return _version_key(version)


def _safe_relpath(value: str) -> str:
    """Return a normalised POSIX relative path or raise."""
    raw = str(value or "").strip()
    if not raw:
        raise OtaError("更新包包含空路径")
    if "\\" in raw:
        raise OtaError(f"更新包路径不能包含反斜杠：{raw}")
    pure = PurePosixPath(raw)
    if pure.is_absolute() or raw.startswith("/"):
        raise OtaError(f"更新包路径不能是绝对路径：{raw}")
    parts = pure.parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise OtaError(f"更新包路径非法：{raw}")
    if ":" in parts[0]:
        raise OtaError(f"更新包路径不能包含盘符：{raw}")
    return "/".join(parts)


def _classify(path: str) -> str:
    for prefix in CONTENT_PREFIXES:
        if path.startswith(prefix):
            return "content"
    for prefix in CORE_PREFIXES:
        if path == prefix.rstrip("/") or path.startswith(prefix):
            return "core"
    raise OtaError(
        f"更新包不允许修改该路径：{path}"
        "（只允许 web/、packages/、extension/dist/、assets/，源码运行还可更新 freeocs/ 与 main.py）"
    )


@dataclass(slots=True)
class OtaFile:
    path: str
    sha256: str
    size: int
    kind: str = "content"


@dataclass(slots=True)
class OtaPackage:
    path: Path
    version: str
    created_at: str = ""
    min_app_version: str = ""
    notes: str = ""
    files: list[OtaFile] = field(default_factory=list)
    archive_bytes: int = 0

    @property
    def core_files(self) -> list[OtaFile]:
        return [item for item in self.files if item.kind == "core"]

    @property
    def total_bytes(self) -> int:
        return sum(item.size for item in self.files)

    def public(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "version": self.version,
            "created_at": self.created_at,
            "min_app_version": self.min_app_version,
            "notes": self.notes,
            "files": len(self.files),
            "core_files": len(self.core_files),
            "size": self.total_bytes,
            "archive_size": self.archive_bytes,
        }


def read_package(zip_path: Path) -> OtaPackage:
    """Read and validate ``ota.json`` from an update zip."""
    archive_path = Path(zip_path).expanduser().resolve()
    if not archive_path.is_file():
        raise OtaError(f"更新包不存在：{archive_path}")
    if archive_path.stat().st_size > MAX_TOTAL_BYTES:
        raise OtaError("更新包过大")
    try:
        with zipfile.ZipFile(archive_path) as archive:
            names = archive.namelist()
            if MANIFEST_NAME not in names:
                raise OtaError("更新包缺少 ota.json")
            if archive.getinfo(MANIFEST_NAME).file_size > 4 * 1024 * 1024:
                raise OtaError("ota.json 过大")
            raw = archive.read(MANIFEST_NAME)
    except zipfile.BadZipFile as exc:
        raise OtaError(f"更新包不是有效的 zip：{exc}") from exc
    try:
        manifest = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OtaError(f"ota.json 无法解析：{exc}") from exc
    if not isinstance(manifest, dict):
        raise OtaError("ota.json 必须是对象")
    if int(manifest.get("format", 0) or 0) != OTA_FORMAT:
        raise OtaError("更新包格式版本不受支持")
    kind = str(manifest.get("kind", "") or OTA_KIND)
    if kind != OTA_KIND:
        raise OtaError(f"不是 llmFWL 更新包：{kind}")
    version = str(manifest.get("version", "") or "").strip()
    if not re.fullmatch(r"\d+(?:\.\d+){0,3}(?:[-+][0-9A-Za-z.-]+)?", version):
        raise OtaError(f"更新包版本号无效：{version or '（空）'}")
    raw_files = manifest.get("files")
    if not isinstance(raw_files, list) or not raw_files:
        raise OtaError("ota.json 的 files 必须是非空数组")
    if len(raw_files) > MAX_FILES:
        raise OtaError("更新包文件数量过多")
    files: list[OtaFile] = []
    seen: set[str] = set()
    total = 0
    for entry in raw_files:
        if not isinstance(entry, dict):
            raise OtaError("ota.json 的 files 项必须是对象")
        path = _safe_relpath(entry.get("path", ""))
        if path == MANIFEST_NAME:
            raise OtaError("更新包不能替换 ota.json 自身")
        if path in seen:
            raise OtaError(f"更新包包含重复路径：{path}")
        seen.add(path)
        kind = _classify(path)
        digest = str(entry.get("sha256", "") or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise OtaError(f"文件哈希无效：{path}")
        try:
            size = int(entry.get("size", 0) or 0)
        except (TypeError, ValueError) as exc:
            raise OtaError(f"文件大小无效：{path}") from exc
        if size < 0 or size > MAX_FILE_BYTES:
            raise OtaError(f"文件过大：{path}")
        total += size
        if total > MAX_TOTAL_BYTES:
            raise OtaError("更新包解压后过大")
        files.append(OtaFile(path=path, sha256=digest, size=size, kind=kind))
    package = OtaPackage(
        path=archive_path,
        version=version,
        created_at=str(manifest.get("created_at", "") or ""),
        min_app_version=str(manifest.get("min_app_version", "") or ""),
        notes=str(manifest.get("notes", "") or "")[:2000],
        files=files,
        archive_bytes=archive_path.stat().st_size,
    )
    return package


def _check_compatible(package: OtaPackage, app_version: str, *, allow_core: bool) -> None:
    if package.min_app_version and _version_key(app_version) < _version_key(
        package.min_app_version
    ):
        raise OtaError(
            f"该更新包需要 llmFWL {package.min_app_version} 或更新版本"
            f"（当前 {app_version}）"
        )
    if package.core_files and not allow_core:
        raise OtaError(
            "该更新包包含 Python 核心代码；当前是安装版，核心更新需要完整安装包。"
            "请使用只含前端/模块/扩展的 OTA 包。"
        )


def inspect(
    zip_path: Path,
    *,
    app_version: str,
    allow_core: bool,
) -> dict[str, Any]:
    package = read_package(zip_path)
    _check_compatible(package, app_version, allow_core=allow_core)
    same_version = _version_key(package.version) == _version_key(app_version)
    return {
        "package": {
            **package.public(),
            "compatible": True,
            "same_version": same_version,
            "core_allowed": allow_core,
        }
    }


def _backup_root(data_dir: Path) -> Path:
    root = updates_dir(data_dir) / "backups"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _prune_backups(data_dir: Path) -> None:
    root = _backup_root(data_dir)
    backups = sorted(
        (item for item in root.iterdir() if item.is_dir()),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    for stale in backups[KEEP_BACKUPS:]:
        shutil.rmtree(stale, ignore_errors=True)


def _extract_verified(package: OtaPackage, staging: Path) -> None:
    staging.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(package.path) as archive:
        names = set(archive.namelist())
        for item in package.files:
            if item.path not in names:
                raise OtaError(f"更新包缺少文件：{item.path}")
            info = archive.getinfo(item.path)
            if info.file_size != item.size:
                raise OtaError(f"文件大小与清单不符：{item.path}")
            if info.file_size > MAX_FILE_BYTES:
                raise OtaError(f"文件过大：{item.path}")
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise OtaError(f"更新包不能包含符号链接：{item.path}")
            data = archive.read(item.path)
            if _sha256_bytes(data) != item.sha256:
                raise OtaError(f"文件校验失败：{item.path}")
            target = staging.joinpath(*PurePosixPath(item.path).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)


def _backup_files(package: OtaPackage, root: Path, backup: Path) -> list[dict[str, Any]]:
    backup.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    for item in package.files:
        target = root.joinpath(*PurePosixPath(item.path).parts)
        record = {"path": item.path, "existed": target.is_file()}
        if record["existed"]:
            saved = backup.joinpath(*PurePosixPath(item.path).parts)
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, saved)
        records.append(record)
    (backup / "backup.json").write_text(
        json.dumps({"version": package.version, "files": records}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return records


def _restore_backup(backup: Path, root: Path) -> int:
    manifest_path = backup / "backup.json"
    if not manifest_path.is_file():
        raise OtaError("备份清单缺失，无法回滚")
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    restored = 0
    for record in data.get("files", []):
        path = _safe_relpath(record.get("path", ""))
        target = root.joinpath(*PurePosixPath(path).parts)
        saved = backup.joinpath(*PurePosixPath(path).parts)
        if record.get("existed"):
            if not saved.is_file():
                raise OtaError(f"备份文件缺失：{path}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(saved, target)
            restored += 1
        else:
            target.unlink(missing_ok=True)
            restored += 1
    return restored


def _read_state(data_dir: Path) -> dict[str, Any]:
    path = updates_dir(data_dir) / "state.json"
    if not path.is_file():
        return {"installed": None, "history": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"installed": None, "history": []}
    if not isinstance(data, dict):
        return {"installed": None, "history": []}
    data.setdefault("installed", None)
    data.setdefault("history", [])
    return data


def _write_state(data_dir: Path, state: dict[str, Any]) -> None:
    folder = updates_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "state.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def state(data_dir: Path) -> dict[str, Any]:
    data = _read_state(data_dir)
    root = _backup_root(data_dir)
    backups = sorted(
        (item.name for item in root.iterdir() if item.is_dir()),
        reverse=True,
    )
    installed = data.get("installed")
    backup_name = str((installed or {}).get("backup", "") or "")
    # A pruned backup means rollback would fail; do not advertise it then.
    has_backup = bool(backup_name) and (root / backup_name).is_dir()
    return {
        "installed": installed,
        "history": list(data.get("history") or [])[-10:],
        "backups": backups,
        "can_rollback": bool(installed) and has_backup,
        "updates_dir": str(updates_dir(data_dir)),
    }


def install(
    zip_path: Path,
    *,
    root: Path,
    data_dir: Path,
    app_version: str,
    allow_core: bool,
) -> dict[str, Any]:
    """Apply an update package to ``root`` (repo root or frozen ``_MEIPASS``)."""
    package = read_package(zip_path)
    _check_compatible(package, app_version, allow_core=allow_core)
    root = Path(root).resolve()
    updates = updates_dir(data_dir)
    updates.mkdir(parents=True, exist_ok=True)
    staging = updates / f"staging-{uuid.uuid4().hex}"
    backup = _backup_root(data_dir) / (
        f"backup-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    )
    applied: list[str] = []
    try:
        _extract_verified(package, staging)
        _backup_files(package, root, backup)
        for item in package.files:
            source = staging.joinpath(*PurePosixPath(item.path).parts)
            target = root.joinpath(*PurePosixPath(item.path).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_name(target.name + ".ota-new")
            shutil.copy2(source, temp)
            for attempt in range(5):
                try:
                    os.replace(temp, target)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.05)
            applied.append(item.path)
    except Exception as exc:  # noqa: BLE001 - restore on any failure
        if applied:
            try:
                _restore_backup(backup, root)
            except Exception:  # noqa: BLE001 - best effort, keep the original error
                pass
        shutil.rmtree(staging, ignore_errors=True)
        if isinstance(exc, OtaError):
            raise
        raise OtaError(f"应用更新失败：{exc}") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    installed = {
        "version": package.version,
        "at": _now_iso(),
        "files": len(package.files),
        "core": bool(package.core_files),
        "backup": backup.name,
        "notes": package.notes,
    }
    data = _read_state(data_dir)
    data["installed"] = installed
    history = list(data.get("history") or [])
    history.append({**installed, "action": "install"})
    data["history"] = history[-10:]
    _write_state(data_dir, data)
    _prune_backups(data_dir)
    return {
        "version": package.version,
        "files": len(package.files),
        "core": bool(package.core_files),
        "backup": backup.name,
        "restart_required": bool(package.core_files),
        "installed": installed,
    }


def rollback(*, root: Path, data_dir: Path) -> dict[str, Any]:
    data = _read_state(data_dir)
    installed = data.get("installed")
    if not installed:
        raise OtaError("没有可回滚的更新")
    backup_name = str(installed.get("backup", "") or "")
    backup = _backup_root(data_dir) / backup_name
    if not backup_name or not backup.is_dir():
        raise OtaError("上次更新的备份已不存在")
    restored = _restore_backup(backup, Path(root).resolve())
    data["installed"] = None
    history = list(data.get("history") or [])
    history.append(
        {
            "action": "rollback",
            "version": installed.get("version", ""),
            "at": _now_iso(),
            "files": restored,
        }
    )
    data["history"] = history[-10:]
    _write_state(data_dir, data)
    return {"restored": restored, "version": installed.get("version", "")}


def build_manifest(
    root: Path,
    *,
    version: str,
    min_app_version: str = "",
    notes: str = "",
    include_core: bool = False,
) -> tuple[dict[str, Any], list[Path]]:
    """Build an ``ota.json`` manifest for files under ``root``."""
    files: list[dict[str, Any]] = []
    selected: list[Path] = []
    prefixes = list(CONTENT_PREFIXES) + (list(CORE_PREFIXES) if include_core else [])
    for prefix in prefixes:
        base = root / prefix.rstrip("/")
        if not base.exists():
            continue
        candidates = [base] if base.is_file() else sorted(base.rglob("*"))
        for path in candidates:
            if not path.is_file():
                continue
            relative = path.relative_to(root).as_posix()
            try:
                _classify(relative)
            except OtaError:
                continue
            if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
                continue
            if relative.startswith("extension/dist/") and path.suffix == ".zip":
                # The app deploys the unpacked extension directories; the
                # ready-made zips are for manual installation only.
                continue
            if relative == MANIFEST_NAME:
                continue
            data = path.read_bytes()
            files.append(
                {
                    "path": relative,
                    "sha256": _sha256_bytes(data),
                    "size": len(data),
                }
            )
            selected.append(path)
    files.sort(key=lambda item: item["path"])
    manifest = {
        "format": OTA_FORMAT,
        "kind": OTA_KIND,
        "version": version,
        "created_at": _now_iso(),
        "min_app_version": min_app_version,
        "notes": notes,
        "files": files,
    }
    return manifest, selected


def build_package(
    root: Path,
    destination: Path,
    *,
    version: str,
    min_app_version: str = "",
    notes: str = "",
    include_core: bool = False,
    only: list[str] | None = None,
) -> dict[str, Any]:
    """Write an OTA zip.  ``only`` limits paths (for diff-style packages)."""
    manifest, selected = build_manifest(
        root,
        version=version,
        min_app_version=min_app_version,
        notes=notes,
        include_core=include_core,
    )
    if only is not None:
        wanted = set(only)
        manifest["files"] = [item for item in manifest["files"] if item["path"] in wanted]
        selected = [path for path in selected if path.relative_to(root).as_posix() in wanted]
    if not manifest["files"]:
        raise OtaError("没有可打包的更新文件")
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_suffix(destination.suffix + ".tmp")
    with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        archive.writestr(
            MANIFEST_NAME,
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        )
        for path in selected:
            archive.write(path, path.relative_to(root).as_posix())
    os.replace(temp, destination)
    return {
        "path": str(destination),
        "version": version,
        "files": len(manifest["files"]),
        "bytes": destination.stat().st_size,
    }
