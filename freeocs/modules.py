# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Module host: lifecycle, status, actions, panels and page-agent RPC."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .events import EventBus
from .packages import Package, PackageManager
from .sdk import Module, ModuleError, ProviderError

logger = logging.getLogger("freeocs.modules")


@dataclass(slots=True)
class RegisteredModule:
    package: Package
    module: Module
    available: bool = True
    missing: list[str] | None = None
    # Every page that starts its own run gets its own module instance so that
    # several pages can run their automation at the same time.
    sessions: dict[str, Module] = field(default_factory=dict)
    # tab_id -> session key ("" means the primary instance).
    tab_owner: dict[str, str] = field(default_factory=dict)

    @property
    def id(self) -> str:
        return self.package.manifest.id


class ModuleHost:
    def __init__(
        self,
        packages: PackageManager,
        events: EventBus,
        asset_url: Callable[[str, str], str],
    ) -> None:
        self.packages = packages
        self.events = events
        self.asset_url = asset_url
        self._lock = threading.RLock()
        self._modules: dict[str, RegisteredModule] = {}

    # -- construction ------------------------------------------------------
    def load(self) -> None:
        with self._lock:
            self._modules.clear()
            for package in self.packages.modules():
                module = package.module
                if module is None:
                    continue
                module.id = package.manifest.id if not module.id else module.id
                module.name = package.manifest.name if not module.name else module.name
                available = package.status == "ready"
                self._modules[package.manifest.id] = RegisteredModule(
                    package=package,
                    module=module,
                    available=available,
                    missing=list(package.missing),
                )

    def get(self, module_id: str) -> RegisteredModule | None:
        return self._modules.get(module_id)

    def modules(self) -> list[RegisteredModule]:
        return list(self._modules.values())

    # -- info --------------------------------------------------------------
    def public(self, module_id: str) -> dict[str, Any]:
        entry = self._require(module_id)
        package = entry.package
        module = entry.module
        manifest = package.manifest
        panels = self.panels(module_id)
        actions: list[dict[str, Any]] = []
        try:
            actions = list(module.actions() or [])
        except Exception as exc:  # noqa: BLE001
            logger.warning("模块 %s actions() 失败: %s", module_id, exc)
        return {
            "id": module_id,
            "name": manifest.name,
            "version": manifest.version,
            "description": manifest.description,
            "platform": manifest.platform,
            "icon": manifest.icon,
            "enabled": package.enabled,
            "available": entry.available,
            "missing": entry.missing or [],
            "status": package.status,
            "load_error": package.load_error,
            "requires": manifest.requires,
            "optional_requires": manifest.optional_requires,
            "provides": manifest.provides,
            "web": manifest.web,
            "page_agents": manifest.page_agents,
            "actions": actions,
            "panels": panels,
            "state": self.state(module_id),
        }

    def list_public(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for entry in self.modules():
            try:
                result.append(self.public(entry.id))
            except Exception:
                continue
        return result

    def panels(self, module_id: str) -> list[dict[str, Any]]:
        entry = self._require(module_id)
        package = entry.package
        manifest = package.manifest
        try:
            custom = entry.module.panels() or []
        except Exception:
            custom = []
        panels = custom or manifest.panels
        result: list[dict[str, Any]] = []
        for panel in panels:
            panel_id = str(panel.get("id", ""))
            entry_path = str(panel.get("entry", "")).removeprefix("web/")
            if not panel_id or not entry_path:
                continue
            styles = panel.get("styles") or []
            result.append(
                {
                    "id": panel_id,
                    "title": str(panel.get("title", panel_id)),
                    "order": int(panel.get("order", 100) or 100),
                    "js_url": self.asset_url(package.manifest.id, entry_path),
                    "css_urls": [
                        self.asset_url(package.manifest.id, str(item).removeprefix("web/"))
                        for item in styles
                    ],
                }
            )
        result.sort(key=lambda item: item["order"])
        return result

    # -- lifecycle ---------------------------------------------------------
    def start(self, module_id: str) -> dict[str, Any]:
        entry = self._require(module_id)
        if not entry.available:
            raise ModuleError(
                "模块不可用，缺少能力：" + (", ".join(entry.missing) or "未知")
            )
        # 应用主界面的“开始”和页面面板的“开始”是同一件事：让目标标签页跑起来、
        # 别的标签页停下，否则主界面点了开始，用户所在的标签页还在跑旧流程。
        self._halt_other_instances(entry, entry.module)
        try:
            entry.module.start()
        except Exception as exc:  # noqa: BLE001 - module boundary
            logger.exception("模块启动失败 %s", module_id)
            self.events.emit(module_id, "log", "error", f"启动失败：{exc}")
            raise ModuleError(f"启动失败：{exc}") from exc
        self.events.emit(module_id, "log", "info", "已请求启动")
        return {"ok": True, "state": self.state(module_id)}

    def stop(self, module_id: str) -> dict[str, Any]:
        entry = self._require(module_id)
        targets = [entry.module, *entry.sessions.values()]
        try:
            for module in targets:
                module.stop()
        except Exception as exc:  # noqa: BLE001
            logger.exception("模块停止失败 %s", module_id)
            raise ModuleError(f"停止失败：{exc}") from exc
        with self._lock:
            entry.sessions.clear()
            entry.tab_owner.clear()
        self.events.emit(module_id, "log", "info", "已请求停止")
        return {"ok": True, "state": self.state(module_id)}

    def invoke(
        self, module_id: str, action: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        entry = self._require(module_id)
        if action == "start":
            return self.start(module_id)
        if action == "stop":
            return self.stop(module_id)
        try:
            result = entry.module.invoke(action, payload or {})
        except Exception as exc:  # noqa: BLE001
            logger.exception("模块动作失败 %s/%s", module_id, action)
            raise ModuleError(f"动作失败：{exc}") from exc
        return result if isinstance(result, dict) else {"ok": True, "data": result}

    def state(self, module_id: str) -> dict[str, Any]:
        entry = self._require(module_id)
        module = self._display_session(entry)
        try:
            state = module.status() or {}
        except Exception as exc:  # noqa: BLE001
            state = {"running": False, "state": "error", "message": f"状态读取失败：{exc}"}
        state.setdefault("running", False)
        state.setdefault("state", "idle")
        state.setdefault("message", "")
        state.setdefault("progress", {"current": 0, "total": 0, "label": ""})
        state.setdefault("stats", {})
        state.setdefault("extra", {})
        state.setdefault("updated_at", "")
        state["available"] = entry.available
        state["missing"] = entry.missing or []
        state["sessions"] = [
            {
                "tab_id": tab_id,
                "running": bool(getattr(item, "_running", False)),
                "state": str(getattr(item, "_state", "idle")),
                "message": str(getattr(item, "_message", "")),
            }
            for tab_id, item in entry.sessions.items()
        ]
        return state

    def handle_agent_request(self, module_id: str, method: str, payload: dict[str, Any]) -> Any:
        entry = self._require(module_id)
        payload = payload or {}
        if not entry.available:
            raise ModuleError(
                "模块不可用，缺少能力：" + (", ".join(entry.missing) or "未知")
            )
        module = self._resolve_session(entry, method, payload)
        try:
            result = module.handle_agent_request(method, payload)
        except ProviderError as exc:
            if exc.status == 404:
                self._pause_on_model_404(entry, module, exc)
            raise
        target = str(getattr(module, "_target_tab_id", "") or "").strip()
        if target:
            with self._lock:
                self._bind_tab(entry, target, module)
        return result

    def _pause_on_model_404(
        self, entry: RegisteredModule, module: Module, exc: ProviderError
    ) -> None:
        """Stop the active answering session and surface the 404 API-key check."""
        message = str(exc) or "模型调用返回 HTTP 404，已暂停答题"
        try:
            module.stop()
        except Exception:  # noqa: BLE001 - best-effort pause
            logger.exception("模型 404 后暂停模块失败 %s", entry.id)

        def _apply_error_state(target: Module) -> None:
            lock = getattr(target, "_lock", None)

            def _set() -> None:
                if hasattr(target, "_active"):
                    target._active = False
                if hasattr(target, "_running"):
                    target._running = False
                if hasattr(target, "_state"):
                    target._state = "error"
                if hasattr(target, "_message"):
                    target._message = message[:500]
                touch = getattr(target, "_touch", None)
                if callable(touch):
                    touch()

            if lock is not None:
                with lock:
                    _set()
            else:
                _set()

        _apply_error_state(module)
        if module is not entry.module and not getattr(entry.module, "_active", False):
            _apply_error_state(entry.module)
        self.events.emit(entry.id, "log", "error", message)

    def _halt_other_instances(self, entry: RegisteredModule, keep: Module) -> None:
        for item in self._all_instances(entry):
            if item is keep or not getattr(item, "_active", False):
                continue
            try:
                item.stop()
            except Exception:  # noqa: BLE001 - one run must not block another
                logger.exception("停止上一个运行实例失败 %s", entry.module.id)

    # -- per-page sessions -------------------------------------------------
    MAX_TAB_SESSIONS = 8

    @staticmethod
    def _all_instances(entry: RegisteredModule) -> list[Module]:
        return [entry.module, *entry.sessions.values()]

    def _owner_session(self, entry: RegisteredModule, tab_id: str) -> Module | None:
        key = entry.tab_owner.get(tab_id)
        if key is None:
            return None
        if key == "":
            return entry.module
        return entry.sessions.get(key)

    def _bind_tab(self, entry: RegisteredModule, tab_id: str, module: Module) -> None:
        tab_id = str(tab_id or "").strip()
        if not tab_id:
            return
        if module is entry.module:
            entry.tab_owner[tab_id] = ""
            return
        for key, item in entry.sessions.items():
            if item is module:
                entry.tab_owner[tab_id] = key
                return

    def _resolve_session(self, entry: RegisteredModule, method: str, payload: dict[str, Any]) -> Module:
        """Pick the module instance that owns the tab sending this request."""
        tab_id = str(payload.get("__tab_id", "") or "").strip()
        if not tab_id:
            return entry.module
        with self._lock:
            owner = self._owner_session(entry, tab_id)
            if owner is not None:
                return owner
            # The app UI binds its chosen tab to the primary instance.
            if tab_id == str(getattr(entry.module, "_target_tab_id", "") or ""):
                entry.tab_owner[tab_id] = ""
                return entry.module
            # A start from this page always opens its own run.
            if method == "start":
                session = self._new_session(entry, tab_id)
                entry.sessions[tab_id] = session
                entry.tab_owner[tab_id] = tab_id
                self._trim_sessions(entry)
                return session
            # Handoff: a page the run just opened belongs to the same run.
            opener = str(payload.get("__opener_tab_id", "") or "").strip()
            if opener:
                parent = self._owner_session(entry, opener)
                if parent is not None:
                    entry.tab_owner[tab_id] = entry.tab_owner.get(opener, "")
                    return parent
            # Exactly one live run: treat the new tab as its course/content tab.
            active = [item for item in self._all_instances(entry) if getattr(item, "_active", False)]
            if len(active) == 1:
                self._bind_tab(entry, tab_id, active[0])
                return active[0]
            if not active:
                return entry.module
            # Several runs: prefer the one already pointing at this tab, else
            # the most recently updated run.
            for item in active:
                if str(getattr(item, "_target_tab_id", "") or "") == tab_id:
                    self._bind_tab(entry, tab_id, item)
                    return item
            latest = max(active, key=lambda item: str(getattr(item, "_updated_at", "") or ""))
            self._bind_tab(entry, tab_id, latest)
            return latest

    def _new_session(self, entry: RegisteredModule, session_key: str) -> Module:
        base = entry.module
        session = type(base)(base.ctx)
        session.id = base.id
        session.name = base.name
        storage = getattr(session, "_storage_path", None)
        if isinstance(storage, Path):
            # Crash-recovery state must not be shared between running pages.
            session._storage_path = storage.with_name(f"agent-state-{session_key}.json")
        return session

    def _trim_sessions(self, entry: RegisteredModule) -> None:
        overflow = len(entry.sessions) - self.MAX_TAB_SESSIONS
        if overflow <= 0:
            return
        for key in list(entry.sessions):
            if overflow <= 0:
                break
            module = entry.sessions[key]
            if getattr(module, "_active", False):
                continue
            try:
                module.stop()
            except Exception:
                pass
            entry.sessions.pop(key, None)
            for tab_id, owner in list(entry.tab_owner.items()):
                if owner == key:
                    entry.tab_owner.pop(tab_id, None)
            overflow -= 1

    @staticmethod
    def _display_session(entry: RegisteredModule) -> Module:
        """Pick the session the app UI should show (latest active one)."""
        best = entry.module
        best_at = str(getattr(best, "_updated_at", "") or "")
        for module in entry.sessions.values():
            if not getattr(module, "_active", False):
                continue
            updated = str(getattr(module, "_updated_at", "") or "")
            if updated >= best_at:
                best, best_at = module, updated
        return best

    # -- settings ----------------------------------------------------------
    def notify_settings_changed(self, package_id: str) -> None:
        entry = self._modules.get(package_id)
        if entry is None:
            return
        try:
            values = self.packages.settings.package_values(package_id)
            entry.module.on_settings_changed(values)
            for session in entry.sessions.values():
                session.on_settings_changed(values)
        except Exception:
            logger.exception("模块设置回调失败 %s", package_id)

    # -- housekeeping ------------------------------------------------------
    def close(self) -> None:
        for entry in list(self._modules.values()):
            for module in [entry.module, *entry.sessions.values()]:
                try:
                    module.stop()
                except Exception:
                    pass

    def _require(self, module_id: str) -> RegisteredModule:
        entry = self._modules.get(module_id)
        if entry is None:
            raise ModuleError(f"未知模块：{module_id}")
        return entry
