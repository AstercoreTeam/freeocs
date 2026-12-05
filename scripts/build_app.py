# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Build the llmFWL desktop app with PyInstaller (onedir by default)."""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS_STAGE = ROOT / "build" / "tools"


def _platform() -> str:
    """Return the running platform; tests replace this to simulate other OSes."""
    return sys.platform
_SOURCE_ITEMS = (
    "main.py",
    "pyproject.toml",
    "README.md",
    "LICENSE",
    ".env.example",
    "build.bat",
    "freeocs",
    "assets",
    "web",
    "packages",
    "extension",
    "scripts",
    "tests",
    "docs",
)
_SOURCE_IGNORE = shutil.ignore_patterns(
    "__pycache__",
    "*.pyc",
    "*.pyo",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
    ".venv",
    "dist",
    "*.log",
)


def stage_source_tree(target: Path) -> Path:
    """Copy the editable source tree next to the frozen executable."""
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    for relative in _SOURCE_ITEMS:
        source = ROOT / relative
        if not source.exists():
            continue
        destination = target / relative
        if source.is_dir():
            shutil.copytree(source, destination, dirs_exist_ok=True, ignore=_SOURCE_IGNORE)
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    print(f"[build] 源代码：{target}")
    return target


# Files required to run adb from a bundled platform-tools folder.
_PLATFORM_TOOLS_FILES = {
    "win32": ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"),
    "linux": ("adb",),
}


def platform_tools_files(platform: str | None = None) -> tuple[str, ...]:
    key = platform or ("win32" if _platform() == "win32" else "linux")
    return _PLATFORM_TOOLS_FILES.get(key, ("adb",))


_RESIDUAL_DIR_PATTERNS = (
    "pip-build-*",
    "pip-ephem-*",
    "pip-install-*",
    "pip-target-*",
    "pytest-of-*",
    "torchinductor_execution",
    "tmp*",
)


def cleanup_residual_dirs(root: Path | None = None) -> list[Path]:
    """Remove interrupted pip/pytest/torch temporary directories."""
    base = Path(root or ROOT).resolve()
    removed: list[Path] = []
    candidates: list[Path] = []
    patterns = list(_RESIDUAL_DIR_PATTERNS)
    if os.environ.get("PYTEST_CURRENT_TEST"):
        # Never delete the active pytest temp tree from a test that calls main().
        patterns = [pattern for pattern in patterns if pattern != "pytest-of-*"]
    for pattern in patterns:
        candidates.extend(base.glob(pattern))
    build_dir = base / "build"
    if build_dir.is_dir():
        for pattern in ("freeocs-models-*", "freeocs-chromium-*"):
            candidates.extend(build_dir.glob(pattern))
    for path in candidates:
        if not path.is_dir():
            continue
        shutil.rmtree(path, ignore_errors=True)
        removed.append(path)
    if removed:
        print("[clean] 已清理残留目录：")
        for path in removed:
            print(f"[clean]   {path}")
    return removed


def resolve_platform_tools(explicit: Path | None = None) -> Path | None:
    """Find a platform-tools folder to bundle (adb + Windows USB DLLs)."""
    candidates: list[Path] = []
    if explicit is not None:
        candidates.append(Path(explicit))
    env = os.environ.get("FREEOCS_PLATFORM_TOOLS", "").strip()
    if env:
        candidates.append(Path(env))
    candidates.append(ROOT / "tools")
    found = shutil.which("adb")
    if found:
        candidates.append(Path(found).resolve().parent)
    if _platform() == "win32":
        local = os.environ.get("LOCALAPPDATA", "").strip()
        if local:
            candidates.append(Path(local) / "Android" / "Sdk" / "platform-tools")
    binary = platform_tools_files()[0]
    for candidate in candidates:
        if (candidate / binary).is_file():
            return candidate.resolve()
    return None


def stage_platform_tools(
    source: Path,
    target: Path | None = None,
    *,
    platform: str | None = None,
) -> Path:
    """Copy the adb runtime into the staging folder added to the bundle."""
    target = TOOLS_STAGE if target is None else Path(target)
    target.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for name in platform_tools_files(platform):
        candidate = Path(source) / name
        if candidate.is_file():
            destination = target / name
            if candidate.resolve() != destination.resolve():
                shutil.copy2(candidate, destination)
            copied.append(name)
    if not copied:
        raise SystemExit(f"{source} 中没有 adb 可执行文件，无法打包 Android 工具")
    notice = Path(source) / "NOTICE.txt"
    if notice.is_file():
        destination = target / "NOTICE.txt"
        if notice.resolve() != destination.resolve():
            shutil.copy2(notice, destination)
    return target


