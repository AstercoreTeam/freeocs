# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Tests for build_tui version management, clean_build_outputs, and menu rows."""

from __future__ import annotations

from pathlib import Path

from scripts import build_tui


def test_bump_semver() -> None:
    assert build_tui.bump_semver("1.0.0", "patch") == "1.0.1"
    assert build_tui.bump_semver("1.2.9", "minor") == "1.3.0"
    assert build_tui.bump_semver("1.0.0", "keep") == "1.0.0"


def test_update_project_version_updates_both_files(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "llmFWL"\nversion = "1.0.0"\n',
        encoding="utf-8",
    )
    pkg = tmp_path / "freeocs"
    pkg.mkdir()
    (pkg / "__init__.py").write_text('__version__ = "1.0.0"\n', encoding="utf-8")

    assert build_tui.read_current_version(tmp_path) == "1.0.0"
    build_tui.update_project_version("1.2.3", tmp_path)
    assert build_tui.read_current_version(tmp_path) == "1.2.3"
    assert '__version__ = "1.2.3"' in (pkg / "__init__.py").read_text(encoding="utf-8")


def test_clean_build_outputs_only_removes_dist_and_build(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    build_dir = tmp_path / "build"
    data_dir = tmp_path / "data"
    dist_dir.mkdir()
    build_dir.mkdir()
    data_dir.mkdir()
    (dist_dir / "old.zip").write_text("x", encoding="utf-8")
    (data_dir / "keep.txt").write_text("ok", encoding="utf-8")

    removed = build_tui.clean_build_outputs(dist_dir, build_dir)
    assert set(removed) == {dist_dir, build_dir}
    assert not dist_dir.exists()
    assert not build_dir.exists()
    assert data_dir.exists()


def test_menu_state_includes_clean_and_version_rows() -> None:
    state = build_tui.MenuState(chromium_available=False, models=[])
    keys = [row.key for row in state.rows()]
    assert "clean_old" in keys
    assert "version_action" in keys
    state.cycle_version(1)
    assert state.version_action == "patch"
