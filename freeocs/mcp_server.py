# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Built-in Model Context Protocol (MCP) server for llmFWL.

Exposes a zero-dependency Streamable HTTP MCP endpoint (``POST /mcp``) on the
loopback ``LocalServer`` so external AI agents (Antigravity, Claude Code,
OpenAI Codex, DeepSeek Harness, etc.) can inspect diagnostics, control course
modules/plugins, and operate the connected browser bridge.
"""

from __future__ import annotations

import hmac
import json
import logging
import secrets
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from . import APP_NAME, __version__
from .browser_launcher import find_site_tab, site_domain, supported_websites
from .browser_launcher import launch_supported_website as launch_website

logger = logging.getLogger("freeocs.mcp")

SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2025-03-26"

SERVER_INSTRUCTIONS = (
    "这是本地运行的 llmFWL（FreeOCS）桌面学习助手 MCP 服务。"
    "你可以用它查看软件/模块状态、排查运行日志与 AI 调用记录、启停课程模块和插件，"
    "以及查看或切换已连接的浏览器标签页。"
    "操作模块前建议先调用 list_modules 或 get_app_status 确认模块 ID 与连接状态。"
)


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def generate_token() -> str:
    return "mcp_" + secrets.token_urlsafe(24)


def is_allowed_origin(origin: str) -> bool:
    """Allow requests without Origin (native CLI/agents) or localhost origins only."""
    raw = str(origin or "").strip()
    if not raw or raw.lower() == "null":
        return True
    try:
        parsed = urlparse(raw)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme in {"http", "https"} and host in {"127.0.0.1", "localhost", "::1"}


@dataclass(slots=True)
class ToolDef:
    name: str
    title: str
    group: str  # "diagnostics" | "modules" | "browser"
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[dict[str, Any]], Any]
    read_only: bool = True

    def mcp_spec(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.input_schema,
            "annotations": {
                "title": self.title,
                "readOnlyHint": self.read_only,
                "destructiveHint": False,
                "openWorldHint": False,
            },
        }

    def ui_spec(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "group": self.group,
            "description": self.description,
            "read_only": self.read_only,
        }


class McpServer:
    """In-process MCP JSON-RPC 2.0 server mounted onto ``LocalServer``."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self._lock = threading.RLock()
        self._sessions: dict[str, dict[str, Any]] = {}
        self._recent_calls: deque[dict[str, Any]] = deque(maxlen=100)
        self._tools: list[ToolDef] = self._build_tools()
        self._tools_by_name: dict[str, ToolDef] = {t.name: t for t in self._tools}

    # -- settings / permissions --------------------------------------------
    def config(self) -> dict[str, Any]:
        settings = getattr(self.app, "settings", None)
        if settings is None:
            return {
                "enabled": True,
                "require_auth": False,
                "auth_token": "",
                "allow_module_control": True,
                "allow_browser_control": True,
            }
        return {
            "enabled": bool(settings.core_get("mcp", "enabled", True)),
            "require_auth": bool(settings.core_get("mcp", "require_auth", False)),
            "auth_token": str(settings.core_get("mcp", "auth_token", "") or "").strip(),
            "allow_module_control": bool(
                settings.core_get("mcp", "allow_module_control", True)
            ),
            "allow_browser_control": bool(
                settings.core_get("mcp", "allow_browser_control", True)
            ),
        }

    def check_auth(self, headers: dict[str, str]) -> tuple[bool, str]:
        cfg = self.config()
        if not cfg["require_auth"]:
            return True, ""
        expected = cfg["auth_token"]
        if not expected:
            return False, "MCP 已开启鉴权，但尚未生成令牌；请在 MCP 接入页生成令牌。"
        lowered = {k.lower(): v for k, v in headers.items()}
        supplied = ""
        auth = str(lowered.get("authorization", "") or "").strip()
        if auth.lower().startswith("bearer "):
            supplied = auth[7:].strip()
        if not supplied:
            supplied = str(lowered.get("x-mcp-token", "") or "").strip()
        if not supplied or not hmac.compare_digest(supplied, expected):
            return False, "MCP 鉴权失败：缺少或无效的 Bearer Token"
        return True, ""

    def _group_allowed(self, group: str, cfg: dict[str, Any]) -> bool:
        if group == "diagnostics":
            return True
        if group == "modules":
            return bool(cfg["allow_module_control"])
        if group == "browser":
            return bool(cfg["allow_browser_control"])
        return False

    def available_tools(self) -> list[ToolDef]:
        cfg = self.config()
        return [t for t in self._tools if self._group_allowed(t.group, cfg)]

    def status_snapshot(self) -> dict[str, Any]:
        cfg = self.config()
        now = time.time()
        with self._lock:
            # Drop idle sessions older than 2 hours
            stale = [
                sid
                for sid, info in self._sessions.items()
                if now - float(info.get("last_seen_ts", 0.0)) > 7200
            ]
            for sid in stale:
                self._sessions.pop(sid, None)
            sessions = [
                {
                    "session_id": sid,
                    "client_name": info.get("client_name", "unknown"),
                    "client_version": info.get("client_version", ""),
                    "protocol_version": info.get("protocol_version", DEFAULT_PROTOCOL_VERSION),
                    "connected_at": info.get("connected_at", ""),
                    "last_seen": info.get("last_seen", ""),
                    "calls": int(info.get("calls", 0)),
                }
                for sid, info in self._sessions.items()
            ]
            recent_calls = list(reversed(self._recent_calls))
        return {
            "enabled": cfg["enabled"],
            "require_auth": cfg["require_auth"],
            "has_token": bool(cfg["auth_token"]),
            "auth_token": cfg["auth_token"] if cfg["require_auth"] else "",
            "allow_module_control": cfg["allow_module_control"],
            "allow_browser_control": cfg["allow_browser_control"],
            "protocol_version": DEFAULT_PROTOCOL_VERSION,
            "supported_versions": list(SUPPORTED_PROTOCOL_VERSIONS),
            "tools": [t.ui_spec() for t in self.available_tools()],
            "all_tools": [t.ui_spec() for t in self._tools],
            "sessions": sessions,
            "recent_calls": recent_calls,
        }

    def clear_history(self) -> None:
        with self._lock:
            self._recent_calls.clear()

    def close_session(self, session_id: str) -> bool:
        sid = str(session_id or "").strip()
        if not sid:
            return False
        with self._lock:
            return self._sessions.pop(sid, None) is not None

    # -- HTTP / JSON-RPC entrypoint ----------------------------------------
    def handle_http_post(
        self,
        payload: Any,
        *,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, Any | None, dict[str, str]]:
        """Process a Streamable HTTP ``POST /mcp`` JSON-RPC payload.

        Returns ``(http_status, json_body_or_None, extra_response_headers)``.
        """
        hdrs = headers or {}
        cfg = self.config()
        if not cfg["enabled"]:
            return (
                503,
                self._rpc_error(None, -32000, "MCP 服务当前已停用；请在 llmFWL 的 MCP 接入页开启。"),
                {},
            )

        origin = hdrs.get("Origin") or hdrs.get("origin") or ""
        if not is_allowed_origin(origin):
            return (
                403,
                self._rpc_error(None, -32003, f"拒绝非本机来源的 MCP 请求：{origin}"),
                {},
            )

        ok, auth_err = self.check_auth(hdrs)
        if not ok:
            return (
                401,
                self._rpc_error(None, -32001, auth_err),
                {"WWW-Authenticate": 'Bearer realm="llmfwl-mcp"'},
            )

        session_id = (
            hdrs.get("Mcp-Session-Id")
            or hdrs.get("mcp-session-id")
            or ""
        ).strip()
        extra_headers: dict[str, str] = {}

        if isinstance(payload, list):
            if not payload:
                return 400, self._rpc_error(None, -32600, "无效的空 JSON-RPC 批处理请求"), {}
            responses: list[dict[str, Any]] = []
            for item in payload:
                resp, new_sid = self._handle_message(item, session_id)
                if new_sid:
                    session_id = new_sid
                    extra_headers["Mcp-Session-Id"] = new_sid
                if resp is not None:
                    responses.append(resp)
            if not responses:
                return 202, None, extra_headers
            return 200, responses, extra_headers

        if not isinstance(payload, dict):
            return 400, self._rpc_error(None, -32600, "JSON-RPC 请求体必须是对象或数组"), {}

        resp, new_sid = self._handle_message(payload, session_id)
        if new_sid:
            extra_headers["Mcp-Session-Id"] = new_sid
        if resp is None:
            return 202, None, extra_headers
        return 200, resp, extra_headers

    def _handle_message(
        self, msg: Any, session_id: str
    ) -> tuple[dict[str, Any] | None, str]:
        if not isinstance(msg, dict):
            return self._rpc_error(None, -32600, "无效的 JSON-RPC 消息"), ""
        if msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return self._rpc_error(msg.get("id"), -32600, "无效的 JSON-RPC 2.0 请求"), ""

        method = msg["method"]
        params = msg.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return self._rpc_error(msg.get("id"), -32602, "params 必须是对象"), ""

        is_notification = "id" not in msg
        req_id = msg.get("id")

        if session_id:
            self._touch_session(session_id)

        if method.startswith("notifications/"):
            return None, ""

        if method == "initialize":
            result, new_sid = self._rpc_initialize(params)
            if is_notification:
                return None, new_sid
            return self._rpc_result(req_id, result), new_sid

        if method == "ping":
            return (None if is_notification else self._rpc_result(req_id, {})), ""

        if method == "tools/list":
            tools = [t.mcp_spec() for t in self.available_tools()]
            return (None if is_notification else self._rpc_result(req_id, {"tools": tools})), ""

        if method == "tools/call":
            result = self._rpc_call_tool(params, session_id)
            return (None if is_notification else self._rpc_result(req_id, result)), ""

        if method == "resources/list":
            return (
                None
                if is_notification
                else self._rpc_result(req_id, {"resources": self._list_resources()})
            ), ""

        if method == "resources/read":
            try:
                contents = self._read_resource(str(params.get("uri", "") or ""))
            except ValueError as exc:
                return self._rpc_error(req_id, -32602, str(exc)), ""
            return (
                None if is_notification else self._rpc_result(req_id, {"contents": contents})
            ), ""

        if method == "prompts/list":
            return (
                None
                if is_notification
                else self._rpc_result(req_id, {"prompts": self._list_prompts()})
            ), ""

        if method == "prompts/get":
            try:
                prompt_data = self._get_prompt(
                    str(params.get("name", "") or ""),
                    params.get("arguments") if isinstance(params.get("arguments"), dict) else {},
                )
            except ValueError as exc:
                return self._rpc_error(req_id, -32602, str(exc)), ""
            return (None if is_notification else self._rpc_result(req_id, prompt_data)), ""

        if is_notification:
            return None, ""
        return self._rpc_error(req_id, -32601, f"未知 MCP 方法：{method}"), ""

    @staticmethod
    def _rpc_result(req_id: Any, result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _rpc_error(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
        err: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            err["data"] = data
        return {"jsonrpc": "2.0", "id": req_id, "error": err}

    def _rpc_initialize(self, params: dict[str, Any]) -> tuple[dict[str, Any], str]:
        requested = str(params.get("protocolVersion", "") or "").strip()
        version = (
            requested
            if requested in SUPPORTED_PROTOCOL_VERSIONS
            else DEFAULT_PROTOCOL_VERSION
        )
        client_info = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
        session_id = uuid.uuid4().hex
        now = time.time()
        with self._lock:
            if len(self._sessions) >= 32:
                oldest = min(
                    self._sessions.items(),
                    key=lambda item: float(item[1].get("last_seen_ts", 0.0)),
                )[0]
                self._sessions.pop(oldest, None)
            self._sessions[session_id] = {
                "client_name": str(client_info.get("name", "MCP Client") or "MCP Client")[:80],
                "client_version": str(client_info.get("version", "") or "")[:40],
                "protocol_version": version,
                "connected_at": _now_iso(),
                "last_seen": _now_iso(),
                "last_seen_ts": now,
                "calls": 0,
            }
        result = {
            "protocolVersion": version,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
                "prompts": {"listChanged": False},
            },
            "serverInfo": {
                "name": "llmfwl",
                "title": f"{APP_NAME} 本地学习助手",
                "version": __version__,
            },
            "instructions": SERVER_INSTRUCTIONS,
        }
        return result, session_id

    def _touch_session(self, session_id: str, *, increment_calls: bool = False) -> None:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return
            session["last_seen"] = _now_iso()
            session["last_seen_ts"] = time.time()
            if increment_calls:
                session["calls"] = int(session.get("calls", 0)) + 1

    def _rpc_call_tool(self, params: dict[str, Any], session_id: str) -> dict[str, Any]:
        name = str(params.get("name", "") or "").strip()
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return self._tool_error(f"工具 {name} 的 arguments 必须是 JSON 对象")

        tool = self._tools_by_name.get(name)
        if tool is None:
            return self._tool_error(f"未知工具：{name}")

        cfg = self.config()
        if not self._group_allowed(tool.group, cfg):
            return self._tool_error(
                f"工具 {name} 所属权限组（{tool.group}）已在 MCP 接入页关闭"
            )

        started = time.perf_counter()
        ok = True
        error_msg = ""
        try:
            data = tool.handler(arguments)
            text = json.dumps(data, ensure_ascii=False, indent=2)
            result: dict[str, Any] = {
                "content": [{"type": "text", "text": text}],
                "isError": False,
            }
            if isinstance(data, dict):
                result["structuredContent"] = data
        except Exception as exc:  # noqa: BLE001
            ok = False
            error_msg = str(exc) or exc.__class__.__name__
            logger.warning("MCP 工具调用失败 %s: %s", name, error_msg)
            result = self._tool_error(error_msg)

        duration_ms = round((time.perf_counter() - started) * 1000)
        if session_id:
            self._touch_session(session_id, increment_calls=True)
        self._record_call(
            tool=tool,
            arguments=arguments,
            ok=ok,
            error=error_msg,
            duration_ms=duration_ms,
            session_id=session_id,
        )
        return result

    @staticmethod
    def _tool_error(message: str) -> dict[str, Any]:
        return {
            "content": [{"type": "text", "text": json.dumps({"ok": False, "error": message}, ensure_ascii=False)}],
            "isError": True,
        }

    def _record_call(
        self,
        *,
        tool: ToolDef,
        arguments: dict[str, Any],
        ok: bool,
        error: str,
        duration_ms: int,
        session_id: str,
    ) -> None:
        try:
            arg_preview = json.dumps(arguments, ensure_ascii=False)[:240] if arguments else "{}"
        except (TypeError, ValueError):
            arg_preview = "{...}"
        with self._lock:
            client = "MCP"
            if session_id and session_id in self._sessions:
                client = str(self._sessions[session_id].get("client_name", "MCP"))
            self._recent_calls.append(
                {
                    "id": uuid.uuid4().hex[:10],
                    "ts": _now_iso(),
                    "tool": tool.name,
                    "group": tool.group,
                    "client": client,
                    "arguments": arg_preview,
                    "ok": ok,
                    "error": error[:300],
                    "duration_ms": duration_ms,
                }
            )
        if not tool.read_only and getattr(self.app, "events", None) is not None:
            level = "info" if ok else "warn"
            msg = f"MCP 调用 {tool.name}" + ("" if ok else f" 失败：{error}")
            self.app.events.emit("mcp", "log", level, msg)

    # -- MCP resources & prompts -------------------------------------------
    def _list_resources(self) -> list[dict[str, Any]]:
        return [
            {
                "uri": "llmfwl://status",
                "name": "app-status",
                "title": "llmFWL 应用状态",
                "description": "当前应用版本、浏览器桥接状态、模块概览与模型配置摘要。",
                "mimeType": "application/json",
            },
            {
                "uri": "llmfwl://logs/recent",
                "name": "recent-logs",
                "title": "最近运行日志",
                "description": "应用和模块最近 100 条运行日志。",
                "mimeType": "application/json",
            },
            {
                "uri": "llmfwl://usage",
                "name": "token-usage",
                "title": "Token 消耗统计",
                "description": "大模型调用 Token 用量与本月费用摘要。",
                "mimeType": "application/json",
            },
        ]

    def _read_resource(self, uri: str) -> list[dict[str, Any]]:
        if uri == "llmfwl://status":
            data = self._tool_get_app_status({})
        elif uri == "llmfwl://logs/recent":
            data = self._tool_get_logs({"limit": 100})
        elif uri == "llmfwl://usage":
            data = self._tool_get_usage({})
        else:
            raise ValueError(f"未知资源 URI：{uri}")
        return [
            {
                "uri": uri,
                "mimeType": "application/json",
                "text": json.dumps(data, ensure_ascii=False, indent=2),
            }
        ]

    def _list_prompts(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "diagnose_issue",
                "title": "排查软件与模块问题",
                "description": "自动检查 llmFWL 应用状态、模块状态、最近错误日志与 AI 调用记录并定位问题。",
                "arguments": [
                    {
                        "name": "module_id",
                        "description": "可选：重点排查的模块 ID（如 chaoxing、ucampus、oneclass、welearn、wisdomtree）",
                        "required": False,
                    }
                ],
            },
            {
                "name": "start_course_module",
                "title": "检查并启动指定课程模块",
                "description": "检查浏览器扩展连接与打开的标签页，确认目标课程模块可用后启动它。",
                "arguments": [
                    {
                        "name": "module_id",
                        "description": "要启动的模块 ID（如 chaoxing、ucampus、oneclass、welearn、wisdomtree）",
                        "required": True,
                    }
                ],
            },
        ]

    def _get_prompt(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "diagnose_issue":
            module_id = str(arguments.get("module_id", "") or "").strip()
            focus = f"并重点检查模块 `{module_id}` 的详细状态与日志" if module_id else ""
            return {
                "description": "排查 llmFWL 运行异常",
                "messages": [
                    {
                        "role": "user",
                        "content": {
                            "type": "text",
                            "text": (
                                "请通过 llmfwl MCP 工具依次调用 `get_app_status`、`list_modules`、"
                                f"`get_logs`（重点看 warn/error）和 `get_ai_calls`，{focus}，"
                                "总结当前状态、发现的异常原因及建议操作。"
                            ),
                        },
                    }
                ],
            }
        if name == "start_course_module":
            module_id = str(arguments.get("module_id", "") or "").strip()
            if not module_id:
                raise ValueError("缺少必填参数 module_id")
            return {
                "description": f"检查并启动模块 {module_id}",
                "messages": [
                    {
                        "role": "user",
                        "content": {
                            "type": "text",
                            "text": (
                                f"请通过 llmfwl MCP 工具先检查 `{module_id}` 的状态（`get_module_state`）"
                                "与浏览器连接标签页（`list_browser_tabs`），若未运行且依赖完整，"
                                f"调用 `start_module` 启动 `{module_id}` 并回报当前状态。"
                            ),
                        },
                    }
                ],
            }
        raise ValueError(f"未知 Prompt：{name}")

    # -- Tool catalog ------------------------------------------------------
    def _build_tools(self) -> list[ToolDef]:
        return [
            # --- Diagnostics (read-only) ---
            ToolDef(
                name="get_app_status",
                title="获取应用总览状态",
                group="diagnostics",
                description="获取 llmFWL 版本、本地服务地址、浏览器扩展连接状态、模型配置摘要（不含 API Key）及模块运行概览。",
                input_schema={"type": "object", "properties": {}, "additionalProperties": False},
                handler=self._tool_get_app_status,
                read_only=True,
            ),
            ToolDef(
                name="list_modules",
                title="列出所有学习模块",
                group="diagnostics",
                description="列出所有已加载的学习模块（ucampus、chaoxing、oneclass、welearn、wisdomtree 等）及其可用性、缺失能力、运行状态和可执行动作。",
                input_schema={"type": "object", "properties": {}, "additionalProperties": False},
                handler=self._tool_list_modules,
                read_only=True,
            ),
            ToolDef(
                name="get_module_state",
                title="查看指定模块状态",
                group="diagnostics",
                description="查看指定学习模块的实时运行状态、进度、统计、当前页面 URL 与最后操作。",
                input_schema={
                    "type": "object",
                    "properties": {
                        "module_id": {
                            "type": "string",
                            "description": "模块 ID，例如 chaoxing、ucampus、oneclass、welearn、wisdomtree",
                        }
                    },
                    "required": ["module_id"],
                    "additionalProperties": False,
                },
                handler=self._tool_get_module_state,
                read_only=True,
            ),
            ToolDef(
                name="list_packages",
                title="列出所有插件与模块包",
                group="diagnostics",
                description="列出全部已安装的模块包与能力插件（LLM、ASR、TTS、OCR 等），包含版本号、启停状态、提供的能力与加载错误。",
                input_schema={
                    "type": "object",
                    "properties": {
                        "kind": {
                            "type": "string",
                            "enum": ["all", "module", "plugin"],
                            "description": "筛选类型：all（默认）、module、plugin",
                        }
                    },
                    "additionalProperties": False,
                },
                handler=self._tool_list_packages,
                read_only=True,
            ),
            ToolDef(
                name="get_logs",
                title="查看运行日志",
                group="diagnostics",
                description="读取 llmFWL 及各模块的最近运行日志，可按模块 ID、日志级别和条数过滤。",
                input_schema={
                    "type": "object",
                    "properties": {
                        "module_id": {
                            "type": "string",
                            "description": "可选：仅查看指定模块/包的日志（如 chaoxing、oneclass、mcp）",
                        },
                        "level": {
                            "type": "string",
                            "enum": ["all", "debug", "info", "success", "warn", "error"],
                            "description": "可选：按日志级别过滤，默认 all",
                        },
                        "limit": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 500,
                            "description": "返回最大条数，默认 80",
                        },
                    },
                    "additionalProperties": False,
                },
                handler=self._tool_get_logs,
                read_only=True,
            ),
            ToolDef(
                name="get_ai_calls",
                title="查看 AI 调用记录",
                group="diagnostics",
                description="读取最近的大模型调用明细（模型、来源模块、耗时、Token、状态与错误摘要）和汇总统计。",
                input_schema={
                    "type": "object",
                    "properties": {
                        "limit": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 200,
                            "description": "返回条数，默认 30",
                        }
                    },
                    "additionalProperties": False,
                },
                handler=self._tool_get_ai_calls,
                read_only=True,
            ),
            ToolDef(
                name="get_usage",
                title="查看 Token 用量与费用",
                group="diagnostics",
                description="查看累计与本月的 Token 消耗、按模型统计及月度消费限额状态。",
                input_schema={"type": "object", "properties": {}, "additionalProperties": False},
                handler=self._tool_get_usage,
                read_only=True,
            ),
            ToolDef(
                name="list_supported_websites",
                title="列出支持的课程网站",
                group="diagnostics",
                description="列出软件内置支持的课程网站列表（site_id、名称、URL、对应 module_id）。",
                input_schema={"type": "object", "properties": {}, "additionalProperties": False},
                handler=self._tool_list_websites,
                read_only=True,
            ),
            # --- Module & plugin control ---
            ToolDef(
                name="start_module",
                title="启动学习模块",
                group="modules",
                description="启动指定的学习模块（如 chaoxing、ucampus、oneclass、welearn、wisdomtree）。",
                input_schema={
                    "type": "object",
                    "properties": {
                        "module_id": {"type": "string", "description": "要启动的模块 ID"}
                    },
                    "required": ["module_id"],
                    "additionalProperties": False,
                },
                handler=self._tool_start_module,
                read_only=False,
            ),
            ToolDef(
                name="stop_module",
                title="停止学习模块",
                group="modules",
                description="停止指定的学习模块及其所有活跃页面会话。",
                input_schema={
                    "type": "object",
                    "properties": {
                        "module_id": {"type": "string", "description": "要停止的模块 ID"}
                    },
                    "required": ["module_id"],
                    "additionalProperties": False,
                },
                handler=self._tool_stop_module,
                read_only=False,
            ),
            ToolDef(
                name="invoke_module_action",
                title="调用模块动作",
                group="modules",
                description="调用指定模块暴露的动作（如 read、next、set-auto-submit 等）。可用 list_modules 查看各模块支持的 actions。",
                input_schema={
                    "type": "object",
                    "properties": {
                        "module_id": {"type": "string", "description": "模块 ID"},
                        "action": {"type": "string", "description": "动作 ID"},
                        "payload": {
                            "type": "object",
                            "description": "可选：传给动作的 JSON 参数对象",
                        },
                    },
                    "required": ["module_id", "action"],
                    "additionalProperties": False,
                },
                handler=self._tool_invoke_module_action,
                read_only=False,
            ),
            ToolDef(
                name="set_package_enabled",
                title="启用或禁用插件/模块包",
                group="modules",
                description="启用或禁用指定的模块包或能力插件（禁用前会自动停止对应运行中的模块）。",
                input_schema={
                    "type": "object",
                    "properties": {
                        "package_id": {"type": "string", "description": "包 ID"},
                        "enabled": {"type": "boolean", "description": "true 为启用，false 为禁用"},
                    },
                    "required": ["package_id", "enabled"],
                    "additionalProperties": False,
                },
                handler=self._tool_set_package_enabled,
                read_only=False,
            ),
            ToolDef(
                name="open_website",
                title="打开支持的课程网站",
                group="modules",
                description="在带扩展的浏览器中打开或切换到指定课程网站（site_id 可由 list_supported_websites 获取），可选同时启动对应模块。",
                input_schema={
                    "type": "object",
                    "properties": {
                        "site_id": {"type": "string", "description": "网站 ID，如 ucampus、chaoxing、oneclass、welearn、wisdomtree"},
                        "auto_start": {
                            "type": "boolean",
                            "description": "是否在打开/切换网页后同时启动对应模块，默认 false",
                        },
                    },
                    "required": ["site_id"],
                    "additionalProperties": False,
                },
                handler=self._tool_open_website,
                read_only=False,
            ),
            # --- Browser bridge control ---
            ToolDef(
                name="list_browser_tabs",
                title="列出浏览器标签页",
                group="browser",
                description="通过已连接的浏览器扩展列出当前打开的所有标签页（id、url、title、active）。",
                input_schema={
                    "type": "object",
                    "properties": {
                        "timeout": {
                            "type": "number",
                            "minimum": 1,
                            "maximum": 30,
                            "description": "等待扩展响应的超时秒数，默认 10",
                        }
                    },
                    "additionalProperties": False,
                },
                handler=self._tool_list_browser_tabs,
                read_only=True,
            ),
            ToolDef(
                name="get_browser_page",
                title="读取当前浏览器页面信息",
                group="browser",
                description="获取当前绑定浏览器标签页的页面标题、URL 及基础页面信息。",
                input_schema={
                    "type": "object",
                    "properties": {
                        "timeout": {
                            "type": "number",
                            "minimum": 1,
                            "maximum": 30,
                            "description": "超时秒数，默认 12",
                        }
                    },
                    "additionalProperties": False,
                },
                handler=self._tool_get_browser_page,
                read_only=True,
            ),
            ToolDef(
                name="activate_browser_tab",
                title="切换或绑定浏览器标签页",
                group="browser",
                description="按 url_pattern 激活匹配标签页，或按 tab_id 绑定目标标签页。",
                input_schema={
                    "type": "object",
                    "properties": {
                        "url_pattern": {
                            "type": "string",
                            "description": "可选：URL 关键字，激活匹配的标签页",
                        },
                        "tab_id": {
                            "type": "string",
                            "description": "可选：直接指定要绑定的标签页 ID",
                        },
                    },
                    "additionalProperties": False,
                },
                handler=self._tool_activate_browser_tab,
                read_only=False,
            ),
            ToolDef(
                name="navigate_browser_tab",
                title="控制浏览器标签页跳转",
                group="browser",
                description="让当前目标浏览器标签页导航到指定 http(s) 网址（可选先绑定 tab_id）。",
                input_schema={
                    "type": "object",
                    "properties": {
                        "url": {"type": "string", "description": "目标 http:// 或 https:// 地址"},
                        "tab_id": {"type": "string", "description": "可选：先切换到指定 tab_id 再跳转"},
                    },
                    "required": ["url"],
                    "additionalProperties": False,
                },
                handler=self._tool_navigate_browser_tab,
                read_only=False,
            ),
        ]

    # -- Tool handlers -----------------------------------------------------
    def _require_modules(self) -> Any:
        modules = getattr(self.app, "modules", None)
        if modules is None:
            raise RuntimeError("模块系统尚未初始化")
        return modules

    def _require_bridge(self) -> Any:
        bridge = getattr(self.app, "web", None) or getattr(
            getattr(self.app, "server", None), "bridge", None
        )
        if bridge is None:
            raise RuntimeError("浏览器中继未初始化")
        return bridge

    def _tool_get_app_status(self, _args: dict[str, Any]) -> dict[str, Any]:
        app = self.app
        modules = app.modules.list_public() if getattr(app, "modules", None) else []
        settings_summary = app.settings.summary() if getattr(app, "settings", None) else {}
        return {
            "app": app.app_info(),
            "bridge": app.bridge_status(),
            "llm": settings_summary.get("llm", {}),
            "capabilities": {
                cap: (app.registry.binding(cap) or (app.registry.active_record(cap).package_id if app.registry.active_record(cap) else ""))
                for cap in app.registry.capabilities()
            }
            if getattr(app, "registry", None)
            else {},
            "modules_summary": [
                {
                    "id": item.get("id"),
                    "name": item.get("name"),
                    "available": item.get("available"),
                    "running": bool((item.get("state") or {}).get("running")),
                    "state": (item.get("state") or {}).get("state"),
                    "message": (item.get("state") or {}).get("message"),
                }
                for item in modules
            ],
        }

    def _tool_list_modules(self, _args: dict[str, Any]) -> dict[str, Any]:
        modules = self._require_modules()
        items = modules.list_public()
        return {"count": len(items), "modules": items}

    def _tool_get_module_state(self, args: dict[str, Any]) -> dict[str, Any]:
        module_id = str(args.get("module_id", "") or "").strip()
        if not module_id:
            raise ValueError("module_id 不能为空")
        modules = self._require_modules()
        return {
            "module_id": module_id,
            "module": modules.public(module_id),
            "state": modules.state(module_id),
        }

    def _tool_list_packages(self, args: dict[str, Any]) -> dict[str, Any]:
        kind = str(args.get("kind", "all") or "all").strip().lower()
        packages = self.app.packages.list_packages() if getattr(self.app, "packages", None) else []
        if kind == "module":
            packages = [p for p in packages if p.get("type") != "plugin"]
        elif kind == "plugin":
            packages = [p for p in packages if p.get("type") == "plugin"]
        return {"count": len(packages), "packages": packages}

    def _tool_get_logs(self, args: dict[str, Any]) -> dict[str, Any]:
        module_id = str(args.get("module_id", "") or "").strip()
        level = str(args.get("level", "all") or "all").strip().lower()
        limit = max(1, min(500, int(args.get("limit", 80) or 80)))
        events_data = self.app.events.since(0, limit=500)
        events = list(events_data.get("events", []))
        if module_id:
            events = [e for e in events if str(e.get("package", "") or "") == module_id]
        if level and level != "all":
            events = [e for e in events if str(e.get("level", "") or "").lower() == level]
        sliced = events[-limit:]
        return {
            "count": len(sliced),
            "last_seq": events_data.get("last_seq", 0),
            "events": sliced,
        }

    def _tool_get_ai_calls(self, args: dict[str, Any]) -> dict[str, Any]:
        limit = max(1, min(200, int(args.get("limit", 30) or 30)))
        store = getattr(self.app, "ai_calls", None)
        if store is None:
            return {"count": 0, "calls": [], "stats": {}}
        calls = store.list(limit)
        return {
            "count": len(calls),
            "stats": store.stats(limit=max(500, limit)),
            "calls": calls,
        }

    def _tool_get_usage(self, _args: dict[str, Any]) -> dict[str, Any]:
        usage = getattr(self.app, "usage", None)
        if usage is None:
            return {"usage": {}}
        return {"usage": usage.summary()}

    def _tool_list_websites(self, _args: dict[str, Any]) -> dict[str, Any]:
        sites = supported_websites()
        return {"count": len(sites), "websites": sites}

    def _tool_start_module(self, args: dict[str, Any]) -> dict[str, Any]:
        module_id = str(args.get("module_id", "") or "").strip()
        if not module_id:
            raise ValueError("module_id 不能为空")
        return self._require_modules().start(module_id)

    def _tool_stop_module(self, args: dict[str, Any]) -> dict[str, Any]:
        module_id = str(args.get("module_id", "") or "").strip()
        if not module_id:
            raise ValueError("module_id 不能为空")
        return self._require_modules().stop(module_id)

    def _tool_invoke_module_action(self, args: dict[str, Any]) -> dict[str, Any]:
        module_id = str(args.get("module_id", "") or "").strip()
        action = str(args.get("action", "") or "").strip()
        payload = args.get("payload")
        if not module_id or not action:
            raise ValueError("module_id 和 action 不能为空")
        if payload is not None and not isinstance(payload, dict):
            raise ValueError("payload 必须是对象")
        return self._require_modules().invoke(module_id, action, payload or {})

    def _tool_set_package_enabled(self, args: dict[str, Any]) -> dict[str, Any]:
        package_id = str(args.get("package_id", "") or "").strip()
        if not package_id:
            raise ValueError("package_id 不能为空")
        enabled = bool(args.get("enabled"))
        if not enabled and getattr(self.app, "modules", None) is not None:
            try:
                self.app.modules.stop(package_id)
            except Exception:  # noqa: BLE001 - non-module packages
                pass
        return self.app.packages.set_enabled(package_id, enabled)

    def _tool_open_website(self, args: dict[str, Any]) -> dict[str, Any]:
        site_id = str(args.get("site_id", "") or "").strip()
        auto_start = bool(args.get("auto_start", False))
        site = next((item for item in supported_websites() if item["id"] == site_id), None)
        if site is None:
            raise ValueError(f"未知网站：{site_id or '（空）'}")

        bridge = self._require_bridge()
        tab: dict[str, Any] | None = None
        if getattr(bridge, "connected", False):
            try:
                tab = find_site_tab(bridge.list_tabs(timeout=2.0), site["url"])
            except Exception:  # noqa: BLE001
                tab = None

        launched = False
        if tab is not None:
            try:
                bridge.activate(site_domain(site["url"]), timeout=5)
            except Exception:  # noqa: BLE001
                tab = None

        if tab is None:
            launch_website(
                site["id"],
                extension_dir=self.app.paths.extension_dir / "chromium",
                profile_dir=self.app.paths.data_dir / "browser-profiles" / "chromium",
                chromium_dir=self.app.chromium.target,
            )
            launched = True

        started_state = None
        if auto_start:
            started = self._require_modules().start(site["module_id"])
            started_state = started.get("state")

        return {
            "ok": True,
            "site_id": site["id"],
            "site": site["name"],
            "module_id": site["module_id"],
            "launched": launched,
            "reused_tab": not launched,
            "started": auto_start,
            "state": started_state,
        }

    def _tool_list_browser_tabs(self, args: dict[str, Any]) -> dict[str, Any]:
        timeout = max(1.0, min(30.0, float(args.get("timeout", 10) or 10)))
        bridge = self._require_bridge()
        tabs = bridge.list_tabs(timeout=timeout)
        return {"count": len(tabs), "tabs": tabs}

    def _tool_get_browser_page(self, args: dict[str, Any]) -> dict[str, Any]:
        timeout = max(1.0, min(30.0, float(args.get("timeout", 12) or 12)))
        bridge = self._require_bridge()
        return {"page": bridge.page_info(timeout=timeout)}

    def _tool_activate_browser_tab(self, args: dict[str, Any]) -> dict[str, Any]:
        url_pattern = str(args.get("url_pattern", "") or "").strip()
        tab_id = str(args.get("tab_id", "") or "").strip()
        if not url_pattern and not tab_id:
            raise ValueError("请至少提供 url_pattern 或 tab_id")
        bridge = self._require_bridge()
        result: dict[str, Any] = {"ok": True}
        if tab_id:
            result["target"] = bridge.set_target(tab_id, timeout=10)
        if url_pattern:
            result["activated"] = bridge.activate(url_pattern, timeout=15)
        return result

    def _tool_navigate_browser_tab(self, args: dict[str, Any]) -> dict[str, Any]:
        url = str(args.get("url", "") or "").strip()
        tab_id = str(args.get("tab_id", "") or "").strip()
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("url 必须是有效的 http:// 或 https:// 地址")
        bridge = self._require_bridge()
        if tab_id:
            bridge.set_target(tab_id, timeout=10)
        res = bridge.navigate(url, timeout=15)
        return {"ok": True, "url": url, "result": res}
