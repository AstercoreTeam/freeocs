# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from freeocs import model_inventory
from freeocs.model_inventory import (
    describe_installations,
    format_report,
    resolve_model_dir,
    scan_root,
)


def write_model_file(root: Path, relative: str, data: bytes = b"x") -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.fixture(autouse=True)
def _isolate_bundled_models(monkeypatch: pytest.MonkeyPatch) -> None:
    # The developer checkout may contain models/; keep scans deterministic.
    monkeypatch.setattr(model_inventory, "bundled_model_roots", lambda: [])


def test_scan_root_reports_complete_and_partial_models(tmp_path: Path) -> None:
    root = tmp_path / "models"
    write_model_file(root, "faster-whisper-base/model.bin", b"a" * 10)
    for name in ("config.json", "tokenizer.json", "vocabulary.txt"):
        write_model_file(root, f"faster-whisper-base/{name}")
    write_model_file(root, "kanade/config.yaml")
    write_model_file(root, "kanade/model.safetensors", b"")  # empty file is not usable

    found = {item["id"]: item for item in scan_root(root)}

    assert found["faster-whisper-base"]["complete"] is True
    assert found["faster-whisper-base"]["size_bytes"] == 13
    assert found["faster-whisper-base"]["source"] == "download"
    assert found["kanade"]["complete"] is False
    assert found["kanade"]["files_missing"] == ["kanade/model.safetensors"]
    assert "kokoro-en" not in found
    assert "ollama-qwen2.5vl-7b" not in found


def test_scan_root_ignores_missing_directory(tmp_path: Path) -> None:
    assert scan_root(tmp_path / "absent") == []


def test_describe_installations_prefers_user_copy_over_bundled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_root = tmp_path / "data" / "models"
    bundled = tmp_path / "app" / "_internal" / "models"
    write_model_file(user_root, "kokoclone/model/kokoro.onnx", b"user")
    write_model_file(user_root, "kokoclone/voice/voices-v1.0.bin", b"user")
    write_model_file(bundled, "kokoclone/model/kokoro.onnx", b"bundled")
    write_model_file(bundled, "kokoclone/voice/voices-v1.0.bin", b"bundled")
    write_model_file(bundled, "kanade/config.yaml")
    write_model_file(bundled, "kanade/model.safetensors", b"w" * 4)
    monkeypatch.setattr(model_inventory, "bundled_model_roots", lambda: [bundled])

    report = describe_installations(user_root, include_ollama=False)

    by_id = {item["id"]: item for item in report["models"]}
    assert by_id["kokoro-en"]["source"] == "download"
    assert by_id["kanade"]["source"] == "bundled"
    assert by_id["kanade"]["complete"] is True
    assert report["installed_count"] == 2
    assert [item["source"] for item in report["dirs"]] == ["download", "bundled"]


def test_describe_installations_lists_ollama_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {
                "models": [
                    {"name": "qwen2.5vl:7b", "size": 5 * 1024 * 1024},
                    {"model": "llama3:8b", "size": 0},
                    {"name": ""},
                ]
            }

    monkeypatch.setattr(
        model_inventory.httpx, "get", lambda url, timeout, **_kwargs: FakeResponse()
    )

    report = describe_installations(tmp_path / "models")

    ollama = [item for item in report["models"] if item["source"] == "ollama"]
    assert [item["name"] for item in ollama] == ["llama3:8b", "qwen2.5vl:7b"]
    assert report["ollama"]["ok"] is True
    assert report["ollama"]["enabled"] is True
    assert report["total_bytes"] == 5 * 1024 * 1024


def test_describe_installations_survives_unreachable_ollama(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(url: str, timeout: float, **_kwargs: object) -> None:
        raise model_inventory.httpx.ConnectError("connection refused")

    monkeypatch.setattr(model_inventory.httpx, "get", fail)

    report = describe_installations(tmp_path / "models")

    assert report["ollama"]["ok"] is False
    assert "无法连接本地 Ollama" in report["ollama"]["error"]
    assert report["models"] == []


def test_ollama_endpoint_rejects_invalid_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_HOST", "ftp://example.com")

    models, error = model_inventory.fetch_ollama_models()

    assert models == []
    assert "OLLAMA_HOST" in error


def test_resolve_model_dir_anchors_relative_paths(tmp_path: Path) -> None:
    default = tmp_path / "data" / "models"

    assert resolve_model_dir("", default) == default
    assert resolve_model_dir(str(tmp_path / "other"), default) == (tmp_path / "other").resolve()
    assert resolve_model_dir("custom", default) == (tmp_path / "data" / "custom").resolve()


def test_format_report_contains_table_and_totals(tmp_path: Path) -> None:
    root = tmp_path / "models"
    write_model_file(root, "kanade/config.yaml")
    write_model_file(root, "kanade/model.safetensors", b"w" * 2048)

    text = format_report(describe_installations(root, include_ollama=False))

    assert "已安装模型" in text
    assert "Kanade 语音模型" in text
    assert "已安装" in text
    assert "2.0 KB" in text
    assert "合计：1 个可用模型" in text


def test_ui_api_lists_installed_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from freeocs.api import UiApi

    root = tmp_path / "models"
    write_model_file(root, "kanade/config.yaml")
    write_model_file(root, "kanade/model.safetensors", b"w" * 8)
    monkeypatch.setattr(model_inventory, "fetch_ollama_models", lambda **_kwargs: ([], "offline"))
    app = SimpleNamespace(model_downloads=SimpleNamespace(default_dir=root))

    result = UiApi(app).get_installed_models("")

    assert result["ok"] is True
    assert result["models"][0]["id"] == "kanade"
    assert result["installed_count"] == 1


def test_list_models_cli_json_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "models"
    write_model_file(root, "kanade/config.yaml")
    write_model_file(root, "kanade/model.safetensors", b"w" * 8)
    monkeypatch.setattr(
        "freeocs.app.Application._select_paths",
        staticmethod(
            lambda portable, **_kwargs: SimpleNamespace(
                default_model_download_dir=tmp_path / "default"
            )
        ),
    )
    monkeypatch.setattr(model_inventory, "fetch_ollama_models", lambda **_kwargs: ([], ""))

    from main import main

    assert main(["--list-models", "--models-dir", str(root), "--json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["models_dir"] == str(root.resolve())
    assert payload["models"][0]["id"] == "kanade"
    assert payload["models"][0]["complete"] is True
