# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import freeocs.api as api_module
from freeocs.api import UiApi

SITES = [
    {
        "id": "chaoxing",
        "name": "学习通",
        "description": "课程视频自动播放",
        "url": "https://i.chaoxing.com/",
        "module_id": "chaoxing",
    }
]


class _Bridge:
    def __init__(self, tabs=None, *, fail_activate: bool = False) -> None:
        self.tabs = list(tabs or [])
        self.fail_activate = fail_activate
        self.activated: list[str] = []
        self.listed = 0

    def list_tabs(self, *, timeout: float = 15.0):
        self.listed += 1
        return list(self.tabs)

    def activate(self, pattern: str, *, timeout: float = 15.0):
        if self.fail_activate:
            raise RuntimeError("未找到匹配标签页")
        self.activated.append(pattern)
        return {"ok": True}


class _Modules:
    def __init__(self, *, available: bool = True, running: bool = False) -> None:
        self.available = available
        self.running = running
        self.started: list[str] = []

    def public(self, module_id: str):
        return {
            "id": module_id,
            "name": "学习通",
            "available": self.available,
            "missing": [] if self.available else ["media.asr"],
            "state": {"running": self.running, "state": "idle", "message": ""},
        }

    def start(self, module_id: str):
        self.started.append(module_id)
        self.running = True
        return {"ok": True, "state": {"running": True, "state": "running", "message": ""}}


def _api(tmp_path: Path, modules=None, bridge=None):
    app = SimpleNamespace(
        modules=modules or _Modules(),
        server=SimpleNamespace(bridge=bridge or _Bridge()),
        paths=SimpleNamespace(extension_dir=tmp_path / "ext", data_dir=tmp_path / "data"),
        chromium=SimpleNamespace(target=None),
    )
    return UiApi(app), app


@pytest.fixture(autouse=True)
def _site_list(monkeypatch):
    monkeypatch.setattr(api_module, "supported_websites", lambda: SITES)


def test_start_site_launches_browser_and_module(tmp_path, monkeypatch) -> None:
    launched: list[str] = []
    monkeypatch.setattr(
        api_module,
        "launch_website",
        lambda site_id, **kwargs: launched.append(site_id) or {"site": "学习通", "browser": "Thorium"},
    )
    api, app = _api(tmp_path)

    result = api.start_site("chaoxing")

    assert result["ok"] is True
    assert result["started"] is True
    assert result["launched"] is True
    assert result["reused_tab"] is False
    assert result["module_id"] == "chaoxing"
    assert launched == ["chaoxing"]
    assert app.modules.started == ["chaoxing"]
    assert "已打开浏览器" in result["message"]


def test_start_site_reuses_open_tab(tmp_path, monkeypatch) -> None:
    launched: list[str] = []
    monkeypatch.setattr(
        api_module,
        "launch_website",
        lambda site_id, **kwargs: launched.append(site_id) or {"site": "学习通", "browser": "Thorium"},
    )
    bridge = _Bridge([{"id": 7, "url": "https://mooc1.chaoxing.com/mycourse/studentstudy"}])
    api, _app = _api(tmp_path, bridge=bridge)

    result = api.start_site("chaoxing")

    assert result["ok"] is True
    assert result["launched"] is False
    assert result["reused_tab"] is True
    assert launched == []
    assert bridge.activated == ["chaoxing.com"]
    assert "复用" in result["message"]


def test_start_site_falls_back_when_tab_focus_fails(tmp_path, monkeypatch) -> None:
    launched: list[str] = []
    monkeypatch.setattr(
        api_module,
        "launch_website",
        lambda site_id, **kwargs: launched.append(site_id) or {"site": "学习通", "browser": "Thorium"},
    )
    bridge = _Bridge([{"id": 7, "url": "https://i.chaoxing.com/"}], fail_activate=True)
    api, _app = _api(tmp_path, bridge=bridge)

    result = api.start_site("chaoxing")

    assert result["ok"] is True
    assert result["launched"] is True
    assert launched == ["chaoxing"]


def test_start_site_keeps_running_module(tmp_path, monkeypatch) -> None:
    launched: list[str] = []
    monkeypatch.setattr(
        api_module,
        "launch_website",
        lambda site_id, **kwargs: launched.append(site_id) or {"site": "学习通", "browser": "Thorium"},
    )
    api, app = _api(tmp_path, modules=_Modules(running=True))

    result = api.start_site("chaoxing")

    assert result["ok"] is True
    assert result["already_running"] is True
    assert result["started"] is False
    assert launched == []
    assert app.modules.started == []


def test_start_site_reports_missing_dependencies(tmp_path, monkeypatch) -> None:
    launched: list[str] = []
    monkeypatch.setattr(
        api_module,
        "launch_website",
        lambda site_id, **kwargs: launched.append(site_id) or {"site": "学习通", "browser": "Thorium"},
    )
    api, _app = _api(tmp_path, modules=_Modules(available=False))

    result = api.start_site("chaoxing")

    assert result["ok"] is False
    assert "缺少依赖" in result["error"]
    assert launched == []


def test_start_site_rejects_unknown_site(tmp_path) -> None:
    api, _app = _api(tmp_path)

    result = api.start_site("nope")

    assert result["ok"] is False
    assert "未知的网站" in result["error"]
