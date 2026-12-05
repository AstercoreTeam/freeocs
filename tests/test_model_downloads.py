# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest

from freeocs import model_downloads
from freeocs.model_downloads import ModelDownloadError, ModelDownloadManager


@pytest.fixture(autouse=True)
def _skip_mirror_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    # Most tests assert the deterministic fallback order; probing has its own test.
    monkeypatch.setattr(model_downloads, "probe_mirrors", lambda *args, **kwargs: [])
    # An ambient HF_ENDPOINT would collapse the mirror list to a single "custom"
    # entry; tests that need it set it explicitly.
    monkeypatch.delenv("HF_ENDPOINT", raising=False)


class FakeResponse:
    def __init__(self, content: bytes, error: Exception | None = None) -> None:
        self.content = content
        self.error = error
        self.headers = {"content-length": str(len(content))}

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def raise_for_status(self) -> None:
        if self.error:
            raise self.error

    def iter_bytes(self, chunk_size: int):
        yield self.content[:5]
        yield self.content[5:]


class FakeClient:
    def __init__(self, content: bytes, error: Exception | None = None) -> None:
        self.content = content
        self.error = error
        self.urls: list[str] = []

    def __enter__(self) -> FakeClient:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def stream(self, method: str, url: str) -> FakeResponse:
        assert method == "GET"
        self.urls.append(url)
        return FakeResponse(self.content, self.error)


class FakeOllamaResponse:
    headers: dict[str, str] = {}
    text = ""

    def __enter__(self) -> FakeOllamaResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def raise_for_status(self) -> None:
        return None

    def iter_lines(self):
        yield '{"status":"pulling manifest"}'
        yield '{"status":"downloading","digest":"sha256:test","total":100,"completed":45}'
        yield '{"status":"downloading","digest":"sha256:test","total":100,"completed":100}'
        yield '{"status":"success"}'


class FakeOllamaClient:
    def __init__(self) -> None:
        self.request: tuple[str, str, dict[str, Any]] | None = None

    def __enter__(self) -> FakeOllamaClient:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def stream(self, method: str, url: str, *, json: dict[str, Any]) -> FakeOllamaResponse:
        self.request = (method, url, json)
        return FakeOllamaResponse()


def wait_for_terminal(manager: ModelDownloadManager) -> dict[str, Any]:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        state = manager.status()
        if state["state"] not in {"downloading", "cancelling"}:
            return state
        time.sleep(0.01)
    raise AssertionError("model download did not finish")


def test_download_writes_catalog_files_and_reports_completion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeClient(b"model data")
    monkeypatch.setattr(model_downloads.httpx, "Client", lambda **_: client)
    monkeypatch.setenv("HF_ENDPOINT", "https://mirror.example")
    manager = ModelDownloadManager(tmp_path / "default")
    target = tmp_path / "chosen"

    manager.start("faster-whisper-base", str(target))
    state = wait_for_terminal(manager)

    assert state["state"] == "completed"
    assert state["progress"] == 100
    assert len(client.urls) == 4
    assert (target / "faster-whisper-base" / "model.bin").read_bytes() == b"model data"
    assert not list(target.rglob("*.part"))
    assert all(url.startswith("https://mirror.example/") for url in client.urls)


def test_failed_download_reports_error_and_removes_partial_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeClient(b"", RuntimeError("remote unavailable"))
    monkeypatch.setattr(model_downloads.httpx, "Client", lambda **_: client)
    manager = ModelDownloadManager(tmp_path / "models")
    target = tmp_path / "chosen"

    manager.start("faster-whisper-base", str(target))
    state = wait_for_terminal(manager)

    assert state["state"] == "failed"
    assert "remote unavailable" in state["error"]
    assert not list(target.rglob("*.part"))


class FlakyClient(FakeClient):
    """Official HF times out, the China mirror serves the file."""

    def stream(self, method: str, url: str) -> FakeResponse:
        assert method == "GET"
        self.urls.append(url)
        if "huggingface.co" in url:
            raise model_downloads.httpx.ConnectTimeout("blocked")
        return FakeResponse(self.content)


