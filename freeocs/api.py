# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""pywebview ``js_api`` exposed to the local frontend."""

from __future__ import annotations

import json
import logging
import os
import platform
import shutil
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .api_diagnostics import DiagnosticsApiMixin, _open_in_file_manager
from .api_mcp import McpApiMixin
from .api_media import MediaApiMixin
from .api_packages import PackagesApiMixin
from .api_update import UpdateApiMixin
from .browser_launcher import find_site_tab, site_domain, supported_websites
from .browser_launcher import launch_supported_website as launch_website

logger = logging.getLogger("freeocs.api")

NAV = [
    {"id": "home", "title": "首页"},
    {"id": "apps", "title": "应用与插件"},
    {"id": "models", "title": "模型下载"},
    {"id": "guide", "title": "操作指南"},
    {"id": "settings", "title": "设置"},
    {"id": "logs", "title": "日志"},
    {"id": "ai-calls", "title": "AI 调用"},
    {"id": "mcp", "title": "MCP 接入"},
    {"id": "updates", "title": "更新与安装"},
    {"id": "themes", "title": "主题"},
]


def _ollama_executable() -> str:
    found = shutil.which("ollama")
    if found:
        return found
    if sys.platform == "win32":
        for env in ("LOCALAPPDATA", "ProgramFiles"):
            base = os.environ.get(env, "")
            if not base:
                continue
            candidate = Path(base) / "Programs" / "Ollama" / "ollama.exe"
            if candidate.is_file():
                return str(candidate)
            candidate = Path(base) / "Ollama" / "ollama.exe"
            if candidate.is_file():
                return str(candidate)
    return ""


def _ollama_state() -> dict[str, Any]:
    from .model_inventory import fetch_ollama_models, ollama_endpoint

    executable = _ollama_executable()
    try:
        endpoint = ollama_endpoint()
    except ValueError:
        endpoint = "http://127.0.0.1:11434"
    models, error = fetch_ollama_models(timeout=1.2)
    return {
        "installed": bool(executable),
        "path": executable,
        "running": not error,
        "endpoint": endpoint,
        "error": error,
        "models": [str(item.get("name", "")) for item in models if item.get("name")],
    }


def _llm_onboarding(app: Any) -> dict[str, Any]:
    ollama = _ollama_state()
    return {
        "provider_mode": str(app.settings.core_get("llm", "provider_mode", "cloud") or "cloud"),
        "api_protocol": str(app.settings.core_get("llm", "api_protocol", "auto") or "auto"),
        "base_url": str(app.settings.core_get("llm", "base_url", "") or ""),
        "model": str(app.settings.core_get("llm", "model", "") or ""),
        "has_api_key": bool(app.settings.core_get("llm", "api_key", "")),
        "ollama": ollama,
        "deepseek": {
            "base_url": "https://api.deepseek.com",
            "model": "deepseek-flash",
            "api_key_url": "https://platform.deepseek.com/api_keys",
        },
        "recommended": "ollama" if ollama["running"] else "cloud",
    }


