# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import json
from pathlib import Path

import pytest

from freeocs.capabilities import CapabilityRegistry
from freeocs.config import SettingsStore
from freeocs.events import EventBus
from freeocs.modules import ModuleHost
from freeocs.packages import PackageManager
from freeocs.sdk import ChatResult, ModuleError

from .helpers import make_paths

PAGE = "https://stu.oneclass.cn/plan/exercise?id=677&week=0"


class FakeWeb:
    connected = True

    def __init__(self) -> None:
        self.target = ""

    def list_tabs(self) -> list[dict[str, object]]:
        return [
            {
                "id": "88",
                "url": "https://stu.oneclass.cn/plan/index",
                "active": True,
            }
        ]

    def set_target(self, tab_id: str) -> dict[str, object]:
        self.target = tab_id
        return {"ok": True}


class FakeLLM:
    def __init__(self, replies: list[str] | None = None) -> None:
        self.replies = list(replies or ['{"answers":["B"]}'])
        self.calls: list[list[dict[str, object]]] = []

    def chat(self, messages, **kwargs):
        self.calls.append(list(messages))
        reply = self.replies.pop(0) if self.replies else '{"answers":["B"]}'
        return ChatResult(message={"role": "assistant", "content": reply})

    def close(self) -> None:
        return None


def build_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replies=None):
    monkeypatch.setenv("FREEOCS_PACKAGES", "source")
    paths = make_paths(tmp_path)
    settings = SettingsStore(paths.settings_file)
    events = EventBus()
    registry = CapabilityRegistry()
    web = FakeWeb()
    llm = FakeLLM(replies)
    registry.register_core("web.bridge", web)
    registry.register_provider("fake_llm", "llm.chat", llm, title="fake")
    registry.set_binding("llm.chat", "fake_llm")
    manager = PackageManager(paths, settings, events, registry, web=web)
    manager.load_all()
    host = ModuleHost(manager, events, manager.asset_url)
    host.load()
    return host, manager, web, llm


def lease(host, client: str = "agent-1") -> dict:
    return host.handle_agent_request(
        "oneclass",
        "poll",
        {
            "client_id": client,
            "url": PAGE,
            "title": "学生端",
            "mode": "exercise",
            "frame": "top",
            "has_content": True,
            "__tab_id": "88",
        },
    )


def test_oneclass_manifest_and_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        entry = host.get("oneclass")
        assert entry is not None
        assert entry.available is True
        manifest = entry.package.manifest
        assert manifest.name == "OneClass"
        assert manifest.type == "module"
        assert manifest.requires == ["llm.chat", "web.bridge"]
        assert manifest.optional_requires == ["media.asr"]
        assert "*://oneclass.cn/*" in manifest.page_agents[0]["matches"]
        assert "*://stu.oneclass.cn/*" in manifest.page_agents[0]["matches"]
        assert "oneclass.cn" in manifest.web["allowed_hosts"]
        assert manifest.settings[0]["title"] == "OneClass"
        values = manager.settings.package_values("oneclass")
        assert values["auto_submit"] is False
        assert values["auto_advance"] is True
        assert values["auto_next_week"] is True
        assert values["auto_enter"] is True
        assert values["week_policy"] == "current"
        assert "max_exercises" not in values, "练习上限已去掉，不应该再有这个设置项"
        assert values["prefer_transcript"] is True
    finally:
        host.close()
        manager.close()


