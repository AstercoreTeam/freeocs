# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Tests for the built-in MCP server, UiApi MCP mixin, and stdio bridge."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from freeocs.api import UiApi
from freeocs.capabilities import CapabilityRegistry
from freeocs.config import SettingsStore
from freeocs.events import EventBus
from freeocs.mcp_server import McpServer, generate_token, is_allowed_origin
from freeocs.mcp_stdio import forward_message


class _DummyModule:
    def __init__(self) -> None:
        self.running = False
        self.last_action: tuple[str, dict[str, Any]] | None = None

    def public(self, module_id: str) -> dict[str, Any]:
        return {
            "id": module_id,
            "name": "测试模块",
            "available": True,
            "actions": [{"id": "read", "label": "读取"}],
            "state": self.state(module_id),
        }

    def list_public(self) -> list[dict[str, Any]]:
        return [self.public("chaoxing")]

    def state(self, _module_id: str) -> dict[str, Any]:
        return {"running": self.running, "state": "running" if self.running else "idle", "message": "ok"}

    def start(self, module_id: str) -> dict[str, Any]:
        self.running = True
        return {"ok": True, "state": self.state(module_id)}

    def stop(self, module_id: str) -> dict[str, Any]:
        self.running = False
        return {"ok": True, "state": self.state(module_id)}

    def invoke(self, _module_id: str, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.last_action = (action, payload)
        return {"ok": True, "action": action, "payload": payload}


class _DummyPackages:
    def __init__(self) -> None:
        self.enabled: dict[str, bool] = {"chaoxing": True, "llm_openai": True}

    def list_packages(self) -> list[dict[str, Any]]:
        return [
            {"id": "chaoxing", "name": "学习通", "type": "module", "enabled": self.enabled["chaoxing"]},
            {"id": "llm_openai", "name": "OpenAI", "type": "plugin", "enabled": self.enabled["llm_openai"]},
        ]

    def set_enabled(self, package_id: str, enabled: bool) -> dict[str, Any]:
        self.enabled[package_id] = enabled
        return {"id": package_id, "enabled": enabled, "needs_restart": True}


class _DummyBridge:
    connected = True

    def __init__(self) -> None:
        self.target: str = ""
        self.navigated: str = ""
        self.activated: str = ""

    def list_tabs(self, timeout: float = 10) -> list[dict[str, Any]]:
        return [{"id": "101", "url": "https://mooc1.chaoxing.com/course", "title": "课程", "active": True}]

    def page_info(self, timeout: float = 12) -> dict[str, Any]:
        return {"url": "https://mooc1.chaoxing.com/course", "title": "课程"}

    def set_target(self, tab_id: str, timeout: float = 10) -> dict[str, Any]:
        self.target = tab_id
        return {"tab_id": tab_id}

    def activate(self, pattern: str, timeout: float = 15) -> dict[str, Any]:
        self.activated = pattern
        return {"pattern": pattern}

    def navigate(self, url: str, timeout: float = 15) -> dict[str, Any]:
        self.navigated = url
        return {"url": url}


def _make_fake_app(tmp_path: Path) -> Any:
    settings = SettingsStore(tmp_path / "settings.json")
    events = EventBus()
    events.emit("chaoxing", "log", "info", "测试日志信息")
    events.emit("chaoxing", "log", "error", "测试错误日志")
    modules = _DummyModule()
    packages = _DummyPackages()
    bridge = _DummyBridge()
    registry = CapabilityRegistry()
    ai_calls = SimpleNamespace(
        list=lambda limit=30: [{"model": "deepseek-chat", "ok": True}],
        stats=lambda limit=500: {"total": 1, "errors": 0},
    )
    usage = SimpleNamespace(summary=lambda: {"total_tokens": 1234, "month_cost": 0.01})
    app = SimpleNamespace(
        settings=settings,
        events=events,
        modules=modules,
        packages=packages,
        web=bridge,
        registry=registry,
        ai_calls=ai_calls,
        usage=usage,
        http_base_url="http://127.0.0.1:8765",
        paths=SimpleNamespace(
            repo=tmp_path,
            data_dir=tmp_path / "data",
            extension_dir=tmp_path / "data" / "extension",
        ),
        chromium=SimpleNamespace(target=tmp_path / "chromium"),
        app_info=lambda: {"name": "llmFWL", "version": "1.0.3", "http_base_url": "http://127.0.0.1:8765"},
        bridge_status=lambda: {"connected": True, "server": "http://127.0.0.1:8765"},
    )
    app.mcp = McpServer(app)
    return app


def test_mcp_origin_allowlist() -> None:
    assert is_allowed_origin("") is True
    assert is_allowed_origin("null") is True
    assert is_allowed_origin("http://127.0.0.1:8765") is True
    assert is_allowed_origin("http://localhost:3000") is True
    assert is_allowed_origin("https://evil.example.com") is False
    assert is_allowed_origin("http://127.0.0.1.evil.com") is False


def test_mcp_initialize_list_and_diagnostics(tmp_path: Path) -> None:
    app = _make_fake_app(tmp_path)
    mcp: McpServer = app.mcp

    status, body, hdrs = mcp.handle_http_post(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "clientInfo": {"name": "claude-code", "version": "1.2.3"},
            },
        }
    )
    assert status == 200
    assert body["result"]["protocolVersion"] == "2025-03-26"
    assert body["result"]["serverInfo"]["name"] == "llmfwl"
    sid = hdrs.get("Mcp-Session-Id", "")
    assert sid

    # Notification returns 202 with empty body
    status, body, _ = mcp.handle_http_post(
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers={"Mcp-Session-Id": sid},
    )
    assert status == 202
    assert body is None

    # List tools
    status, body, _ = mcp.handle_http_post(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        headers={"Mcp-Session-Id": sid},
    )
    assert status == 200
    tool_names = {t["name"] for t in body["result"]["tools"]}
    assert {
        "get_app_status",
        "list_modules",
        "get_logs",
        "start_module",
        "stop_module",
        "list_browser_tabs",
        "navigate_browser_tab",
    }.issubset(tool_names)

    # Call get_logs with filter
    status, body, _ = mcp.handle_http_post(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "get_logs", "arguments": {"module_id": "chaoxing", "level": "error"}},
        },
        headers={"Mcp-Session-Id": sid},
    )
    assert status == 200
    assert body["result"]["isError"] is False
    parsed = json.loads(body["result"]["content"][0]["text"])
    assert parsed["count"] == 1
    assert parsed["events"][0]["message"] == "测试错误日志"


