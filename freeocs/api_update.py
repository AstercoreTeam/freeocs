# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""OTA update endpoints for UiApi."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from . import __version__, ota

logger = logging.getLogger("freeocs.api_update")


class UpdateApiMixin:
    """Mixin providing inspect/install/rollback for minimal OTA packages."""

    _update_lock = threading.Lock()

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

    def pick_update_package(self) -> dict[str, Any]:
        try:
            import webview

            if not webview.windows:
                raise RuntimeError("窗口尚未就绪")
            result = webview.windows[0].create_file_dialog(
                webview.OPEN_DIALOG,
                file_types=("llmFWL 更新包 (*.zip;*.otapkg)", "所有文件 (*.*)"),
            )
            if not result:
                return self._ok(cancelled=True)
            path = result[0] if isinstance(result, (list, tuple)) else result
            return self._ok(path=str(path))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def inspect_update_package(self, path: str) -> dict[str, Any]:
        try:
            package = ota.inspect(
                Path(str(path)),
                app_version=__version__,
                allow_core=not ota.is_frozen(),
            )
            return self._ok(**package)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def install_update_package(self, path: str) -> dict[str, Any]:
        if not self._update_lock.acquire(blocking=False):
            return self._fail(RuntimeError("已有更新正在安装"))
        try:
            app = self.app
            result = ota.install(
                Path(str(path)),
                root=app.paths.repo,
                data_dir=app.paths.data_dir,
                app_version=__version__,
                allow_core=not ota.is_frozen(),
            )
            reloaded = self._reload_runtime()
            app.events.emit(
                "",
                "log",
                "success",
                f"已应用更新包 v{result['version']}（{result['files']} 个文件）",
            )
            return self._ok(**result, **reloaded)
        except Exception as exc:  # noqa: BLE001
            logger.warning("安装更新失败：%s", exc)
            return self._fail(exc)
        finally:
            self._update_lock.release()

    def rollback_update(self) -> dict[str, Any]:
        if not self._update_lock.acquire(blocking=False):
            return self._fail(RuntimeError("已有更新正在安装"))
        try:
            app = self.app
            result = ota.rollback(root=app.paths.repo, data_dir=app.paths.data_dir)
            reloaded = self._reload_runtime()
            app.events.emit("", "log", "warn", f"已回滚更新 v{result['version']}")
            return self._ok(**result, **reloaded)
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

    # -- helpers -----------------------------------------------------------
    def _reload_runtime(self) -> dict[str, Any]:
        """Stop modules, reload packages/extension and refresh the windows.

        The reload is delayed a moment so the JS caller receives this API
        response (and can show "正在重新加载…") before the page is replaced.
        """
        app = self.app
        stopped = 0
        try:
            if app.modules is not None:
                for entry in app.modules.modules():
                    try:
                        entry.module.stop()
                        stopped += 1
                    except Exception:  # noqa: BLE001
                        pass
        except Exception:  # noqa: BLE001
            logger.exception("停止模块失败")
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
        return {"stopped": stopped, "reload_scheduled": True}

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