def test_oneclass_lease_and_target_tab(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, manager, web, _llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("oneclass")
        assert web.target == "88"
        poll = lease(host)
        assert poll["lease"] is True
        assert poll["desired_running"] is True
        assert poll["auto_submit"] is False
        assert poll["auto_next_week"] is True
        assert poll["week_policy"] == "current"
        assert poll["prefer_transcript"] is True
        assert "remaining" not in poll and "max_exercises" not in poll

        other = host.handle_agent_request(
            "oneclass",
            "poll",
            {
                "client_id": "agent-2",
                "url": "https://stu.oneclass.cn/plan/index",
                "has_content": True,
                "__tab_id": "99",
            },
        )
        assert other["lease"] is False
    finally:
        host.close()
        manager.close()


def test_oneclass_rejects_foreign_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("oneclass")
        with pytest.raises(ModuleError):
            host.handle_agent_request(
                "oneclass",
                "poll",
                {
                    "client_id": "agent-1",
                    "url": "https://evil.example.com/plan/index",
                    "has_content": True,
                    "__tab_id": "88",
                },
            )
    finally:
        host.close()
        manager.close()


def test_oneclass_cloze_uses_selects_or_virtual_drag() -> None:
    """选词填空：有下拉就写 select，没有下拉才用虚拟鼠标拖词条。"""
    agent = (Path(__file__).resolve().parent.parent / "packages/src/oneclass/web/page-agent.js").read_text(
        encoding="utf-8"
    )
    assert 'qsa("#blankDropzone .blank_select")' in agent
    assert "dragCloze" in agent
    assert "virtualDrag" in agent
    # jQuery UI 需要的三个属性，少一个拖动就落不了地
    assert 'Object.defineProperty(event, "pageX"' in agent
    assert 'Object.defineProperty(event, "pageY"' in agent
    assert 'Object.defineProperty(event, "which"' in agent
    # 拖不动时退回写 .txt，保证 submit() 读得到
    assert '<div class="txt">' in agent
    # 拖拽构建没有 .blank_select，读取题目时两种空位都要认
    assert "!selects.length && !blanks.length" in agent


def test_oneclass_week_switch_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("oneclass")
        lease(host)
        host.handle_agent_request(
            "oneclass",
            "event",
            {
                "agent_id": "agent-1",
                "__tab_id": "88",
                "type": "week_switch",
                "from_week": 0,
                "to_week": 1,
            },
        )
        state = host.state("oneclass")
        assert state["state"] == "running"
        assert "第 1 周已完成" in state["message"]
        assert "第 2 周" in state["message"]
    finally:
        host.close()
        manager.close()


def test_oneclass_choice_answer_and_filled_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, manager, _web, llm = build_host(
        tmp_path, monkeypatch, ['{"answers":["C","A"]}']
    )
    try:
        host.start("oneclass")
        lease(host)
        answer = host.handle_agent_request(
            "oneclass",
            "answer",
            {
                "agent_id": "agent-1",
                "__tab_id": "88",
                "url": PAGE,
                "task": {
                    "kind": "choice",
                    "title": "阅读理解",
                    "material": "Passage about organic food.",
                    "questions": [
                        {
                            "stem": "What is the dilemma?",
                            "options": [
                                {"key": "A", "text": "Taste"},
                                {"key": "C", "text": "Price"},
                            ],
                        },
                        {
                            "stem": "What does science say?",
                            "options": [
                                {"key": "A", "text": "Uncertain"},
                                {"key": "B", "text": "Clear"},
                            ],
                        },
                    ],
                },
            },
        )
        assert answer["answers"] == ["C", "A"]
        prompt = str(llm.calls[-1][-1]["content"])
        assert "阅读理解" in prompt
        assert '"answers"' in prompt
        state = host.state("oneclass")
        assert state["extra"]["last_answer"] == "C, A"

        host.handle_agent_request(
            "oneclass",
            "event",
            {
                "agent_id": "agent-1",
                "__tab_id": "88",
                "type": "filled",
                "exercise_id": "681",
                "title": "阅读理解",
                "kind": "choice",
                "count": 2,
                "answers": "C A",
            },
        )
        state = host.state("oneclass")
        assert state["state"] == "waiting"
        assert state["stats"]["exercises"] == 1
        assert state["stats"]["filled"] == 2
        assert "阅读理解" in state["message"]
    finally:
        host.close()
        manager.close()


def test_oneclass_matching_and_cloze_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, manager, _web, _llm = build_host(
        tmp_path,
        monkeypatch,
        [
            '{"answers":["B","A"]}',
            '{"answers":["available","earned","effect"]}',
        ],
    )
    try:
        host.start("oneclass")
        lease(host)
        matching = host.handle_agent_request(
            "oneclass",
            "answer",
            {
                "agent_id": "agent-1",
                "__tab_id": "88",
                "url": PAGE,
                "task": {
                    "kind": "matching",
                    "title": "段落匹配",
                    "choices": [
                        {"key": "A", "text": "Paragraph A"},
                        {"key": "B", "text": "Paragraph B"},
                    ],
                    "questions": [{"stem": "Statement 1"}, {"stem": "Statement 2"}],
                },
            },
        )
        assert matching["answers"] == ["B", "A"]

        cloze = host.handle_agent_request(
            "oneclass",
            "answer",
            {
                "agent_id": "agent-1",
                "__tab_id": "88",
                "url": PAGE,
                "task": {
                    "kind": "cloze",
                    "title": "选词填空",
                    "material": "Capitalists __1__ every ounce of surplus.",
                    "words": ["available", "earned", "effect", "squeezed"],
                    "blanks": 3,
                },
            },
        )
        assert cloze["answers"] == ["available", "earned", "effect"]
    finally:
        host.close()
        manager.close()


def test_oneclass_cloze_rejects_words_outside_bank(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, manager, _web, llm = build_host(
        tmp_path,
        monkeypatch,
        ['{"answers":["invented","earned","effect"]}', '{"answers":["invented","earned","effect"]}'],
    )
    try:
        host.start("oneclass")
        lease(host)
        with pytest.raises(ModuleError):
            host.handle_agent_request(
                "oneclass",
                "answer",
                {
                    "agent_id": "agent-1",
                    "__tab_id": "88",
                    "url": PAGE,
                    "task": {
                        "kind": "cloze",
                        "title": "选词填空",
                        "material": "x __1__ y",
                        "words": ["available", "earned", "effect"],
                        "blanks": 3,
                    },
                },
            )
        assert len(llm.calls) == 2
    finally:
        host.close()
        manager.close()


def test_oneclass_translation_and_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    essay = (
        "Robots will change campus life in many ways. They can deliver books, "
        "guide visitors and help students with daily tasks. We should use them "
        "carefully and keep learning how to work with them."
    )
    host, manager, _web, _llm = build_host(
        tmp_path,
        monkeypatch,
        ['{"text":"China has an old saying that a teacher for one day is a father for life."}', json.dumps({"text": essay})],
    )
    try:
        host.start("oneclass")
        lease(host)
        translation = host.handle_agent_request(
            "oneclass",
            "answer",
            {
                "agent_id": "agent-1",
                "__tab_id": "88",
                "url": PAGE,
                "task": {
                    "kind": "translation",
                    "title": "翻译",
                    "material": "中国有句老话：一日为师，终身为父。",
                },
            },
        )
        assert translation["text"].startswith("China has an old saying")

        writing = host.handle_agent_request(
            "oneclass",
            "answer",
            {
                "agent_id": "agent-1",
                "__tab_id": "88",
                "url": PAGE,
                "task": {
                    "kind": "writing",
                    "title": "作文",
                    "material": "Write about robots on campus.",
                    "min_words": 30,
                    "max_words": 60,
                },
            },
        )
        assert writing["text"] == essay
    finally:
        host.close()
        manager.close()


def test_oneclass_stop_semantics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("oneclass")
        lease(host)
        host.stop("oneclass")
        state = host.state("oneclass")
        assert state["state"] == "stopping"
        poll = lease(host)
        assert poll["active"] is False
        assert poll["stopping"] is True
        host.handle_agent_request(
            "oneclass",
            "event",
            {"agent_id": "agent-1", "__tab_id": "88", "type": "stopped", "message": "已停止"},
        )
        state = host.state("oneclass")
        assert state["state"] == "idle"
        assert state["running"] is False
    finally:
        host.close()
        manager.close()


def test_oneclass_rejects_unknown_kind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("oneclass")
        lease(host)
        with pytest.raises(ModuleError):
            host.handle_agent_request(
                "oneclass",
                "answer",
                {
                    "agent_id": "agent-1",
                    "__tab_id": "88",
                    "url": PAGE,
                    "task": {"kind": "essay", "title": "?", "questions": []},
                },
            )
    finally:
        host.close()
        manager.close()


def test_oneclass_panel_and_transcript_fixes() -> None:
    """悬浮窗不限 /plan 路径并启用 Shadow DOM；听力原文优先 sentencejson。"""
    agent = (Path(__file__).resolve().parent.parent / "packages/src/oneclass/web/page-agent.js").read_text(
        encoding="utf-8"
    )
    assert "attachShadow" in agent
    assert "isPrimaryOneClassFrame" in agent
    assert "display:block !important" in agent
    assert '["plan", "exercise", "analysis", "explain"].indexOf(kind)' not in agent
    # 听力原文应先于 info.parse 读取 sentencejson（包含末尾小题）
    assert agent.index("info.sentencejson") < agent.index("info.parse")
    # 跨周选题跳过未解锁周，且不硬编码 <= 11
    assert "if (Number(week.isLock) === 1) continue;" in agent
    assert "index <= 11" not in agent


def test_oneclass_no_double_count_and_keeps_progress_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("oneclass")
        lease(host)
        host.handle_agent_request(
            "oneclass",
            "event",
            {
                "agent_id": "agent-1",
                "__tab_id": "88",
                "type": "status",
                "status": {
                    "url": PAGE,
                    "title": "一课英语学生端",
                    "mode": "exercise",
                    "running": True,
                    "status": "正在请模型作答：阅读理解…",
                    "metrics": {"filled": 5, "exercises": 1, "errors": 0},
                },
            },
        )
        # 后续轮询不应覆盖正在作答的进度提示
        lease(host)
        state = host.state("oneclass")
        assert state["message"] == "正在请模型作答：阅读理解…"
        assert state["stats"]["filled"] == 0
        assert state["stats"]["exercises"] == 0

        host.handle_agent_request(
            "oneclass",
            "event",
            {
                "agent_id": "agent-1",
                "__tab_id": "88",
                "type": "filled",
                "exercise_id": "681",
                "title": "阅读理解",
                "kind": "choice",
                "count": 5,
                "answers": "A B C D A",
            },
        )
        state = host.state("oneclass")
        assert state["state"] == "waiting"
        assert state["stats"]["filled"] == 5
        assert state["stats"]["exercises"] == 1
    finally:
        host.close()
        manager.close()


def test_oneclass_non_content_page_stays_connected_and_agent_start_binds_sender_tab(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, manager, web, _llm = build_host(tmp_path, monkeypatch)
    try:
        # 从非默认标签页悬浮窗点击开始时，应绑定发送方标签页
        host.handle_agent_request("oneclass", "start", {"__tab_id": "99"})
        assert web.target == "99"
        poll = host.handle_agent_request(
            "oneclass",
            "poll",
            {
                "client_id": "agent-home",
                "url": "https://stu.oneclass.cn/index/home",
                "title": "一课英语学生端",
                "mode": "home",
                "frame": "top",
                "has_content": False,
                "__tab_id": "99",
            },
        )
        assert poll["lease"] is True
        state = host.state("oneclass")
        assert state["extra"]["connected"] is True
        assert state["extra"]["page_mode"] == "home"
        assert state["extra"]["target_tab_id"] == "99"
    finally:
        host.close()
        manager.close()
