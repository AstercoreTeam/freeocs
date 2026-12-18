# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Application assembly and pywebview lifecycle."""

from __future__ import annotations

import logging
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

from . import APP_NAME, __version__
from .ai_calls import AICallStore
from .browser_launcher import extension_version, refresh_extension_cache, supported_websites
from .capabilities import CapabilityRegistry
from .chromium import ChromiumDownloadManager
from .config import SettingsStore
from .events import EventBus
from .logging_setup import setup_logging
from .mcp_server import McpServer
from .memory_stats import MemoryMonitor
from .model_downloads import ModelDownloadManager
from .modules import ModuleHost
from .onboarding import OnboardingStore
from .packages import PackageManager
from .paths import AppPaths, build_paths, ensure_writable
from .server import LocalServer
from .theme_gacha import ThemeGachaStore
from .themes import ThemeManager
from .transports.browser_bridge import BrowserBridge
from .ui_state import UiStateStore
from .usage import UsageStore

logger = logging.getLogger("freeocs.app")

# .NET Framework may classify assemblies under some drives as "remote" and
# refuse to load pythonnet's Python.Runtime.dll.  The switch makes LoadFile
# behave like a normal local load; pywebview needs it on such machines.
os.environ.setdefault("COMPLUS_LoadFromRemoteSources", "1")


def _window_icon(web_dir: Path) -> str | None:
    """Return the window icon path only when the GTK backend can decode it.

    pywebview's GTK backend calls ``set_icon_from_file`` unguarded, so a
    malformed ``favicon.ico`` aborts startup before the window appears.
    """
    icon = web_dir / "favicon.ico"
    if not icon.is_file():
        return None
    if not sys.platform.startswith("linux"):
        return str(icon)
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf

        GdkPixbuf.Pixbuf.new_from_file(str(icon))
    except Exception:
        logger.warning("窗口图标无法加载，已跳过：%s", icon)
        return None
    return str(icon)


