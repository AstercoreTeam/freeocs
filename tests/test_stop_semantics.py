# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Stop semantics: delivery, acknowledgement and late-callback safety."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from freeocs.capabilities import CapabilityRegistry
from freeocs.config import SettingsStore
from freeocs.events import EventBus
from freeocs.modules import ModuleHost
from freeocs.packages import PackageManager
from freeocs.sdk import ChatResult, ModuleError
from freeocs.transports.browser_bridge import BrowserBridge

from .helpers import make_paths

PAGES = {
    "ucampus": "https://course.unipus.cn/app/cmgt/resource-detail/1",
    "welearn": "https://welearn.sflep.com/student/index.aspx",
    "chaoxing": "https://mooc1.chaoxing.com/mycourse/studentstudy",
    "wisdomtree": "https://onlineweb.zhihuishu.com/studentIndex",
}


class FakeLLM:
    def chat(self, messages, **kwargs):
        return ChatResult(
            message={"role": "assistant", "content": '{"answer":"B","explanation":"ok"}'}
        )

    def close(self) -> None:
        return None


@pytest.fixture()
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleHost]:
    monkeypatch.setenv("FREEOCS_PACKAGES", "source")
    paths = make_paths(tmp_path)
    settings = SettingsStore(paths.settings_file)
    events = EventBus()
    registry = CapabilityRegistry()
    web = BrowserBridge()
    registry.register_core("web.bridge", web)
    manager = PackageManager(paths, settings, events, registry, web=web)
    manager.load_all()
    module_host = ModuleHost(manager, events, manager.asset_url)
    module_host.load()
    registry.register_provider("fake_llm", "llm.chat", FakeLLM(), title="fake")
    registry.set_binding("llm.chat", "fake_llm")
    try:
        yield module_host
    finally:
        module_host.close()
        manager.close()


def poll(module_id: str, client: str = "client-a", *, has_content: bool = True, **extra):
    payload = {
        "client_id": client,
        "url": PAGES[module_id],
        "title": "课程",
        "has_content": has_content,
        "running": True,
        **extra,
    }
    return payload


def agent(host: ModuleHost, module_id: str, method: str, payload: dict | None = None):
    return host.handle_agent_request(module_id, method, payload or {})


def test_ucampus_stop_reaches_a_reloaded_page(host: ModuleHost) -> None:
    host.start("ucampus")
    first = agent(host, "ucampus", "poll", poll("ucampus"))
    assert first["command"]["action"] == "start"
    assert first["command"]["run_id"]
    assert first["active"] is True

    host.stop("ucampus")
    state = host.state("ucampus")
    assert state["running"] is False
    assert state["state"] == "stopping"
    assert state["message"] == "正在停止…"

    # A page that reloaded (new client id) must still receive the stop.
    reloaded = agent(
        host, "ucampus", "poll", poll("ucampus", "client-reloaded", has_content=False)
    )
    assert reloaded["active"] is False
    assert reloaded["stopping"] is True
    assert reloaded["command"] == {"action": "stop"}

    run_id = state["extra"]["run_id"]
    agent(host, "ucampus", "stopped", {"run_id": run_id, "reason": "已停止"})
    assert host.state("ucampus")["state"] == "idle"
    assert host.state("ucampus")["message"] == "已停止"


def test_ucampus_stop_ignores_late_callbacks(host: ModuleHost) -> None:
    host.start("ucampus")
    agent(host, "ucampus", "poll", poll("ucampus"))
    host.stop("ucampus")

    agent(host, "ucampus", "finish", {"reason": "自动学习结束，本次完成 3 道题。"})
    agent(host, "ucampus", "report", {"running": True, "status": "正在答题"})
    state = host.state("ucampus")
    assert state["running"] is False
    assert state["state"] == "stopping"
    assert "自动学习结束" not in state["message"]


def test_ucampus_answer_is_rejected_after_stop(host: ModuleHost) -> None:
    host.start("ucampus")
    host.stop("ucampus")
    with pytest.raises(ModuleError):
        agent(
            host,
            "ucampus",
            "answer",
            {"question": "Pick one.", "options": ["A. a", "B. b"]},
        )


def test_ucampus_stop_without_ack_falls_back_to_idle(host: ModuleHost) -> None:
    host.start("ucampus")
    host.stop("ucampus")
    module = host.get("ucampus").module
    module._stopped_at -= 60  # noqa: SLF001 - simulate a page that never acks
    state = host.state("ucampus")
    assert state["state"] == "idle"
    assert state["message"] == "已停止"


def test_ucampus_start_after_stop_rearms(host: ModuleHost) -> None:
    host.start("ucampus")
    host.stop("ucampus")
    host.start("ucampus")
    response = agent(host, "ucampus", "poll", poll("ucampus", "client-new"))
    assert response["active"] is True
    assert response["stopping"] is False
    assert response["command"]["action"] == "start"
    assert response["command"]["run_id"]
    assert host.state("ucampus")["state"] == "running"


def test_welearn_stop_ack_and_late_finish(host: ModuleHost) -> None:
    host.start("welearn")
    host.stop("welearn")
    state = host.state("welearn")
    assert state["state"] == "stopping"
    assert state["extra"]["stopping"] is True

    response = agent(host, "welearn", "poll", poll("welearn", "welearn-client"))
    assert response["active"] is False
    assert response["desired_running"] is False
    assert response["stopping"] is True

    agent(
        host,
        "welearn",
        "event",
        {"agent_id": "welearn-client", "type": "stopped", "message": "已停止"},
    )
    assert host.state("welearn")["state"] == "idle"

    # A late "finished" must not turn the stop into "waiting for submit".
    agent(
        host,
        "welearn",
        "event",
        {"agent_id": "welearn-client", "type": "finished", "message": "等待手动提交"},
    )
    state = host.state("welearn")
    assert state["state"] == "idle"
    assert state["message"] == "已停止"


def test_chaoxing_stop_ack_and_late_status(host: ModuleHost) -> None:
    host.start("chaoxing")
    host.stop("chaoxing")
    assert host.state("chaoxing")["state"] == "stopping"

    response = agent(host, "chaoxing", "poll", poll("chaoxing", "cx-client"))
    assert response["active"] is False
    assert response["stopping"] is True

    agent(
        host,
        "chaoxing",
        "event",
        {
            "agent_id": "cx-client",
            "type": "status",
            "status": {"running": True, "status": "正在答题"},
        },
    )
    assert host.state("chaoxing")["running"] is False

    agent(
        host,
        "chaoxing",
        "event",
        {"agent_id": "cx-client", "type": "stopped", "message": "已停止"},
    )
    assert host.state("chaoxing")["state"] == "idle"


def test_wisdomtree_stop_ack_and_late_finish(host: ModuleHost) -> None:
    host.start("wisdomtree")
    host.stop("wisdomtree")
    assert host.state("wisdomtree")["state"] == "stopping"

    response = agent(host, "wisdomtree", "poll", poll("wisdomtree", "zhs-client"))
    assert response["desired_running"] is False
    assert response["stopping"] is True

    agent(
        host,
        "wisdomtree",
        "event",
        {"agent_id": "zhs-client", "type": "finished", "message": "等待手动提交"},
    )
    state = host.state("wisdomtree")
    assert state["state"] == "idle"
    assert state["message"] == "已停止"

    agent(
        host,
        "wisdomtree",
        "event",
        {"agent_id": "zhs-client", "type": "stopped", "message": "已停止"},
    )
    assert host.state("wisdomtree")["state"] == "idle"
