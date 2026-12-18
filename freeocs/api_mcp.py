# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""MCP integration endpoints for UiApi."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

from .mcp_server import generate_token
from .paths import app_root


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _resolve_runtime_target(app: Any) -> dict[str, Any]:
    """Resolve install dir (frozen) or source root (source run) and stdio launcher."""
    frozen = _is_frozen()
    executable = str(Path(sys.executable).resolve()) if sys.executable else "python"
    if frozen:
        work_dir = str(app_root())
        work_dir_label = "安装目录"
    else:
        repo = getattr(getattr(app, "paths", None), "repo", None)
        work_dir = str(Path(repo).resolve()) if repo is not None else str(app_root())
        work_dir_label = "源代码目录"
    return {
        "frozen": frozen,
        "run_mode": "installed" if frozen else "source",
        "work_dir": work_dir,
        "work_dir_label": work_dir_label,
        "executable": executable,
    }


def _quote_cmd(value: str) -> str:
    return f'"{value}"' if " " in value else value


def _build_integration(
    endpoint: str,
    *,
    token: str,
    frozen: bool,
    executable: str,
    work_dir: str,
    work_dir_label: str,
) -> dict[str, Any]:
    """Generate one universal agent prompt plus HTTP / stdio config snippets."""
    auth_note = (
        f"，鉴权请求头为 Authorization: Bearer {token}"
        if token
        else "，无需鉴权"
    )
    auth_header_json = {"Authorization": f"Bearer {token}"} if token else None

    if frozen:
        stdio_args = ["--mcp-stdio", "--mcp-url", endpoint]
        if token:
            stdio_args.extend(["--mcp-token", token])
    else:
        stdio_args = ["-m", "freeocs.mcp_stdio", "--url", endpoint]
        if token:
            stdio_args.extend(["--token", token])

    stdio_cmd_preview = " ".join([_quote_cmd(executable), *(_quote_cmd(a) for a in stdio_args)])

    prompt = (
        f"请为我接入本地 MCP 服务 llmfwl（Streamable HTTP 地址：{endpoint}{auth_note}；"
        f"若当前工具仅支持 stdio，可用命令 {stdio_cmd_preview}，{work_dir_label}：{work_dir}），"
        "接入后调用 get_app_status 确认连接并汇报软件状态。"
    )

    http_entry: dict[str, Any] = {"url": endpoint}
    if auth_header_json:
        http_entry["headers"] = auth_header_json

    stdio_entry: dict[str, Any] = {
        "command": executable,
        "args": stdio_args,
        "cwd": work_dir,
    }

    snippets = {
        "http": {
            "label": "Streamable HTTP 通用配置（JSON）",
            "format": "json",
            "code": json.dumps(
                {"mcpServers": {"llmfwl": http_entry}}, ensure_ascii=False, indent=2
            ),
            "note": "适用于支持 Streamable HTTP 的各类 AI Agent 工具；直接把上方一句话发给 AI 通常会自动完成对应格式配置。",
        },
        "stdio": {
            "label": f"stdio 兼容桥接配置（{work_dir_label}）",
            "format": "json",
            "code": json.dumps(
                {"mcpServers": {"llmfwl": stdio_entry}}, ensure_ascii=False, indent=2
            ),
            "command": stdio_cmd_preview,
            "note": (
                "当前为安装版模式，直接调用已安装可执行文件的 --mcp-stdio 桥接参数，无需本机额外安装 Python。"
                if frozen
                else "当前为源代码运行模式，通过源码目录与当前 Python 解释器启动零依赖 stdio 桥接。"
            ),
        },
    }

    return {
        "prompt": prompt,
        "snippets": snippets,
        "stdio_command": stdio_cmd_preview,
    }