class Application:
    def __init__(
        self,
        *,
        portable: bool = False,
        port: int | None = None,
        dev: bool = False,
        log_level: str | None = None,
    ) -> None:
        self.dev = dev
        self.paths: AppPaths = self._select_paths(portable)
        # Capture whether this is an existing profile before any settings save.
        self._profile_existed = self.paths.settings_file.is_file()
        # Let the browser launcher find a Chromium downloaded into the data dir.
        os.environ.setdefault("FREEOCS_CHROMIUM_DIR", str(self.paths.data_dir / "chromium"))
        self.model_downloads = ModelDownloadManager(self.paths.default_model_download_dir)
        self.onboarding = OnboardingStore(self.paths.data_dir / "onboarding.json")
        if not self.onboarding.path.exists():
            if self._profile_existed:
                # Existing installs should not see the first-run wizard again.
                self.onboarding.complete({"skipped": True})
            else:
                self.onboarding.begin()
        self.chromium = ChromiumDownloadManager(self.paths.data_dir / "chromium")
        self.settings = SettingsStore(self.paths.settings_file)
        # Shell state (sidebar/header toggles, last opened site) lives next to the
        # data dir instead of the WebView profile so cleaning the browser cache
        # does not reset the UI.
        self.ui_state = UiStateStore(self.paths.data_dir / "ui-state.json")
        self.themes = ThemeManager(self.paths.data_dir / "themes")
        self.theme_gacha = ThemeGachaStore(self.paths.data_dir / "theme-gacha.json")
        level = log_level or str(self.settings.core_get("ui", "log_level", "info"))
        setup_logging(self.paths.log_file, level)
        self.events = EventBus()
        self.memory = MemoryMonitor(ttl_seconds=3.0)
        self.usage = UsageStore(self.paths.data_dir / "usage.json", self.settings)
        self.ai_calls = AICallStore(self.paths.data_dir / "ai-calls", self.settings)
        self.usage.attach_call_store(self.ai_calls)
        self.registry = CapabilityRegistry()
        self.registry.set_usage(self.usage)
        self.registry.apply_bindings(self.settings.capability_bindings())
        self.web = BrowserBridge()
        self.registry.register_core(
            "web.bridge", self.web, title="浏览器中继", description="浏览器扩展中继"
        )

        configured_port = (
            int(port) if port is not None else int(self.settings.core_get("bridge", "port", 8765))
        )
        self.server = LocalServer(configured_port, events=self.events, bridge=self.web)
        self.mcp = McpServer(self)
        self.server.mcp = self.mcp
        self.server.start()
        self.http_base_url = self.server.base_url

        self.packages = PackageManager(
            self.paths,
            self.settings,
            self.events,
            self.registry,
            http_base_url=self.http_base_url,
            web=self.web,
        )
        self.modules: ModuleHost | None = None
        self._ui_api: Any = None
        self._window: Any = None
        self._module_windows: dict[str, Any] = {}
        self._prepare_extensions()
        logger.info("llmFWL %s 启动，数据目录 %s", __version__, self.paths.data_dir)

    @staticmethod
    def _select_paths(portable: bool, *, announce: bool = True) -> AppPaths:
        """Pick a writable data root without assuming any absolute machine path."""
        if portable:
            return build_paths(portable=True).ensure()
        try:
            paths = build_paths(portable=False).ensure()
            writable = ensure_writable(paths)
        except OSError:
            writable = False
        if writable:
            return paths
        try:
            fallback = build_paths(portable=True).ensure()
            fallback_ok = ensure_writable(fallback)
        except OSError:
            fallback_ok = False
        if fallback_ok:
            if announce:
                print(
                    f"[llmFWL] 默认数据目录不可写，已改用 {fallback.data_dir}",
                    file=sys.stderr,
                )
            return fallback
        temp_paths = build_paths(
            portable=True,
            portable_root=Path(tempfile.gettempdir()) / APP_NAME,
        ).ensure()
        if announce:
            print(
                f"[llmFWL] 数据目录不可写，已改用临时目录 {temp_paths.data_dir}",
                file=sys.stderr,
            )
        return temp_paths

    def _prepare_extensions(self) -> None:
        """Copy built extension directories into the data dir for "load unpacked"."""
        for browser in ("chromium", "firefox"):
            dist = self.paths.extension_dist_dir / browser
            target = self.paths.extension_dir / browser
            source_manifest = self.paths.repo / "extension" / browser / "manifest.json"
            shared = self.paths.repo / "extension" / "shared"
            try:
                target.mkdir(parents=True, exist_ok=True)
                if dist.is_dir() and (dist / "manifest.json").is_file():
                    shutil.copytree(dist, target, dirs_exist_ok=True)
                elif source_manifest.is_file() and shared.is_dir():
                    shutil.copytree(shared, target, dirs_exist_ok=True)
                    shutil.copy2(source_manifest, target / "manifest.json")
                else:
                    logger.warning("扩展资源缺失：%s", browser)
                    continue
                # Browser loaders (and snap home interfaces) prefer world-readable
                # extension assets; 600 files from zip/copy are needlessly strict.
                for path in [target, *target.rglob("*")]:
                    try:
                        path.chmod(0o755 if path.is_dir() else 0o644)
                    except OSError:
                        pass
                logger.info("浏览器扩展已准备：%s", target)
            except OSError as exc:
                logger.warning("准备浏览器扩展失败 %s: %s", browser, exc)
        self._refresh_extension_cache()

    def _refresh_extension_cache(self) -> None:
        """Drop stale extension workers after an update and remember the version.

        Chromium caches the unpacked extension's service worker and keeps
        serving it after a restart, so a freshly deployed ``background.js``
        would not run until the extension is reloaded by hand.  The server needs
        the deployed version too, to warn when a browser still reports an older
        one.
        """
        extension = self.paths.extension_dir / "chromium"
        version = extension_version(extension)
        self.server.extension_version = version
        if not version:
            return
        profiles = self.paths.data_dir / "browser-profiles"
        if not profiles.is_dir():
            return
        for profile in sorted(path for path in profiles.iterdir() if path.is_dir()):
            result = refresh_extension_cache(profile, extension)
            if result["running"]:
                logger.warning(
                    "扩展已更新到 %s，但 %s 正被浏览器占用；关闭浏览器后重新打开即可生效",
                    version,
                    profile.name,
                )
            elif result["purged"]:
                logger.info("扩展已更新到 %s，已清理 %s 的旧版缓存", version, profile.name)

    # -- lifecycle ---------------------------------------------------------
    def load_packages(self) -> None:
        self.packages.reload()
        self._apply_preferred_capabilities()
        self.modules = ModuleHost(self.packages, self.events, self.packages.asset_url)
        self.modules.load()
        self.server.packages = self.packages
        self.server.modules = self.modules
        self.events.emit("", "log", "info", "框架已就绪")

    def _apply_preferred_capabilities(self) -> None:
        """Local-first defaults when the user has not bound a capability yet."""
        preferred = {
            "media.asr": "asr_whisper",
            "media.tts": "tts_kokoclone",
            "media.ocr": "ocr_rapid",
        }
        current = self.settings.capability_bindings()
        for capability, package_id in preferred.items():
            if current.get(capability):
                continue
            providers = {item["package_id"] for item in self.registry.providers(capability)}
            if package_id in providers:
                self.registry.set_binding(capability, package_id)

    def create_ui_api(self) -> Any:
        from .api import UiApi

        self._ui_api = UiApi(self)
        return self._ui_api

    def run(self) -> None:
        import webview

        self.load_packages()
        api = self.create_ui_api()
        web_dir = self.paths.web_dir
        if not (web_dir / "index.html").is_file():
            raise RuntimeError(f"前端资源不存在：{web_dir / 'index.html'}")
        # A fresh query string prevents WebKit from reusing an old cached
        # module.js/app.js after a source update or restart.
        index_url = f"{web_dir / 'index.html'}?v={int(time.time())}"
        self._window = webview.create_window(
            "llmFWL - 学习助手",
            index_url,
            js_api=api,
            width=1240,
            height=780,
            min_size=(960, 600),
        )
        try:
            storage = self.paths.cache_dir / "webview"
            storage.mkdir(parents=True, exist_ok=True)
            start_kwargs: dict[str, Any] = {
                "http_server": True,
                "debug": self.dev,
                "private_mode": False,
                "storage_path": str(storage),
                "icon": _window_icon(web_dir),
            }
            # pywebview may try Qt first even when only GTK/WebKit2 is installed.
            # Force the Linux backend so the window actually opens.
            if sys.platform.startswith("linux"):
                start_kwargs["gui"] = "gtk"
            webview.start(**start_kwargs)
        finally:
            self.shutdown()

    def open_module_console(self, module_id: str) -> dict[str, Any]:
        """Open (or focus) a dedicated pywebview console window for a module."""
        import webview

        if self.modules is None:
            raise RuntimeError("模块系统未初始化")
        public = self.modules.public(str(module_id))
        if not public:
            raise RuntimeError(f"模块不存在：{module_id}")
        existing = self._module_windows.get(module_id)
        if existing is not None:
            try:
                existing.show()
                existing.restore()
                return {"ok": True, "module": module_id, "focused": True}
            except Exception:
                self._module_windows.pop(module_id, None)
        main = self._window
        base = ""
        if main is not None:
            base = str(getattr(main, "real_url", "") or "")
            if not base:
                try:
                    base = str(main.get_current_url() or "")
                except Exception:
                    base = ""
        parsed = urlparse(base)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise RuntimeError("主窗口尚未就绪，无法打开模块控制台")
        url = (
            f"{parsed.scheme}://{parsed.netloc}/console.html"
            f"?module={quote(str(module_id))}&v={int(time.time())}"
        )
        index = len(self._module_windows)
        window = webview.create_window(
            f"{APP_NAME} - {public.get('name') or module_id} 控制台",
            url,
            js_api=self._ui_api,
            x=110 + index * 36,
            y=90 + index * 36,
            width=1440,
            height=980,
            min_size=(980, 680),
            background_color="#f6f8fc",
        )
        self._module_windows[str(module_id)] = window
        try:
            window.events.closed += lambda: self._module_windows.pop(str(module_id), None)
        except Exception:
            pass
        logger.info("已打开模块控制台：%s", module_id)
        return {"ok": True, "module": module_id, "url": url}

    def list_module_consoles(self) -> list[str]:
        return sorted(self._module_windows.keys())

    def close_module_console(self, module_id: str) -> dict[str, Any]:
        window = self._module_windows.pop(str(module_id), None)
        if window is None:
            return {"ok": True, "closed": False}
        try:
            window.destroy()
        except Exception:
            pass
        return {"ok": True, "closed": True}

    def shutdown(self) -> None:
        try:
            self.model_downloads.close()
        except Exception:
            logger.exception("停止模型下载失败")
        try:
            if self.modules is not None:
                self.modules.close()
        except Exception:
            logger.exception("关闭模块失败")
        try:
            self.registry.close()
        except Exception:
            pass
        try:
            self.web.close()
        except Exception:
            pass
        try:
            self.server.stop()
        except Exception:
            logger.exception("关闭本地服务失败")
        logger.info("llmFWL 已退出")

    # -- info --------------------------------------------------------------
    def app_info(self) -> dict[str, Any]:
        return {
            "name": "llmFWL",
            "version": __version__,
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "dev": self.dev,
            "portable": self.paths.portable,
            "data_dir": str(self.paths.data_dir),
            "config_dir": str(self.paths.config_dir),
            "log_file": str(self.paths.log_file),
            "web_dir": str(self.paths.web_dir),
            "packages_dir": str(self.paths.packages_dir),
            "extension_dir": str(self.paths.extension_dir),
            "http_base_url": self.http_base_url,
            "pid": os.getpid(),
        }

    def home(self) -> dict[str, Any]:
        packages = self.packages.list_packages()
        modules = self.modules.list_public() if self.modules else []
        running = [item for item in modules if item.get("state", {}).get("running")]
        llm = self.settings.summary()["llm"]
        bridge = self.server.bridge_status()
        return {
            "ok": True,
            "app": self.app_info(),
            "websites": supported_websites(),
            "llm": llm,
            "bridge": bridge,
            "packages": {
                "total": len(packages),
                "enabled": len([item for item in packages if item.get("enabled")]),
                "modules": len([item for item in packages if item.get("type") != "plugin"]),
            },
            "modules": {
                "total": len(modules),
                "running": len(running),
                "items": modules,
            },
            "module_failures": _module_failures(packages),
            "capabilities": _active_capabilities(self.registry),
            "ui_state": self.ui_state.load(),
            "events": self.events.since(0, limit=12)["events"],
            "usage": self.usage.summary(),
            "memory": self.memory.snapshot(),
        }

    def bridge_status(self) -> dict[str, Any]:
        data = self.server.bridge_status()
        data["server"] = self.http_base_url
        data["extension_dir"] = str(self.paths.extension_dir)
        data["web"] = self.web.status()
        return data


