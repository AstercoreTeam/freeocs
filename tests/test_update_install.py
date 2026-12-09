# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Update/install endpoints: archive detection, verified install, rollback."""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from freeocs import __version__, ota
from freeocs.api import UiApi
from freeocs.capabilities import CapabilityRegistry
from freeocs.config import SettingsStore
from freeocs.events import EventBus
from freeocs.packages import PackageManager
from tests.helpers import ROOT, make_paths, zip_package

FIXTURE = ROOT / "tests" / "fixtures" / "demo_module"


def _repo_tree(root: Path, *, marker: str = "v1") -> Path:
    """A minimal app root: only the content an OTA package may replace."""
    (root / "web").mkdir(parents=True, exist_ok=True)
    (root / "web" / "index.html").write_text(f"<html>{marker}</html>", encoding="utf-8")
    (root / "packages" / "dist").mkdir(parents=True, exist_ok=True)
    return root


def _ota_package(tmp_path: Path, *, version: str = "1.0.1") -> Path:
    source = _repo_tree(tmp_path / "ota-source", marker="v2")
    (source / "packages" / "dist" / "demo-9.9.9.focpkg").write_bytes(b"new")
    destination = tmp_path / f"llmFWL-ota-{version}.zip"
    ota.build_package(source, destination, version=version, notes="测试更新")
    return destination


def _make_app(tmp_path: Path, repo: Path) -> SimpleNamespace:
    paths = make_paths(tmp_path, repo=repo)
    events = EventBus()
    registry = CapabilityRegistry()
    manager = PackageManager(paths, SettingsStore(paths.settings_file), events, registry)
    manager.load_all()
    app = SimpleNamespace(
        paths=paths,
        events=events,
        modules=None,
        packages=manager,
        _window=None,
        _module_windows={},
    )
    app.load_packages = lambda: None
    app._prepare_extensions = lambda: None
    return app


def _api(app: SimpleNamespace) -> UiApi:
    api = UiApi(app)
    api._reload_windows = lambda: None
    return api


def test_inspect_detects_ota_package(tmp_path: Path) -> None:
    repo = _repo_tree(tmp_path / "app")
    api = _api(_make_app(tmp_path, repo))
    result = api.inspect_import_archive(str(_ota_package(tmp_path)))
    assert result["ok"] is True
    assert result["archive_type"] == "ota"
    assert result["version"] == "1.0.1"
    assert result["files"] >= 2
    assert result["compatible"] is True
    assert result["notes"] == "测试更新"


def test_inspect_detects_plugin_package(tmp_path: Path) -> None:
    repo = _repo_tree(tmp_path / "app")
    api = _api(_make_app(tmp_path, repo))
    archive = zip_package(FIXTURE, tmp_path / "demo.focpkg")
    result = api.inspect_import_archive(str(archive))
    assert result["ok"] is True
    assert result["archive_type"] == "package"
    assert result["id"] == "demo_module"
    assert result["compatible"] is True


def test_inspect_rejects_unknown_zip(tmp_path: Path) -> None:
    archive = tmp_path / "random.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("readme.txt", b"hello")
    api = _api(_make_app(tmp_path, _repo_tree(tmp_path / "app")))
    result = api.inspect_import_archive(str(archive))
    assert result["ok"] is False
    assert "ota.json" in result["error"]


def test_ota_install_is_verified_and_rolls_back(tmp_path: Path) -> None:
    repo = _repo_tree(tmp_path / "app")
    api = _api(_make_app(tmp_path, repo))
    package = _ota_package(tmp_path)

    result = api.install_import_archive(str(package))
    assert result["ok"] is True
    assert result["archive_type"] == "ota"
    assert (repo / "web" / "index.html").read_text(encoding="utf-8") == "<html>v2</html>"
    assert (repo / "packages" / "dist" / "demo-9.9.9.focpkg").is_file()
    state = api.get_update_state()
    assert state["ok"] is True
    assert state["installed"]["version"] == "1.0.1"
    assert state["can_rollback"] is True
    # The backup really holds the file that was replaced.
    state_file = tmp_path / "data" / "updates" / "state.json"
    record = json.loads(state_file.read_text(encoding="utf-8"))["installed"]["backup"]
    kept = tmp_path / "data" / "updates" / "backups" / record / "web" / "index.html"
    assert kept.read_text(encoding="utf-8") == "<html>v1</html>"

    rolled = api.rollback_update()
    assert rolled["ok"] is True
    assert (repo / "web" / "index.html").read_text(encoding="utf-8") == "<html>v1</html>"
    assert not (repo / "packages" / "dist" / "demo-9.9.9.focpkg").exists()
    assert api.get_update_state()["can_rollback"] is False


