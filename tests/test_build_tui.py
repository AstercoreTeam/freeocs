# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Tests for build_tui version management, clean_build_outputs, and menu rows."""

from __future__ import annotations

from pathlib import Path

from scripts import build_release, build_tui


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


def test_presets_zip_default_installer_full_and_clean_only(tmp_path: Path) -> None:
    models = [{"id": "kokoro-zh", "name": "Kokoro 中文", "size_bytes": 100, "complete": True}]
    state = build_tui.MenuState(chromium_available=True, models=models, output_dir=tmp_path / "dist")

    # Default is fast portable zip without models, Chromium, installer, or OTA.
    assert state.preset == "zip"
    assert state.onefile is False
    assert state.make_zip is True
    assert state.models_enabled is False
    assert state.chromium is False
    assert state.installer is False
    assert state.ota is False

    # Format switch toggles mutually between portable zip and Windows installer (.exe).
    state.cycle_format(1)
    assert state.installer is True
    assert state.make_zip is False
    assert state.onefile is False
    assert state.preset == "custom"

    state.set_preset("installer")
    assert state.installer is True
    assert state.make_zip is False
    assert state.onefile is False
    assert state.models_enabled is False
    # Installer mode allows bundling Chromium and all models without zip or OTA.
    state.set_all(True)
    assert state.installer is True
    assert state.chromium is True
    assert state.models_enabled is True
    assert state.make_zip is False
    state.ota = False
    assert state.ota is False

    state.set_preset("full")
    assert state.chromium is True
    assert state.models_enabled is True
    assert state.make_zip is True
    assert state.installer is True
    assert state.ota is True
    assert state.onefile is False

    state.set_preset("clean_only")
    assert state.clean_only is True
    (tmp_path / "dist").mkdir()
    assert build_tui.run_build(state, assume_yes=True) == 0
    assert not (tmp_path / "dist").exists()


def test_infer_setup_variant_and_release_command() -> None:
    assert build_tui.infer_setup_variant([]) == "models-none"
    assert build_tui.infer_setup_variant(["faster-whisper-base"]) == "models-asr"
    assert build_tui.infer_setup_variant(["kokoro-zh"]) == "models-tts"
    assert build_tui.infer_setup_variant(["faster-whisper-base", "kokoro-zh"]) == "models-asr-tts"

    cmd = build_release.release_command(
        chromium=False,
        model_ids=[],
        make_zip=False,
        onefile=False,
        installer=True,
        setups=["models-none"],
        no_packs=True,
        ota=False,
    )
    assert "--no-zip" in cmd
    assert "--setup" in cmd and "models-none" in cmd
    assert "--no-packs" in cmd
    assert "--no-ota" in cmd
    assert "--onefile" not in cmd
