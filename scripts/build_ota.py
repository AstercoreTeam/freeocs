# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Build a minimal OTA update package (frontend + modules + extension).

Unlike the full release zip this contains no models, Chromium or frozen
runtime, so it is small enough to hand out as a patch.  Use ``--include-core``
for source installs, where ``freeocs/`` and ``main.py`` are actually imported.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import freeocs  # noqa: E402
from freeocs import ota  # noqa: E402
from freeocs.packages import _version_key  # noqa: E402

PACKAGE_RE = re.compile(r"^(?P<id>.+)-(?P<version>\d+(?:\.\d+)*)$")


def latest_package_files(root: Path) -> list[str]:
    """Return the newest ``packages/dist/<id>-<version>.focpkg`` per module."""
    folder = root / "packages" / "dist"
    if not folder.is_dir():
        return []
    latest: dict[str, tuple[tuple[int, ...], Path]] = {}
    for path in folder.glob("*.focpkg"):
        match = PACKAGE_RE.match(path.stem)
        if not match:
            continue
        package_id = match.group("id")
        version = match.group("version")
        key = _version_key(version)
        current = latest.get(package_id)
        if current is None or key > current[0]:
            latest[package_id] = (key, path)
    return sorted(path.relative_to(root).as_posix() for _key, path in latest.values())


def build(
    *,
    version: str,
    output_dir: Path,
    min_app_version: str = "",
    notes: str = "",
    include_core: bool = False,
    diff: Path | None = None,
) -> dict[str, object]:
    manifest, _selected = ota.build_manifest(
        ROOT,
        version=version,
        min_app_version=min_app_version,
        notes=notes,
        include_core=include_core,
    )
    keep = set(latest_package_files(ROOT))
    keep.update(
        item["path"]
        for item in manifest["files"]
        if not item["path"].startswith("packages/dist/")
    )
    if diff is not None:
        previous = ota.read_package(diff)
        old = {item.path: item.sha256 for item in previous.files}
        keep = {
            item["path"]
            for item in manifest["files"]
            if item["path"] in keep and old.get(item["path"]) != item["sha256"]
        }
    destination = Path(output_dir) / f"llmFWL-ota-{version}.zip"
    result = ota.build_package(
        ROOT,
        destination,
        version=version,
        min_app_version=min_app_version,
        notes=notes,
        include_core=include_core,
        only=sorted(keep),
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建 llmFWL 最小 OTA 更新包")
    parser.add_argument("--version", default=freeocs.__version__, help="更新包版本（默认当前应用版本）")
    parser.add_argument("--min-app-version", default="", help="要求的最低应用版本")
    parser.add_argument("--notes", default="", help="更新说明")
    parser.add_argument("--output", type=Path, default=None, help="输出文件（默认 dist/llmFWL-ota-<版本>.zip）")
    parser.add_argument(
        "--include-core",
        action="store_true",
        help="同时打包 freeocs/ 与 main.py（仅源码运行需要）",
    )
    parser.add_argument(
        "--diff",
        type=Path,
        default=None,
        help="只打包与该 OTA 包内容不同的文件（用于增量更新）",
    )
    args = parser.parse_args(argv)
    output = args.output or (ROOT / "dist" / f"llmFWL-ota-{args.version}.zip")
    try:
        result = build(
            version=args.version,
            output_dir=output.parent,
            min_app_version=args.min_app_version,
            notes=args.notes,
            include_core=args.include_core,
            diff=args.diff,
        )
    except ota.OtaError as exc:
        print(f"[ota] 构建失败：{exc}", file=sys.stderr)
        return 1
    if output.name != Path(str(result["path"])).name:
        Path(str(result["path"])).replace(output)
        result["path"] = str(output)
    print(f"[ota] {result['version']} -> {result['path']}（{result['files']} 个文件，{result['bytes']} B）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