class McpApiMixin:
    """Mixin providing MCP status, settings, universal one-sentence prompt, and self-test."""

    def get_mcp_state(self) -> dict[str, Any]:
        try:
            app = self.app
            mcp = getattr(app, "mcp", None)
            if mcp is None:
                raise RuntimeError("MCP 服务尚未初始化")
            snapshot = mcp.status_snapshot()
            endpoint = f"{app.http_base_url}/mcp"
            token = snapshot["auth_token"] if snapshot["require_auth"] else ""
            runtime = _resolve_runtime_target(app)
            generated = _build_integration(
                endpoint,
                token=token,
                frozen=runtime["frozen"],
                executable=runtime["executable"],
                work_dir=runtime["work_dir"],
                work_dir_label=runtime["work_dir_label"],
            )
            return self._ok(
                endpoint=endpoint,
                base_url=app.http_base_url,
                **runtime,
                **snapshot,
                **generated,
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def update_mcp_settings(self, patch: Any = None) -> dict[str, Any]:
        try:
            values = patch
            if isinstance(values, str):
                values = json.loads(values)
            if not isinstance(values, dict):
                raise ValueError("MCP 设置必须是 JSON 对象")

            allowed = {"enabled", "require_auth", "allow_module_control", "allow_browser_control"}
            update: dict[str, Any] = {}
            for key in allowed:
                if key in values:
                    update[key] = bool(values[key])

            if update.get("require_auth"):
                existing = str(self.app.settings.core_get("mcp", "auth_token", "") or "").strip()
                if not existing:
                    update["auth_token"] = generate_token()

            if update:
                self.app.settings.save_section("mcp", update)
            return self.get_mcp_state()
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def rotate_mcp_token(self) -> dict[str, Any]:
        try:
            token = generate_token()
            self.app.settings.save_section("mcp", {"auth_token": token, "require_auth": True})
            return self.get_mcp_state()
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def clear_mcp_history(self) -> dict[str, Any]:
        try:
            mcp = getattr(self.app, "mcp", None)
            if mcp is not None:
                mcp.clear_history()
            return self.get_mcp_state()
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def test_mcp_server(self) -> dict[str, Any]:
        """Run an in-process MCP JSON-RPC handshake + tools/list + get_app_status check."""
        try:
            mcp = getattr(self.app, "mcp", None)
            if mcp is None:
                raise RuntimeError("MCP 服务尚未初始化")
            cfg = mcp.config()
            headers: dict[str, str] = {}
            if cfg["require_auth"] and cfg["auth_token"]:
                headers["Authorization"] = f"Bearer {cfg['auth_token']}"

            started = time.perf_counter()
            status1, init_resp, resp_hdrs = mcp.handle_http_post(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "llmfwl-self-test", "version": "1.0"},
                    },
                },
                headers=headers,
            )
            if status1 != 200 or not isinstance(init_resp, dict) or "error" in init_resp:
                err = (
                    (init_resp or {}).get("error", {}).get("message")
                    if isinstance(init_resp, dict)
                    else f"HTTP {status1}"
                )
                raise RuntimeError(f"MCP initialize 失败：{err}")

            sid = resp_hdrs.get("Mcp-Session-Id", "")
            if sid:
                headers["Mcp-Session-Id"] = sid

            status2, list_resp, _ = mcp.handle_http_post(
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                headers=headers,
            )
            if status2 != 200 or not isinstance(list_resp, dict) or "error" in list_resp:
                raise RuntimeError(f"MCP tools/list 失败（HTTP {status2}）")

            status3, call_resp, _ = mcp.handle_http_post(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "get_app_status", "arguments": {}},
                },
                headers=headers,
            )
            if status3 != 200 or not isinstance(call_resp, dict) or "error" in call_resp:
                raise RuntimeError(f"MCP tools/call 失败（HTTP {status3}）")

            if sid:
                mcp.close_session(sid)

            tools = ((list_resp.get("result") or {}).get("tools")) or []
            init_result = init_resp.get("result") or {}
            latency_ms = round((time.perf_counter() - started) * 1000)
            return self._ok(
                latency_ms=latency_ms,
                protocol_version=init_result.get("protocolVersion", ""),
                server_info=init_result.get("serverInfo", {}),
                tool_count=len(tools),
                endpoint=f"{self.app.http_base_url}/mcp",
                message=f"MCP 握手与工具调用正常（协议 {init_result.get('protocolVersion', '')}，{len(tools)} 个可用工具，耗时 {latency_ms} ms）",
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)
