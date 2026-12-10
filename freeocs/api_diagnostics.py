# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Diagnostics, logs, storage cleanup, guide, and OS helper endpoints for UiApi."""

from __future__ import annotations

import os
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any

from .browser_launcher import find_browsers


def _open_in_file_manager(target: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(target))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target)])


class DiagnosticsApiMixin:
    """Mixin providing events, AI call logs, storage cleanup, guide, and OS dialogs."""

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
            _open_in_file_manager(folder)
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

    def scan_junk_files(self) -> dict[str, Any]:
        try:
            from .junk import scan_junk

            return self._ok(**scan_junk(self.app.paths))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def clean_junk_files(self, items: list[str] | None = None) -> dict[str, Any]:
        try:
            from .junk import clean_junk

            selected = list(items) if items is not None else None
            result = clean_junk(self.app.paths, selected)
            return self._ok(**result)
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

    def get_memory_usage(self, force: bool = False) -> dict[str, Any]:
        try:
            return self._ok(memory=self.app.memory.snapshot(force=bool(force)))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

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
            _open_in_file_manager(target)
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