def test_download_falls_back_to_china_mirror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("HF_ENDPOINT", raising=False)
    client = FlakyClient(b"mirror data")
    monkeypatch.setattr(model_downloads.httpx, "Client", lambda **_: client)
    manager = ModelDownloadManager(tmp_path / "models")
    target = tmp_path / "chosen"

    manager.start("faster-whisper-base", str(target))
    state = wait_for_terminal(manager)

    assert state["state"] == "completed"
    assert (target / "faster-whisper-base" / "model.bin").read_bytes() == b"mirror data"
    assert client.urls[0].startswith("https://huggingface.co/")
    assert client.urls[1].startswith("https://hf-mirror.com/")


def test_auto_probe_orders_fastest_mirror_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FlakyClient(b"mirror data")
    monkeypatch.setattr(model_downloads.httpx, "Client", lambda **_: client)
    monkeypatch.setattr(
        model_downloads,
        "probe_mirrors",
        lambda model, item, mirrors: [
            {"id": "huggingface", "ok": False, "speed": 0},
            {"id": "hf-mirror.com", "ok": True, "speed": 1_000},
            {"id": "hf-mirror.net", "ok": True, "speed": 5_000},
            {"id": "modelscope", "ok": True, "speed": 100},
        ],
    )
    manager = ModelDownloadManager(tmp_path / "models")
    target = tmp_path / "chosen"

    manager.start("faster-whisper-base", str(target))
    state = wait_for_terminal(manager)

    assert state["state"] == "completed"
    assert state["mirror"] == "hf-mirror.net"
    assert state["mirror_speed"] == 5_000
    assert state["mirror_probe"][0]["id"] == "huggingface"
    assert client.urls
    assert all(url.startswith("https://hf-mirror.net/") for url in client.urls)