def build(
    onefile: bool,
    clean: bool,
    name: str,
    platform_tools: Path | None = None,
    chromium: Path | None = None,
    models: Path | None = None,
    output_dir: Path | None = None,
    bundle_platform_tools: bool = True,
    include_source: bool = False,
    console: bool = False,
) -> Path:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        raise SystemExit("未安装 PyInstaller：uv pip install pyinstaller（或安装 dev extra）") from None
    sep = ";" if _platform() == "win32" else ":"
    dist_dir = Path(output_dir).expanduser().resolve() if output_dir else ROOT / "dist"
    work_dir = dist_dir.parent / "build" / name
    data_dirs = ["web", "packages/dist", "extension/dist"]
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        # A console build keeps one terminal window for the whole session and
        # lets child processes (ffmpeg, ASR helpers) inherit it instead of
        # spawning/flickering their own consoles during testing.
        "--console" if console else "--windowed",
        "--name",
        name,
        "--onefile" if onefile else "--onedir",
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--collect-submodules=webview",
    ]
    icon = ROOT / "assets" / "app.ico"
    if _platform() == "win32" and icon.is_file():
        cmd.extend(["--icon", str(icon)])
    if _platform().startswith("linux"):
        cmd.extend(
            [
                "--hidden-import=webview.platforms.gtk",
                "--hidden-import=gi",
                "--hidden-import=gi.repository.Gtk",
                "--hidden-import=gi.repository.WebKit2",
            ]
        )
    if clean:
        cmd.append("--clean")
    # Optional runtime dependencies are loaded dynamically by plugins.  Collect
    # them explicitly so the packaged app is self-contained (models stay out).
    optional_modules = [
        "faster_whisper", "ctranslate2", "av", "tokenizers",
        "onnxruntime", "rapidocr_onnxruntime", "pyttsx3",
        "kokoro_onnx", "kanade_tokenizer",
        "soundfile", "misaki", "vocos", "safetensors",
        "huggingface_hub", "imageio_ffmpeg", "numpy", "PIL",
        "yaml", "jsonargparse",
    ]
    for module in optional_modules:
        try:
            available = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            available = False
        if available:
            cmd.extend(["--collect-all", module])
    for relative in data_dirs:
        source = ROOT / relative
        if source.exists():
            cmd.extend(["--add-data", f"{source}{sep}{relative}"])
    tools_source = resolve_platform_tools(platform_tools) if bundle_platform_tools else None
    if not bundle_platform_tools:
        print("[build] 按参数跳过 adb 打包")
    elif tools_source is not None:
        staged = stage_platform_tools(tools_source)
        print(f"[build] 打包 Android platform-tools：{tools_source}")
        cmd.extend(["--add-data", f"{staged}{sep}tools"])
    else:
        print("[build] 未找到 platform-tools，跳过 adb 打包（可用 --platform-tools 指定目录）")
    if chromium is not None:
        source = Path(chromium).expanduser().resolve()
        has_binary = any(
            (source / relative).is_file()
            for relative in (
                "chrome-win/chrome.exe",
                "chrome.exe",
                "thorium.exe",
                "supermium.exe",
                "BIN/thorium.exe",
                "chrome-win64/chrome.exe",
                "chrome-linux/chrome",
                "Chromium.app/Contents/MacOS/Chromium",
            )
        )
        if not has_binary:
            raise SystemExit(f"{source} 中没有 Chromium 可执行文件（先运行 --download-chromium）")
        print(f"[build] 打包 Chromium：{source}")
        cmd.extend(["--add-data", f"{source}{sep}tools/chromium"])
    if models is not None:
        source = Path(models).expanduser().resolve()
        if not source.is_dir():
            raise SystemExit(f"模型目录不存在：{source}")
        print(f"[build] 打包模型：{source}")
        cmd.extend(["--add-data", f"{source}{sep}models"])
    # torch is handled by PyInstaller's own hook; collecting it with
    # --collect-all adds headers, tests and build tools that the app never uses.
    for module in ("torch", "torchaudio"):
        try:
            if importlib.util.find_spec(module) is not None:
                cmd.extend(["--hidden-import", module])
        except (ImportError, ValueError):
            pass
    for extra in ("README.md", "LICENSE"):
        source = ROOT / extra
        if source.exists():
            cmd.extend(["--add-data", f"{source}{sep}."])
    cmd.append(str(ROOT / "main.py"))
    print("[build]", " ".join(cmd))
    result = subprocess.run(cmd, cwd=ROOT, check=False)
    if result.returncode != 0:
        raise SystemExit(f"PyInstaller 失败，退出码 {result.returncode}")
    if onefile:
        output = dist_dir / (name + (".exe" if _platform() == "win32" else ""))
        print(f"[build] 单文件：{output}")
    else:
        output = dist_dir / name
        trim_runtime(output)
        if include_source:
            stage_source_tree(output / "source")
        print(f"[build] 目录：{output}")
    return output


