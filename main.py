# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""llmFWL entry point."""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from pathlib import Path

from freeocs import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="llmFWL", description="llmFWL 学习助手")
    parser.add_argument("--version", action="version", version=f"llmFWL {__version__}")
    parser.add_argument("--dev", action="store_true", help="开发模式（源码包 + 调试日志）")
    parser.add_argument("--portable", action="store_true", help="数据保存在程序目录 data/")
    parser.add_argument("--port", type=int, default=None, help="本地 HTTP 端口（默认 8765）")
    parser.add_argument("--log-level", default=None, help="debug/info/warn/error")
    parser.add_argument(
        "--download-chromium",
        action="store_true",
        help="从国内镜像下载 Chromium 并解压（用于自动加载扩展）",
    )
    parser.add_argument("--chromium-dir", default=None, help="Chromium 安装目录")
    parser.add_argument(
        "--chromium-revision", type=int, default=None, help="指定 Chromium 快照版本号"
    )
    parser.add_argument(
        "--chromium-zip", default=None, help="使用离线 chrome-win.zip（跳过下载）"
    )
    parser.add_argument(
        "--chromium-workers",
        type=int,
        default=None,
        help="分块下载并发数（1-8，默认取 FREEOCS_CHROMIUM_WORKERS 或 4）",
    )
    parser.add_argument(
        "--download-thorium",
        action="store_true",
        help="下载带 H.264/AAC 的 Thorium 并替换内置浏览器（自动测速选最快镜像）",
    )
    parser.add_argument("--thorium-dir", default=None, help="配合 --download-thorium 指定安装目录")
    parser.add_argument("--thorium-mirror", default=None, help="指定 Thorium 下载镜像 URL，跳过测速")
    parser.add_argument("--thorium-workers", type=int, default=4, help="Thorium 分块下载并发数（1-8）")
    parser.add_argument(
        "--list-models",
        action="store_true",
        help="列出已安装的模型（扫描数据目录、内置模型和本地 Ollama）",
    )
    parser.add_argument("--models-dir", default=None, help="配合 --list-models 指定扫描目录")
    parser.add_argument("--json", action="store_true", help="配合 --list-models 输出 JSON")
    parser.add_argument(
        "--check-env",
        action="store_true",
        help="检查运行环境（临时目录、WebView2 / GTK 依赖）并退出",
    )
    parser.add_argument(
        "--mcp-stdio",
        action="store_true",
        help="以 MCP stdio 桥接模式运行（转发到本机 llmFWL HTTP /mcp 接口，兼容安装版）",
    )
    parser.add_argument("--mcp-url", default=None, help="配合 --mcp-stdio 指定 MCP HTTP 地址")
    parser.add_argument("--mcp-token", default=None, help="配合 --mcp-stdio 指定 Bearer Token")
    return parser


