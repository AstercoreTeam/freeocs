# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Build the external offline packs (models / Chromium) used by the installer."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.packaging_common import (  # noqa: E402
    PACK_VARIANTS,
    artifact_stem,
    expand_packs,
    find_7z,
    normalize_version,
)


def pack_sources(variant: str, app_dir: Path) -> list[Path]:
    """Relative paths (from ``app_dir``) that belong to one pack."""
    if variant not in PACK_VARIANTS:
        raise ValueError(f"未知离线包变体：{variant}")
    kind, models = PACK_VARIANTS[variant]
    if kind == "chromium":
        target = app_dir / "chromium"
        if not target.is_dir():
            raise FileNotFoundError(f"缺少 Chromium 目录：{target}")
        return [Path("chromium")]
    sources = []
    for name in models:
        target = app_dir / "models" / name
        if not target.is_dir():
            raise FileNotFoundError(f"缺少模型目录：{target}")
        sources.append(Path("models") / name)
    return sources


def build_pack(
    variant: str,
    *,
    version: str,
    app_dir: Path,
    output_dir: Path,
    seven_zip: Path | None = None,
    dry_run: bool = False,
) -> dict[str, object]:
    version = normalize_version(version)
    app_dir = Path(app_dir).resolve()
    output_dir = Path(output_dir).resolve()
    sources = pack_sources(variant, app_dir)
    output = output_dir / f"{artifact_stem('pack', version, variant)}.7z"
    if dry_run:
        return {"path": str(output), "sources": [str(item) for item in sources], "bytes": 0}
    tool = seven_zip or find_7z()
    if tool is None:
        raise RuntimeError("未找到 7z.exe；请安装 7-Zip 或设置 SEVEN_ZIP")
    output_dir.mkdir(parents=True, exist_ok=True)
    output.unlink(missing_ok=True)
    command = [
        str(tool),
        "a",
        "-t7z",
        "-m0=lzma2",
        "-mx=9",
        "-mmt=8",
        str(output),
        *[item.as_posix() for item in sources],
    ]
    result = subprocess.run(command, cwd=app_dir, check=False)
    if result.returncode != 0 or not output.is_file():
        raise RuntimeError(f"7-Zip 打包失败（{variant}），退出码 {result.returncode}")
    return {
        "path": str(output),
        "sources": [str(item) for item in sources],
        "bytes": output.stat().st_size,
    }


def build_all(
    variants: list[str] | tuple[str, ...],
    *,
    version: str,
    app_dir: Path,
    output_dir: Path,
    seven_zip: Path | None = None,
    dry_run: bool = False,
) -> list[dict[str, object]]:
    results = []
    for variant in variants:
        result = build_pack(
            variant,
            version=version,
            app_dir=app_dir,
            output_dir=output_dir,
            seven_zip=seven_zip,
            dry_run=dry_run,
        )
        results.append(result)
        size = f"{int(result['bytes']) / 1024 / 1024:.1f} MB"
        print(f"[pack] {variant} -> {result['path']}（{size}）")
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建 llmFWL 离线模型/浏览器包")
    parser.add_argument("--version", default="1.0.0")
    parser.add_argument(
        "--pack",
        action="append",
        dest="packs",
        choices=[*PACK_VARIANTS, "all"],
        help="离线包变体，可重复；默认 all",
    )
    parser.add_argument("--app-dir", type=Path, default=ROOT / "dist" / "llmFWL")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        variants = expand_packs(args.packs)
        build_all(
            variants,
            version=args.version,
            app_dir=args.app_dir,
            output_dir=args.output_dir,
            dry_run=args.dry_run,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[pack] 构建失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
