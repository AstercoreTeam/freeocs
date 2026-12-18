# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from freeocs.capabilities import CapabilityRegistry
from freeocs.config import SettingsStore
from freeocs.events import EventBus
from freeocs.modules import ModuleHost
from freeocs.packages import PackageManager
from freeocs.sdk import ProviderError

from .helpers import make_paths


class _FakeResponse:
    def __init__(self, status_code: int, *, text: str = "", json_data: Any = None) -> None:
        self.status_code = status_code
        self.text = text
        self._json_data = json_data

    def json(self) -> Any:
        if self._json_data is None:
            raise ValueError("not json")
        return self._json_data

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
            response = httpx.Response(self.status_code, request=request, text=self.text)
            raise httpx.HTTPStatusError("error", request=request, response=response)


def _make_provider(settings: dict[str, Any]):
    from packages.src.llm_openai.backend.main import OpenAICompatibleLLM

    api = SimpleNamespace(
        core_settings=SimpleNamespace(
            get=lambda _section, key, default=None: settings.get(key, default)
        )
    )
    return OpenAICompatibleLLM(api)  # type: ignore[arg-type]


def test_llm_404_reports_invalid_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str]] = []

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def post(self, url: str, **kwargs):
            calls.append(("POST", url))
            return _FakeResponse(404, text='{"error":"not found"}')

        def get(self, url: str, **kwargs):
            calls.append(("GET", url))
            return _FakeResponse(401, text='{"error":"invalid_api_key"}')

    monkeypatch.setattr(httpx, "Client", FakeClient)
    provider = _make_provider(
        {
            "base_url": "https://api.example.com/v1",
            "api_key": "sk-bad-key",
            "model": "gpt-4o",
        }
    )

    with pytest.raises(ProviderError) as exc_info:
        provider.chat([{"role": "user", "content": "hi"}])

    err = exc_info.value
    assert err.status == 404
    assert err.retryable is False
    assert "API Key 不可用" in str(err)
    assert "401" in str(err)
    assert "已暂停答题" in str(err)
    assert calls == [
        ("POST", "https://api.example.com/v1/chat/completions"),
        ("GET", "https://api.example.com/v1/models"),
    ]


def test_llm_404_reports_valid_api_key_and_missing_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def post(self, url: str, **kwargs):
            return _FakeResponse(404, text="model not found")

        def get(self, url: str, **kwargs):
            return _FakeResponse(
                200,
                json_data={"data": [{"id": "deepseek-chat"}, {"id": "deepseek-reasoner"}]},
            )

    monkeypatch.setattr(httpx, "Client", FakeClient)
    provider = _make_provider(
        {
            "base_url": "https://api.deepseek.com",
            "api_key": "sk-valid-key",
            "model": "deepseek-nonexistent",
        }
    )

    with pytest.raises(ProviderError) as exc_info:
        provider.chat([{"role": "user", "content": "hi"}])

    msg = str(exc_info.value)
    assert exc_info.value.status == 404
    assert "API Key 可用" in msg
    assert "deepseek-nonexistent" in msg
    assert "deepseek-chat" in msg
    assert "已暂停答题" in msg


def test_llm_404_reports_missing_api_key_for_cloud_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get_called = False

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def post(self, url: str, **kwargs):
            return _FakeResponse(404, text="not found")

        def get(self, url: str, **kwargs):
            nonlocal get_called
            get_called = True
            return _FakeResponse(404)

    monkeypatch.setattr(httpx, "Client", FakeClient)
    provider = _make_provider(
        {
            "base_url": "https://api.example.com/v1",
            "api_key": "",
            "model": "gpt-4o",
        }
    )

    with pytest.raises(ProviderError) as exc_info:
        provider.chat([{"role": "user", "content": "hi"}])

    assert exc_info.value.status == 404
    assert "API Key 未填写" in str(exc_info.value)
    assert get_called is False