def test_mcp_module_and_browser_controls_and_permissions(tmp_path: Path) -> None:
    app = _make_fake_app(tmp_path)
    mcp: McpServer = app.mcp

    # Start module
    status, body, _ = mcp.handle_http_post(
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "start_module", "arguments": {"module_id": "chaoxing"}},
        }
    )
    assert status == 200
    assert body["result"]["isError"] is False
    assert app.modules.running is True

    # Invoke module action
    status, body, _ = mcp.handle_http_post(
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {
                "name": "invoke_module_action",
                "arguments": {"module_id": "chaoxing", "action": "read", "payload": {"x": 1}},
            },
        }
    )
    assert status == 200
    assert app.modules.last_action == ("read", {"x": 1})

    # Browser navigate
    status, body, _ = mcp.handle_http_post(
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {
                "name": "navigate_browser_tab",
                "arguments": {"tab_id": "101", "url": "https://mooc1.chaoxing.com/work"},
            },
        }
    )
    assert status == 200
    assert body["result"]["isError"] is False
    assert app.web.target == "101"
    assert app.web.navigated == "https://mooc1.chaoxing.com/work"

    # Disable module control -> start_module should be rejected and hidden from tools/list
    app.settings.save_section("mcp", {"allow_module_control": False})
    status, body, _ = mcp.handle_http_post(
        {
            "jsonrpc": "2.0",
            "id": 13,
            "method": "tools/call",
            "params": {"name": "start_module", "arguments": {"module_id": "chaoxing"}},
        }
    )
    assert status == 200
    assert body["result"]["isError"] is True
    assert "权限组" in body["result"]["content"][0]["text"]


