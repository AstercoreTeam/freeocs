# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Update and local-archive endpoints for UiApi.

Two archive shapes reach the "更新与安装" page:

* OTA packages (``ota.json``) are applied with :func:`freeocs.ota.install`,
  which verifies every hash, keeps a backup and can roll back;
* plugin/module packages (``manifest.json``) are installed with
  :meth:`PackageManager.install_zip`, which validates the archive, stages it
  under the data directory and writes the registry.

Both paths live here so the UI never has to unzip an untrusted archive itself.
"""

from __future__ import annotations

import logging
import threading
import time
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

from . import __version__, ota
from .packages import validate_archive

logger = logging.getLogger("freeocs.api_update")

ARCHIVE_SUFFIXES = {".zip", ".otapkg", ".focpkg"}


class UpdateApiMixin:
    """Mixin providing update state, archive preview, install and rollback."""

    _update_lock = threading.Lock()

    # -- state -------------------------------------------------------------
    def get_update_state(self) -> dict[str, Any]:
        try:
            app = self.app
            frozen = ota.is_frozen()
            return self._ok(
                version=__version__,
                frozen=frozen,
                can_core=not frozen,
                app_root=str(app.paths.repo),
                **ota.state(app.paths.data_dir),
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- picking -----------------------------------------------------------
    def pick_update_package(self) -> dict[str, Any]:
        try:
            import webview

            if not webview.windows:
                raise RuntimeError("窗口尚未就绪")
            result = webview.windows[0].create_file_dialog(
                webview.OPEN_DIALOG,
                file_types=(
                    "llmFWL 更新包或插件 (*.zip;*.otapkg;*.focpkg)",
                    "OTA 更新包 (*.zip;*.otapkg)",
                    "插件/模块包 (*.focpkg;*.zip)",
                    "所有文件 (*.*)",
                ),
            )
            if not result:
                return self._ok(cancelled=True)
            path = result[0] if isinstance(result, (list, tuple)) else result
            return self._ok(path=str(path))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- inspect -----------------------------------------------------------
    def inspect_import_archive(self, path: str) -> dict[str, Any]:
        """Detect and describe a local .zip/.otapkg/.focpkg before installing."""
        try:
            return self._ok(**self._preview_archive(Path(str(path))))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def inspect_update_package(self, path: str) -> dict[str, Any]:
        """OTA-only variant kept for callers that already know the type."""
        try:
            preview = self._preview_archive(Path(str(path)))
            if preview["archive_type"] != "ota":
                raise ota.OtaError("该文件是插件/模块包，不是 OTA 更新包")
            return self._ok(**preview)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- install -----------------------------------------------------------
    def install_import_archive(
        self, path: str, install_dependencies: bool = False
    ) -> dict[str, Any]:
        """Install a detected OTA update or plugin/module package."""
        if not self._update_lock.acquire(blocking=False):
            return self._fail(RuntimeError("已有安装任务正在进行，请稍候"))
        try:
            archive = Path(str(path))
            preview = self._preview_archive(archive)
            if not preview.get("compatible"):
                raise ota.OtaError(
                    str(preview.get("compatible_error") or "该更新包与当前版本不兼容")
                )
            app = self.app
            stopped = self._stop_modules()
            if preview["archive_type"] == "package":
                result = app.packages.install_zip(
                    archive, install_dependencies=bool(install_dependencies)
                )
                package = result.get("package") or {}
                message = (
                    f"已安装插件/模块 {package.get('name') or preview['name']} "
                    f"{package.get('version') or preview['version']}"
                )
            else:
                install_root = ota.resolve_install_root(app.paths.repo, app.paths.data_dir)
                result = ota.install(
                    archive,
                    root=install_root,
                    data_dir=app.paths.data_dir,
                    app_version=__version__,
                    allow_core=not ota.is_frozen(),
                )
                if install_root != app.paths.repo.resolve():
                    if (install_root / "web").is_dir():
                        app.paths.web_dir = install_root / "web"
                    if (install_root / "packages" / "dist").is_dir():
                        app.paths.packages_dist_dir = install_root / "packages" / "dist"
                    if (install_root / "extension" / "dist").is_dir():
                        app.paths.extension_dist_dir = install_root / "extension" / "dist"
                message = f"已应用更新包 v{result['version']}（{result['files']} 个文件）"
                if result.get("restart_required"):
                    message += "；核心代码已替换，请重启应用。"
            reloaded = self._reload_runtime(stop_modules=False)
            message += "已重新加载。" if reloaded.get("reload_scheduled") else ""
            app.events.emit("", "log", "success", message)
            return self._ok(
                archive_type=preview["archive_type"],
                message=message,
                stopped=stopped,
                **result,
                **reloaded,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("安装本地包失败：%s", exc)
            return self._fail(exc)
        finally:
            self._update_lock.release()

    def install_update_package(self, path: str) -> dict[str, Any]:
        """OTA-only install, kept for callers that already know the type."""
        try:
            preview = self._preview_archive(Path(str(path)))
            if preview["archive_type"] != "ota":
                raise ota.OtaError("该文件是插件/模块包，不是 OTA 更新包")
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)
        return self.install_import_archive(path)

    def rollback_update(self) -> dict[str, Any]:
        if not self._update_lock.acquire(blocking=False):
            return self._fail(RuntimeError("已有安装任务正在进行，请稍候"))
        try:
            app = self.app
            self._stop_modules()
            install_root = ota.resolve_install_root(
                app.paths.repo, app.paths.data_dir, seed=False
            )
            result = ota.rollback(root=install_root, data_dir=app.paths.data_dir)
            reloaded = self._reload_runtime(stop_modules=False)
            app.events.emit("", "log", "warn", f"已回滚更新 v{result['version']}")
            return self._ok(
                message=f"已回滚更新 v{result['version']}（恢复 {result['restored']} 个文件）",
                **result,
                **reloaded,
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)
        finally:
            self._update_lock.release()

    def open_updates_dir(self) -> dict[str, Any]:
        try:
            from .api_diagnostics import _open_in_file_manager

            folder = ota.updates_dir(self.app.paths.data_dir)
            folder.mkdir(parents=True, exist_ok=True)
            _open_in_file_manager(folder)
            return self._ok(path=str(folder))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- preview helpers ---------------------------------------------------
    def _preview_archive(self, archive: Path) -> dict[str, Any]:
        target = Path(archive).expanduser()
        if not target.is_file():
            raise FileNotFoundError(f"文件不存在：{target}")
        if target.suffix.lower() not in ARCHIVE_SUFFIXES:
            raise ValueError("仅支持 .zip、.otapkg 或 .focpkg 格式的压缩包")
        names = _archive_names(target)
        # ota.json wins: it is the stricter format and carries hashes for every
        # file, so a mislabelled plugin archive can never take the loose path.
        if ota.MANIFEST_NAME in names:
            return self._preview_ota(target)
        if "manifest.json" in names:
            return self._preview_package(target)
        raise ValueError("未识别的压缩包：缺少 ota.json 或 manifest.json")

    def _preview_ota(self, target: Path) -> dict[str, Any]:
        package = ota.read_package(target)
        frozen = ota.is_frozen()
        try:
            info = ota.inspect(target, app_version=__version__, allow_core=not frozen)["package"]
            compatible, compatible_error = True, ""
        except ota.OtaError as exc:
            info = {
                **package.public(),
                "compatible": False,
                "same_version": ota.version_key(package.version)
                == ota.version_key(__version__),
                "core_allowed": not frozen,
            }
            compatible, compatible_error = False, str(exc)
        return {
            "archive_type": "ota",
            "kind": "ota",
            "path": str(target),
            # ``package`` mirrors the older inspect_update_package payload.
            "package": info,
            "name": "llmFWL OTA 更新包",
            "version": package.version,
            "description": package.notes,
            "size": package.archive_bytes,
            "unpacked_size": package.total_bytes,
            "files": len(package.files),
            "core_files": len(package.core_files),
            "created_at": package.created_at,
            "min_app_version": package.min_app_version,
            "notes": package.notes,
            "compatible": compatible,
            "compatible_error": compatible_error,
            "same_version": bool(info.get("same_version")),
            "core_allowed": not frozen,
            "restart_required": bool(package.core_files),
        }

    def _preview_package(self, target: Path) -> dict[str, Any]:
        info = validate_archive(target)
        manifest = info.manifest
        compatible, compatible_error = True, ""
        if manifest.min_app_version and ota.version_key(__version__) < ota.version_key(
            manifest.min_app_version
        ):
            compatible = False
            compatible_error = (
                f"该插件需要 llmFWL {manifest.min_app_version} 或更新版本（当前 {__version__}）"
            )
        installed = getattr(getattr(self.app, "packages", None), "packages", {}) or {}
        existing = installed.get(manifest.id)
        if existing is not None and getattr(existing, "builtin", False):
            # PackageManager.discover() ignores an external package whose id
            # matches a built-in one, so installing it would silently do nothing.
            compatible = False
            compatible_error = (
                f"内置包 {manifest.id} 已存在；内置模块请用 OTA 更新包升级，"
                "不要导入同名的 .focpkg。"
            )
        return {
            "archive_type": "package",
            "kind": manifest.type,
            "path": str(target),
            "name": manifest.name,
            "version": manifest.version,
            "description": manifest.description,
            "id": manifest.id,
            "type": manifest.type,
            "author": manifest.author,
            "size": info.size,
            "sha256": info.sha256,
            "requires": list(manifest.requires),
            "optional_requires": list(manifest.optional_requires),
            "provides": list(manifest.provides),
            "dependencies": list(manifest.dependencies),
            "compatible": compatible,
            "compatible_error": compatible_error,
            "restart_required": False,
        }

    # -- runtime reload ----------------------------------------------------
    def _stop_modules(self) -> int:
        """Stop running modules so an install never swaps files under them."""
        modules = getattr(self.app, "modules", None)
        if modules is None:
            return 0
        stopped = 0
        try:
            entries = list(modules.modules())
        except Exception:  # noqa: BLE001 - module host may be half initialised
            logger.debug("枚举模块失败", exc_info=True)
            return 0
        for entry in entries:
            try:
                entry.module.stop()
                stopped += 1
            except Exception:  # noqa: BLE001 - never block an install
                logger.exception("停止模块失败")
        return stopped

    def _reload_runtime(self, *, stop_modules: bool = True) -> dict[str, Any]:
        """Stop modules, reload packages/extension and refresh the windows.

        The window reload is delayed a moment so the JS caller receives this API
        response (and can show "正在重新加载…") before the page is replaced.
        """
        app = self.app
        stopped = self._stop_modules() if stop_modules else 0
        try:
            app.load_packages()
        except Exception:  # noqa: BLE001
            logger.exception("重新加载模块失败")
        try:
            app._prepare_extensions()  # noqa: SLF001 - app lifecycle helper
        except Exception:  # noqa: BLE001
            logger.exception("重新部署扩展失败")

        def refresh() -> None:
            time.sleep(0.8)
            self._reload_windows()

        threading.Thread(target=refresh, name="ota-reload", daemon=True).start()
        payload: dict[str, Any] = {"reload_scheduled": True}
        if stop_modules:
            payload["stopped"] = stopped
        return payload

    def _reload_windows(self) -> None:
        from urllib.parse import urlparse

        app = self.app
        stamp = time.time_ns()
        main = getattr(app, "_window", None)
        base = ""
        if main is not None:
            try:
                base = str(getattr(main, "real_url", "") or "")
            except Exception:  # noqa: BLE001
                base = ""
            if not base:
                try:
                    base = str(main.get_current_url() or "")
                except Exception:  # noqa: BLE001
                    base = ""
        parsed = urlparse(base)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            # pywebview serves the UI over its internal HTTP server; reloading
            # through file:// would break the app's relative fetch() calls.
            index_url = f"{parsed.scheme}://{parsed.netloc}/index.html?v={stamp}"
        else:
            index_url = f"{(app.paths.web_dir / 'index.html').as_uri()}?v={stamp}"
        if main is not None:
            try:
                main.load_url(index_url)
            except Exception:  # noqa: BLE001
                logger.debug("刷新主窗口失败", exc_info=True)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            console_base = f"{parsed.scheme}://{parsed.netloc}/console.html"
            for module_id, window in list(getattr(app, "_module_windows", {}).items()):
                try:
                    window.load_url(
                        f"{console_base}?module={quote(str(module_id))}&v={stamp}"
                    )
                except Exception:  # noqa: BLE001
                    logger.debug("刷新模块控制台失败：%s", module_id, exc_info=True)


def _archive_names(path: Path) -> set[str]:
    """Return the member names of a zip, with a readable error for bad files."""
    try:
        with zipfile.ZipFile(path) as archive:
            return set(archive.namelist())
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError(f"不是有效的 zip 压缩包：{exc}") from exc