def test_user_selected_mirror_is_used_exclusively(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeClient(b"modelscope data")
    monkeypatch.setattr(model_downloads.httpx, "Client", lambda **_: client)
    manager = ModelDownloadManager(tmp_path / "models")

    manager.start("faster-whisper-base", str(tmp_path / "target"), mirror="modelscope")
    state = wait_for_terminal(manager)

    assert state["state"] == "completed"
    assert state["mirror"] == "modelscope"
    assert len(client.urls) == 4
    assert all(
        url.startswith(
            "https://www.modelscope.cn/models/Systran/faster-whisper-base/resolve/master/"
        )
        for url in client.urls
    )


def test_modelscope_mirror_is_rejected_for_models_without_one(tmp_path: Path) -> None:
    manager = ModelDownloadManager(tmp_path / "models")

    with pytest.raises(ModelDownloadError, match="不支持下载源"):
        manager.start("kanade", str(tmp_path / "target"), mirror="modelscope")


def test_mirror_preference_is_persisted(tmp_path: Path) -> None:
    manager = ModelDownloadManager(tmp_path / "models")

    assert manager.mirror_preference == "auto"
    assert manager.set_mirror("hf-mirror.net") == "hf-mirror.net"

    reloaded = ModelDownloadManager(tmp_path / "models")
    assert reloaded.mirror_preference == "hf-mirror.net"
    with pytest.raises(ModelDownloadError, match="未知下载源"):
        manager.set_mirror("not-a-mirror")


def test_catalog_exposes_per_model_mirror_support(tmp_path: Path) -> None:
    manager = ModelDownloadManager(tmp_path / "models")

    assert {item["id"] for item in manager.mirror_options()} >= {
        "auto",
        "huggingface",
        "hf-mirror.com",
        "hf-mirror.net",
        "modelscope",
    }
    assert "modelscope" in manager.model_mirror_ids("faster-whisper-base")
    assert "modelscope" not in manager.model_mirror_ids("kanade")
    assert manager.model_mirror_ids("ollama-qwen2.5vl-7b") == ["auto"]


def test_ui_api_exposes_and_saves_mirror_choice(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from freeocs.api import UiApi

    manager = ModelDownloadManager(tmp_path / "models")
    api = UiApi(SimpleNamespace(model_downloads=manager))

    catalog = api.get_model_download_catalog()
    assert catalog["ok"] is True
    assert catalog["mirror"] == "auto"
    assert any(item["id"] == "hf-mirror.net" for item in catalog["mirrors"])
    whisper = next(item for item in catalog["models"] if item["id"] == "faster-whisper-base")
    assert "modelscope" in whisper["mirrors"]

    saved = api.set_model_mirror("hf-mirror.net")
    assert saved == {"ok": True, "mirror": "hf-mirror.net"}


def test_default_endpoints_try_both_china_mirrors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("HF_ENDPOINT", raising=False)

    assert ModelDownloadManager._endpoints() == [
        "https://huggingface.co",
        "https://hf-mirror.com",
        "https://hf-mirror.net",
    ]


def test_unknown_model_is_rejected(tmp_path: Path) -> None:
    manager = ModelDownloadManager(tmp_path / "models")

    with pytest.raises(ModelDownloadError, match="未知模型"):
        manager.start("arbitrary-repository", str(tmp_path))

    with pytest.raises(ModelDownloadError, match="保存目录"):
        manager.start("faster-whisper-base", "")


def test_model_endpoint_must_use_https_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HF_ENDPOINT", "http://mirror.example")

    with pytest.raises(ModelDownloadError, match="HTTPS"):
        ModelDownloadManager._endpoint()

    monkeypatch.setenv("HF_ENDPOINT", "https://user:secret@mirror.example")
    with pytest.raises(ModelDownloadError, match="HTTPS"):
        ModelDownloadManager._endpoint()


def test_cancelled_download_removes_partial_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first_chunk_written = threading.Event()
    release_stream = threading.Event()

    class BlockingResponse(FakeResponse):
        def iter_bytes(self, chunk_size: int):
            yield b"first"
            first_chunk_written.set()
            release_stream.wait(timeout=5)
            yield b"second"

    class BlockingClient(FakeClient):
        def stream(self, method: str, url: str) -> BlockingResponse:
            assert method == "GET"
            return BlockingResponse(b"")

    client = BlockingClient(b"")
    monkeypatch.setattr(model_downloads.httpx, "Client", lambda **_: client)
    manager = ModelDownloadManager(tmp_path / "models")
    target = tmp_path / "chosen"

    manager.start("faster-whisper-base", str(target))
    assert first_chunk_written.wait(timeout=2)
    assert manager.cancel()["state"] == "cancelling"
    release_stream.set()
    state = wait_for_terminal(manager)

    assert state["state"] == "cancelled"
    assert not list(target.rglob("*.part"))
    assert not (target / "faster-whisper-base" / "config.json").exists()


def test_ollama_catalog_entry_pulls_recommended_qwen_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeOllamaClient()
    monkeypatch.setattr(model_downloads.httpx, "Client", lambda **_: client)
    manager = ModelDownloadManager(tmp_path / "models")

    entry = next(item for item in manager.catalog() if item["kind"] == "ollama")
    assert entry["ollama_tag"] == "qwen2.5vl:7b"
    manager.start(entry["id"], "")
    state = wait_for_terminal(manager)

    assert state["state"] == "completed"
    assert state["progress"] == 100
    assert state["kind"] == "ollama"
    assert client.request == (
        "POST",
        "http://127.0.0.1:11434/api/pull",
        {"name": "qwen2.5vl:7b", "stream": True},
    )


def test_ollama_unavailable_reports_startup_guidance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class UnavailableClient(FakeOllamaClient):
        def stream(self, method: str, url: str, *, json: dict[str, Any]) -> FakeOllamaResponse:
            raise model_downloads.httpx.ConnectError("connection refused")

    monkeypatch.setattr(model_downloads.httpx, "Client", lambda **_: UnavailableClient())
    manager = ModelDownloadManager(tmp_path / "models")

    manager.start("ollama-qwen2.5vl-7b", "")
    state = wait_for_terminal(manager)

    assert state["state"] == "failed"
    assert "安装并启动 Ollama" in state["error"]