def _prepare_console() -> None:
    """Windows: keep helper processes from flashing their own console windows.

    A windowed (``--windowed``) build has no console, so every ffmpeg / ASR /
    TTS helper would allocate a console window and disappear again — that is
    the flicker seen while testing the packaged exe.  A console build
    (``--console``) owns one terminal for the whole session; helpers inherit
    it and the log stream is printed there.
    """
    if sys.platform != "win32":
        return
    import subprocess

    if not getattr(subprocess.Popen, "_freeocs_no_window", False):
        original = subprocess.Popen.__init__

        def patched(self, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
            flags = int(kwargs.get("creationflags", 0) or 0)
            # CREATE_NO_WINDOW is ignored (and must not be combined) when the
            # caller explicitly asks for a new console.
            if not flags & subprocess.CREATE_NEW_CONSOLE:
                kwargs["creationflags"] = flags | subprocess.CREATE_NO_WINDOW
            return original(self, *args, **kwargs)

        subprocess.Popen.__init__ = patched  # type: ignore[method-assign]
        subprocess.Popen._freeocs_no_window = True  # type: ignore[attr-defined]
    try:
        import ctypes

        ctypes.windll.kernel32.SetConsoleTitleW("llmFWL")
    except Exception:  # noqa: BLE001 - no console in windowed builds
        pass


def _ensure_writable_temp() -> str | None:
    """Ensure TEMP/TMP points to a writable directory, falling back to ./.tmp."""
    import tempfile
    from pathlib import Path

    current = tempfile.gettempdir()
    probe = Path(current) / f".freeocs_probe_{os.getpid()}"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return None
    except OSError:
        fallback = Path(__file__).resolve().parent / ".tmp"
        fallback.mkdir(parents=True, exist_ok=True)
        os.environ["TEMP"] = str(fallback)
        os.environ["TMP"] = str(fallback)
        tempfile.tempdir = str(fallback)
        return f"系统临时目录不可写 ({current})，已自动回退到 {fallback}"


def _check_webview_runtime() -> list[str]:
    """Check platform-specific WebView runtime dependencies and return warnings."""
    warnings: list[str] = []
    if sys.platform == "win32":
        try:
            import winreg

            guid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
            found = False
            for root, subkey in (
                (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{guid}"),
                (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
                (winreg.HKEY_CURRENT_USER, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
            ):
                try:
                    with winreg.OpenKey(root, subkey) as key:
                        val, _ = winreg.QueryValueEx(key, "pv")
                        if val:
                            found = True
                            break
                except OSError:
                    continue
            if not found:
                warnings.append(
                    "未检测到 Microsoft Edge WebView2 Runtime，"
                    "若窗口无法打开请安装：https://developer.microsoft.com/microsoft-edge/webview2/"
                )
        except Exception:  # noqa: BLE001
            pass
    elif sys.platform.startswith("linux"):
        if os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("GDK_BACKEND"):
            warnings.append("检测到 Wayland 会话，若窗口渲染异常可尝试设置 GDK_BACKEND=x11")
        try:
            import gi  # type: ignore[import-not-found]

            gi.require_version("WebKit2", "4.1")
        except Exception:  # noqa: BLE001
            warnings.append("未检测到 PyGObject / WebKit2 (4.1)，请确认已安装 gir1.2-webkit2-4.1 与 gir1.2-gtk-3.0")
    return warnings


def _preflight_check(verbose: bool = False) -> int:
    """Run startup environment checks; print diagnostics when verbose or on warnings."""
    notes: list[str] = []
    temp_note = _ensure_writable_temp()
    if temp_note:
        notes.append(temp_note)
    notes.extend(_check_webview_runtime())

    if verbose:
        if notes:
            for item in notes:
                print(f"[preflight] {item}")
        else:
            print("[preflight] 环境检查通过")
    else:
        for item in notes:
            print(f"[preflight] {item}", file=sys.stderr)
    return 0


def _needs_rebuild(src_dir: Path, dist_dir: Path) -> bool:
    if not src_dir.is_dir():
        return False
    if not dist_dir.is_dir():
        return True
    dist_files = [p for p in dist_dir.rglob("*") if p.is_file()]
    if not dist_files:
        return True
    oldest_dist = min(p.stat().st_mtime for p in dist_files)
    for src in src_dir.rglob("*"):
        if src.is_file() and "__pycache__" not in src.parts and src.stat().st_mtime > oldest_dist:
            return True
    return False


def _dev_autobuild() -> None:
    """In --dev mode, rebuild packages/extension if source files are newer than dist."""
    import subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parent
    tasks = [
        (root / "packages" / "src", root / "packages" / "dist", root / "scripts" / "build_packages.py", "packages"),
        (root / "extension" / "src", root / "extension" / "dist", root / "scripts" / "build_extension.py", "extension"),
    ]
    for src_dir, dist_dir, script, label in tasks:
        if script.is_file() and _needs_rebuild(src_dir, dist_dir):
            print(f"[dev] 检测到 {label} 源码变更，正在自动增量构建…")
            subprocess.run([sys.executable, str(script)], cwd=str(root), check=False)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.mcp_stdio:
        from freeocs.mcp_stdio import main as mcp_stdio_main

        bridge_argv: list[str] = []
        if args.mcp_url:
            bridge_argv.extend(["--url", args.mcp_url])
        if args.mcp_token:
            bridge_argv.extend(["--token", args.mcp_token])
        return mcp_stdio_main(bridge_argv)
    _prepare_console()
    if args.check_env:
        return _preflight_check(verbose=True)
    if args.list_models:
        return _list_models(args)
    if args.download_chromium:
        return _download_chromium(args)
    if args.download_thorium:
        return _download_thorium(args)
    _preflight_check(verbose=False)
    if args.dev:
        os.environ.setdefault("FREEOCS_PACKAGES", "source")
        _dev_autobuild()
    try:
        from freeocs.app import Application

        app = Application(
            portable=args.portable,
            port=args.port,
            dev=args.dev,
            log_level=args.log_level or ("debug" if args.dev else None),
        )
        app.run()
        return 0
    except Exception as exc:  # noqa: BLE001 - top-level boundary
        traceback.print_exc()
        _show_fatal(str(exc))
        return 1


def _list_models(args: argparse.Namespace) -> int:
    import json

    from freeocs.app import Application
    from freeocs.model_inventory import (
        describe_installations,
        format_report,
        resolve_model_dir,
    )

    try:
        default_dir = Application._select_paths(args.portable, announce=False).default_model_download_dir
    except Exception:  # noqa: BLE001 - listing must work even if probing fails
        from freeocs.paths import build_paths

        default_dir = build_paths(portable=args.portable).models_dir
    root = resolve_model_dir(args.models_dir, default_dir)
    report = describe_installations(root)
    report["models_dir"] = str(root)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_report(report))
    return 0


def _download_thorium(args: argparse.Namespace) -> int:
    from pathlib import Path

    from freeocs.chromium import ChromiumError, default_dir, download_thorium

    target = Path(args.thorium_dir) if args.thorium_dir else default_dir(portable=args.portable)
    print(f"[thorium] 安装目录：{target}")
    print("[thorium] 先测速，选择最快的镜像…")
    last_download = {"value": -1}
    last_extract = {"value": -1}

    def download_progress(done: int, total: int) -> None:
        if not total:
            return
        percent = int(done * 100 / total)
        if percent == last_download["value"]:
            return
        last_download["value"] = percent
        print(f"\r[thorium] 下载 {percent:3d}%  {done / 1048576:.1f}/{total / 1048576:.1f} MB", end="", flush=True)

    def extract_progress(done: int, total: int) -> None:
        if not total:
            return
        percent = int(done * 100 / total)
        if percent == last_extract["value"]:
            return
        last_extract["value"] = percent
        print(f"\r[thorium] 解压 {percent:3d}%  {done}/{total}", end="", flush=True)

    try:
        executable = download_thorium(
            target,
            mirror=args.thorium_mirror,
            progress=download_progress,
            extract_progress=extract_progress,
            workers=args.thorium_workers,
        )
    except ChromiumError as exc:
        print(f"\n[thorium] 失败：{exc}", file=sys.stderr)
        return 1
    print(f"\n[thorium] 已安装：{executable}")
    print("[thorium] 启动 llmFWL 后会优先使用它；首次需要在该独立 profile 登录学习通。")
    return 0


def _download_chromium(args: argparse.Namespace) -> int:
    from pathlib import Path

    from freeocs.chromium import (
        ChromiumError,
        default_dir,
        download_chromium,
        install_from_zip,
    )

    target = Path(args.chromium_dir) if args.chromium_dir else default_dir(portable=args.portable)
    print(f"[chromium] 安装目录：{target}")
    last_percent = {"value": -1}

    def progress(done: int, total: int) -> None:
        if not total:
            return
        percent = int(done * 100 / total)
        if percent == last_percent["value"]:
            return
        last_percent["value"] = percent
        print(
            f"\r[chromium] 下载 {percent:3d}%  {done / 1048576:.1f}/{total / 1048576:.1f} MB",
            end="",
            flush=True,
        )

    try:
        if args.chromium_zip:
            print("[chromium] 从离线 zip 安装…")
            executable = install_from_zip(Path(args.chromium_zip), target)
        else:
            executable = download_chromium(
                target,
                revision=args.chromium_revision,
                workers=args.chromium_workers,
                progress=progress,
            )
    except ChromiumError as exc:
        print(f"\n[chromium] 失败：{exc}", file=sys.stderr)
        return 1
    print(f"\n[chromium] 已安装：{executable}")
    print("启动 llmFWL 后会优先使用它加载扩展；也可设置 FREEOCS_CHROMIUM_DIR 指向该目录。")
    return 0


def _show_fatal(message: str) -> None:
    """Best-effort desktop error dialog before exiting.

    Uses the Win32 message box instead of tkinter so packaged builds can drop
    the whole Tcl/Tk runtime (~7 MB) — it is the only tkinter user in the app.
    """
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, str(message), "llmFWL 启动失败", 0x10)
            return
        except Exception:  # noqa: BLE001 - fall back to stderr
            pass
    print(f"llmFWL 启动失败：{message}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