def test_llm_404_falls_back_to_v1_models_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    probed: list[str] = []

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def post(self, url: str, **kwargs):
            return _FakeResponse(404, text="route not found")

        def get(self, url: str, **kwargs):
            probed.append(url)
            if url.endswith("/v1/models"):
                return _FakeResponse(403, text="forbidden")
            return _FakeResponse(404, text="not found")

    monkeypatch.setattr(httpx, "Client", FakeClient)
    provider = _make_provider(
        {
            "base_url": "https://api.example.com",
            "api_key": "sk-test",
            "model": "my-model",
        }
    )

    with pytest.raises(ProviderError) as exc_info:
        provider.chat([{"role": "user", "content": "hi"}])

    assert probed == ["https://api.example.com/models", "https://api.example.com/v1/models"]
    assert "API Key 不可用" in str(exc_info.value)
    assert "403" in str(exc_info.value)


def test_module_host_pauses_answering_and_notifies_on_404(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FREEOCS_PACKAGES", "source")

    class Failing404LLM:
        def chat(self, messages, **kwargs):
            raise ProviderError(
                "模型调用返回 HTTP 404：API Key 不可用（鉴权返回 HTTP 401）；已暂停答题",
                provider="llm_openai",
                status=404,
            )

        def close(self) -> None:
            return None

    class FakeWeb:
        connected = True

        def list_tabs(self):
            return [{"id": "42", "url": "https://mooc1.chaoxing.com/work/doHomeWorkNew", "active": True}]

        def set_target(self, tab_id: str):
            return {"ok": True}

    paths = make_paths(tmp_path)
    settings = SettingsStore(paths.settings_file)
    events = EventBus()
    registry = CapabilityRegistry()
    web = FakeWeb()
    registry.register_core("web.bridge", web)
    registry.register_provider("llm_404", "llm.chat", Failing404LLM(), title="404")
    registry.set_binding("llm.chat", "llm_404")
    manager = PackageManager(paths, settings, events, registry, web=web)
    manager.load_all()
    host = ModuleHost(manager, events, manager.asset_url)
    host.load()
    try:
        host.start("chaoxing")
        poll = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "agent-1",
                "url": "https://mooc1.chaoxing.com/work/doHomeWorkNew",
                "mode": "quiz",
                "has_content": True,
                "__tab_id": "42",
            },
        )
        assert poll["lease"] is True

        with pytest.raises(ProviderError, match="API Key 不可用"):
            host.handle_agent_request(
                "chaoxing",
                "answer",
                {
                    "agent_id": "agent-1",
                    "__tab_id": "42",
                    "url": "https://mooc1.chaoxing.com/work/doHomeWorkNew",
                    "question": {
                        "id": "q1",
                        "type": "single",
                        "stem": "1 + 1 = ?",
                        "options": [{"key": "A", "text": "1"}, {"key": "B", "text": "2"}],
                        "blanks": 0,
                    },
                },
            )

        state = host.state("chaoxing")
        assert state["running"] is False
        assert state["state"] == "error"
        assert "API Key 不可用" in state["message"]
        assert "已暂停答题" in state["message"]

        # 下一次轮询通知页面停止继续答题
        after = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "agent-1",
                "url": "https://mooc1.chaoxing.com/work/doHomeWorkNew",
                "mode": "quiz",
                "has_content": True,
                "__tab_id": "42",
            },
        )
        assert after["active"] is False
        assert after["desired_running"] is False
        assert after["lease"] is False

        recent = events.since(0, limit=50)["events"]
        assert any(
            ev.get("package") == "chaoxing"
            and ev.get("level") == "error"
            and "API Key 不可用" in str(ev.get("message", ""))
            for ev in recent
        )
    finally:
        host.close()
        manager.close()


