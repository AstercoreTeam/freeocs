# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from freeocs import model_inventory
from freeocs.api import UiApi
from freeocs.model_downloads import ModelDownloadManager
from freeocs.onboarding import OnboardingStore

from .helpers import make_paths


class FakeChromium:
    def installed(self) -> None:
        return None

    def status(self) -> dict[str, Any]:
        return {"state": "idle", "percent": 0}


def make_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[UiApi, Any]:
    paths = make_paths(tmp_path)
    app = SimpleNamespace(
        paths=paths,
        model_downloads=ModelDownloadManager(paths.default_model_download_dir),
        chromium=FakeChromium(),
        onboarding=OnboardingStore(paths.data_dir / "onboarding.json"),
        settings=SimpleNamespace(core_get=lambda section, key, default=None: default),
    )
    monkeypatch.setattr(model_inventory, "bundled_model_roots", lambda: [])
    monkeypatch.setattr(
        "freeocs.api._ollama_state",
        lambda: {
            "installed": False,
            "path": "",
            "running": False,
            "endpoint": "http://127.0.0.1:11434",
            "error": "offline",
            "models": [],
        },
    )
    return UiApi(app), app


def write_model_file(root: Path, relative: str, data: bytes = b"x") -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_onboarding_store_completes_and_resets(tmp_path: Path) -> None:
    store = OnboardingStore(tmp_path / "onboarding.json")

    assert store.completed is False
    data = store.complete({"chromium": True, "asr": False, "tts": True})
    assert data["completed"] is True
    assert data["choices"] == {
        "chromium": True,
        "asr": False,
        "tts": True,
        "llm": "",
        "skipped": False,
    }
    assert json.loads((tmp_path / "onboarding.json").read_text(encoding="utf-8"))["completed"]

    store.reset()
    assert store.completed is False


def test_onboarding_detects_windows_and_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    api, app = make_api(tmp_path, monkeypatch)

    result = api.get_onboarding()

    assert result["ok"] is True
    assert result["required"] is True
    assert result["is_windows"] is True
    assert result["defaults"] == {"chromium": True, "asr": True, "tts": True}
    assert result["models"]["asr"]["id"] == "faster-whisper-base"
    assert result["defaults"]["tts"] is True
    assert app.onboarding.completed is False


def test_onboarding_marks_installed_models_and_chromium(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    api, app = make_api(tmp_path, monkeypatch)
    root = app.paths.default_model_download_dir
    write_model_file(root, "faster-whisper-base/model.bin")
    for name in ("config.json", "tokenizer.json", "vocabulary.txt"):
        write_model_file(root, f"faster-whisper-base/{name}")
    write_model_file(root, "kokoclone/model/kokoro.onnx")
    write_model_file(root, "kokoclone/voice/voices-v1.0.bin")
    write_model_file(root, "kokoclone/model/kokoro-v1.1-zh.onnx")
    write_model_file(root, "kokoclone/voice/voices-v1.1-zh.bin")
    write_model_file(root, "kokoclone/model/config-v1.1-zh.json")
    app.chromium.installed = lambda: Path("C:/chromium/chrome.exe")  # type: ignore[method-assign]

    result = api.get_onboarding()

    assert result["defaults"] == {"chromium": False, "asr": False, "tts": False}
    assert result["models"]["asr"]["installed"] is True
    assert result["models"]["tts"]["installed"] is True
    assert result["chromium"]["installed"] is True


def test_onboarding_non_windows_does_not_preselect_chromium(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    api, _ = make_api(tmp_path, monkeypatch)

    result = api.get_onboarding()

    assert result["is_windows"] is False
    assert result["defaults"]["chromium"] is False


def test_onboarding_reports_ollama_and_deepseek_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api, _ = make_api(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "freeocs.api._ollama_state",
        lambda: {
            "installed": True,
            "path": "C:/Ollama/ollama.exe",
            "running": True,
            "endpoint": "http://127.0.0.1:11434",
            "error": "",
            "models": ["qwen2.5vl:7b"],
        },
    )

    result = api.get_onboarding()

    assert result["llm"]["ollama"]["installed"] is True
    assert result["llm"]["ollama"]["running"] is True
    assert result["llm"]["recommended"] == "ollama"
    assert result["llm"]["deepseek"]["base_url"] == "https://api.deepseek.com"
    assert result["llm"]["has_api_key"] is False


def test_complete_onboarding_records_llm_choice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api, app = make_api(tmp_path, monkeypatch)

    result = api.complete_onboarding({"llm": "cloud", "skipped": False})

    assert result["ok"] is True
    assert result["onboarding"]["choices"]["llm"] == "cloud"
    assert app.onboarding.completed is True


def test_complete_onboarding_accepts_json_string_and_marks_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api, app = make_api(tmp_path, monkeypatch)

    result = api.complete_onboarding('{"chromium": true, "skipped": false}')

    assert result["ok"] is True
    assert result["onboarding"]["choices"]["chromium"] is True
    assert app.onboarding.completed is True
    assert api.get_onboarding()["required"] is False
    assert api.reset_onboarding()["required"] is True
    assert app.onboarding.completed is False
