# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""ASR model lookup must follow bundled and downloaded model layouts."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from packages.src.asr_whisper.backend.main import WhisperASR


def _make_api(tmp_path: Path, *, data_model: bool = False, repo_model: bool = False):
    repo = tmp_path / "repo"
    package_dir = repo / "packages" / "src" / "asr_whisper"
    package_dir.mkdir(parents=True)
    data_dir = tmp_path / "data" / "package-data" / "asr_whisper"
    data_dir.mkdir(parents=True)
    if data_model:
        model = data_dir / "models" / "faster-whisper-base"
        model.mkdir(parents=True)
        (model / "model.bin").write_bytes(b"model")
    if repo_model:
        model = repo / "models" / "faster-whisper-base"
        model.mkdir(parents=True)
        (model / "model.bin").write_bytes(b"model")
    return SimpleNamespace(
        data_dir=data_dir,
        package_dir=package_dir,
        settings={},
    )


def test_model_dir_finds_source_checkout_models(tmp_path: Path) -> None:
    api = _make_api(tmp_path, repo_model=True)
    asr = WhisperASR(api)
    assert asr._model_dir() == tmp_path / "repo" / "models" / "faster-whisper-base"


def test_model_dir_prefers_package_data_when_present(tmp_path: Path) -> None:
    api = _make_api(tmp_path, data_model=True, repo_model=True)
    asr = WhisperASR(api)
    assert asr._model_dir() == (
        tmp_path / "data" / "package-data" / "asr_whisper" / "models" / "faster-whisper-base"
    )


def test_model_dir_honours_explicit_setting(tmp_path: Path) -> None:
    api = _make_api(tmp_path, repo_model=True)
    custom = tmp_path / "custom"
    custom.mkdir()
    (custom / "model.bin").write_bytes(b"model")
    api.settings["model_dir"] = str(custom)
    asr = WhisperASR(api)
    assert asr._model_dir() == custom


def test_model_dir_accepts_parent_of_model_folder(tmp_path: Path) -> None:
    api = _make_api(tmp_path, repo_model=True)
    api.settings["model_dir"] = str(tmp_path / "repo" / "models")
    asr = WhisperASR(api)
    assert asr._model_dir() == tmp_path / "repo" / "models" / "faster-whisper-base"