def test_arbitrary_openai_endpoint_with_query_preserved(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def post(self, url: str, headers=None, json=None, **kwargs):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            return _FakeResponse(
                200,
                json_data={
                    "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
                },
            )

    monkeypatch.setattr(httpx, "Client", FakeClient)
    full_url = "https://azure.example.com/openai/deployments/d1/chat/completions?api-version=2024-02-01"
    provider = _make_provider(
        {
            "api_protocol": "auto",
            "base_url": full_url,
            "api_key": "sk-azure",
            "model": "gpt-4o",
        }
    )
    result = provider.chat([{"role": "user", "content": "hello"}])
    assert captured["url"] == full_url
    assert captured["headers"]["Authorization"] == "Bearer sk-azure"
    assert result.message["content"] == "ok"


def test_anthropic_protocol_arbitrary_relay_messages_and_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def post(self, url: str, headers=None, json=None, **kwargs):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            return _FakeResponse(
                200,
                json_data={
                    "id": "msg_1",
                    "role": "assistant",
                    "model": "claude-sonnet-4-5",
                    "stop_reason": "end_turn",
                    "content": [
                        {"type": "thinking", "thinking": "step 1"},
                        {"type": "text", "text": '{"answers":["B"]}'},
                    ],
                    "usage": {
                        "input_tokens": 100,
                        "output_tokens": 25,
                        "cache_read_input_tokens": 20,
                    },
                },
            )

    monkeypatch.setattr(httpx, "Client", FakeClient)
    provider = _make_provider(
        {
            "api_protocol": "anthropic",
            "base_url": "https://relay.example.com/custom-claude",
            "api_key": "sk-custom-relay",
            "model": "claude-sonnet-4-5",
            "temperature": 0.3,
            "max_tokens": 1024,
        }
    )

    result = provider.chat(
        [
            {"role": "system", "content": "You are a tutor."},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Solve this"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
                ],
            },
        ]
    )

    assert captured["url"] == "https://relay.example.com/custom-claude/v1/messages"
    assert captured["headers"]["x-api-key"] == "sk-custom-relay"
    assert captured["headers"]["anthropic-version"] == "2023-06-01"
    assert "Authorization" not in captured["headers"]
    assert captured["json"]["system"] == "You are a tutor."
    assert captured["json"]["max_tokens"] == 1024
    assert captured["json"]["messages"][0]["content"][1] == {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"},
    }
    assert result.message["content"] == '{"answers":["B"]}'
    assert result.message["reasoning_content"] == "step 1"
    assert result.finish_reason == "end_turn"
    assert result.usage["prompt_tokens"] == 120
    assert result.usage["completion_tokens"] == 25
    assert result.usage["total_tokens"] == 145
    assert result.usage["prompt_cache_hit_tokens"] == 20


def test_auto_protocol_detection_and_anthropic_404_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str, dict[str, str]]] = []

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def post(self, url: str, headers=None, **kwargs):
            calls.append(("POST", url, dict(headers or {})))
            if "openrouter" in url:
                return _FakeResponse(
                    200,
                    json_data={"choices": [{"message": {"role": "assistant", "content": "hi"}}]},
                )
            return _FakeResponse(404, text='{"type":"error","error":{"type":"not_found_error"}}')

        def get(self, url: str, headers=None, **kwargs):
            calls.append(("GET", url, dict(headers or {})))
            return _FakeResponse(401, text="invalid x-api-key")

    monkeypatch.setattr(httpx, "Client", FakeClient)

    # OpenRouter serving Claude stays on OpenAI protocol under auto mode
    openrouter = _make_provider(
        {
            "api_protocol": "auto",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key": "sk-or-v1-123",
            "model": "anthropic/claude-3.5-sonnet",
        }
    )
    assert openrouter.chat([{"role": "user", "content": "hi"}]).message["content"] == "hi"
    assert calls[0][1] == "https://openrouter.ai/api/v1/chat/completions"

    # Full /messages URL auto-detects Anthropic and probes /models with x-api-key on 404
    calls.clear()
    anthropic_relay = _make_provider(
        {
            "api_protocol": "auto",
            "base_url": "https://proxy.example.com/v1/messages?route=main",
            "api_key": "sk-ant-bad",
            "model": "claude-3-5-sonnet",
        }
    )
    with pytest.raises(ProviderError) as exc_info:
        anthropic_relay.chat([{"role": "user", "content": "hi"}])

    assert exc_info.value.status == 404
    assert "API Key 不可用" in str(exc_info.value)
    assert calls[0][1] == "https://proxy.example.com/v1/messages?route=main"
    assert calls[0][2]["x-api-key"] == "sk-ant-bad"
    assert calls[1][0] == "GET"
    assert calls[1][1] == "https://proxy.example.com/v1/models?route=main"
    assert calls[1][2]["x-api-key"] == "sk-ant-bad"


def test_settings_store_supports_api_protocol(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.json")
    assert store.core_get("llm", "api_protocol") == "auto"
    store.save_section("llm", {"api_protocol": "anthropic", "base_url": "https://api.anthropic.com"})
    assert store.core_get("llm", "api_protocol") == "anthropic"
    assert store.summary()["llm"]["api_protocol"] == "anthropic"
