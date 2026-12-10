# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Package, module, and settings endpoints for UiApi."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .packages import validate_archive
from .sdk import ModuleError, SettingsError


class PackagesApiMixin:
    """Mixin providing package, module, and settings methods."""

    # -- packages ----------------------------------------------------------
    def list_packages(self) -> dict[str, Any]:
        try:
            return self._ok(packages=self.app.packages.list_packages())
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def set_package_enabled(self, package_id: str, enabled: bool) -> dict[str, Any]:
        try:
            if not enabled and self.app.modules is not None:
                # Stop the module before disabling it: otherwise the page agent
                # keeps working until the (required) restart.
                try:
                    self.app.modules.stop(str(package_id))
                except Exception:  # noqa: BLE001 - unknown/non-module packages
                    pass
            return self._ok(**self.app.packages.set_enabled(str(package_id), bool(enabled)))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def install_package_dialog(self) -> dict[str, Any]:
        try:
            import webview

            return self._choose(
                webview.OPEN_DIALOG,
                file_types=("llmFWL 包 (*.focpkg;*.zip)", "所有文件 (*.*)"),
            )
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
            "description": "一般来说是不需要去修改这边的参数的，改炸了？点击右边的恢复默认。",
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
