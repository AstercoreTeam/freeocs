# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Application shell state (window toggles, last opened site) kept by the backend.

The pywebview shell used ``localStorage`` for these flags, which is per WebView
profile and therefore lost whenever the cache directory is cleaned.
"""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from pathlib import Path
from typing import Any

_SITE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

DEFAULTS: dict[str, Any] = {
    "navCollapsed": False,
    "headerHidden": False,
    "lastSite": "",
}


class UiStateError(RuntimeError):
    """Raised when the ui-state file cannot be read or written."""


class UiStateStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def _normalize(self, raw: Any) -> dict[str, Any]:
        state = dict(DEFAULTS)
        if not isinstance(raw, dict):
            return state
        if isinstance(raw.get("navCollapsed"), bool):
            state["navCollapsed"] = raw["navCollapsed"]
        if isinstance(raw.get("headerHidden"), bool):
            state["headerHidden"] = raw["headerHidden"]
        site = str(raw.get("lastSite", "") or "").strip()
        if site and _SITE_ID_RE.match(site):
            state["lastSite"] = site
        return state

    def load(self) -> dict[str, Any]:
        with self._lock:
            try:
                document = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return dict(DEFAULTS)
            except (OSError, json.JSONDecodeError):
                # Corrupted UI state must never block the shell from starting.
                return dict(DEFAULTS)
            return self._normalize(document)

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            raise UiStateError("UI 状态补丁必须是对象")
        with self._lock:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                raw = {}
            merged = self._normalize(raw)
            if isinstance(patch.get("navCollapsed"), bool):
                merged["navCollapsed"] = patch["navCollapsed"]
            if isinstance(patch.get("headerHidden"), bool):
                merged["headerHidden"] = patch["headerHidden"]
            if "lastSite" in patch:
                site = str(patch.get("lastSite", "") or "").strip()
                if site and not _SITE_ID_RE.match(site):
                    raise UiStateError(f"站点标识无效：{site}")
                merged["lastSite"] = site
            encoded = json.dumps(merged, ensure_ascii=False, indent=2)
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
                raise UiStateError(f"写入 UI 状态失败：{exc}") from exc
            return merged
