# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import base64
from pathlib import Path
from types import SimpleNamespace

import pytest

from freeocs.capabilities import CapabilityRegistry
from freeocs.config import SettingsStore
from freeocs.events import EventBus
from freeocs.modules import ModuleHost
from freeocs.packages import PackageManager
from freeocs.sdk import ChatResult, ModuleError

from .helpers import make_paths


class FakeWeb:
    connected = True

    def __init__(self) -> None:
        self.target = ""

    def list_tabs(self) -> list[dict[str, object]]:
        return [
            {
                "id": "77",
                "url": "https://centercourseware.sflep.com/inspire%202/index.html#/1/1-1-1",
                "active": True,
            }
        ]

    def set_target(self, tab_id: str) -> dict[str, object]:
        self.target = tab_id
        return {"ok": True}


class FakeASR:
    def transcribe(self, data, *, filename="", language=None):
        assert data
        return SimpleNamespace(text="hello world", language=language or "en", duration=1.0)


class FakeTTS:
    def synthesize(self, text, *, voice=None, language=None, output_format="mp3"):
        assert text
        return SimpleNamespace(data=b"ID3fake", mime="audio/mpeg", ext="mp3", duration=1.0)


class FakeLLM:
    def __init__(self) -> None:
        self.calls: list[list[dict[str, object]]] = []

    def chat(self, messages, **kwargs):
        self.calls.append(list(messages))
        return ChatResult(message={"role": "assistant", "content": '{"answers":["B"]}'})

    def close(self) -> None:
        return None


def build_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FREEOCS_PACKAGES", "source")
    paths = make_paths(tmp_path)
    settings = SettingsStore(paths.settings_file)
    events = EventBus()
    registry = CapabilityRegistry()
    web = FakeWeb()
    llm = FakeLLM()
    registry.register_core("web.bridge", web)
    registry.register_provider("fake_llm", "llm.chat", llm, title="fake")
    registry.set_binding("llm.chat", "fake_llm")
    registry.register_provider("fake_asr", "media.asr", FakeASR(), title="fake")
    registry.set_binding("media.asr", "fake_asr")
    registry.register_provider("fake_tts", "media.tts", FakeTTS(), title="fake")
    registry.set_binding("media.tts", "fake_tts")
    manager = PackageManager(paths, settings, events, registry, web=web)
    manager.load_all()
    host = ModuleHost(manager, events, manager.asset_url)
    host.load()
    return host, manager, web, llm