def _module_failures(packages: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Summarise enabled modules that failed to load or lost a dependency.

    The home page turns this into a visible banner; without it a broken build
    silently shows "模块未加载" on every website card with no hint why.
    """
    failures: list[dict[str, str]] = []
    for item in packages:
        if item.get("type") == "plugin" or not item.get("enabled"):
            continue
        status = str(item.get("status") or "")
        if status not in {"error", "unavailable"}:
            continue
        missing = "、".join(item.get("missing") or [])
        error = str(item.get("load_error") or "").strip()
        if not error and missing:
            error = f"缺少能力：{missing}"
        failures.append(
            {
                "id": str(item.get("id") or ""),
                "name": str(item.get("name") or item.get("id") or ""),
                "status": status,
                "error": error,
            }
        )
    return failures


def _active_capabilities(registry: Any) -> dict[str, str]:
    """Map each capability to the provider package that would actually be used.

    The home page turns this into "this website needs these local models"; a
    capability bound to a cloud provider (e.g. ``asr_openai``) must not ask the
    user to download a local model.
    """
    if registry is None:
        return {}
    active: dict[str, str] = {}
    try:
        capabilities = registry.capabilities()
    except Exception:  # noqa: BLE001 - registry boundary
        return {}
    for capability in capabilities:
        try:
            record = registry.active_record(capability)
        except Exception:  # noqa: BLE001
            continue
        package_id = str(getattr(record, "package_id", "") or "")
        if package_id:
            active[str(capability)] = package_id
    return active


def create_app(**kwargs: Any) -> Application:
    app = Application(**kwargs)
    app.load_packages()
    return app


__all__ = ["Application", "Path", "create_app"]
