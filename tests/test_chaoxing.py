# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

from pathlib import Path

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
                "id": "42",
                "url": "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=1",
                "active": True,
            }
        ]

    def set_target(self, tab_id: str) -> dict[str, object]:
        self.target = tab_id
        return {"ok": True}


class FakeLLM:
    def __init__(self, content: str = '{"answers":["B"]}') -> None:
        self.content = content
        self.calls: list[list[dict[str, object]]] = []

    def chat(self, messages, **kwargs):
        self.calls.append(list(messages))
        return ChatResult(message={"role": "assistant", "content": self.content})

    def close(self) -> None:
        return None


def build_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: str = '{"answers":["B"]}'):
    monkeypatch.setenv("FREEOCS_PACKAGES", "source")
    paths = make_paths(tmp_path)
    settings = SettingsStore(paths.settings_file)
    events = EventBus()
    registry = CapabilityRegistry()
    web = FakeWeb()
    llm = FakeLLM(content)
    registry.register_core("web.bridge", web)
    registry.register_provider("fake_llm", "llm.chat", llm, title="fake")
    registry.set_binding("llm.chat", "fake_llm")
    manager = PackageManager(paths, settings, events, registry, web=web)
    manager.load_all()
    host = ModuleHost(manager, events, manager.asset_url)
    host.load()
    return host, manager, web, llm


def test_chaoxing_manifest_uses_browser_bridge(tmp_path: Path, monkeypatch) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        entry = host.get("chaoxing")
        assert entry is not None
        assert entry.available is True
        assert entry.package.manifest.platform == "web"
        assert entry.package.manifest.requires == ["llm.chat", "web.bridge"]
        assert entry.package.manifest.page_agents[0]["matches"] == [
            "*://chaoxing.com/*",
            "*://*.chaoxing.com/*",
            "*://xuexitong.com/*",
            "*://*.xuexitong.com/*",
        ]
        settings = manager.settings.package_values("chaoxing")
        assert settings["auto_submit"] is False
        assert settings["auto_next_chapter"] is True
        assert settings["play_video"] is True
    finally:
        host.close()
        manager.close()


def test_chaoxing_page_agent_and_answer(tmp_path: Path, monkeypatch) -> None:
    host, manager, web, llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("chaoxing")
        poll = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "agent-1",
                "url": "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=1",
                "title": "军事课",
                "mode": "course",
                "has_content": True,
                "__tab_id": "42",
            },
        )
        assert poll["lease"] is True
        assert poll["desired_running"] is True
        assert poll["auto_submit"] is False
        assert web.target == "42"

        other_tab = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "agent-2",
                "url": "https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId=2",
                "mode": "other",
                "has_content": False,
                "__tab_id": "99",
            },
        )
        assert other_tab["lease"] is False
        assert other_tab["desired_running"] is False

        with pytest.raises(ModuleError, match="自动化控制权"):
            host.handle_agent_request(
                "chaoxing",
                "event",
                {
                    "agent_id": "other-agent",
                    "__tab_id": "42",
                    "type": "finished",
                    "message": "伪造完成",
                },
            )
        assert host.state("chaoxing")["running"] is True

        answer = host.handle_agent_request(
            "chaoxing",
            "answer",
            {
                "agent_id": "agent-1",
                "__tab_id": "42",
                "url": "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=1",
                "question": {
                    "id": "q1",
                    "type": "single",
                    "stem": "1 + 1 = ?",
                    "options": [
                        {"key": "A", "text": "1"},
                        {"key": "B", "text": "2"},
                    ],
                    "blanks": 0,
                },
            },
        )
        assert answer["answers"] == ["B"]
        assert llm.calls
        assert host.state("chaoxing")["extra"]["last_answer"] == "B"
    finally:
        host.close()
        manager.close()


def test_chaoxing_accepts_new_content_tab_from_course_page(tmp_path: Path, monkeypatch) -> None:
    host, manager, web, _llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("chaoxing")
        first = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "course-agent",
                "url": "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=1",
                "mode": "course",
                "has_content": True,
                "__tab_id": "42",
            },
        )
        assert first["lease"] is True

        chapter = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "chapter-agent",
                "url": "https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId=2",
                "mode": "chapter",
                "has_content": True,
                "__tab_id": "77",
            },
        )
        assert chapter["lease"] is True
        assert chapter["desired_running"] is True
        assert host.state("chaoxing")["extra"]["target_tab_id"] == "77"

        old = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "course-agent",
                "url": "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=1",
                "mode": "course",
                "has_content": True,
                "__tab_id": "42",
            },
        )
        assert old["lease"] is False
    finally:
        host.close()
        manager.close()


def test_chaoxing_rejects_non_site_and_non_lease_answer(tmp_path: Path, monkeypatch) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("chaoxing")
        with pytest.raises(ModuleError, match="学习通网页"):
            host.handle_agent_request(
                "chaoxing",
                "poll",
                {"client_id": "agent-1", "url": "https://example.com", "has_content": True},
            )
        with pytest.raises(ModuleError, match="自动化控制权"):
            host.handle_agent_request(
                "chaoxing",
                "answer",
                {
                    "agent_id": "other-agent",
                    "url": "https://mooc1.chaoxing.com/work/doHomeWorkNew",
                    "question": {"type": "single", "stem": "题目", "options": []},
                },
            )
    finally:
        host.close()
        manager.close()


def test_chaoxing_storage_roundtrip_and_corruption_protection(
    tmp_path: Path, monkeypatch
) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        module = host.get("chaoxing").module
        module.handle_agent_request(
            "storage-save",
            {"data": {"cx_course_url": "https://mooc2-ans.chaoxing.com/course/1"}},
        )
        loaded = module.handle_agent_request("storage-load", {})
        assert loaded["data"]["cx_course_url"].endswith("/course/1")

        module._storage_path.write_text("{", encoding="utf-8")
        with pytest.raises(ModuleError, match="学习通页面状态"):
            module.handle_agent_request("storage-load", {})
        assert module._storage_path.read_text(encoding="utf-8") == "{"
    finally:
        host.close()
        manager.close()


@pytest.mark.parametrize(
    ("reply", "question_type", "blanks", "expected"),
    [
        ('{"answers":["B"]}', "single", 0, ["B"]),
        ("B", "judge", 0, ["B"]),
        ("答案是 B", "single", 0, ["B"]),
        ('{"answers":["A","C"]}', "multiple", 0, ["A", "C"]),
        ("AC", "multiple", 0, ["A", "C"]),
        ('{"answers":["hello","world"]}', "fill", 2, ["hello", "world"]),
        ("hello\nworld", "fill", 2, ["hello", "world"]),
    ],
)
def test_chaoxing_answer_parser(
    reply: str, question_type: str, blanks: int, expected: list[str]
) -> None:
    from packages.src.chaoxing.backend.module import _parse_answers

    assert _parse_answers(reply, question_type, blanks) == expected


def test_chaoxing_parse_answers_rejects_empty() -> None:
    from packages.src.chaoxing.backend.module import _parse_answers

    with pytest.raises(ModuleError):
        _parse_answers('{"answers":[]}', "single", 0)
