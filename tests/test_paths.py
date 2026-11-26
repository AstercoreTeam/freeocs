# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

from pathlib import Path

from freeocs import paths as paths_module
from freeocs.paths import build_paths, ensure_writable


def test_portable_paths(tmp_path: Path) -> None:
    paths = build_paths(portable=True, repo=tmp_path).ensure()
    assert paths.config_dir == tmp_path / "data" / "config"
    assert paths.data_dir == tmp_path / "data"
    assert paths.settings_file.parent.is_dir()
    assert paths.packages_dir.is_dir()
    assert paths.web_dir == tmp_path / "web"


def test_default_model_download_directory_is_in_data_dir(tmp_path: Path) -> None:
    paths = build_paths(portable=True, repo=tmp_path)

    assert paths.default_model_download_dir == tmp_path / "data" / "models"


def test_portable_root_can_differ_from_resource_root(tmp_path: Path) -> None:
    paths = build_paths(
        portable=True,
        repo=tmp_path / "resources",
        portable_root=tmp_path / "app",
    ).ensure()

    assert paths.data_dir == tmp_path / "app" / "data"
    assert paths.settings_file.parent == tmp_path / "app" / "data" / "config"
    assert paths.web_dir == tmp_path / "resources" / "web"


def test_app_root_uses_executable_dir_when_frozen(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(paths_module.sys, "frozen", True, raising=False)
    monkeypatch.setattr(paths_module.sys, "executable", str(tmp_path / "FreeOCS.exe"))

    assert paths_module.app_root() == tmp_path


def test_non_portable_paths_have_expected_names() -> None:
    paths = build_paths(portable=False)
    assert paths.settings_file.name == "settings.json"
    assert paths.log_file.name == "freeocs.log"
    assert paths.packages_src_dir.name == "src"


def test_extension_dir_is_not_hidden() -> None:
    paths = build_paths(portable=False)
    assert paths.extension_dir.name == "extensions"
    assert paths.extension_dir.parent.name == "FreeOCS"
    assert not paths.extension_dir.name.startswith(".")


def test_ensure_writable_true(tmp_path: Path) -> None:
    paths = build_paths(portable=True, repo=tmp_path).ensure()
    assert ensure_writable(paths) is True


def test_ensure_writable_detects_denied_write(monkeypatch, tmp_path: Path) -> None:
    paths = build_paths(portable=True, repo=tmp_path).ensure()

    def deny(self, *args, **kwargs):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(Path, "write_text", deny)
    assert ensure_writable(paths) is False