class UiApi(McpApiMixin, MediaApiMixin, PackagesApiMixin, DiagnosticsApiMixin, UpdateApiMixin):
    def __init__(self, app: Any) -> None:
        self.app = app

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _ok(**values: Any) -> dict[str, Any]:
        return {"ok": True, **values}

    @staticmethod
    def _fail(exc: Any, code: str = "") -> dict[str, Any]:
        message = str(exc) or exc.__class__.__name__
        logger.warning("UI API 错误：%s", message)
        return {"ok": False, "error": message, "code": code or getattr(exc, "code", "")}

    # -- bootstrap ---------------------------------------------------------
    def get_bootstrap(self) -> dict[str, Any]:
        try:
            app = self.app
            settings = app.settings
            modules = app.modules.list_public() if app.modules else []
            return self._ok(
                app=app.app_info(),
                nav=NAV,
                packages=app.packages.list_packages(),
                modules=modules,
                bridge=app.bridge_status(),
                settings=settings.summary(),
                last_seq=app.events.last_seq,
                ui=settings.section_values("ui", mask=True),
                active_theme=app.themes.get_theme(
                    str(settings.core_get("ui", "theme_pack", "default") or "default")
                ),
                ui_state=app.ui_state.load(),
                license={
                    "required": not bool(settings.core_get("legal", "accepted", False)),
                    "accepted": bool(settings.core_get("legal", "accepted", False)),
                    "spdx": "AGPL-3.0-only",
                },
                onboarding={"required": not app.onboarding.completed},
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_ui_state(self) -> dict[str, Any]:
        try:
            return self._ok(state=self.app.ui_state.load())
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def update_ui_state(self, patch: Any = None) -> dict[str, Any]:
        try:
            values: Any = patch
            if isinstance(values, str):
                try:
                    values = json.loads(values)
                except json.JSONDecodeError:
                    values = {}
            state = self.app.ui_state.update(values if isinstance(values, dict) else {})
            return self._ok(state=state)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def accept_license(self) -> dict[str, Any]:
        try:
            self.app.settings.save_section(
                "legal",
                {
                    "accepted": True,
                    "accepted_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                },
            )
            return self._ok(accepted=True)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_license_document(self) -> dict[str, Any]:
        try:
            from . import legal

            return self._ok(document=legal.document())
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def decline_license(self) -> dict[str, Any]:
        try:
            import webview

            if webview.windows:
                webview.windows[0].destroy()
        except Exception:
            pass
        return self._ok(exiting=True)

    def get_nav(self) -> dict[str, Any]:
        return self._ok(nav=NAV)

    # -- first-run onboarding ---------------------------------------------
    def get_onboarding(self) -> dict[str, Any]:
        try:
            from .chromium import platform_spec
            from .model_inventory import describe_installations

            app = self.app
            report = describe_installations(
                app.model_downloads.default_dir, include_ollama=False
            )
            installed = {item["id"]: item for item in report["models"]}
            try:
                chromium_path = app.chromium.installed()
            except Exception:  # noqa: BLE001 - unsupported platform
                chromium_path = None
            try:
                platform_spec()
                chromium_supported = True
            except Exception:  # noqa: BLE001 - unsupported platform
                chromium_supported = False
            asr = installed.get("faster-whisper-base", {})
            tts_ids = ("kokoro-en", "kokoro-zh")
            asr_done = bool(asr.get("complete"))
            tts_done = all(
                bool(installed.get(model_id, {}).get("complete")) for model_id in tts_ids
            )
            return self._ok(
                required=not app.onboarding.completed,
                completed=app.onboarding.completed,
                platform=sys.platform,
                system=platform.system() or sys.platform,
                release=platform.release(),
                is_windows=sys.platform == "win32",
                data_dir=str(app.paths.data_dir),
                default_model_dir=str(app.model_downloads.default_dir),
                chromium={
                    "installed": bool(chromium_path),
                    "path": str(chromium_path) if chromium_path else "",
                    "supported": chromium_supported,
                    "status": app.chromium.status(),
                },
                models={
                    "asr": {
                        "id": "faster-whisper-base",
                        "name": "语音转文字（faster-whisper base）",
                        "installed": asr_done,
                        "size": "约 140 MB",
                    },
                    "tts": {
                        "ids": list(tts_ids),
                        "name": "文字转语音（Kokoro 英文 + 中文）",
                        "installed": tts_done,
                        "size": "约 290 MB",
                    },
                },
                defaults={
                    "chromium": (
                        chromium_supported
                        and not chromium_path
                        and sys.platform == "win32"
                    ),
                    "asr": not asr_done,
                    "tts": not tts_done,
                },
                llm=_llm_onboarding(app),
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def complete_onboarding(self, choices: Any = None) -> dict[str, Any]:
        try:
            values: Any = choices
            if isinstance(values, str):
                try:
                    values = json.loads(values)
                except json.JSONDecodeError:
                    values = {}
            data = self.app.onboarding.complete(values if isinstance(values, dict) else {})
            return self._ok(onboarding=data)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def reset_onboarding(self) -> dict[str, Any]:
        try:
            self.app.onboarding.reset()
            return self._ok(required=True)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_app_info(self) -> dict[str, Any]:
        return self._ok(app=self.app.app_info())

    def get_home(self) -> dict[str, Any]:
        try:
            return self.app.home()
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def launch_supported_website(self, site_id: str) -> dict[str, Any]:
        try:
            result = self._launch_site(site_id)
            logger.info("已打开 %s（%s）", result["site"], result["browser"])
            return self._ok(**result)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def _launch_site(self, site_id: str) -> dict[str, Any]:
        return launch_website(
            str(site_id),
            extension_dir=self.app.paths.extension_dir / "chromium",
            profile_dir=self.app.paths.data_dir / "browser-profiles" / "chromium",
            chromium_dir=self.app.chromium.target,
        )

    def start_site(self, site_id: str) -> dict[str, Any]:
        """Open the site (or focus its open tab) and start the module.

        The home page offers a single "开始" button; this keeps the two steps
        that used to be separate (open website, start module) consistent:
        running it twice never opens a duplicate window or double-starts.
        """
        try:
            wanted = str(site_id or "").strip()
            site = next(
                (item for item in supported_websites() if item["id"] == wanted), None
            )
            if site is None:
                raise ValueError(f"未知的网站：{wanted or '（空）'}")
            modules = self.app.modules
            if modules is None:
                raise RuntimeError("模块系统未初始化")
            module_id = site["module_id"]
            module = modules.public(module_id)
            state = module.get("state") or {}
            if state.get("running"):
                return self._ok(
                    site=site["name"],
                    module_id=module_id,
                    started=False,
                    launched=False,
                    already_running=True,
                    state=state,
                    message="模块已在运行",
                )
            if module.get("available") is False:
                missing = "、".join(module.get("missing") or []) or "未知能力"
                raise RuntimeError(
                    f"{site['name']} 缺少依赖：{missing}；请先在“应用与插件”中处理"
                )

            bridge = self.app.server.bridge
            tab: dict[str, Any] | None = None
            try:
                tab = find_site_tab(bridge.list_tabs(timeout=2.0), site["url"])
            except Exception:  # noqa: BLE001 - no extension connected yet is normal
                tab = None
            launched = False
            if tab is not None:
                try:
                    bridge.activate(site_domain(site["url"]), timeout=5)
                except Exception:  # noqa: BLE001 - tab vanished between list and focus
                    tab = None
            if tab is None:
                self._launch_site(site["id"])
                launched = True

            try:
                started = modules.start(module_id)
            except Exception as exc:  # noqa: BLE001
                where = "已打开浏览器窗口" if launched else "已切换到已打开的窗口"
                raise RuntimeError(f"{where}，但模块启动失败：{exc}") from exc
            message = (
                f"已打开浏览器并启动{site['name']}"
                if launched
                else f"已复用已打开的{site['name']}窗口并启动"
            )
            logger.info("%s", message)
            return self._ok(
                site=site["name"],
                module_id=module_id,
                started=True,
                launched=launched,
                reused_tab=not launched,
                already_running=False,
                state=started.get("state") or {},
                message=message,
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_reports(self) -> dict[str, Any]:
        try:
            roots = list((self.app.paths.data_dir / "package-data").glob("*/reports"))
            reports: list[dict[str, Any]] = []
            for root in roots:
                if not root.is_dir():
                    continue
                for path in sorted(root.glob("*.zip"), key=lambda item: item.stat().st_mtime, reverse=True):
                    reports.append(
                        {
                            "name": path.name,
                            "path": str(path),
                            "size": path.stat().st_size,
                            "modified": path.stat().st_mtime,
                        }
                    )
            return self._ok(
                reports=reports,
                folder=str(self.app.paths.data_dir / "package-data" / "ucampus" / "reports"),
                issue="https://github.com/AstercoreTeam/freeocs/issues",
                email="support@astercore.dpdns.org",
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def open_reports(self) -> dict[str, Any]:
        try:
            folder = self.app.paths.data_dir / "package-data" / "ucampus" / "reports"
            folder.mkdir(parents=True, exist_ok=True)
            _open_in_file_manager(folder)
            webbrowser.open("https://github.com/AstercoreTeam/freeocs/issues")
            return self._ok(
                folder=str(folder),
                issue="https://github.com/AstercoreTeam/freeocs/issues",
                email="support@astercore.dpdns.org",
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def open_report_email(self) -> dict[str, Any]:
        try:
            email = "support@astercore.dpdns.org"
            subject = quote("llmFWL AI 报告提交")
            body = quote(
                "请把 llmFWL 生成的 AI 报告 zip 作为附件发送。\n\n"
                "报告目录："
                f"{self.app.paths.data_dir / 'package-data' / 'ucampus' / 'reports'}\n\n"
                "请在邮件中简单描述页面和问题。"
            )
            webbrowser.open(f"mailto:{email}?subject={subject}&body={body}")
            return self._ok(email=email)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_usage(self) -> dict[str, Any]:
        try:
            return self._ok(usage=self.app.usage.summary())
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- themes ------------------------------------------------------------
    def _total_tokens(self) -> int:
        try:
            summary = self.app.usage.summary()
            return int(summary.get("total_tokens", 0) or 0)
        except Exception:  # noqa: BLE001
            return 0

    def list_themes(self) -> dict[str, Any]:
        try:
            from .theme_gacha import EXCHANGE_COST, RARITY_LABELS

            active_id = str(
                self.app.settings.core_get("ui", "theme_pack", "default") or "default"
            )
            pool = self.app.themes.gacha_pool()
            gacha_state = self.app.theme_gacha.status(self._total_tokens(), pool=pool)
            unlocked_set = set(gacha_state["unlocked"])
            counts = gacha_state["counts"]
            themes = self.app.themes.list_themes(include_gacha=True)
            for item in themes:
                is_gacha = bool(item.get("gacha_only"))
                rarity = str(item.get("rarity") or "")
                item["unlocked"] = (not is_gacha) or (item["id"] in unlocked_set)
                item["owned_count"] = int(counts.get(item["id"], 0)) if is_gacha else 1
                if is_gacha and rarity:
                    item["rarity_label"] = RARITY_LABELS.get(rarity, rarity)
                    item["exchange_cost"] = EXCHANGE_COST.get(rarity, 0)
            return self._ok(
                themes=themes,
                active_id=active_id,
                mode=str(self.app.settings.core_get("ui", "theme", "light") or "light"),
                gacha=gacha_state,
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_active_theme(self) -> dict[str, Any]:
        try:
            active_id = str(
                self.app.settings.core_get("ui", "theme_pack", "default") or "default"
            )
            pool = self.app.themes.gacha_pool()
            if self.app.themes.is_gacha_theme(active_id) and not self.app.theme_gacha.is_unlocked(
                active_id, pool=pool
            ):
                active_id = "default"
            return self._ok(
                theme=self.app.themes.get_theme(active_id),
                mode=str(self.app.settings.core_get("ui", "theme", "light") or "light"),
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def set_theme_pack(self, theme_id: str) -> dict[str, Any]:
        try:
            target = str(theme_id or "default").strip().lower() or "default"
            pool = self.app.themes.gacha_pool()
            if self.app.themes.is_gacha_theme(target) and not self.app.theme_gacha.is_unlocked(
                target, pool=pool
            ):
                raise ValueError("该限定主题尚未解锁，请先通过抽卡或星尘兑换获得")
            theme = self.app.themes.get_theme(target)
            self.app.settings.save_section("ui", {"theme_pack": theme["id"]})
            return self._ok(theme=theme, active_id=theme["id"])
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_theme_gacha(self) -> dict[str, Any]:
        try:
            pool = self.app.themes.gacha_pool()
            return self._ok(gacha=self.app.theme_gacha.status(self._total_tokens(), pool=pool))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def draw_theme_gacha(self, count: int = 1) -> dict[str, Any]:
        try:
            pool = self.app.themes.gacha_pool()
            res = self.app.theme_gacha.draw(int(count), self._total_tokens(), pool=pool)
            return self._ok(**res)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def exchange_theme_gacha(self, theme_id: str) -> dict[str, Any]:
        try:
            pool = self.app.themes.gacha_pool()
            res = self.app.theme_gacha.exchange(theme_id, self._total_tokens(), pool=pool)
            return self._ok(**res)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def pick_theme_file(self) -> dict[str, Any]:
        try:
            import webview

            if not webview.windows:
                raise RuntimeError("窗口尚未就绪")
            result = webview.windows[0].create_file_dialog(
                webview.OPEN_DIALOG,
                file_types=(
                    "主题文件 (*.json;*.css;*.zip)",
                    "JSON 主题 (*.json)",
                    "CSS 样式 (*.css)",
                    "主题包 (*.zip)",
                    "所有文件 (*.*)",
                ),
            )
            if not result:
                return self._ok(cancelled=True)
            path = result[0] if isinstance(result, (list, tuple)) else result
            return self._ok(path=str(path))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def install_theme(
        self,
        path: str,
        gacha_only: bool = False,
        rarity: str = "rare",
    ) -> dict[str, Any]:
        try:
            theme = self.app.themes.install_from_file(
                Path(str(path)),
                gacha_only=bool(gacha_only),
                rarity=str(rarity or "rare"),
            )
            return self._ok(theme=theme)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def delete_theme(self, theme_id: str) -> dict[str, Any]:
        try:
            removed = self.app.themes.delete_theme(theme_id)
            current_id = str(
                self.app.settings.core_get("ui", "theme_pack", "default") or "default"
            )
            if removed and current_id == str(theme_id or "").strip().lower():
                self.app.settings.save_section("ui", {"theme_pack": "default"})
                current_id = "default"
            return self._ok(
                removed=removed,
                active_id=current_id,
                active_theme=self.app.themes.get_theme(current_id),
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)
