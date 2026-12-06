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
from freeocs.app import _active_capabilities, _module_failures
from freeocs.capabilities import CapabilityRegistry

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


class _ModelDownloads:
    def __init__(self, root: Path, catalog: list[dict]) -> None:
        self.default_dir = root
        self._catalog = catalog

    def catalog(self):
        return [dict(item) for item in self._catalog]


def _api(tmp_path: Path, modules=None, bridge=None, models=None):
    app = SimpleNamespace(
        modules=modules or _Modules(),
        server=SimpleNamespace(bridge=bridge or _Bridge()),
        paths=SimpleNamespace(extension_dir=tmp_path / "ext", data_dir=tmp_path / "data"),
        chromium=SimpleNamespace(target=None),
        model_downloads=models or _ModelDownloads(tmp_path / "models", []),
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


def test_active_capabilities_reports_effective_provider() -> None:
    registry = CapabilityRegistry()
    registry.register_provider("asr_openai", "media.asr", object())
    registry.register_provider("asr_whisper", "media.asr", object())
    registry.register_provider("tts_kokoclone", "media.tts", object())
    registry.set_binding("media.asr", "asr_whisper")

    active = _active_capabilities(registry)

    assert active["media.asr"] == "asr_whisper"
    assert active["media.tts"] == "tts_kokoclone"
    assert _active_capabilities(None) == {}


def test_check_model_installed_reports_state(tmp_path, monkeypatch) -> None:
    root = tmp_path / "models"
    (root / "vocoder").mkdir(parents=True)
    (root / "vocoder" / "pytorch_model.bin").write_bytes(b"x" * 8)
    catalog = [
        {
            "id": "vocoder",
            "name": "Vocos 声码器",
            "kind": "files",
            "files": ["vocoder/config.yaml", "vocoder/pytorch_model.bin"],
        }
    ]
    api, _app = _api(tmp_path, models=_ModelDownloads(root, catalog))

    import freeocs.model_inventory as model_inventory

    monkeypatch.setattr(model_inventory, "bundled_model_roots", lambda: [])
    partial = api.check_model_installed("vocoder")
    assert partial["ok"] is True
    assert partial["installed"] is False
    assert partial["missing"] == ["vocoder/config.yaml"]

    (root / "vocoder" / "config.yaml").write_text("y", encoding="utf-8")
    complete = api.check_model_installed("vocoder")
    assert complete["installed"] is True
    assert complete["missing"] == []

    unknown = api.check_model_installed("nope")
    assert unknown["ok"] is False
    assert "未知模型" in unknown["error"]


def test_check_model_installed_counts_bundled_models(tmp_path, monkeypatch) -> None:
    download_dir = tmp_path / "data" / "models"
    bundled = tmp_path / "install" / "models"
    (bundled / "vocoder").mkdir(parents=True)
    (bundled / "vocoder" / "config.yaml").write_text("y", encoding="utf-8")
    (bundled / "vocoder" / "pytorch_model.bin").write_bytes(b"x" * 8)
    catalog = [
        {
            "id": "vocoder",
            "name": "Vocos 声码器",
            "kind": "files",
            "files": ["vocoder/config.yaml", "vocoder/pytorch_model.bin"],
        }
    ]
    api, _app = _api(tmp_path, models=_ModelDownloads(download_dir, catalog))

    import freeocs.model_inventory as model_inventory

    monkeypatch.setattr(model_inventory, "bundled_model_roots", lambda: [bundled])
    result = api.check_model_installed("vocoder")

    assert result["installed"] is True
    assert result["directory"] == str(bundled)


def test_module_failures_reports_load_errors() -> None:
    packages = [
        {
            "id": "chaoxing",
            "name": "学习通",
            "type": "module",
            "enabled": True,
            "status": "error",
            "load_error": "ModuleNotFoundError: No module named 'freeocs.agent_state'",
        },
        {
            "id": "ucampus",
            "name": "U校园",
            "type": "module",
            "enabled": True,
            "status": "unavailable",
            "missing": ["media.asr"],
        },
        {
            "id": "welearn",
            "name": "WE Learn",
            "type": "module",
            "enabled": False,
            "status": "error",
            "load_error": "boom",
        },
        {
            "id": "llm_openai",
            "name": "OpenAI",
            "type": "plugin",
            "enabled": True,
            "status": "error",
            "load_error": "boom",
        },
        {"id": "wisdomtree", "name": "智慧树", "type": "module", "enabled": True, "status": "ready"},
    ]

    failures = _module_failures(packages)

    assert [item["id"] for item in failures] == ["chaoxing", "ucampus"]
    assert "agent_state" in failures[0]["error"]
    assert failures[1]["error"] == "缺少能力：media.asr"
