# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import httpx


def test_health(running_server) -> None:
    server, _manager, _host = running_server
    response = httpx.get(f"{server.base_url}/health", timeout=5)
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["name"] == "llmFWL"


def test_module_api_requires_extension_header(running_server) -> None:
    server, _manager, _host = running_server
    url = f"{server.base_url}/api/module/demo_module/ping"
    response = httpx.post(url, json={}, timeout=5)
    assert response.status_code == 403
    response = httpx.post(
        url,
        json={},
        headers={"X-FreeOCS-Client": "browser-bridge"},
        timeout=5,
    )
    assert response.status_code == 400


def test_agents_endpoint_empty(running_server) -> None:
    server, _manager, _host = running_server
    response = httpx.get(f"{server.base_url}/extension/agents", params={"url": "https://example.com"}, timeout=5)
    assert response.status_code == 200
    assert response.json()["agents"] == []


def test_unknown_path(running_server) -> None:
    server, _manager, _host = running_server
    response = httpx.get(f"{server.base_url}/nope", timeout=5)
    assert response.status_code == 404


def _register(server, version: str) -> dict:
    response = httpx.post(
        f"{server.base_url}/extension/register",
        json={"browser": "chrome", "version": version, "extension_id": "test"},
        timeout=5,
    )
    assert response.status_code == 200
    return response.json()


def test_extension_register_warns_on_stale_version(running_server) -> None:
    server, _manager, _host = running_server
    server.extension_version = "0.2.2"
    before = server.events.last_seq

    _register(server, "0.2.1")

    events = server.events.since(before, limit=50)["events"]
    assert any(
        event["level"] == "warn" and "0.2.1" in event["message"] and "0.2.2" in event["message"]
        for event in events
    )
    status = server.bridge_status()
    assert status["expected_version"] == "0.2.2"
    assert status["stale"] is True


def test_extension_register_accepts_current_version(running_server) -> None:
    server, _manager, _host = running_server
    server.extension_version = "0.2.2"
    before = server.events.last_seq

    _register(server, "0.2.2")

    events = server.events.since(before, limit=50)["events"]
    assert not [event for event in events if event["level"] == "warn"]
    status = server.bridge_status()
    assert status["expected_version"] == "0.2.2"
    assert status["stale"] is False


def test_extension_poll_reports_version_from_header(running_server) -> None:
    server, _manager, _host = running_server
    server.extension_version = "0.2.2"
    before = server.events.last_seq

    def poll() -> None:
        response = httpx.get(
            f"{server.base_url}/extension/poll",
            params={"timeout": "0.1"},
            headers={"X-FreeOCS-Extension-Version": "0.2.1"},
            timeout=5,
        )
        assert response.status_code == 200

    poll()
    poll()

    status = server.bridge_status()
    assert status["info"]["version"] == "0.2.1"
    assert status["stale"] is True
    warnings = [
        event
        for event in server.events.since(before, limit=50)["events"]
        if event["level"] == "warn"
    ]
    assert len(warnings) == 1
