# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Zero-dependency stdio-to-Streamable-HTTP bridge for llmFWL's MCP server.

Usage::

    python -m freeocs.mcp_stdio --url http://127.0.0.1:8765/mcp

Reads newline-delimited JSON-RPC 2.0 messages from stdin, forwards them to the
running llmFWL loopback MCP HTTP endpoint, and writes JSON-RPC responses back
to stdout so stdio-only MCP clients can connect seamlessly.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any


def _default_url() -> str:
    env_url = os.environ.get("FREEOCS_MCP_URL", "").strip()
    if env_url:
        return env_url
    port = os.environ.get("FREEOCS_PORT", "").strip() or "8765"
    return f"http://127.0.0.1:{port}/mcp"


def _write_stdout(payload: Any) -> None:
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _rpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def forward_message(
    url: str,
    raw_line: str,
    *,
    session_id: str = "",
    token: str = "",
    timeout: float = 60.0,
) -> tuple[Any | None, str]:
    """Forward a single JSON-RPC line to the HTTP MCP endpoint.

    Returns ``(decoded_response_or_None, updated_session_id)``.
    """
    try:
        parsed = json.loads(raw_line)
    except json.JSONDecodeError as exc:
        return _rpc_error(None, -32700, f"JSON 解析错误：{exc}"), session_id

    req_id = parsed.get("id") if isinstance(parsed, dict) else None
    is_notification = isinstance(parsed, dict) and "id" not in parsed

    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json, text/event-stream",
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    if token:
        headers["Authorization"] = f"Bearer {token}"

    request = urllib.request.Request(
        url,
        data=raw_line.encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            new_sid = resp.headers.get("Mcp-Session-Id") or session_id
            status = getattr(resp, "status", 200)
            body = resp.read().decode("utf-8", "replace").strip()
            if status == 202 or not body:
                return None, new_sid
            try:
                return json.loads(body), new_sid
            except json.JSONDecodeError:
                if is_notification:
                    return None, new_sid
                return _rpc_error(req_id, -32603, f"MCP 服务端返回了非 JSON 内容：{body[:200]}"), new_sid
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace").strip()
        except Exception:
            pass
        if is_notification:
            return None, session_id
        if body:
            try:
                decoded = json.loads(body)
                if isinstance(decoded, dict) and "error" in decoded:
                    if decoded.get("id") is None and req_id is not None:
                        decoded["id"] = req_id
                    return decoded, session_id
            except json.JSONDecodeError:
                pass
        return (
            _rpc_error(req_id, -32001, f"llmFWL MCP 返回 HTTP {exc.code}：{body[:200] or exc.reason}"),
            session_id,
        )
    except urllib.error.URLError as exc:
        if is_notification:
            return None, session_id
        return (
            _rpc_error(
                req_id,
                -32001,
                f"无法连接 llmFWL 本地 MCP 服务（{url}），请确认 llmFWL 已启动：{exc.reason}",
            ),
            session_id,
        )
    except Exception as exc:  # noqa: BLE001
        if is_notification:
            return None, session_id
        return _rpc_error(req_id, -32603, f"MCP 桥接异常：{exc}"), session_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="llmFWL MCP stdio-to-HTTP bridge")
    parser.add_argument("--url", default=_default_url(), help="llmFWL MCP HTTP endpoint URL")
    parser.add_argument(
        "--token",
        default=os.environ.get("FREEOCS_MCP_TOKEN", "").strip(),
        help="Optional Bearer token when MCP authentication is enabled",
    )
    parser.add_argument("--timeout", type=float, default=60.0, help="HTTP request timeout in seconds")
    args = parser.parse_args(argv)

    if sys.stdin is None or sys.stdout is None:
        return 1
    if hasattr(sys.stdin, "reconfigure"):
        try:
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass

    session_id = ""
    for line in sys.stdin:
        text = line.strip()
        if not text:
            continue
        response, session_id = forward_message(
            args.url,
            text,
            session_id=session_id,
            token=args.token,
            timeout=args.timeout,
        )
        if response is not None:
            _write_stdout(response)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
