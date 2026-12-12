# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""OTA update package tests: build, validate, apply, rollback."""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import pytest

from freeocs import __version__, ota


def _write_tree(root: Path, *, marker: str = "v1") -> Path:
    (root / "web").mkdir(parents=True)
    (root / "web" / "index.html").write_text(f"<html>{marker}</html>", encoding="utf-8")
    (root / "packages" / "dist").mkdir(parents=True)
    (root / "packages" / "dist" / "ucampus-0.1.0.focpkg").write_bytes(b"old-package")
    (root / "extension" / "dist" / "chromium").mkdir(parents=True)
    (root / "extension" / "dist" / "chromium" / "manifest.json").write_text("{}", encoding="utf-8")
    (root / "freeocs").mkdir(parents=True)
    (root / "freeocs" / "app.py").write_text("VERSION = 1\n", encoding="utf-8")
    (root / "main.py").write_text("print('v1')\n", encoding="utf-8")
    return root


def _build(tmp_path: Path, *, include_core: bool = False, version: str = "1.0.1") -> tuple[Path, Path, Path]:
    source = _write_tree(tmp_path / "source", marker="v2")
    (source / "web" / "index.html").write_text("<html>v2</html>", encoding="utf-8")
    (source / "packages" / "dist" / "ucampus-0.2.0.focpkg").write_bytes(b"new-package")
    (source / "freeocs" / "app.py").write_text("VERSION = 2\n", encoding="utf-8")
    destination = tmp_path / f"llmFWL-ota-{version}.zip"
    ota.build_package(
        source,
        destination,
        version=version,
        min_app_version="0.2.0",
        notes="test update",
        include_core=include_core,
    )
    target = _write_tree(tmp_path / "target", marker="v1")
    return source, destination, target


def test_package_roundtrip_content_only(tmp_path: Path) -> None:
    _source, package, target = _build(tmp_path)
    inspected = ota.inspect(package, app_version=__version__, allow_core=False)
    info = inspected["package"]
    assert info["version"] == "1.0.1"
    assert info["files"] >= 3
    assert info["core_files"] == 0
    assert info["compatible"] is True

    result = ota.install(
        package,
        root=target,
        data_dir=tmp_path / "data",
        app_version=__version__,
        allow_core=False,
    )
    assert result["version"] == "1.0.1"
    assert result["restart_required"] is False
    assert (target / "web" / "index.html").read_text(encoding="utf-8") == "<html>v2</html>"
    assert (target / "packages" / "dist" / "ucampus-0.2.0.focpkg").is_file()
    # The old package is left in place: the loader picks the newest version.
    assert (target / "packages" / "dist" / "ucampus-0.1.0.focpkg").is_file()
    assert not (target / "freeocs" / "app.py").read_text(encoding="utf-8").startswith("VERSION = 2")

    state = ota.state(tmp_path / "data")
    assert state["installed"]["version"] == "1.0.1"
    assert state["can_rollback"] is True


def test_install_and_rollback_restores_previous_files(tmp_path: Path) -> None:
    _source, package, target = _build(tmp_path)
    original = (target / "web" / "index.html").read_text(encoding="utf-8")
    ota.install(
        package,
        root=target,
        data_dir=tmp_path / "data",
        app_version=__version__,
        allow_core=False,
    )
    assert (target / "web" / "index.html").read_text(encoding="utf-8") != original

    result = ota.rollback(root=target, data_dir=tmp_path / "data")
    assert result["restored"] >= 3
    assert (target / "web" / "index.html").read_text(encoding="utf-8") == original
    assert not (target / "packages" / "dist" / "ucampus-0.2.0.focpkg").exists()
    assert ota.state(tmp_path / "data")["installed"] is None


def test_core_files_require_source_mode(tmp_path: Path) -> None:
    _source, package, target = _build(tmp_path, include_core=True)
    with pytest.raises(ota.OtaError, match="核心"):
        ota.inspect(package, app_version=__version__, allow_core=False)
    result = ota.install(
        package,
        root=target,
        data_dir=tmp_path / "data",
        app_version=__version__,
        allow_core=True,
    )
    assert result["core"] is True
    assert result["restart_required"] is True
    assert "VERSION = 2" in (target / "freeocs" / "app.py").read_text(encoding="utf-8")


def test_min_app_version_is_enforced(tmp_path: Path) -> None:
    source = _write_tree(tmp_path / "source", marker="v2")
    package = tmp_path / "future.zip"
    ota.build_package(
        source,
        package,
        version="2.0.0",
        min_app_version="9.9.9",
    )
    with pytest.raises(ota.OtaError, match="需要 llmFWL"):
        ota.inspect(package, app_version=__version__, allow_core=False)


def test_tampered_file_is_rejected(tmp_path: Path) -> None:
    _source, package, target = _build(tmp_path)
    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(package) as source_zip, zipfile.ZipFile(tampered, "w") as out:
        for info in source_zip.infolist():
            data = source_zip.read(info.filename)
            if info.filename == "web/index.html":
                data = b"<html>v9</html>"  # same length, different bytes
            out.writestr(info, data)
    with pytest.raises(ota.OtaError, match="校验失败"):
        ota.install(
            tampered,
            root=target,
            data_dir=tmp_path / "data",
            app_version=__version__,
            allow_core=False,
        )
    # Nothing was written when verification failed.
    assert (target / "web" / "index.html").read_text(encoding="utf-8") == "<html>v1</html>"


