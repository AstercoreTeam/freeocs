# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Installer/pack naming and Inno script generation tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts import build_installer, build_packs
from scripts.packaging_common import (
    ALL_MODELS,
    DEFAULT_SETUPS,
    artifact_stem,
    expand_packs,
    expand_setups,
    numeric_version,
)


def _app_tree(tmp_path: Path) -> Path:
    app = tmp_path / "app"
    app.mkdir()
    (app / "llmFWL.exe").write_bytes(b"MZ")
    (app / "_internal").mkdir()
    (app / "_internal" / "python.dll").write_bytes(b"dll")
    (app / "chromium").mkdir()
    (app / "chromium" / "chrome.exe").write_bytes(b"MZ")
    (app / "models").mkdir()
    for name in ALL_MODELS:
        (app / "models" / name).mkdir()
        (app / "models" / name / "model.bin").write_bytes(b"model")
    return app


def test_artifact_names() -> None:
    assert artifact_stem("setup", "1.0.0", "models-asr-tts") == (
        "llmFWL-setup-1.0.0-models-asr-tts"
    )
    assert artifact_stem("pack", "1.0.0", "models-tts") == "llmFWL-pack-1.0.0-models-tts"
    assert artifact_stem("portable", "1.0.0", platform="win-x64") == (
        "llmFWL-portable-1.0.0-win-x64"
    )
    assert artifact_stem("ota", "1.0.0-beta.1") == "llmFWL-ota-1.0.0-beta.1"


def test_numeric_version_for_inno() -> None:
    assert numeric_version("1.0.0") == "1.0.0.0"
    assert numeric_version("1.2.3-beta.4") == "1.2.3.0"
    assert numeric_version("1.2") == "1.2.0.0"


def test_expand_variants() -> None:
    assert expand_setups(["all"]) == list(DEFAULT_SETUPS)
    assert expand_packs(["all"]) == [
        "models-asr-tts",
        "models-asr",
        "models-tts",
        "chromium",
    ]
    with pytest.raises(ValueError):
        expand_setups(["nope"])


def test_pack_sources(tmp_path: Path) -> None:
    app = _app_tree(tmp_path)
    assert [str(item) for item in build_packs.pack_sources("models-asr", app)] == [
        str(Path("models") / "faster-whisper-base")
    ]
    assert [str(item) for item in build_packs.pack_sources("chromium", app)] == ["chromium"]
    result = build_packs.build_pack(
        "models-asr",
        version="1.0.0",
        app_dir=app,
        output_dir=tmp_path / "dist",
        dry_run=True,
    )
    assert result["path"].endswith("llmFWL-pack-1.0.0-models-asr.7z")


def test_iss_fixed_variant_contains_models(tmp_path: Path) -> None:
    app = _app_tree(tmp_path)
    script = build_installer.iss_script(
        "models-asr-tts",
        version="1.0.0",
        app_dir=app,
        output_dir=tmp_path / "dist",
        repo_root=tmp_path,
    )
    assert "DefaultDirName={localappdata}\\Programs\\llmFWL" in script
    assert "PrivilegesRequired=lowest" in script
    assert "AppId={{8F1D3C7A-5B2E-4A6D-9C1F-7E3A2B6D4C90}}" in script
    assert "models\\faster-whisper-base\\*" in script
    assert "models\\kokoclone\\*" in script
    assert "[Components]" not in script
    assert "CreateInputFilePage" not in script


def test_iss_select_variant_has_component_checkboxes(tmp_path: Path) -> None:
    app = _app_tree(tmp_path)
    script = build_installer.iss_script(
        "models-select",
        version="1.0.0",
        app_dir=app,
        output_dir=tmp_path / "dist",
        repo_root=tmp_path,
    )
    assert "[Types]" in script
    assert "[Components]" in script
    assert 'Name: "asr"' in script
    assert 'Name: "tts"' in script
    assert "Components: asr;" in script
    assert "Components: tts;" in script
    assert "CreateInputFilePage" not in script


def test_iss_none_variant_has_pack_page(tmp_path: Path) -> None:
    app = _app_tree(tmp_path)
    script = build_installer.iss_script(
        "models-none",
        version="1.0.0",
        app_dir=app,
        output_dir=tmp_path / "dist",
        repo_root=tmp_path,
    )
    assert "CreateInputFilePage" in script
    assert "CreateExtractionPage" in script
    assert "ExtractPage.Extract" in script
    assert "ArchiveExtraction=full" in script
    assert "models\\faster-whisper-base\\*" not in script
    assert "chromium\\*" in script


def test_build_setup_dry_run_writes_script(tmp_path: Path) -> None:
    app = _app_tree(tmp_path)
    result = build_installer.build_setup(
        "models-none",
        version="1.0.0",
        app_dir=app,
        output_dir=tmp_path / "dist",
        repo_root=tmp_path,
        dry_run=True,
    )
    script_path = Path(str(result["script"]))
    assert script_path.is_file()
    assert "llmFWL-setup-1.0.0-models-none" in script_path.name
    assert result["path"].endswith("llmFWL-setup-1.0.0-models-none.exe")
