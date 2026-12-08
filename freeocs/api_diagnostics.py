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

    def inspect_import_archive(self, path: str) -> dict[str, Any]:
        """Inspect a .focpkg or .zip archive and detect whether it is a plugin/module or OTA update."""
        import json
        import zipfile
        from pathlib import Path

        archive_path = Path(path).expanduser()
        if not archive_path.is_file():
            return self._fail(f"文件不存在：{archive_path}")
        if archive_path.suffix.lower() not in {".focpkg", ".zip"}:
            return self._fail("仅支持 .focpkg 或 .zip 格式的压缩包")
        try:
            with zipfile.ZipFile(archive_path, "r") as zf:
                names = set(zf.namelist())
                if "manifest.json" in names:
                    manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                    kind = str(manifest.get("kind", "plugin"))
                    return self._ok(
                        archive_type="ota" if kind == "ota" else "package",
                        kind=kind,
                        id=str(manifest.get("id", archive_path.stem)),
                        name=str(manifest.get("name", archive_path.stem)),
                        version=str(manifest.get("version", "unknown")),
                        description=str(manifest.get("description", "")),
                        path=str(archive_path),
                    )
                if "ota.json" in names:
                    meta = json.loads(zf.read("ota.json").decode("utf-8"))
                    return self._ok(
                        archive_type="ota",
                        kind="ota",
                        id=str(meta.get("id", "llmfwl-ota")),
                        name=str(meta.get("name", "llmFWL OTA 更新包")),
                        version=str(meta.get("version", "unknown")),
                        description=str(meta.get("description", "")),
                        path=str(archive_path),
                    )
                if any(n.startswith(("freeocs/", "web/")) or n == "main.py" for n in names):
                    return self._ok(
                        archive_type="ota",
                        kind="ota",
                        id="llmfwl-ota",
                        name="llmFWL OTA 更新包",
                        version="unknown",
                        description="检测到核心源码/前端文件，将覆盖安装到程序目录",
                        path=str(archive_path),
                    )
                return self._fail("未识别的压缩包格式（缺少 manifest.json 或 OTA 结构）")
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def install_import_archive(self, path: str) -> dict[str, Any]:
        """Install a detected .focpkg plugin/module or .zip OTA update package."""
        import shutil
        import zipfile
        from pathlib import Path

        info = self.inspect_import_archive(path)
        if not info.get("ok"):
            return info
        archive_path = Path(path).expanduser()
        archive_type = info["archive_type"]
        try:
            if archive_type == "package":
                dest_dir = self.app.paths.packages_dir
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest = dest_dir / archive_path.name
                if archive_path.resolve() != dest.resolve():
                    shutil.copy2(archive_path, dest)
                return self._ok(
                    archive_type="package",
                    installed_to=str(dest),
                    restart_required=True,
                    message=f"已导入插件/模块 {info['name']} ({info['version']})，重启后生效。",
                )

            target_root = self.app.paths.repo
            skip_prefixes = (".git/", "data/", "models/", "logs/", ".venv/")
            with zipfile.ZipFile(archive_path, "r") as zf:
                for member in zf.infolist():
                    if member.is_dir():
                        continue
                    rel = member.filename.lstrip("/")
                    if not rel or ".." in Path(rel).parts or rel.startswith(skip_prefixes):
                        continue
                    out_path = target_root / rel
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member) as src, out_path.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
            return self._ok(
                archive_type="ota",
                installed_to=str(target_root),
                restart_required=True,
                message=f"OTA 更新包 {info['name']} ({info['version']}) 已安装，请重启程序。",
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)
