# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Per-module page-agent state stored by the backend.

Page agents used to keep this in ``localStorage``: it is per browser profile, so
switching between the bundled Chromium and a system browser (or clearing site
data) silently reset the automation toggles, the submit handoff and the panel
position.  The store keeps one JSON map per module and is the single source of
truth; the page agents only cache it in memory.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any


class AgentStateError(RuntimeError):
    """Raised when the state file cannot be read, validated or written."""


class AgentStateStore:
    """Atomic, size-limited JSON map shared by every page of one module."""

    def __init__(
        self,
        path: Path,
        *,
        label: str,
        format_id: str = "freeocs.agent-state",
        version: int = 1,
        limit: int = 1024 * 1024,
        max_keys: int = 100,
    ) -> None:
        self.path = Path(path)
        self.label = label
        self.format = format_id
        self.version = version
        self.limit = limit
        self.max_keys = max_keys
        self._lock = threading.Lock()

    # -- validation --------------------------------------------------------
    def _valid_keys(self, data: Any) -> bool:
        if not isinstance(data, dict) or len(data) > self.max_keys:
            return False
        return all(isinstance(key, str) and 0 < len(key) <= 100 for key in data)

    def _valid_document(self, document: Any) -> bool:
        return (
            isinstance(document, dict)
            and document.get("format") == self.format
            and document.get("version") == self.version
            and self._valid_keys(document.get("data"))
        )

    # -- io ----------------------------------------------------------------
    def load(self) -> dict[str, Any]:
        with self._lock:
            try:
                if self.path.stat().st_size > self.limit:
                    raise AgentStateError(f"{self.label} 页面状态文件过大")
                document = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return {}
            except AgentStateError:
                raise
            except (OSError, json.JSONDecodeError) as exc:
                raise AgentStateError(f"无法读取 {self.label} 页面状态：{exc}") from exc
            if not self._valid_document(document):
                raise AgentStateError(f"{self.label} 页面状态格式未知或已损坏")
            return dict(document["data"])

    def save(self, data: dict[str, Any]) -> dict[str, Any]:
        if not self._valid_keys(data):
            raise AgentStateError("页面状态字段过多或键名无效")
        try:
            encoded = json.dumps(
                {"format": self.format, "version": self.version, "data": data},
                ensure_ascii=False,
                indent=2,
            )
        except (TypeError, ValueError) as exc:
            raise AgentStateError(f"页面状态不能序列化：{exc}") from exc
        if len(encoded.encode("utf-8")) > self.limit:
            raise AgentStateError("页面状态过大")
        with self._lock:
            temp_path = self.path.with_name(f"{self.path.name}.{uuid.uuid4().hex}.tmp")
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temp_path.write_text(encoded, encoding="utf-8")
                os.replace(temp_path, self.path)
            except OSError as exc:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise AgentStateError(f"写入 {self.label} 页面状态失败：{exc}") from exc
        return dict(data)

    def merge(self, patch: dict[str, Any]) -> dict[str, Any]:
        """Apply a shallow patch: ``None`` deletes a key, other values replace."""
        if not isinstance(patch, dict):
            raise AgentStateError("页面状态补丁必须是对象")
        try:
            data = self.load()
        except AgentStateError:
            data = {}
        for key, value in patch.items():
            if not isinstance(key, str) or not key or len(key) > 100:
                raise AgentStateError("页面状态键名无效")
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        return self.save(data)