def test_mcp_auth_origin_and_disable_guards(tmp_path: Path) -> None:
    app = _make_fake_app(tmp_path)
    mcp: McpServer = app.mcp

    # External origin rejected even without auth
    status, _body, _ = mcp.handle_http_post(
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        headers={"Origin": "https://attacker.example"},
    )
    assert status == 403

    # Optional Bearer token auth
    token = generate_token()
    app.settings.save_section("mcp", {"require_auth": True, "auth_token": token})
    status, _body, _ = mcp.handle_http_post({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    assert status == 401
    status, body, _ = mcp.handle_http_post(
        {"jsonrpc": "2.0", "id": 3, "method": "ping"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert status == 200
    assert body["result"] == {}

    # Master switch disabled -> 503
    app.settings.save_section("mcp", {"enabled": False})
    status, _body, _ = mcp.handle_http_post(
        {"jsonrpc": "2.0", "id": 4, "method": "ping"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert status == 503


def test_mcp_ui_api_one_sentence_prompt_source_and_installed(
    tmp_path: Path, monkeypatch
) -> None:
    import sys

    app = _make_fake_app(tmp_path)
    api = UiApi(app)

    # 1) Source run mode -> uses source directory + python -m freeocs.mcp_stdio
    state = api.get_mcp_state()
    assert state["ok"] is True
    assert state["enabled"] is True
    assert state["require_auth"] is False
    assert state["frozen"] is False
    assert state["work_dir_label"] == "源代码目录"
    assert state["work_dir"] == str(tmp_path.resolve())
    assert state["endpoint"] == "http://127.0.0.1:8765/mcp"
    assert "http://127.0.0.1:8765/mcp" in state["prompt"]
    assert "无需鉴权" in state["prompt"]
    assert f"源代码目录：{tmp_path.resolve()}" in state["prompt"]
    assert "-m freeocs.mcp_stdio" in state["prompt"]
    assert "http" in state["snippets"]
    assert "stdio" in state["snippets"]
    stdio_cfg = json.loads(state["snippets"]["stdio"]["code"])["mcpServers"]["llmfwl"]
    assert stdio_cfg["cwd"] == str(tmp_path.resolve())
    assert "-m" in stdio_cfg["args"] and "freeocs.mcp_stdio" in stdio_cfg["args"]

    # Self-test succeeds end-to-end
    tested = api.test_mcp_server()
    assert tested["ok"] is True
    assert tested["tool_count"] >= 15

    # Enabling auth auto-generates a token and updates the universal prompt
    updated = api.update_mcp_settings({"require_auth": True})
    assert updated["ok"] is True
    assert updated["require_auth"] is True
    assert updated["auth_token"].startswith("mcp_")
    assert updated["auth_token"] in updated["prompt"]

    # 2) Installed (frozen) mode -> uses install directory + llmFWL.exe --mcp-stdio
    install_dir = tmp_path / "Program Files" / "llmFWL"
    install_dir.mkdir(parents=True)
    fake_exe = install_dir / "llmFWL.exe"
    fake_exe.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))

    installed_state = api.get_mcp_state()
    assert installed_state["ok"] is True
    assert installed_state["frozen"] is True
    assert installed_state["work_dir_label"] == "安装目录"
    assert installed_state["work_dir"] == str(install_dir.resolve())
    assert f"安装目录：{install_dir.resolve()}" in installed_state["prompt"]
    assert "--mcp-stdio" in installed_state["prompt"]
    assert "--mcp-token" in installed_state["prompt"]
    installed_stdio = json.loads(installed_state["snippets"]["stdio"]["code"])["mcpServers"]["llmfwl"]
    assert installed_stdio["command"] == str(fake_exe.resolve())
    assert installed_stdio["cwd"] == str(install_dir.resolve())
    assert installed_stdio["args"][0] == "--mcp-stdio"


def test_main_mcp_stdio_flag_dispatches(monkeypatch) -> None:
    import main as entry

    captured: list[list[str]] = []

    def fake_stdio_main(argv: list[str] | None = None) -> int:
        captured.append(list(argv or []))
        return 0

    monkeypatch.setattr("freeocs.mcp_stdio.main", fake_stdio_main)
    rc = entry.main(["--mcp-stdio", "--mcp-url", "http://127.0.0.1:9999/mcp", "--mcp-token", "tok"])
    assert rc == 0
    assert captured == [["--url", "http://127.0.0.1:9999/mcp", "--token", "tok"]]


def test_mcp_stdio_bridge_parses_invalid_json() -> None:
    resp, sid = forward_message("http://127.0.0.1:8765/mcp", "{bad-json")
    assert sid == ""
    assert resp["error"]["code"] == -32700