def test_path_traversal_is_rejected(tmp_path: Path) -> None:
    package = tmp_path / "evil.zip"
    manifest = {
        "format": 1,
        "kind": "llmFWL-ota",
        "version": "1.0.1",
        "files": [{"path": "../evil.txt", "sha256": "0" * 64, "size": 1}],
    }
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("ota.json", json.dumps(manifest))
        archive.writestr("../evil.txt", b"x")
    with pytest.raises(ota.OtaError, match="路径非法|不能包含"):
        ota.read_package(package)


def test_unknown_prefix_is_rejected(tmp_path: Path) -> None:
    package = tmp_path / "bad.zip"
    manifest = {
        "format": 1,
        "kind": "llmFWL-ota",
        "version": "1.0.1",
        "files": [{"path": "models/secret.bin", "sha256": "0" * 64, "size": 1}],
    }
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("ota.json", json.dumps(manifest))
        archive.writestr("models/secret.bin", b"x")
    with pytest.raises(ota.OtaError, match="不允许修改"):
        ota.read_package(package)


def test_latest_package_files_keeps_newest(tmp_path: Path) -> None:
    from scripts.build_ota import latest_package_files

    root = tmp_path / "repo"
    dist = root / "packages" / "dist"
    dist.mkdir(parents=True)
    for name in ("ucampus-0.13.19.focpkg", "ucampus-0.13.20.focpkg", "welearn-0.3.2.focpkg"):
        (dist / name).write_bytes(b"x")
    (dist / "notes.txt").write_text("ignore", encoding="utf-8")
    assert latest_package_files(root) == [
        "packages/dist/ucampus-0.13.20.focpkg",
        "packages/dist/welearn-0.3.2.focpkg",
    ]


def test_update_api_state(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from freeocs.api import UiApi
    from tests.helpers import make_paths

    paths = make_paths(tmp_path)
    app = SimpleNamespace(paths=paths)
    api = UiApi(app)
    result = api.get_update_state()
    assert result["ok"] is True
    assert result["version"] == __version__
    assert result["frozen"] is False
    assert result["can_rollback"] is False
    assert result["updates_dir"].endswith("updates")


def test_update_api_install_and_inspect(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from freeocs.api import UiApi
    from freeocs.events import EventBus
    from tests.helpers import make_paths

    _source, package, target = _build(tmp_path)
    paths = make_paths(tmp_path)
    paths.repo = target
    app = SimpleNamespace(paths=paths, events=EventBus(), modules=None)
    app.load_packages = lambda: None
    app._prepare_extensions = lambda: None
    api = UiApi(app)
    api._reload_windows = lambda: None

    inspected = api.inspect_update_package(str(package))
    assert inspected["ok"] is True
    assert inspected["package"]["version"] == "1.0.1"

    result = api.install_update_package(str(package))
    assert result["ok"] is True
    assert result["version"] == "1.0.1"
    assert result["reload_scheduled"] is True
    assert (target / "web" / "index.html").read_text(encoding="utf-8") == "<html>v2</html>"
    assert api.get_update_state()["can_rollback"] is True


def test_reload_windows_keeps_http_origin(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from freeocs.api import UiApi
    from tests.helpers import make_paths

    class FakeWindow:
        def __init__(self, url: str) -> None:
            self.real_url = url
            self.loaded: list[str] = []

        def load_url(self, url: str) -> None:
            self.loaded.append(url)

    paths = make_paths(tmp_path)
    main = FakeWindow("http://127.0.0.1:9999/index.html")
    console = FakeWindow("http://127.0.0.1:9999/console.html?module=ucampus")
    app = SimpleNamespace(paths=paths, _window=main, _module_windows={"ucampus": console})
    api = UiApi(app)
    api._reload_windows()
    assert main.loaded and main.loaded[0].startswith("http://127.0.0.1:9999/index.html?v=")
    assert console.loaded and "console.html?module=ucampus" in console.loaded[0]


def test_install_keeps_only_recent_backups(tmp_path: Path) -> None:
    _source, package, target = _build(tmp_path)
    data_dir = tmp_path / "data"
    for _index in range(ota.KEEP_BACKUPS + 2):
        ota.install(
            package,
            root=target,
            data_dir=data_dir,
            app_version=__version__,
            allow_core=False,
        )
    backups = [item for item in (data_dir / "updates" / "backups").iterdir() if item.is_dir()]
    assert len(backups) <= ota.KEEP_BACKUPS


def test_build_package_writes_manifest(tmp_path: Path) -> None:
    source = _write_tree(tmp_path / "source", marker="v2")
    package = tmp_path / "out.zip"
    result = ota.build_package(source, package, version="1.2.3", notes="hello")
    assert result["files"] >= 3
    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read("ota.json"))
    assert manifest["version"] == "1.2.3"
    assert manifest["notes"] == "hello"
    assert {item["path"] for item in manifest["files"]} >= {"web/index.html"}
    shutil.rmtree(tmp_path / "source", ignore_errors=True)


def test_resolve_install_root_falls_back_to_data_overlay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _write_tree(tmp_path / "readonly-repo", marker="v1")
    data_dir = tmp_path / "data"
    monkeypatch.setattr(ota, "_dir_writable", lambda _p: False)

    overlay = ota.resolve_install_root(repo, data_dir)
    assert overlay == (data_dir / "ota-root").resolve()
    assert (overlay / "web" / "index.html").read_text(encoding="utf-8") == "<html>v1</html>"