def trim_runtime(output: Path) -> None:
    """Remove files collected by PyInstaller that inference never needs."""
    internal = output / "_internal"
    if not internal.is_dir():
        return
    for relative in (
        "torch/test", "torch/include", "torch/bin",
        "share/icons", "share/themes", "onnxruntime/datasets",
    ):
        target = internal / relative
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
    lib = internal / "torch" / "lib"
    if lib.is_dir():
        for pattern in ("*test*.so", "libaoti_custom_ops.so", "libbackend_with_compiler.so"):
            for target in lib.glob(pattern):
                target.unlink(missing_ok=True)


def package_onedir(
    name: str, archive_format: str = "gztar", dist_dir: Path | None = None
) -> Path:
    """Archive the onedir build (tar.gz on Linux, zip for Windows delivery)."""
    base_dir = Path(dist_dir).expanduser().resolve() if dist_dir else ROOT / "dist"
    source = base_dir / name
    if not source.is_dir():
        raise SystemExit(f"未找到构建目录：{source}")
    archive = shutil.make_archive(
        str(base_dir / name),
        archive_format,
        root_dir=source.parent,
        base_dir=name,
    )
    print(f"[build] 压缩包：{archive}")
    print(f"[build] ZIP 链接：{Path(archive).as_uri()}")
    return Path(archive)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建 llmFWL 桌面应用")
    parser.add_argument("--onefile", action="store_true", help="单文件模式（不推荐，启动慢）")
    parser.add_argument("--no-clean", action="store_true", help="不清理 PyInstaller 缓存")
    parser.add_argument(
        "--console",
        action="store_true",
        help="构建带常驻控制台的版本（日志直接输出到终端，推荐自测用）",
    )
    parser.add_argument("--name", default="llmFWL")
    parser.add_argument("--tar", action="store_true", help="Linux 下额外生成 tar.gz")
    parser.add_argument("--zip", action="store_true", help="额外生成 zip（Windows 发布用）")
    parser.add_argument(
        "--platform-tools",
        type=Path,
        default=None,
        help="platform-tools 目录（含 adb.exe）；默认自动查找 FREEOCS_PLATFORM_TOOLS、tools/ 或 PATH",
    )
    parser.add_argument(
        "--chromium",
        type=Path,
        default=None,
        help="把已下载的 Chromium 目录打进 tools/chromium（先用 --download-chromium）",
    )
    parser.add_argument(
        "--models",
        type=Path,
        default=None,
        help="把模型目录（如 data/models）打进 _internal/models",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="输出目录（默认仓库下的 dist/）；空间不足时可指向其他磁盘",
    )
    platform_group = parser.add_mutually_exclusive_group()
    platform_group.add_argument("--linux", action="store_true", help="在 Linux 上构建")
    platform_group.add_argument("--windows", action="store_true", help="在 Windows 上构建")
    args = parser.parse_args(argv)
    cleanup_residual_dirs()
    requested_platform = "windows" if args.windows else "linux" if args.linux else None
    current_platform = "windows" if _platform() == "win32" else "linux" if _platform().startswith("linux") else None
    if requested_platform and requested_platform != current_platform:
        parser.error(f"PyInstaller 不支持跨平台构建；请在 {requested_platform} 主机上运行")
    output = build(
        onefile=args.onefile,
        clean=not args.no_clean,
        name=args.name,
        platform_tools=args.platform_tools,
        chromium=args.chromium,
        models=args.models,
        output_dir=args.output_dir,
        console=args.console,
    )
    dist_dir = args.output_dir.expanduser().resolve() if args.output_dir else ROOT / "dist"
    if args.tar and _platform() != "win32" and output.suffix != ".exe":
        if output.is_dir():
            package_onedir(args.name, "gztar", dist_dir)
    if args.zip:
        package_onedir(args.name, "zip", dist_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