def test_tampered_ota_is_rejected_before_writing(tmp_path: Path) -> None:
    repo = _repo_tree(tmp_path / "app")
    api = _api(_make_app(tmp_path, repo))
    package = _ota_package(tmp_path)
    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(package) as source, zipfile.ZipFile(tampered, "w") as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == "web/index.html":
                data = b"<html>v9</html>"  # same length, different bytes
            target.writestr(info, data)

    result = api.install_import_archive(str(tampered))
    assert result["ok"] is False
    assert "校验失败" in result["error"]
    assert (repo / "web" / "index.html").read_text(encoding="utf-8") == "<html>v1</html>"
    assert api.get_update_state()["installed"] is None


def test_frozen_install_rejects_core_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo_tree(tmp_path / "app")
    api = _api(_make_app(tmp_path, repo))
    source = _repo_tree(tmp_path / "core-source", marker="v2")
    (source / "freeocs").mkdir()
    (source / "freeocs" / "app.py").write_text("VERSION = 2\n", encoding="utf-8")
    package = tmp_path / "core.zip"
    ota.build_package(source, package, version="1.0.1", include_core=True)

    monkeypatch.setattr(ota, "is_frozen", lambda: True)
    preview = api.inspect_import_archive(str(package))
    assert preview["ok"] is True
    assert preview["compatible"] is False
    assert "核心" in preview["compatible_error"]

    result = api.install_import_archive(str(package))
    assert result["ok"] is False
    assert not (repo / "freeocs" / "app.py").exists()


def test_package_install_goes_through_package_manager(tmp_path: Path) -> None:
    repo = _repo_tree(tmp_path / "app")
    app = _make_app(tmp_path, repo)
    api = _api(app)
    archive = zip_package(FIXTURE, tmp_path / "demo.focpkg")

    result = api.install_import_archive(str(archive))
    assert result["ok"] is True
    assert result["archive_type"] == "package"
    assert result["package"]["id"] == "demo_module"

    target = app.paths.packages_dir / "demo_module" / "0.1.0"
    assert (target / "manifest.json").is_file()
    assert (app.paths.packages_dir / "demo_module" / "current").read_text().strip() == "0.1.0"
    registry = json.loads(app.paths.registry_file.read_text(encoding="utf-8"))
    assert "demo_module" in registry["installed"]


def test_installing_builtin_id_is_refused(tmp_path: Path) -> None:
    repo = _repo_tree(tmp_path / "app")
    builtin = zip_package(FIXTURE, repo / "packages" / "dist" / "demo_module-0.1.0.focpkg")
    assert builtin.is_file()
    app = _make_app(tmp_path, repo)
    assert app.packages.packages["demo_module"].builtin is True

    api = _api(app)
    preview = api.inspect_import_archive(str(zip_package(FIXTURE, tmp_path / "demo.focpkg")))
    assert preview["ok"] is True
    assert preview["compatible"] is False
    assert "内置包" in preview["compatible_error"]


def test_update_package_endpoint_rejects_plugin(tmp_path: Path) -> None:
    repo = _repo_tree(tmp_path / "app")
    api = _api(_make_app(tmp_path, repo))
    archive = zip_package(FIXTURE, tmp_path / "demo.focpkg")
    inspected = api.inspect_update_package(str(archive))
    assert inspected["ok"] is False
    assert "OTA" in inspected["error"]
    installed = api.install_update_package(str(archive))
    assert installed["ok"] is False
    assert "OTA" in installed["error"]
    assert not (tmp_path / "data" / "packages" / "demo_module").exists()


def test_can_rollback_is_false_when_backup_is_gone(tmp_path: Path) -> None:
    repo = _repo_tree(tmp_path / "app")
    api = _api(_make_app(tmp_path, repo))
    assert api.install_import_archive(str(_ota_package(tmp_path)))["ok"] is True
    state = api.get_update_state()
    assert state["can_rollback"] is True

    backups = tmp_path / "data" / "updates" / "backups"
    for item in list(backups.iterdir()):
        shutil.rmtree(item)
    assert api.get_update_state()["can_rollback"] is False
    assert api.rollback_update()["ok"] is False


def test_update_state_reports_mode(tmp_path: Path) -> None:
    api = _api(_make_app(tmp_path, _repo_tree(tmp_path / "app")))
    state = api.get_update_state()
    assert state["version"] == __version__
    assert state["frozen"] is False
    assert state["can_core"] is True
    assert state["installed"] is None
    assert state["updates_dir"].endswith("updates")
