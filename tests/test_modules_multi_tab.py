# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Per-page module sessions: several pages can run at the same time."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from freeocs.events import EventBus
from freeocs.modules import ModuleHost, RegisteredModule
from freeocs.sdk import Module


class FakeModule(Module):
    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self._active = False
        self._running = False
        self._state = "idle"
        self._message = "等待开始"
        self._target_tab_id = ""
        self._updated_at = "2026-12-05T00:00:00+08:00"

    def start(self) -> None:
        self._active = True
        self._running = True
        self._state = "running"
        self._message = "运行中"

    def stop(self) -> None:
        self._active = False
        self._running = False
        self._state = "idle"
        self._message = "已停止"

    def status(self) -> dict[str, Any]:
        return {
            "running": self._running,
            "state": self._state,
            "message": self._message,
            "updated_at": self._updated_at,
        }

    def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "action": action}

    def handle_agent_request(self, method: str, payload: dict[str, Any]) -> Any:
        if method == "start":
            self.start()
            self._target_tab_id = str(payload.get("__tab_id", "") or "")
        elif method == "stop":
            self.stop()
        elif method == "touch":
            self._message = str(payload.get("message", "") or "")
        return self.status()


def make_host() -> tuple[ModuleHost, FakeModule]:
    manifest = SimpleNamespace(id="demo", name="Demo", version="1.0.0")
    package = SimpleNamespace(manifest=manifest, status="ready", enabled=True)
    primary = FakeModule(None)  # type: ignore[arg-type]
    host = ModuleHost(None, EventBus(), lambda *_: "")  # type: ignore[arg-type]
    host._modules["demo"] = RegisteredModule(package=package, module=primary)
    return host, primary


def test_two_starts_run_in_independent_sessions() -> None:
    host, primary = make_host()

    host.handle_agent_request("demo", "start", {"__tab_id": "11"})
    host.handle_agent_request("demo", "start", {"__tab_id": "22"})
    host.handle_agent_request("demo", "touch", {"__tab_id": "22", "message": "第二个页面"})

    entry = host.get("demo")
    assert entry is not None
    assert len(entry.sessions) == 2
    first, second = entry.sessions["11"], entry.sessions["22"]
    assert first is not second
    assert primary._active is False
    assert first._message == "运行中"
    assert second._message == "第二个页面"


def test_new_tab_joins_the_only_running_page() -> None:
    host, _primary = make_host()
    host.handle_agent_request("demo", "start", {"__tab_id": "11"})

    # Course page opened its content tab; no start was clicked there.
    status = host.handle_agent_request("demo", "poll", {"__tab_id": "33"})
    host.handle_agent_request("demo", "touch", {"__tab_id": "33", "message": "内容页"})

    entry = host.get("demo")
    assert entry is not None
    assert len(entry.sessions) == 1
    assert status["running"] is True
    assert entry.sessions["11"]._message == "内容页"


def test_opened_tab_follows_its_parent_run() -> None:
    host, _primary = make_host()
    host.handle_agent_request("demo", "start", {"__tab_id": "11"})
    host.handle_agent_request("demo", "start", {"__tab_id": "22"})

    host.handle_agent_request(
        "demo", "touch", {"__tab_id": "33", "__opener_tab_id": "22", "message": "第二个页面的子页"}
    )

    entry = host.get("demo")
    assert entry is not None
    assert entry.sessions["22"]._message == "第二个页面的子页"
    assert entry.sessions["11"]._message == "运行中"


def test_stop_stops_every_page() -> None:
    host, primary = make_host()
    host.handle_agent_request("demo", "start", {"__tab_id": "11"})
    host.handle_agent_request("demo", "start", {"__tab_id": "22"})

    result = host.stop("demo")

    entry = host.get("demo")
    assert entry is not None
    assert entry.sessions == {}
    assert entry.tab_owner == {}
    assert primary._active is False
    assert result["state"]["running"] is False


def test_state_reports_running_pages() -> None:
    host, _primary = make_host()
    host.handle_agent_request("demo", "start", {"__tab_id": "44"})

    state = host.state("demo")

    assert state["running"] is True
    assert state["sessions"] == [
        {"tab_id": "44", "running": True, "state": "running", "message": "运行中"}
    ]


def test_primary_instance_keeps_its_bound_tab() -> None:
    host, primary = make_host()
    primary._target_tab_id = "88"

    host.handle_agent_request("demo", "start", {"__tab_id": "88"})

    entry = host.get("demo")
    assert entry is not None
    assert entry.sessions == {}
    assert primary._active is True


def test_content_frame_tab_stays_in_the_running_session() -> None:
    host, _primary = make_host()
    host.handle_agent_request("demo", "start", {"__tab_id": "81"})

    host.handle_agent_request(
        "demo",
        "poll",
        {"__tab_id": "82", "url": "https://content.example/video/1", "has_content": True},
    )

    entry = host.get("demo")
    assert entry is not None
    assert set(entry.sessions) == {"81"}
