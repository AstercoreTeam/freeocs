# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""One-command Windows/Linux release build for llmFWL.

The individual build scripts still work on their own; this script only chains
them in the right order and bundles the optional local assets that a complete
offline package needs:

1. built-in ``packages/dist/*.focpkg``;
2. browser extension bundles in ``extension/dist``;
3. PyInstaller onedir application;
4. Chromium and local models;
5. a ready-to-ship zip in ``dist/``.

Both source-tree model layouts are merged by default:
``models/`` (faster-whisper) and ``data/models/`` (Kokoro/Kanade).
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.packaging_common import (  # noqa: E402
    PACK_VARIANTS,
    SETUP_VARIANTS,
    normalize_version,
)

DIST = ROOT / "dist"
CHROMIUM_LAYOUTS = (
    "chrome-win/chrome.exe",
    "chrome.exe",
    "thorium.exe",
    "BIN/thorium.exe",
    "supermium.exe",
    "chrome-win64/chrome.exe",
    "chrome-linux/chrome",
    "Chromium.app/Contents/MacOS/Chromium",
)
_MODEL_SKIP_SUFFIXES = (".part", ".tmp", ".crdownload", ".lock")

# Models that used to be downloaded on first use.  A packaged release must ship
# them, otherwise speech synthesis fails on machines without internet.
VOCOS_REPO = "charactr/vocos-mel-24khz"
VOCOS_FILES = ("config.yaml", "pytorch_model.bin")
WAVLM_NAME = "wavlm_base_plus.pth"
WAVLM_URL = f"https://download.pytorch.org/torchaudio/models/{WAVLM_NAME}"


def _hf_endpoints() -> tuple[str, ...]:
    import os

    configured = os.environ.get("HF_ENDPOINT", "").strip()
    if configured:
        return (configured,)
    return ("https://huggingface.co", "https://hf-mirror.com", "https://hf-mirror.net")


def _download_file(url: str, target: Path) -> bool:
    import urllib.request

    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    try:
        with urllib.request.urlopen(url, timeout=60) as response, partial.open("wb") as handle:
            shutil.copyfileobj(response, handle, length=1024 * 1024)
        partial.replace(target)
        return True
    except Exception as exc:  # noqa: BLE001 - report and continue the build
        print(f"[release] 下载失败（{url}）：{exc}")
        partial.unlink(missing_ok=True)
        return False


def ensure_tts_runtime_models(staging: Path, sources: list[Path]) -> list[str]:
    """Copy/download the vocoder and WavLM weights into *staging*.

    Both are required for offline speech synthesis; historically they were
    fetched at runtime (Hugging Face / download.pytorch.org), which fails on
    machines without internet.  Prefer existing local copies, then download.
    """
    staging = Path(staging)
    added: list[str] = []

    vocoder = staging / "vocoder"
    if not (vocoder / "pytorch_model.bin").is_file():
        local = next(
            (
                Path(root) / "vocoder"
                for root in sources
                if (Path(root) / "vocoder" / "pytorch_model.bin").is_file()
            ),
            None,
        )
        if local is not None:
            shutil.copytree(local, vocoder, dirs_exist_ok=True)
            added.append("vocoder（本地模型目录）")
        else:
            try:
                from huggingface_hub import hf_hub_download
            except Exception as exc:  # noqa: BLE001 - optional at build time
                print(f"[release] 无法导入 huggingface_hub，跳过 vocoder 下载：{exc}")
            else:
                for endpoint in _hf_endpoints():
                    try:
                        for name in VOCOS_FILES:
                            hf_hub_download(
                                repo_id=VOCOS_REPO,
                                filename=name,
                                local_dir=str(vocoder),
                                endpoint=endpoint,
                                etag_timeout=5,
                            )
                    except Exception as exc:  # noqa: BLE001 - try the next mirror
                        print(f"[release] vocoder 下载失败（{endpoint}）：{exc}")
                        continue
                    if (vocoder / "pytorch_model.bin").is_file():
                        added.append(f"vocoder（{endpoint}）")
                        break

    wavlm = staging / "torch" / "hub" / "checkpoints" / WAVLM_NAME
    if not wavlm.is_file():
        import os

        torch_home = os.environ.get("TORCH_HOME", "").strip()
        cached = Path(torch_home) if torch_home else Path.home() / ".cache" / "torch"
        cached_file = cached / "hub" / "checkpoints" / WAVLM_NAME
        if cached_file.is_file():
            wavlm.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cached_file, wavlm)
            added.append("wavlm（本地缓存）")
        elif _download_file(WAVLM_URL, wavlm):
            added.append("wavlm（download.pytorch.org）")

    return added



def default_model_sources() -> list[Path]:
    """Model directories in merge order (later sources win on conflicts)."""
    from freeocs.paths import build_paths

    candidates = [ROOT / "models", ROOT / "data" / "models"]
    user_models = build_paths(portable=False).models_dir
    if user_models not in candidates:
        candidates.append(user_models)
    return [candidate for candidate in candidates if candidate.is_dir()]


def default_chromium() -> Path | None:
    from freeocs.paths import build_paths

    user_chromium = build_paths(portable=False).data_dir / "chromium"
    for candidate in (ROOT / "data" / "chromium", ROOT / "tools" / "chromium", user_chromium):
        if is_chromium_dir(candidate):
            return candidate
    return None


def is_chromium_dir(path: Path | None) -> bool:
    if path is None or not Path(path).is_dir():
        return False
    return any((Path(path) / relative).is_file() for relative in CHROMIUM_LAYOUTS)


def merge_models(sources: list[Path], target: Path) -> int:
    """Copy several model roots into one staging directory.

    ``copytree`` cannot overlay two directories portably, so copy file by file;
    later sources intentionally override earlier ones.
    """
    target.mkdir(parents=True, exist_ok=True)
    copied = 0
    for source in sources:
        source = Path(source).expanduser().resolve()
        if not source.is_dir():
            raise SystemExit(f"模型目录不存在：{source}")
        for path in source.rglob("*"):
            if not path.is_file() or path.name.endswith(_MODEL_SKIP_SUFFIXES):
                continue
            relative = path.relative_to(source)
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
            copied += 1
    return copied


def _catalog_models():
    from freeocs.model_downloads import MODEL_CATALOG

    return [model for model in MODEL_CATALOG if not model.ollama_tag]


def discover_models(sources: list[Path] | None = None) -> list[dict[str, object]]:
    """Return packageable local models and the files already on disk."""
    roots = [Path(item).expanduser().resolve() for item in (sources or default_model_sources())]
    entries: list[dict[str, object]] = []
    for model in _catalog_models():
        present: list[Path] = []
        size = 0
        for item in model.files:
            for root in roots:
                path = root / item.destination
                if not path.is_file() or path.stat().st_size <= 0:
                    continue
                present.append(path)
                size += path.stat().st_size
                break
        if not present:
            continue
        entries.append(
            {
                "id": model.id,
                "name": model.name,
                "description": model.description,
                "complete": len(present) == len(model.files),
                "files_present": len(present),
                "file_count": len(model.files),
                "size_bytes": size,
                "path": str(present[0].parent),
            }
        )
    return entries


def stage_models_by_id(model_ids: list[str], sources: list[Path], target: Path) -> int:
    """Copy only the catalog files for the selected model IDs."""
    from freeocs.model_downloads import MODEL_CATALOG

    by_id = {model.id: model for model in MODEL_CATALOG}
    roots = [Path(item).expanduser().resolve() for item in sources]
    selected: list[str] = []
    for model_id in model_ids:
        if model_id not in by_id:
            raise SystemExit(f"未知模型：{model_id}")
        if by_id[model_id].ollama_tag:
            raise SystemExit(f"Ollama 模型由 Ollama 管理，不能打进安装包：{model_id}")
        if model_id not in selected:
            selected.append(model_id)
    missing: list[str] = []
    copied = 0
    for model_id in selected:
        for item in by_id[model_id].files:
            source = next(
                (
                    root / item.destination
                    for root in roots
                    if (root / item.destination).is_file()
                    and (root / item.destination).stat().st_size > 0
                ),
                None,
            )
            if source is None:
                missing.append(f"{model_id}/{item.destination}")
                continue
            destination = target / item.destination
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            copied += 1
    if missing:
        raise SystemExit("以下模型文件不存在，无法打包：" + "；".join(missing))
    return copied


def _is_link(path: Path) -> bool:
    target = Path(path)
    return target.is_symlink() or (
        hasattr(target, "is_junction") and target.is_junction()
    )


def stage_linked_chromium(source: Path, target: Path) -> Path:
    """Copy a linked Chromium install before PyInstaller replaces dist/.

    A junction such as ``data/chromium -> dist/.../_internal/tools/chromium``
    points inside the output directory.  PyInstaller deletes that directory
    first, which used to leave the link dangling and silently fall back to
    Edge.  Staging the files makes the build safe.
    """
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)
    return target


def format_size(value: int | float) -> str:
    size = float(value)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return ""


def _size_text(path: Path) -> str:
    if path.is_file():
        value = path.stat().st_size
    elif path.is_dir():
        value = sum(item.stat().st_size for item in path.rglob("*") if item.is_file())
    else:
        return "不存在"
    return format_size(value)


def release_command(
    *,
    chromium: bool,
    model_ids: list[str],
    output_dir: str = "",
    make_zip: bool = True,
    onefile: bool = False,
    executable: str | None = None,
    installer: bool = True,
    setups: list[str] | None = None,
    no_packs: bool = False,
    ota: bool = True,
    only_ota: bool = False,
    only_packages: bool = False,
) -> list[str]:
    """Build the build_release.py argument list for an interactive front-end."""
    command = [executable or sys.executable, str(ROOT / "scripts" / "build_release.py")]
    if only_packages:
        command.append("--only-packages")
        if output_dir.strip():
            command.extend(["--output-dir", output_dir.strip()])
        return command
    if only_ota:
        command.append("--only-ota")
        if output_dir.strip():
            command.extend(["--output-dir", output_dir.strip()])
        return command
    if onefile:
        command.extend(["--onefile", "--no-chromium", "--no-zip"])
    else:
        if not chromium:
            command.append("--no-chromium")
        if not make_zip:
            command.append("--no-zip")
    if model_ids:
        for model_id in model_ids:
            command.extend(["--model-id", model_id])
    else:
        command.append("--no-models")
    if not installer:
        command.append("--no-installer")
    else:
        for setup_variant in setups or []:
            command.extend(["--setup", setup_variant])
        if no_packs:
            command.append("--no-packs")
    if not ota:
        command.append("--no-ota")
    if output_dir.strip():
        command.extend(["--output-dir", output_dir.strip()])
    return command


def build_release(args: argparse.Namespace) -> Path | None:
    from freeocs import __version__ as app_version
    from scripts import build_app, build_extension, build_packages

    version = normalize_version(str(getattr(args, "version", None) or app_version))
    build_app.cleanup_residual_dirs()
    output_dir = Path(args.output_dir).expanduser().resolve() if args.output_dir else DIST
    output_dir.mkdir(parents=True, exist_ok=True)

    if not args.skip_packages:
        print("\n[release] 1/5 构建内置包")
        if build_packages.main([]) != 0:
            raise SystemExit("内置包构建失败")
    else:
        print("\n[release] 1/5 跳过内置包")

    if getattr(args, "only_packages", False):
        print("\n[release] 仅内置包：完成（输出 packages/dist/*.focpkg）")
        return None

    if not args.skip_extension:
        print("\n[release] 2/5 构建浏览器扩展")
        build_extension.build()
    else:
        print("\n[release] 2/5 跳过浏览器扩展")

    if not getattr(args, "no_ota", False):
        from scripts import build_ota

        print("\n[release] 生成 OTA 更新包")
        try:
            ota_result = build_ota.build(version=version, output_dir=output_dir)
            print(
                f"[release] OTA：{ota_result['path']}"
                f"（{ota_result['files']} 个文件，{ota_result['bytes']} B）"
            )
        except Exception as exc:  # noqa: BLE001 - OTA must not block a full build
            if getattr(args, "only_ota", False):
                raise SystemExit(f"OTA 更新包构建失败：{exc}") from exc
            print(f"[release] OTA 构建失败（不影响完整包）：{exc}", file=sys.stderr)

    if getattr(args, "only_ota", False):
        print("\n[release] 仅 OTA 更新包：完成（未构建桌面应用）")
        return None

    chromium: Path | None = None
    if not args.no_chromium:
        chromium = Path(args.chromium).expanduser().resolve() if args.chromium else default_chromium()
        if chromium is not None and not is_chromium_dir(chromium):
            raise SystemExit(f"{chromium} 中没有 Chromium 可执行文件")
        if chromium is None:
            print("[release] 未找到 Chromium，跳过（可用 --chromium 指定）")
        elif args.chromium is None:
            print(f"[release] 自动打包 Chromium：{chromium}")

    model_sources: list[Path] = []
    if not args.no_models:
        model_sources = (
            [Path(item).expanduser().resolve() for item in args.models]
            if args.models
            else default_model_sources()
        )
        if not model_sources:
            print("[release] 未找到本地模型目录，跳过（可用 --models 指定）")

    print("\n[release] 3/5 构建桌面应用")
    staging: Path | None = None
    chromium_staging: Path | None = None
    models_arg: Path | None = None
    chromium_arg = chromium
    try:
        if chromium is not None and _is_link(chromium):
            # Stage next to the build output: ``build/freeocs-*`` is treated as
            # leftover junk and removed by cleanup_residual_dirs(), which can
            # delete an in-progress staging copy mid-build.
            staging_root = output_dir
            staging_root.mkdir(parents=True, exist_ok=True)
            chromium_staging = Path(
                tempfile.mkdtemp(prefix="llmFWL-stage-chromium-", dir=str(staging_root))
            )
            stage_linked_chromium(chromium, chromium_staging)
            chromium_arg = chromium_staging
            print(f"[release] 已复制链接形式的 Chromium：{chromium}")
        if model_sources:
            staging_root = output_dir
            staging_root.mkdir(parents=True, exist_ok=True)
            staging = Path(
                tempfile.mkdtemp(prefix="llmFWL-stage-models-", dir=str(staging_root))
            )
            model_ids = list(getattr(args, "model_id", None) or [])
            if model_ids:
                count = stage_models_by_id(model_ids, model_sources, staging)
                print(
                    f"[release] 按模型选择打包 {len(model_ids)} 项，共 {count} 个文件："
                    + "，".join(model_ids)
                )
            else:
                count = merge_models(model_sources, staging)
                print(
                    f"[release] 合并 {len(model_sources)} 个模型目录，共 {count} 个文件："
                    + "，".join(str(item) for item in model_sources)
                )
            models_arg = staging
            added = ensure_tts_runtime_models(staging, model_sources)
            if added:
                print("[release] 已补齐离线语音模型：" + "，".join(added))
            if not (staging / "vocoder" / "pytorch_model.bin").is_file():
                print(
                    "[release] 警告：模型里没有 vocoder/，打包版首次语音合成需要联网"
                    "下载 Vocos 声码器；把 charactr/vocos-mel-24khz 的 config.yaml 和 "
                    "pytorch_model.bin 放到 models/vocoder/ 后可离线使用"
                )
            if not (
                staging / "torch" / "hub" / "checkpoints" / "wavlm_base_plus.pth"
            ).is_file():
                print(
                    "[release] 警告：模型里没有 torch/hub/checkpoints/wavlm_base_plus.pth，"
                    "打包版首次语音合成会尝试从 download.pytorch.org 下载约 360 MB；"
                    "把它放到 models/torch/hub/checkpoints/ 后可离线使用"
                )
        output = build_app.build(
            onefile=args.onefile,
            clean=not args.no_clean,
            name=args.name,
            chromium=chromium_arg,
            models=models_arg,
            output_dir=output_dir,
            include_source=not args.onefile,
            console=args.console,
        )
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        if chromium_staging is not None:
            shutil.rmtree(chromium_staging, ignore_errors=True)

    archive: Path | None = None
    if args.no_zip:
        print("\n[release] 4/5 跳过压缩包")
    elif output.is_dir():
        print("\n[release] 4/5 生成发布压缩包")
        archive = build_app.package_onedir(
            args.name,
            "zip",
            output_dir,
            archive_name=f"llmFWL-portable-{version}-win-x64",
        )
    else:
        print("\n[release] 4/5 单文件模式，不生成目录压缩包")

    if not getattr(args, "no_installer", False) and output.is_dir():
        if (output / "llmFWL.exe").is_file():
            from scripts import build_installer
            from scripts.packaging_common import expand_packs, expand_setups

            print("\n[release] 构建安装包与离线包")
            packs = (
                []
                if getattr(args, "no_packs", False)
                else expand_packs(getattr(args, "packs", None))
            )
            try:
                build_installer.build_all(
                    expand_setups(getattr(args, "setups", None)),
                    packs,
                    version=version,
                    app_dir=output,
                    output_dir=output_dir,
                )
            except Exception as exc:  # noqa: BLE001
                raise SystemExit(f"安装包构建失败：{exc}") from exc
        else:
            print("[release] 跳过安装包：应用目录中没有 llmFWL.exe")

    print("\n[release] 5/5 完成")
    if output.is_dir():
        print(f"[release] 应用目录：{output}（{_size_text(output)}）")
    else:
        print(f"[release] 可执行文件：{output}（{_size_text(output)}）")
        if output.is_file():
            print(f"[release] EXE 链接：{output.as_uri()}")
    if archive is not None:
        print(f"[release] 发布压缩包：{archive}（{_size_text(archive)}）")
        print(f"[release] ZIP 链接：{archive.as_uri()}")
    if staging is not None:
        print("[release] 临时模型目录已清理")
    return archive


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="llmFWL 一键发布构建（内置包 + 扩展 + PyInstaller + 可选资源 + zip）"
    )
    parser.add_argument("--name", default="llmFWL", help="应用/压缩包名称")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="输出目录（默认仓库 dist/；空间不足时可指向其他磁盘）",
    )
    parser.add_argument("--onefile", action="store_true", help="单文件模式（不推荐）")
    parser.add_argument(
        "--console",
        action="store_true",
        help="带常驻控制台构建（日志直接打印到终端，子进程不再闪窗；自测推荐）",
    )
    parser.add_argument("--no-clean", action="store_true", help="不清理 PyInstaller 缓存")
    parser.add_argument(
        "--version",
        default=None,
        help="发布版本（默认 freeocs.__version__；可写 1.0.0-beta.1）",
    )
    parser.add_argument("--no-zip", action="store_true", help="不生成发布 zip")
    parser.add_argument("--no-ota", action="store_true", help="不生成 OTA 更新包")
    parser.add_argument(
        "--only-ota",
        action="store_true",
        help="只构建内置包 + 扩展 + OTA 更新包，不构建桌面应用/安装包",
    )
    parser.add_argument(
        "--only-packages",
        action="store_true",
        help="只构建 packages/dist/*.focpkg，不构建扩展/应用/安装包",
    )
    parser.add_argument("--no-installer", action="store_true", help="不生成 Inno Setup 安装包")
    parser.add_argument(
        "--setup",
        action="append",
        dest="setups",
        choices=[*SETUP_VARIANTS, "all"],
        help="安装包变体，可重复；默认 all（models-asr-tts / models-select / models-none）",
    )
    parser.add_argument(
        "--pack",
        action="append",
        dest="packs",
        choices=[*PACK_VARIANTS, "all"],
        help="离线包变体，可重复；默认 all",
    )
    parser.add_argument("--no-packs", action="store_true", help="不构建离线包")
    parser.add_argument("--skip-packages", action="store_true", help="跳过内置包构建")
    parser.add_argument("--skip-extension", action="store_true", help="跳过扩展构建")
    parser.add_argument(
        "--models",
        action="append",
        metavar="DIR",
        help="模型目录，可重复；默认合并 models/ 和 data/models/",
    )
    parser.add_argument(
        "--model-id",
        action="append",
        metavar="ID",
        help="只打包指定模型（可重复，如 faster-whisper-base / kokoro-en / kokoro-zh / kanade）",
    )
    parser.add_argument("--no-models", action="store_true", help="不打包模型")
    parser.add_argument("--chromium", type=Path, default=None, help="Chromium 目录")
    parser.add_argument("--no-chromium", action="store_true", help="不打包 Chromium")
    parser.add_argument(
        "--slim",
        action="store_true",
        help="精简包：不打包模型和 Chromium",
    )
    args = parser.parse_args(argv)
    if args.only_ota and args.only_packages:
        parser.error("--only-ota 与 --only-packages 不能同时使用")
    if args.only_ota and args.no_ota:
        parser.error("--only-ota 与 --no-ota 不能同时使用")
    if args.only_packages and args.skip_packages:
        parser.error("--only-packages 与 --skip-packages 不能同时使用")
    if args.slim:
        args.no_models = True
        args.no_chromium = True
    if args.models and args.no_models:
        parser.error("--models 与 --no-models/--slim 不能同时使用")
    if args.model_id and args.no_models:
        parser.error("--model-id 与 --no-models/--slim 不能同时使用")
    if args.models and args.model_id:
        parser.error("--models 与 --model-id 不能同时使用")
    if args.chromium and args.no_chromium:
        parser.error("--chromium 与 --no-chromium/--slim 不能同时使用")

    if sys.platform not in {"win32", "linux"}:
        print("当前只支持在 Windows/Linux 上构建（PyInstaller 不支持跨平台）", file=sys.stderr)
        return 2
    print(f"[release] Python：{sys.executable}")
    print(f"[release] 平台：{sys.platform}")
    try:
        build_release(args)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - top-level build boundary
        print(f"\n[release] 构建失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
