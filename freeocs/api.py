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
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import quote

from . import voice_samples
from .browser_launcher import find_browsers
from .browser_launcher import launch_supported_website as launch_website
from .packages import validate_archive
from .sdk import ModuleError, SettingsError

logger = logging.getLogger("freeocs.api")

NAV = [
    {"id": "home", "title": "首页"},
    {"id": "apps", "title": "应用与插件"},
    {"id": "models", "title": "模型下载"},
    {"id": "guide", "title": "操作指南"},
    {"id": "settings", "title": "设置"},
    {"id": "logs", "title": "日志"},
    {"id": "ai-calls", "title": "AI 调用"},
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


class UiApi:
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
                license={
                    "required": not bool(settings.core_get("legal", "accepted", False)),
                    "accepted": bool(settings.core_get("legal", "accepted", False)),
                    "spdx": "AGPL-3.0-only",
                },
                onboarding={"required": not app.onboarding.completed},
            )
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
            result = launch_website(
                str(site_id),
                extension_dir=self.app.paths.extension_dir / "chromium",
                profile_dir=self.app.paths.data_dir / "browser-profiles" / "chromium",
                chromium_dir=self.app.chromium.target,
            )
            logger.info("已打开 %s（%s）", result["site"], result["browser"])
            return self._ok(**result)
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
            if sys.platform == "win32":
                os.startfile(str(folder))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(folder)])
            else:
                subprocess.Popen(["xdg-open", str(folder)])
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

    def get_model_download_catalog(self) -> dict[str, Any]:
        try:
            manager = self.app.model_downloads
            models = manager.catalog()
            for item in models:
                item["mirrors"] = manager.model_mirror_ids(item["id"])
            return self._ok(
                models=models,
                default_dir=str(manager.default_dir),
                download=manager.status(),
                mirrors=manager.mirror_options(),
                mirror=manager.mirror_preference,
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def start_model_download(
        self, model_id: str, target_dir: str, mirror: str = ""
    ) -> dict[str, Any]:
        try:
            return self._ok(
                download=self.app.model_downloads.start(
                    str(model_id), str(target_dir), str(mirror or "")
                )
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def set_model_mirror(self, mirror: str) -> dict[str, Any]:
        try:
            selected = self.app.model_downloads.set_mirror(str(mirror))
            return self._ok(mirror=selected)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_model_download_status(self) -> dict[str, Any]:
        try:
            return self._ok(download=self.app.model_downloads.status())
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def cancel_model_download(self) -> dict[str, Any]:
        try:
            return self._ok(download=self.app.model_downloads.cancel())
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_installed_models(self, target_dir: str = "") -> dict[str, Any]:
        try:
            from .model_inventory import describe_installations, resolve_model_dir

            manager = self.app.model_downloads
            root = resolve_model_dir(str(target_dir or ""), manager.default_dir)
            report = describe_installations(root)
            report["models_dir"] = str(root)
            return self._ok(**report)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- Chromium (dev snapshot for automatic extension loading) -----------
    def start_chromium_download(self, revision: Any = None) -> dict[str, Any]:
        try:
            value: int | None = None
            if str(revision or "").strip():
                value = int(str(revision).strip())
            return self._ok(download=self.app.chromium.start(value))
        except (TypeError, ValueError) as exc:
            return self._fail(exc, "BAD_REVISION")
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_chromium_download_status(self) -> dict[str, Any]:
        try:
            return self._ok(download=self.app.chromium.status())
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- voice samples -----------------------------------------------------
    def _voice_sample(self) -> dict[str, object]:
        values = self.app.settings.package_values("tts_kokoclone")
        return voice_samples.describe_sample(values.get("reference_audio", ""))

    def _voice_sample_root(self) -> Path:
        return self.app.paths.data_dir / "voice-samples"

    def _store_voice_sample(self, path: Path) -> dict[str, Any]:
        saved = self.save_settings("tts_kokoclone", {"reference_audio": str(path)})
        if not saved.get("ok"):
            return saved
        return self._ok(sample=voice_samples.describe_sample(path))

    def get_voice_sample(self) -> dict[str, Any]:
        try:
            return self._ok(sample=self._voice_sample())
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def import_voice_sample(self) -> dict[str, Any]:
        try:
            import webview

            chosen = self._choose(
                webview.OPEN_DIALOG,
                file_types=(
                    "音频文件 (*.wav;*.mp3;*.m4a;*.ogg;*.webm;*.flac)",
                    "所有文件 (*.*)",
                ),
            )
            if chosen.get("cancelled"):
                return self._ok(cancelled=True, sample=self._voice_sample())
            path = voice_samples.import_voice_sample(
                str(chosen["path"]),
                self._voice_sample_root(),
            )
            return self._store_voice_sample(path)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def save_voice_sample(self, extension: str, data_base64: str) -> dict[str, Any]:
        try:
            data = voice_samples.decode_base64(str(data_base64 or ""))
            path = voice_samples.save_voice_sample(
                data,
                str(extension or ""),
                self._voice_sample_root(),
            )
            return self._store_voice_sample(path)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def clear_voice_sample(self) -> dict[str, Any]:
        try:
            saved = self.save_settings("tts_kokoclone", {"reference_audio": ""})
            if not saved.get("ok"):
                return saved
            return self._ok(sample=voice_samples.describe_sample(""))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- packages ----------------------------------------------------------
    def list_packages(self) -> dict[str, Any]:
        try:
            return self._ok(packages=self.app.packages.list_packages())
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def set_package_enabled(self, package_id: str, enabled: bool) -> dict[str, Any]:
        try:
            return self._ok(**self.app.packages.set_enabled(str(package_id), bool(enabled)))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def install_package_dialog(self) -> dict[str, Any]:
        try:
            import webview

            windows = webview.windows
            if not windows:
                raise RuntimeError("窗口尚未就绪")
            result = windows[0].create_file_dialog(
                webview.OPEN_DIALOG,
                allow_multiple=False,
                file_types=("llmFWL 包 (*.focpkg;*.zip)", "所有文件 (*.*)"),
            )
            if not result:
                return self._ok(cancelled=True)
            path = result[0] if isinstance(result, (list, tuple)) else result
            return self._ok(path=str(path))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def inspect_package(self, path: str) -> dict[str, Any]:
        try:
            info = validate_archive(Path(path))
            manifest = info.manifest
            return self._ok(
                package={
                    "id": manifest.id,
                    "name": manifest.name,
                    "version": manifest.version,
                    "type": manifest.type,
                    "description": manifest.description,
                    "author": manifest.author,
                    "requires": manifest.requires,
                    "optional_requires": manifest.optional_requires,
                    "provides": manifest.provides,
                    "dependencies": manifest.dependencies,
                    "sha256": info.sha256,
                    "size": info.size,
                }
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def install_package(self, path: str, install_dependencies: bool = False) -> dict[str, Any]:
        try:
            return self._ok(
                **self.app.packages.install_zip(
                    Path(path), install_dependencies=bool(install_dependencies)
                )
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def uninstall_package(self, package_id: str) -> dict[str, Any]:
        try:
            return self._ok(**self.app.packages.uninstall(str(package_id)))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- modules -----------------------------------------------------------
    def list_modules(self) -> dict[str, Any]:
        try:
            modules = self.app.modules.list_public() if self.app.modules else []
            return self._ok(modules=modules)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_module(self, module_id: str) -> dict[str, Any]:
        try:
            if self.app.modules is None:
                raise ModuleError("模块系统未初始化")
            return self._ok(module=self.app.modules.public(str(module_id)))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_module_state(self, module_id: str) -> dict[str, Any]:
        try:
            if self.app.modules is None:
                raise ModuleError("模块系统未初始化")
            return self._ok(state=self.app.modules.state(str(module_id)))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_module_panels(self, module_id: str) -> dict[str, Any]:
        try:
            if self.app.modules is None:
                raise ModuleError("模块系统未初始化")
            return self._ok(panels=self.app.modules.panels(str(module_id)))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def module_start(self, module_id: str) -> dict[str, Any]:
        try:
            if self.app.modules is None:
                raise ModuleError("模块系统未初始化")
            return self._ok(**self.app.modules.start(str(module_id)))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def module_stop(self, module_id: str) -> dict[str, Any]:
        try:
            if self.app.modules is None:
                raise ModuleError("模块系统未初始化")
            return self._ok(**self.app.modules.stop(str(module_id)))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def open_module_console(self, module_id: str) -> dict[str, Any]:
        try:
            return self._ok(**self.app.open_module_console(str(module_id)))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def list_module_consoles(self) -> dict[str, Any]:
        try:
            return self._ok(consoles=self.app.list_module_consoles())
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def close_module_console(self, module_id: str) -> dict[str, Any]:
        try:
            return self._ok(**self.app.close_module_console(str(module_id)))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def module_invoke(
        self, module_id: str, action: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        try:
            if self.app.modules is None:
                raise ModuleError("模块系统未初始化")
            return self._ok(**self.app.modules.invoke(str(module_id), str(action), payload or {}))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- settings ----------------------------------------------------------
    def _capability_section(self) -> dict[str, Any]:
        registry = self.app.registry
        fields: list[dict[str, Any]] = []
        for capability in registry.capabilities():
            providers = registry.providers(capability)
            if not providers:
                continue
            active = next((item for item in providers if item.get("active")), providers[0])
            fields.append(
                {
                    "key": capability,
                    "label": capability,
                    "type": "select",
                    "default": active.get("package_id", ""),
                    "options": [
                        {
                            "value": item.get("package_id", ""),
                            "label": f"{item.get('title') or item.get('package_id')} "
                            f"({item.get('package_id')})",
                        }
                        for item in providers
                    ],
                    "help": "同一能力有多个提供者时，选择当前使用的一个。",
                }
            )
        if not fields:
            fields.append(
                {
                    "key": "_info",
                    "label": "尚未加载能力提供者",
                    "type": "info",
                    "default": "",
                }
            )
        return {
            "id": "capabilities",
            "title": "能力绑定",
            "description": "选择同一能力使用哪个插件提供者。",
            "group": "capability",
            "order": 100,
            "fields": fields,
        }

    def get_settings_schema(self) -> dict[str, Any]:
        try:
            sections = self.app.settings.schema()
            sections.append(self._capability_section())
            sections.sort(key=lambda item: (int(item.get("order", 500)), str(item.get("id"))))
            return self._ok(sections=sections)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_settings_values(self) -> dict[str, Any]:
        try:
            values = self.app.settings.public_values()
            values["capabilities"] = self.app.settings.capability_bindings()
            return self._ok(values=values)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def save_settings(self, section_id: str, values: dict[str, Any]) -> dict[str, Any]:
        try:
            if not isinstance(values, dict):
                raise SettingsError("设置值必须是对象")
            if section_id == "capabilities":
                saved = self.app.settings.save_section("capabilities", values)
                for capability in self.app.registry.capabilities():
                    if capability not in values:
                        continue
                    self.app.registry.set_binding(capability, values.get(capability) or None)
                return self._ok(saved=saved)
            saved = self.app.settings.save_section(str(section_id), values)
            section = self.app.settings.section(str(section_id)) or {}
            package_id = section.get("package_id")
            if package_id and self.app.modules is not None:
                self.app.modules.notify_settings_changed(str(package_id))
            needs_restart = section_id == "bridge"
            return self._ok(saved=saved, needs_restart=needs_restart)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def reset_settings(self, section_id: str) -> dict[str, Any]:
        try:
            if section_id == "capabilities":
                self.app.settings.save_section("capabilities", {})
                return self._ok(saved={})
            return self._ok(saved=self.app.settings.reset_section(str(section_id)))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def test_llm(self) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            llm = self.app.registry.require("llm.chat", consumer="settings")
            result = llm.chat(
                [
                    {"role": "system", "content": "只回复两个字母：OK"},
                    {"role": "user", "content": "ping"},
                ],
                temperature=0,
                max_tokens=8,
                timeout=30,
            )
            message = result.message or {}
            content = message.get("content") or ""
            return self._ok(
                content=str(content)[:200],
                model=self.app.settings.core_get("llm", "model"),
                latency_ms=round((time.perf_counter() - started) * 1000),
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- events / diagnostics ---------------------------------------------
    def get_ai_calls(self, limit: int = 200) -> dict[str, Any]:
        try:
            calls = self.app.ai_calls.list(int(limit or 200))
            return self._ok(
                calls=calls,
                stats=self.app.ai_calls.stats(limit=max(500, int(limit or 200))),
                folder=str(self.app.ai_calls.root),
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def open_ai_calls(self) -> dict[str, Any]:
        try:
            folder = self.app.ai_calls.root
            folder.mkdir(parents=True, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(str(folder))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(folder)])
            else:
                subprocess.Popen(["xdg-open", str(folder)])
            return self._ok(folder=str(folder))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_events(self, after_seq: int = 0, limit: int = 200) -> dict[str, Any]:
        try:
            data = self.app.events.since(int(after_seq or 0), limit=int(limit or 200))
            return self._ok(**data)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def clear_events(self) -> dict[str, Any]:
        self.app.events.clear()
        return self._ok()

    def get_storage_usage(self) -> dict[str, Any]:
        try:
            from .storage_cleanup import inspect_storage

            return self._ok(**inspect_storage(self.app.paths))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def clean_storage(self, categories: list[str] | None = None) -> dict[str, Any]:
        try:
            from .storage_cleanup import clean_storage as do_clean

            selected = list(categories or [])
            result = do_clean(self.app.paths, selected)
            if "logs" in result.get("cleaned", []):
                self.app.events.clear()
            if "config" in result.get("cleaned", []):
                self.app.settings.reload()
            return self._ok(**result)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_bridge_status(self) -> dict[str, Any]:
        return self._ok(bridge=self.app.bridge_status())

    def refresh_android_devices(self) -> dict[str, Any]:
        try:
            devices = self.app.adb.list_devices()
            return self._ok(devices=devices, adb=self.app.adb.adb_path)
        except Exception as exc:  # noqa: BLE001
            return self._ok(devices=[], error=str(exc), adb="")

    def get_guide_data(self) -> dict[str, Any]:
        app = self.app
        browsers = [
            {"name": browser.name, "path": browser.executable}
            for browser in find_browsers(extra_dirs=[app.chromium.target])
        ]
        installed = app.chromium.installed()
        return self._ok(
            extension_dir=str(app.paths.extension_dir),
            chromium_dir=str(app.paths.extension_dir / "chromium"),
            firefox_dir=str(app.paths.extension_dir / "firefox"),
            data_dir=str(app.paths.data_dir),
            config_dir=str(app.paths.config_dir),
            log_file=str(app.paths.log_file),
            server_url=app.http_base_url,
            browsers=browsers,
            chromium_path=str(installed) if installed else "",
            chromium_download=app.chromium.status(),
            platform=sys.platform,
        )

    # -- OS helpers --------------------------------------------------------
    def open_path(self, path: str) -> dict[str, Any]:
        try:
            target = Path(str(path)).expanduser().resolve()
            if not target.exists():
                raise FileNotFoundError(f"路径不存在：{target}")
            if sys.platform == "win32":
                os.startfile(str(target))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(target)])
            else:
                subprocess.Popen(["xdg-open", str(target)])
            return self._ok(path=str(target))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def open_external(self, url: str) -> dict[str, Any]:
        try:
            value = str(url or "").strip()
            if not value.startswith(("http://", "https://")):
                raise ValueError("只允许打开 http(s) 链接")
            webbrowser.open(value)
            return self._ok(url=value)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def _choose(
        self,
        dialog: Any,
        *,
        file_types: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        import webview

        if not webview.windows:
            raise RuntimeError("窗口尚未就绪")
        options: dict[str, Any] = {}
        if file_types:
            options["file_types"] = file_types
        result = webview.windows[0].create_file_dialog(dialog, **options)
        if not result:
            return self._ok(cancelled=True)
        path = result[0] if isinstance(result, (list, tuple)) else result
        return self._ok(path=str(path))

    def choose_directory(self) -> dict[str, Any]:
        try:
            import webview

            return self._choose(webview.FOLDER_DIALOG)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def choose_file(self) -> dict[str, Any]:
        try:
            import webview

            return self._choose(webview.OPEN_DIALOG)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)