def test_welearn_manifest_targets_sflep(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        entry = host.get("welearn")
        assert entry is not None
        assert entry.available is True
        assert entry.package.manifest.name == "WE Learn"
        assert entry.package.manifest.platform == "web"
        assert entry.package.manifest.requires == ["llm.chat", "web.bridge"]
        assert entry.package.manifest.optional_requires == ["media.asr", "media.tts"]
        matches = entry.package.manifest.page_agents[0]["matches"]
        assert "*://centercourseware.sflep.com/*" in matches
        assert "*://welearn.sflep.com/*" in matches
        settings = manager.settings.package_values("welearn")
        assert settings["prefer_official_key"] is True
        assert settings["generic_fallback"] is True
        assert settings["auto_enter_task"] is True
        assert settings["subjective_rewrite"] is True
        assert settings["subjective_max_words"] == 120
        assert settings["auto_advance"] is True
    finally:
        host.close()
        manager.close()


def test_welearn_lease_answer_and_events(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    host, manager, web, llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("welearn")
        assert web.target == "77"
        poll = host.handle_agent_request(
            "welearn",
            "poll",
            {
                "client_id": "agent-1",
                "url": "https://centercourseware.sflep.com/inspire%202/index.html#/1/1-1-1",
                "title": "Unit 1",
                "mode": "et",
                "frame": "child",
                "has_content": True,
                "__tab_id": "77",
            },
        )
        assert poll["lease"] is True
        assert poll["desired_running"] is True
        assert poll["prefer_official_key"] is True

        answer = host.handle_agent_request(
            "welearn",
            "answer",
            {
                "agent_id": "agent-1",
                "__tab_id": "77",
                "url": "https://centercourseware.sflep.com/inspire%202/index.html#/1/1-1-1",
                "question": {
                    "id": "q1",
                    "type": "single",
                    "stem": "What did the speaker say?",
                    "options": [
                        {"key": "A", "text": "Rain."},
                        {"key": "B", "text": "Snow."},
                    ],
                    "blanks": 0,
                },
            },
        )
        assert answer["answers"] == ["B"]
        assert llm.calls
        state = host.state("welearn")
        assert state["extra"]["last_answer"] == "B"
        assert state["stats"]["answered"] == 1

        finished = host.handle_agent_request(
            "welearn",
            "event",
            {
                "agent_id": "agent-1",
                "__tab_id": "77",
                "type": "finished",
                "message": "已填写 3 题，请核对后提交",
            },
        )
        assert finished["ok"] is True
        state = host.state("welearn")
        assert state["running"] is False
        assert state["state"] == "waiting"
    finally:
        host.close()
        manager.close()


def test_welearn_subjective_prompt_asks_for_rewrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, manager, _web, llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("welearn")
        host.handle_agent_request(
            "welearn",
            "poll",
            {
                "client_id": "agent-1",
                "url": "https://course.sflep.com/course/1",
                "has_content": True,
                "__tab_id": "77",
            },
        )
        host.handle_agent_request(
            "welearn",
            "answer",
            {
                "agent_id": "agent-1",
                "__tab_id": "77",
                "url": "https://course.sflep.com/course/1",
                "question": {
                    "type": "short",
                    "stem": "What is your dream?",
                    "subjective": True,
                },
            },
        )
        prompt = str(llm.calls[-1][-1]["content"])
        assert "改写" in prompt
        assert "压缩" in prompt
        assert "不要故意写错" in prompt
    finally:
        host.close()
        manager.close()


def test_welearn_transcribe_and_tts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        encoded = base64.b64encode(b"audio-bytes").decode("ascii")
        result = host.handle_agent_request(
            "welearn", "transcribe", {"audio_base64": encoded, "filename": "a.webm"}
        )
        assert result["text"] == "hello world"
        speech = host.handle_agent_request(
            "welearn", "tts", {"text": "Good morning.", "output_format": "mp3"}
        )
        assert base64.b64decode(speech["audio_base64"]) == b"ID3fake"
        assert speech["mime"] == "audio/mpeg"
    finally:
        host.close()
        manager.close()


def test_welearn_rejects_other_sites_and_foreign_lease(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("welearn")
        with pytest.raises(ModuleError, match="WE Learn 网页"):
            host.handle_agent_request(
                "welearn",
                "poll",
                {"client_id": "agent-1", "url": "https://example.com", "has_content": True},
            )
        host.handle_agent_request(
            "welearn",
            "poll",
            {
                "client_id": "agent-1",
                "url": "https://course.sflep.com/course/1",
                "has_content": True,
                "__tab_id": "77",
            },
        )
        with pytest.raises(ModuleError, match="自动化控制权"):
            host.handle_agent_request(
                "welearn",
                "answer",
                {
                    "agent_id": "agent-2",
                    "__tab_id": "77",
                    "url": "https://course.sflep.com/course/1",
                    "question": {"type": "single", "stem": "题目", "options": []},
                },
            )
    finally:
        host.close()
        manager.close()


def test_welearn_auto_submit_toggle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        module = host.get("welearn").module
        result = module.invoke("set-auto-submit", {"value": True})
        assert result["auto_submit"] is True
        assert manager.settings.package_values("welearn")["auto_submit"] is True
        module.invoke("set-auto-submit", {"value": False})
        assert manager.settings.package_values("welearn")["auto_submit"] is False
    finally:
        host.close()
        manager.close()


def test_welearn_storage_roundtrip_and_corruption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        module = host.get("welearn").module
        module.handle_agent_request(
            "storage-save",
            {"data": {"lastPage": "https://course.sflep.com/course/1"}},
        )
        loaded = module.handle_agent_request("storage-load", {})
        assert loaded["data"]["lastPage"].endswith("/course/1")

        module._storage_path.write_text("{", encoding="utf-8")
        with pytest.raises(ModuleError, match="WE Learn 页面状态"):
            module.handle_agent_request("storage-load", {})
        assert module._storage_path.read_text(encoding="utf-8") == "{"
    finally:
        host.close()
        manager.close()


def test_welearn_new_courseware_embedded_answers_and_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2026 AI 课件：内嵌答案直填、写作范文与提交/清记忆修复的静态回归断言。"""
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        entry = host.get("welearn")
        assert entry is not None
        agent = (entry.package.root / "web" / "page-agent.js").read_text(encoding="utf-8")
        for marker in (
            "function activeCoursewareRoot()",
            "function pageAlreadySubmitted()",
            "function firstSolutionVariant(",
            "function fillEmbeddedAnswers(",
            "function fillWriting(",
            "function writingSampleText(",
            "function reflectionFallbackAnswer(",
            "口语模型作答失败，改用备用口语稿",
            "function autoSubmit(",
            'page.querySelector("article, section, .body, .part_title")',
            'element.closest("[data-submitted]")',
            'root.querySelectorAll(\'input[data-itemtype="input"][data-solution]\')',
            "reflectionFallbackAnswer(textOf(wrapper.parentElement || wrapper))",
            "clearedHandled",
            "await clearHandled()",
            "必须看渲染后文字",
        ):
            assert marker in agent
        clear_block = agent.split("async function clearHandled()", 1)[1].split(
            "// 同一标签页里", 1
        )[0]
        assert "clearClaims();" not in clear_block
    finally:
        host.close()
        manager.close()
